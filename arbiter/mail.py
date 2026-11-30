"""Emails. Everything goes into the outbox first (a record of what was said to whom). With BREVO_API_KEY + EMAIL_FROM set
it is also sent; without them (on a laptop) it stays in the outbox marked 'local' and founders can read it in the console."""
from __future__ import annotations

import os

import httpx

from .db import DB, new_id, now

BASE_URL_DEFAULT = "http://localhost:8800"


PRODUCTION_URL = "https://arbiter.agentdaemon.xyz"     # 29 Nov: Arbiter's own address; every link in emails, QR codes and cards


def base_url() -> str:
    default = PRODUCTION_URL if os.getenv("APP_ENV") == "production" else BASE_URL_DEFAULT
    return os.getenv("ARBITER_BASE_URL", default).rstrip("/")


EVENT_WORDS = {"requests": "Brevo accepted it", "delivered": "Delivered to the inbox server", "opened": "Opened",
               "clicks": "A link was clicked", "deferred": "Delayed: the receiving server asked Brevo to try later",
               "softBounces": "Bounced for now (mailbox full or server busy)", "hardBounces": "Bounced: the address does not exist",
               "blocked": "Blocked by Brevo (this address bounced or complained before)", "spam": "Marked as spam by the reader",
               "invalid": "Invalid address", "error": "Brevo could not send it", "unsubscribed": "The reader unsubscribed",
               "loadedByProxy": "Opened (through a mail proxy)"}


def brevo_events(email: str, days: int = 7) -> dict:
    """What Brevo knows about the emails sent to one address in the last few days: accepted, delivered, bounced, blocked..."""
    key = os.getenv("BREVO_API_KEY", "").strip()
    if not key:
        return {"error": "Email is not set up on this server."}
    try:
        resp = httpx.get("https://api.brevo.com/v3/smtp/statistics/events", timeout=15,
                         headers={"api-key": key, "accept": "application/json"},
                         params={"email": email, "days": days, "limit": 50, "sort": "desc"})
    except httpx.HTTPError as exc:
        return {"error": f"Brevo could not be reached ({type(exc).__name__})."}
    if resp.status_code != 200:
        return {"error": f"Brevo answered {resp.status_code}: {resp.text[:200]}"}
    events = []
    for e in (resp.json() or {}).get("events") or []:
        events.append({"when": str(e.get("date", ""))[:25].replace("T", " "),          # with Brevo's time zone "subject": str(e.get("subject", ""))[:160],
                       "event": e.get("event", ""), "what": EVENT_WORDS.get(e.get("event", ""), e.get("event", "")),
                       "reason": str(e.get("reason", ""))[:300], "from": e.get("from", "")})
    return {"events": events}


def html_of(subject: str, body: str) -> str:
    """The same email as HTML, in Arbiter's look (30 Nov redesign): a light card with a Crimson light bar, the wordmark, the text
    as paragraphs and every link that stands on its own line as a button. Inline styles only, because mail apps drop <style>.
    The plain text stays the real message; this is how it looks in mail apps that show HTML."""
    import html as _h
    import re as _re
    paras = []
    for block in _re.split(r"\n\s*\n", (body or "").strip()):
        lines = [ln.rstrip() for ln in block.splitlines()]
        if len(lines) == 1 and _re.fullmatch(r"https?://\S+", lines[0].strip()):
            url = _h.escape(lines[0].strip(), quote=True)
            paras.append(f'<p style="margin:22px 0"><a href="{url}" style="display:inline-block;background:#9b1b30;'
                         f'background-image:linear-gradient(135deg,#ff2d4a,#e8513f);color:#ffffff;text-decoration:none;'
                         f'font-weight:600;padding:12px 22px;border-radius:999px">Open in Arbiter &rarr;</a><br>'
                         f'<span style="font-size:12px;color:#67626b;word-break:break-all">{url}</span></p>')
            continue
        text = "<br>".join(_h.escape(ln) for ln in lines)
        text = _re.sub(r"(https?://[^\s<]+)", lambda m: f'<a href="{m.group(1)}" style="color:#9b1b30">{m.group(1)}</a>', text)
        paras.append(f'<p style="margin:0 0 16px">{text}</p>')
    return (
        '<!doctype html><html><body style="margin:0;padding:0;background:#f3f0ea">'
        '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f3f0ea;padding:28px 12px">'
        '<tr><td align="center"><table role="presentation" width="100%" cellpadding="0" cellspacing="0" '
        'style="max-width:600px;background:#fffdf9;border-radius:18px;overflow:hidden;border:1px solid #e6dfd6">'
        '<tr><td style="height:6px;background:#ff2d4a;background-image:linear-gradient(90deg,#5c0a1c,#ff2d4a,#ffb35c,#ff2d4a,#5c0a1c)"></td></tr>'
        '<tr><td style="padding:26px 32px 6px;font-family:Arial,Helvetica,sans-serif">'
        '<div style="font-size:20px;font-weight:700;letter-spacing:.06em;color:#141013">ARBITER '
        '<span style="font-size:11px;font-weight:500;letter-spacing:.12em;color:#9b1b30">BY TECHGATES</span></div>'
        f'<div style="margin-top:18px;font-size:22px;line-height:1.3;font-weight:700;color:#141013">{_h.escape(subject)}</div></td></tr>'
        '<tr><td style="padding:14px 32px 8px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.65;color:#2a2530">'
        + "".join(paras) +
        '</td></tr><tr><td style="padding:18px 32px 26px;border-top:1px solid #efe8df;font-family:Arial,Helvetica,sans-serif;'
        'font-size:12px;color:#67626b">Arbiter recommends; judges decide. &middot; '
        f'<a href="{base_url()}" style="color:#9b1b30">arbiter.agentdaemon.xyz</a></td></tr>'
        '</table></td></tr></table></body></html>')


def send(db: DB, to: str, subject: str, body: str, *, kind: str = "", org_id: str = "", event_id: str = "") -> dict:
    row = db.insert("outbox", {"id": new_id(), "to_email": to.strip().lower(), "subject": subject[:200], "body": body[:20000],
                               "kind": kind, "org_id": org_id, "event_id": event_id, "status": "queued", "error": "",
                               "created_at": now(), "sent_at": ""})
    key, sender = os.getenv("BREVO_API_KEY", "").strip(), os.getenv("EMAIL_FROM", "").strip()
    if not (key and sender):
        db.update("outbox", {"id": row["id"]}, {"status": "local"})
        return {**row, "status": "local"}
    try:
        resp = httpx.post("https://api.brevo.com/v3/smtp/email", timeout=15,
                          headers={"api-key": key, "accept": "application/json", "content-type": "application/json"},
                          json={"sender": {"email": sender, "name": "Arbiter"}, "to": [{"email": row["to_email"]}],
                                "subject": row["subject"], "textContent": row["body"],
                                "htmlContent": html_of(row["subject"], row["body"])})
        ok = resp.status_code in (200, 201, 202)
        ref = ""
        if ok:
            try:
                ref = "brevo:" + str(resp.json().get("messageId", ""))[:180]      # to ask Brevo later what became of it
            except ValueError:
                ref = ""
        db.update("outbox", {"id": row["id"]}, {"status": "sent" if ok else "failed", "sent_at": now() if ok else "",
                                                "error": ref if ok else f"HTTP {resp.status_code}: {resp.text[:200]}"})
    except httpx.HTTPError as exc:
        db.update("outbox", {"id": row["id"]}, {"status": "failed", "error": type(exc).__name__})
    return row
