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


OUTBOX_COLS = ("id", "to_email", "subject", "body", "kind", "org_id", "event_id", "status", "error", "created_at", "sent_at",
               "dedupe", "attempts", "next_try_at")
MAX_TRIES = 4                                   # 11 Dec (audit BUG-029): a failed email is tried again, up to 4 times in all
RETRY_AFTER_S = (60, 300, 1800)                 # ...1 minute, 5 minutes and 30 minutes after each failure
INLINE = False                                  # tests set True: deliver at commit, in the same thread, so they can look at it


def configured() -> bool:
    return bool(os.getenv("BREVO_API_KEY", "").strip() and os.getenv("EMAIL_FROM", "").strip())


def _row(to: str, subject: str, body: str, kind: str, org_id: str, event_id: str, dedupe: str) -> dict:
    return {"id": new_id(), "to_email": to.strip().lower(), "subject": subject[:200], "body": body[:20000], "kind": kind,
            "org_id": org_id, "event_id": event_id, "status": "queued" if configured() else "local", "error": "",
            "created_at": now(), "sent_at": "", "dedupe": dedupe[:200], "attempts": 0, "next_try_at": ""}


DEDUPE_CONFLICT = "ON CONFLICT (dedupe) WHERE dedupe != '' DO NOTHING"


def send_now(db: DB, to: str, subject: str, body: str, **kw) -> dict:
    """One email the person pressing waits for (the founders' test email, resend, write): saved and committed first, then
    handed to Brevo in this request so the page can say whether it was accepted. Returns the outbox row as it ends up."""
    row = send(db, to, subject, body, _later=False, **kw)
    db.commit()
    if row["status"] == "queued":
        deliver(db, row["id"])
    return db.one("SELECT * FROM outbox WHERE id = ?", (row["id"],)) or row


def send(db: DB, to: str, subject: str, body: str, *, kind: str = "", org_id: str = "", event_id: str = "",
         dedupe: str = "", _later: bool = True) -> dict:
    """11 Dec (audit BUG-002/003): an email is a row in the outbox, written in the page's own transaction. It is sent by a
    background sender only once that transaction is committed (the transactional outbox), so a page never waits for Brevo
    and a rolled-back action never emails anyone. dedupe: a key that may be emailed only once, ever (a second send with the
    same key, from a double click or two people pressing at once, writes nothing and returns status 'duplicate')."""
    row = _row(to, subject, body, kind, org_id, event_id, dedupe)
    if dedupe:
        cur = db.run(f"INSERT INTO outbox ({', '.join(OUTBOX_COLS)}) VALUES ({', '.join('?' for _ in OUTBOX_COLS)}) {DEDUPE_CONFLICT}",
                     [row[c] for c in OUTBOX_COLS])
        if cur.rowcount == 0:
            return {**row, "status": "duplicate"}
    else:
        db.insert("outbox", row)
    if row["status"] == "queued" and _later:
        db.on_commit(lambda: deliver_soon([row["id"]]))
    return row


def send_many(db: DB, messages: list[dict]) -> int:
    """Many emails in one batch (results and certificates for every participant): each message is a dict of send()'s
    arguments (to, subject, body, kind, org_id, event_id, dedupe). Keys already emailed are skipped. Returns how many were
    queued: the honest number, never "everyone" when some were already sent."""
    rows = [_row(m["to"], m["subject"], m["body"], m.get("kind", ""), m.get("org_id", ""), m.get("event_id", ""),
                 m.get("dedupe", "")) for m in messages]
    keys = [r["dedupe"] for r in rows if r["dedupe"]]
    seen: set[str] = set()
    for i in range(0, len(keys), 500):
        part = keys[i:i + 500]
        seen |= {r["dedupe"] for r in db.all(f"SELECT dedupe FROM outbox WHERE dedupe IN ({','.join('?' * len(part))})", part)}
    fresh, batch = [], set()
    for r in rows:
        if r["dedupe"] and (r["dedupe"] in seen or r["dedupe"] in batch):
            continue
        batch.add(r["dedupe"])
        fresh.append(r)
    db.insert_many("outbox", [{c: r[c] for c in OUTBOX_COLS} for r in fresh], conflict=DEDUPE_CONFLICT)
    ids = [r["id"] for r in fresh if r["status"] == "queued"]
    if ids:
        db.on_commit(lambda: deliver_soon(ids))
    return len(fresh)


_SENDER = None
_SENDER_LOCK = __import__("threading").Lock()


def _sender():
    """A few background threads that hand emails to Brevo (in whichever process committed them: the web app or the worker)."""
    global _SENDER
    with _SENDER_LOCK:
        if _SENDER is None:
            from concurrent.futures import ThreadPoolExecutor
            try:
                n = max(1, min(16, int(os.getenv("ARBITER_MAIL_THREADS", "4"))))
            except ValueError:
                n = 4
            _SENDER = ThreadPoolExecutor(max_workers=n, thread_name_prefix="arbiter-mail")
        return _SENDER


def deliver_soon(ids: list[str]) -> None:
    if not ids:
        return
    if INLINE:
        _deliver_batch(ids)
        return
    for i in range(0, len(ids), 25):                 # a batch per task: one database connection for 25 emails
        _sender().submit(_deliver_batch, ids[i:i + 25])


