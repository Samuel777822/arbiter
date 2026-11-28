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
                                "subject": row["subject"], "textContent": row["body"]})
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
