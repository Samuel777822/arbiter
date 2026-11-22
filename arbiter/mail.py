"""Emails. Everything goes into the outbox first (a record of what was said to whom). With BREVO_API_KEY + EMAIL_FROM set
it is also sent; without them (on a laptop) it stays in the outbox marked 'local' and founders can read it in the console."""
from __future__ import annotations

import os

import httpx

from .db import DB, new_id, now

BASE_URL_DEFAULT = "http://localhost:8800"


def base_url() -> str:
    return os.getenv("ARBITER_BASE_URL", BASE_URL_DEFAULT).rstrip("/")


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
        db.update("outbox", {"id": row["id"]}, {"status": "sent" if ok else "failed", "sent_at": now() if ok else "",
                                                "error": "" if ok else f"HTTP {resp.status_code}"})
    except httpx.HTTPError as exc:
        db.update("outbox", {"id": row["id"]}, {"status": "failed", "error": type(exc).__name__})
    return row