def _deliver_batch(ids: list[str]) -> None:
    import logging
    db = DB()
    try:
        for outbox_id in ids:
            try:
                deliver(db, outbox_id)
            except Exception:
                logging.getLogger("arbiter.mail").exception("delivering %s failed", outbox_id)
                db.rollback()
    finally:
        db.close()


def _retryable(status_code: int) -> bool:
    return status_code == 429 or status_code >= 500        # busy or broken at Brevo; a 400 (a bad address) never gets better


def deliver(db: DB, outbox_id: str) -> str:
    """Send one queued (or due-for-retry) email. Safe to call twice at once: the UPDATE claims the row for one sender only,
    so an email is never handed to Brevo twice. Returns its new status."""
    from datetime import datetime, timedelta, timezone
    stuck_at = (datetime.now(timezone.utc) + timedelta(minutes=10)).isoformat(timespec="seconds")   # if still 'sending' then
    cur = db.run("UPDATE outbox SET status = 'sending', attempts = attempts + 1, next_try_at = ? "
                 "WHERE id = ? AND status IN ('queued', 'failed')", (stuck_at, outbox_id))
    if cur.rowcount != 1:
        db.commit()
        return "skipped"
    row = db.one("SELECT * FROM outbox WHERE id = ?", (outbox_id,))
    db.commit()                                             # claimed: no other sender takes it while Brevo answers
    key, sender = os.getenv("BREVO_API_KEY", "").strip(), os.getenv("EMAIL_FROM", "").strip()
    if not (key and sender):
        db.update("outbox", {"id": outbox_id}, {"status": "local", "next_try_at": ""})
        db.commit()
        return "local"
    retry = True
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
        error = ref if ok else f"HTTP {resp.status_code}: {resp.text[:200]}"
        retry = _retryable(resp.status_code)
    except httpx.HTTPError as exc:
        ok, error = False, type(exc).__name__
    if ok:
        db.update("outbox", {"id": outbox_id}, {"status": "sent", "sent_at": now(), "error": error, "next_try_at": ""})
    else:
        tries = row.get("attempts") or 1                    # already counts this try (the claim added it)
        again = ""
        if retry and tries < MAX_TRIES:
            wait = RETRY_AFTER_S[min(tries, len(RETRY_AFTER_S)) - 1]
            again = (datetime.now(timezone.utc) + timedelta(seconds=wait)).isoformat(timespec="seconds")
        db.update("outbox", {"id": outbox_id}, {"status": "failed", "error": error[:400], "next_try_at": again})
    db.commit()
    return "sent" if ok else "failed"


def due(db: DB, limit: int = 200) -> list[str]:
    """Emails the worker should (re)send now: queued over 2 minutes ago and never picked up (the process that wrote them
    stopped first), or failed and due for another try."""
    from datetime import datetime, timedelta, timezone
    stamp = datetime.now(timezone.utc)
    stale = (stamp - timedelta(minutes=2)).isoformat(timespec="seconds")
    # a sender that stopped mid-send (a deploy): Brevo may have sent it, so it is marked failed for a founder to look at,
    # never sent again by itself (a missing email can be resent from the outbox; a double one can't be taken back)
    db.run("UPDATE outbox SET status = 'failed', error = 'Interrupted while sending: check with Brevo before resending', "
           "next_try_at = '' WHERE status = 'sending' AND next_try_at <= ?", (stamp.isoformat(timespec="seconds"),))
    db.commit()
    return [r["id"] for r in db.all("SELECT id FROM outbox WHERE (status = 'queued' AND created_at <= ?) "
                                     "OR (status = 'failed' AND next_try_at != '' AND next_try_at <= ?) ORDER BY created_at LIMIT ?",
                                     (stale, stamp.isoformat(timespec="seconds"), limit))]


def pending(db: DB) -> bool:
    """Is any email still waiting to go (or to be tried again)? Keeps a resting worker awake until the outbox is empty."""
    return bool(db.one("SELECT 1 AS x FROM outbox WHERE status IN ('queued', 'sending') "
                       "OR (status = 'failed' AND next_try_at != '') LIMIT 1"))     # 'sending' ends within 10 minutes (due)


def progress(db: DB, event_id: str, kinds: tuple[str, ...]) -> dict:
    """11 Dec (audit BUG-011): what really happened to an event's emails of these kinds, for the organizer: sent, still
    going out, failed (after every retry). On a laptop 'local' (kept in the outbox, not sent) counts as sent."""
    rows = db.all(f"SELECT status, next_try_at, COUNT(*) AS n FROM outbox WHERE event_id = ? AND kind IN ({','.join('?' * len(kinds))}) "
                  "GROUP BY status, next_try_at", (event_id, *kinds))
    out = {"sent": 0, "going": 0, "failed": 0, "total": 0}
    for r in rows:
        if r["status"] in ("sent", "local"):
            out["sent"] += r["n"]
        elif r["status"] == "failed" and not r["next_try_at"]:
            out["failed"] += r["n"]
        else:
            out["going"] += r["n"]
        out["total"] += r["n"]
    return out
