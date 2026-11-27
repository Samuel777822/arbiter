"""27 Nov: teams pay their fee online with Paytm (prepared, off until the merchant keys are set). Paytm is faked here."""
from arbiter import payments
from arbiter.db import DB
from tests.conftest import sign_in
from tests.test_engine import one
from tests.test_teams import ready_event, student


class FakePaytm:
    def __init__(self, monkeypatch):
        self.calls, self.status = [], {"resultStatus": "PENDING"}
        self.amount = "40.00"
        monkeypatch.setenv("PAYTM_MID", "TESTMID123")
        monkeypatch.setenv("PAYTM_MERCHANT_KEY", "k" * 16)
        monkeypatch.setattr(payments, "TRANSPORT", self.post)
        monkeypatch.setattr(payments, "sign", lambda text, key: "SIGNED")
        monkeypatch.setattr(payments, "verify", lambda params, key, checksum: checksum == "GOOD")

    def post(self, url, payload):
        self.calls.append((url, payload))
        assert payload["head"]["signature"] == "SIGNED"
        if "initiateTransaction" in url:
            return {"body": {"resultInfo": {"resultStatus": "S", "resultCode": "0000"}, "txnToken": "TOKEN-1"}}
        order = payload["body"]["orderId"]
        return {"body": {"resultInfo": self.status, "orderId": order, "txnAmount": self.amount, "txnId": "T99"}}


def team_with_fee(app, paise=4000):
    c, token, org, slug, code = ready_event(app)
    d = DB()
    d.run("UPDATE events SET price_per_team_paise = ?, payer = 'teams' WHERE slug = ?", (paise, slug))
    d.commit()
    d.close()
    lead, ltoken = student(app, "ananya@college.edu", "Ananya R")
    lead.post(f"/e/{slug}/join", data={"csrf": ltoken, "do": "create", "event_code": code, "name": "Team Lumen"})
    return c, slug, lead, ltoken, one("SELECT * FROM teams WHERE name = 'Team Lumen'")


def test_without_paytm_keys_teams_pay_their_organizers(app):
    c, slug, lead, ltoken, team = team_with_fee(app)
    page = lead.get(f"/e/{slug}/team").get_data(as_text=True)
    assert "Pay your organizers the way they told you" in page and "with Paytm" not in page
    page = lead.post(f"/e/{slug}/team/pay", data={"csrf": ltoken}, follow_redirects=True).get_data(as_text=True)
    assert "Online payment is not switched on yet" in page


def test_a_team_pays_and_only_paytms_own_answer_marks_it_paid(app, monkeypatch):
    fake = FakePaytm(monkeypatch)
    c, slug, lead, ltoken, team = team_with_fee(app)
    assert "Pay ₹40 with Paytm" in lead.get(f"/e/{slug}/team").get_data(as_text=True)
    r = lead.post(f"/e/{slug}/team/pay", data={"csrf": ltoken})
    page = r.get_data(as_text=True)
    assert "merchants/TESTMID123.js" in page and "TOKEN-1" in page and "40.00" in page
    assert "securestage.paytmpayments.com" in r.headers["Content-Security-Policy"]
    url, payload = fake.calls[0]
    body = payload["body"]
    assert body["txnAmount"] == {"value": "40.00", "currency": "INR"} and body["websiteName"] == "WEBSTAGING"
    assert body["callbackUrl"].endswith("/payments/paytm/callback") and set(body["userInfo"]) == {"custId"}   # no email or phone
    order = one("SELECT * FROM payments WHERE team_id = ?", (team["id"],))["order_id"]

    paytm = app.test_client()                                   # Paytm's post: not signed in, no form token
    r = paytm.post("/payments/paytm/callback", data={"ORDERID": order, "STATUS": "TXN_SUCCESS", "CHECKSUMHASH": "GOOD"})
    assert r.status_code == 302 and r.headers["Location"].endswith("?payment=pending")         # Paytm itself says pending
    assert one("SELECT paid_status FROM teams WHERE id = ?", (team["id"],))["paid_status"] == "unpaid"
    assert "Already paid? Check again" in lead.get(f"/e/{slug}/team").get_data(as_text=True)

    fake.status = {"resultStatus": "TXN_SUCCESS", "resultCode": "01"}
    r = lead.post(f"/e/{slug}/team/pay/check", data={"csrf": ltoken})
    assert r.headers["Location"].endswith("?payment=paid")
    assert one("SELECT paid_status FROM teams WHERE id = ?", (team["id"],))["paid_status"] == "paid"
    page = lead.get(f"/e/{slug}/team?payment=paid").get_data(as_text=True)
    assert "Payment received" in page and "with Paytm" not in page
    page = lead.post(f"/e/{slug}/team/pay", data={"csrf": ltoken}, follow_redirects=True).get_data(as_text=True)
    assert "already paid" in page                                                              # never charged twice


def test_a_wrong_amount_or_a_forged_callback_never_marks_a_team_paid(app, monkeypatch):
    fake = FakePaytm(monkeypatch)
    c, slug, lead, ltoken, team = team_with_fee(app)
    lead.post(f"/e/{slug}/team/pay", data={"csrf": ltoken})
    order = one("SELECT * FROM payments WHERE team_id = ?", (team["id"],))["order_id"]
    fake.status, fake.amount = {"resultStatus": "TXN_SUCCESS"}, "1.00"                        # paid, but ₹1 instead of ₹40
    app.test_client().post("/payments/paytm/callback", data={"ORDERID": order, "STATUS": "TXN_SUCCESS", "CHECKSUMHASH": "FORGED"})
    assert one("SELECT status FROM payments WHERE order_id = ?", (order,))["status"] == "review"
    assert one("SELECT paid_status FROM teams WHERE id = ?", (team["id"],))["paid_status"] == "unpaid"
    assert app.test_client().post("/payments/paytm/callback", data={"ORDERID": "NOPE"}).status_code == 404
    log = DB().one("SELECT * FROM audit_log WHERE action = 'payment_callback'")
    assert '"genuine": false' in log["detail"]
