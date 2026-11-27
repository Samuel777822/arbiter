"""Paytm Payment Gateway (JS Checkout): each team pays its fee online. Prepared 27 Nov; switched off until PAYTM_MID and
PAYTM_MERCHANT_KEY are set.

How a payment goes:
1. A team member presses "Pay". We create an order and ask Paytm for a one-time transaction token (Initiate Transaction API),
   signed with our merchant key.
2. Their browser opens Paytm's own payment window (JS Checkout) with that token. Card, UPI and wallet details go to Paytm only;
   Arbiter never sees them.
3. Paytm sends the result to our callback. We check its signature, then ask Paytm's Transaction Status API ourselves, and
   only a TXN_SUCCESS for the exact order and amount marks the team as paid. Nothing the browser says is trusted on its own.

Settings (Render > Environment):
  PAYTM_MID            the merchant id from the Paytm dashboard
  PAYTM_MERCHANT_KEY   the merchant key (secret: only in Render, never in code or chat)
  PAYTM_ENV            staging (test money) or production
  PAYTM_WEBSITE        optional; WEBSTAGING on staging, DEFAULT in production unless Paytm gives another
  PAYTM_HOST           optional; Paytm's host if it changes (staging https://securestage.paytmpayments.com,
                       production https://secure.paytmpayments.com)
"""
from __future__ import annotations

import json
import os
import secrets
import time

import httpx

from .db import DB, new_id, now

HOSTS = {"staging": "https://securestage.paytmpayments.com", "production": "https://secure.paytmpayments.com"}


def settings() -> dict:
    env = "production" if os.getenv("PAYTM_ENV", "staging").strip().lower() == "production" else "staging"
    return {"mid": os.getenv("PAYTM_MID", "").strip(), "key": os.getenv("PAYTM_MERCHANT_KEY", "").strip(), "env": env,
            "website": os.getenv("PAYTM_WEBSITE", "").strip() or ("DEFAULT" if env == "production" else "WEBSTAGING"),
            "host": (os.getenv("PAYTM_HOST", "").strip() or HOSTS[env]).rstrip("/")}


def enabled() -> bool:
    s = settings()
    return bool(s["mid"] and s["key"])


def script_url() -> str:
    s = settings()
    return f"{s['host']}/merchantpgpui/checkoutjs/merchants/{s['mid']}.js"


# ---------------------------------------------------------------- signatures (Paytm's own checksum library)
def sign(text: str, key: str) -> str:
    from paytmchecksum import generateSignature             # Paytm's own library (paytmchecksum, which uses pycryptodome)
    return generateSignature(text, key)


def verify(params: dict | str, key: str, checksum: str) -> bool:
    from paytmchecksum import verifySignature
    try:
        return bool(verifySignature(dict(params) if isinstance(params, dict) else params, key, checksum))
    except Exception:
        return False


def _post(url: str, payload: dict) -> dict:
    """POST JSON to Paytm; tests replace this."""
    resp = httpx.post(url, json=payload, timeout=20)
    return resp.json()


TRANSPORT = _post


def _signed(body: dict) -> dict:
    s = settings()
    text = json.dumps(body, separators=(",", ":"))
    return {"body": body, "head": {"signature": sign(text, s["key"])}}


# ---------------------------------------------------------------- the three steps
def amount_text(paise: int) -> str:
    return f"{paise / 100:.2f}"


def start(db: DB, event: dict, team: dict, user: dict, callback_url: str) -> dict:
    """Create an order for this team's fee and get Paytm's transaction token. Returns the payment row (with txn_token)."""
    s = settings()
    paise = int(event.get("price_per_team_paise") or 0)
    if not enabled():
        raise ValueError("Online payment is not switched on yet. Pay your organizers the way they told you.")
    if paise <= 0:
        raise ValueError("This hackathon has no fee set yet.")
    if team.get("paid_status") in ("paid", "waived", "organizer"):
        raise ValueError("Your team's fee is already paid.")
    order_id = f"ARB{int(time.time())}{secrets.token_hex(4).upper()}"          # alphanumeric, under 50 characters
    body = {"requestType": "Payment", "mid": s["mid"], "websiteName": s["website"], "orderId": order_id,
            "callbackUrl": callback_url, "txnAmount": {"value": amount_text(paise), "currency": "INR"},
            "userInfo": {"custId": user["id"]}}                                   # no name, email or phone sent to Paytm
    out = TRANSPORT(f"{s['host']}/theia/api/v1/initiateTransaction?mid={s['mid']}&orderId={order_id}", _signed(body))
    info = ((out or {}).get("body") or {}).get("resultInfo") or {}
    token = ((out or {}).get("body") or {}).get("txnToken", "")
    row = db.insert("payments", {"id": new_id(), "event_id": event["id"], "team_id": team["id"], "org_id": event["org_id"],
                                 "order_id": order_id, "gateway": "paytm", "gateway_ref": "",
                                 "amount_paise": paise, "status": "started" if token else "failed",
                                 "paytm_status": info.get("resultStatus", ""), "message": str(info.get("resultMsg", ""))[:300],
                                 "created_by": user["id"], "created_at": now(), "updated_at": now(), "paid_at": ""})
    db.audit("payment_started", user["email"], org_id=event["org_id"], event_id=event["id"], team=team["name"], order=order_id,
             ok=bool(token))
    if not token:
        raise ValueError("Paytm could not start the payment. Please try again in a minute.")
    return {**row, "txn_token": token}


def confirm(db: DB, order_id: str) -> dict:
    """Ask Paytm for the final status of one order and record it. Only TXN_SUCCESS for the exact amount marks the team paid."""
    s = settings()
    pay = db.one("SELECT * FROM payments WHERE order_id = ?", (order_id,))
    if not pay:
        raise ValueError("Unknown order.")
    if pay["status"] == "paid":
        return pay
    out = TRANSPORT(f"{s['host']}/v3/order/status", _signed({"mid": s["mid"], "orderId": order_id}))
    body = (out or {}).get("body") or {}
    info = body.get("resultInfo") or {}
    result = info.get("resultStatus", "")
    amount_ok = body.get("txnAmount") == amount_text(pay["amount_paise"]) and body.get("orderId") == order_id
    status = "paid" if result == "TXN_SUCCESS" and amount_ok else ("failed" if result == "TXN_FAILURE" else "pending")
    if result == "TXN_SUCCESS" and not amount_ok:
        status = "review"                                  # paid, but not what we asked for: a founder looks at it
    values = {"status": status, "paytm_status": result, "message": str(info.get("resultMsg", ""))[:300],
              "gateway_ref": str(body.get("txnId", ""))[:80], "updated_at": now()}
    if status == "paid":
        values["paid_at"] = now()
        db.update("teams", {"id": pay["team_id"]}, {"paid_status": "paid"})
    db.update("payments", {"id": pay["id"]}, values)
    db.audit("payment_" + status, "paytm", event_id=pay["event_id"], order=order_id, txn=values["gateway_ref"])
    return {**pay, **values}


def callback_is_genuine(form: dict) -> bool:
    """The callback's CHECKSUMHASH must match the other fields, signed with our key. Even then, confirm() asks Paytm."""
    s = settings()
    params = {k: v for k, v in form.items() if k != "CHECKSUMHASH"}
    return bool(form.get("CHECKSUMHASH")) and verify(params, s["key"], form["CHECKSUMHASH"])
