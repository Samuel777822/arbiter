"""Every AI call goes through here: the right model for each job, a fallback if it fails, prompt caching, robust JSON,
and the cost of every call in rupees recorded against the event's budget.

Models (22 Nov 2026 research; each can be changed with an environment variable):
  watch  DeepSeek V4.1 Flash  following commits during the event          ARBITER_MODEL_WATCH
  review DeepSeek V4.1 Flash  the full report on every team                ARBITER_MODEL_REVIEW
  vision Haiku 5.5            reading screenshots of the live site         ARBITER_MODEL_VISION
  select Sonnet 5.5           choosing the shortlist from every report     ARBITER_MODEL_SELECT
  deep   Sonnet 5.5           the deep review of shortlisted teams         ARBITER_MODEL_DEEP

TRANSPORT does the HTTP call; tests replace it. With ARBITER_AI_DEMO=1 (and no key), a demo transport answers from the facts
so the whole product can be tried on a laptop for free."""
from __future__ import annotations

import json
import os
import re
import time

import httpx

from .db import DB, new_id, now

ROLE_MODELS = {
    "watch": ("ARBITER_MODEL_WATCH", ["deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5"]),
    "review": ("ARBITER_MODEL_REVIEW", ["deepseek/deepseek-v4.1-flash", "anthropic/claude-haiku-5.5"]),
    "vision": ("ARBITER_MODEL_VISION", ["anthropic/claude-haiku-5.5"]),
    "select": ("ARBITER_MODEL_SELECT", ["anthropic/claude-sonnet-5.5"]),
    "deep": ("ARBITER_MODEL_DEEP", ["anthropic/claude-sonnet-5.5"]),
    "writer": ("ARBITER_MODEL_WRITER", ["anthropic/claude-haiku-5.5", "deepseek/deepseek-v4.1-flash"]),   # 27 Nov
}
# USD per million tokens: (input, output, cached input, long-prompt threshold, multiplier above it)
PRICES = {
    "deepseek/deepseek-v4.1-flash": (0.05, 0.199, 0.001, 10**9, 1),
    "anthropic/claude-haiku-5.5": (0.10, 0.50, 0.01, 100_000, 5),
    "anthropic/claude-sonnet-5.5": (2.0, 10.0, 0.10, 10**9, 1),
    "deepseek/deepseek-v4-pro": (0.888, 1.508, 0.20, 10**9, 1),        # 1 Dec: OpenRouter's price; candidate for the deep review
    "google/gemini-3.8-flash": (0.83, 4.12, 0.21, 10**9, 1),
}
INR_PER_USD = float(os.getenv("ARBITER_INR_PER_USD", "85")) * 1.055        # + OpenRouter's 5.5% credit fee
CALL_MAX_S = float(os.getenv("ARBITER_AI_CALL_MAX_S", "240"))   # 1 Dec: one answer may take at most this long, then the next model


class AIUnavailable(RuntimeError):
    pass


# ---------------------------------------------------------------- 2 Dec: a circuit breaker per model
# When a model fails BREAKER_FAILS times in a row (across every worker), it is "open": calls skip it at once and go to the
# next model, instead of each waiting minutes for it to time out. After BREAKER_COOL_S one call may try it again
# ("half-open"); an answer closes it, a failure keeps it open. Only a model that could not answer counts as a failure.
import threading as _threading

BREAKER_FAILS = int(os.getenv("ARBITER_AI_BREAKER_FAILS", "5"))
BREAKER_COOL_S = float(os.getenv("ARBITER_AI_BREAKER_COOL_S", "120"))
_breakers: dict[str, dict] = {}
_breaker_lock = _threading.Lock()
_clock = time.monotonic


def breaker_allows(model: str) -> bool:
    """May this model be called now? Closed: yes. Open: no, until the cool-down ends; then exactly one call (half-open)."""
    with _breaker_lock:
        b = _breakers.get(model)
        if not b or b["fails"] < BREAKER_FAILS:
            return True
        if _clock() >= b["until"]:
            b["until"] = _clock() + BREAKER_COOL_S        # this call is the probe; others keep skipping until it answers
            return True
        return False


def breaker_record(model: str, ok: bool) -> None:
    with _breaker_lock:
        b = _breakers.setdefault(model, {"fails": 0, "until": 0.0})
        if ok:
            b["fails"], b["until"] = 0, 0.0
        else:
            b["fails"] += 1
            if b["fails"] >= BREAKER_FAILS:
                b["until"] = _clock() + BREAKER_COOL_S


def provider_down(error: str) -> bool:
    """Does this failure say the PROVIDER is unwell (so the breaker may count it)? Dropped connections, timeouts, 5xx,
    429 and account-wide 401/402 do. A request refused because of its own content (400, 404, 413, 422) does not: one
    team's unusual prompt must never switch the AI off for everyone."""
    e = error.lower()
    if any(k in e for k in ("connection lost", "no full answer within", "timeout", "timed out", "overloaded")):
        return True
    m = re.search(r"http (\d{3})", e)
    return bool(m) and (m.group(1).startswith("5") or m.group(1) in ("429", "401", "402"))


def breaker_reset() -> None:
    with _breaker_lock:
        _breakers.clear()


def models_for(role: str) -> list[str]:
    env, defaults = ROLE_MODELS[role]
    chosen = os.getenv(env, "").strip()
    return [chosen] + [m for m in defaults if m != chosen] if chosen else list(defaults)


def cost_usd(model: str, tokens_in: int, tokens_out: int, cached: int = 0) -> float:
    pin, pout, pcache, limit, mult = PRICES.get(model, (2.0, 10.0, 0.2, 10**9, 1))
    m = mult if tokens_in > limit else 1
    return ((tokens_in - cached) * pin * m + cached * pcache * m + tokens_out * pout * m) / 1e6


def openrouter_transport(model: str, messages: list, max_tokens: int, json_mode: bool) -> dict:
    key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not key:
        raise AIUnavailable("No OPENROUTER_API_KEY set")
    body = {"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": 0.2, "usage": {"include": True}}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    # 27 Nov: no cache_control. Marking a prompt cacheable costs 25% MORE on its input the first time, and deep reviews and
    # rankings are each sent once, so the cache never paid off (it was most of the gap between ₹29 and GateHub's ₹53).
    if model.startswith("deepseek/"):
        # Found in the 23 Nov live test: with thinking on, DeepSeek spent all 6,000 answer tokens thinking and returned
        # nothing. Our prompts already say exactly what to write, so it answers directly: faster, cheaper, valid JSON.
        body["reasoning"] = {"enabled": False}
    # 27 Nov live test: deep reviews of big projects (Sonnet writing for 2+ minutes) were cut off after ~2 minutes of a
    # silent connection, and the attempt was lost. Streaming keeps bytes flowing the whole time (OpenRouter also sends
    # keep-alive comments), so a long answer arrives; the read timeout only applies between pieces.
    body["stream"] = True
    try:
        with httpx.stream("POST", "https://openrouter.ai/api/v1/chat/completions", json=body,
                          timeout=httpx.Timeout(600, connect=15, read=90),
                          headers={"Authorization": f"Bearer {key}", "HTTP-Referer": "https://arbiter.agentdaemon.xyz",
                                   "X-Title": "Arbiter"}) as resp:
            if resp.status_code >= 400:
                resp.read()
                raise AIUnavailable(f"{model}: HTTP {resp.status_code} {resp.text[:200]}")
            return read_stream(model, resp.iter_lines(), deadline=time.monotonic() + CALL_MAX_S)
    except httpx.HTTPError as exc:                       # a dropped or timed-out connection is a failed call, recorded as such
        raise AIUnavailable(f"{model}: connection lost ({type(exc).__name__})") from None


def read_stream(model: str, lines, deadline: float | None = None) -> dict:
    """Put a streamed answer back together: its text, why it stopped, and its token counts and cost (in the last piece).
    Past the deadline (time.monotonic()), the call is given up so the next model can answer in time."""
    parts, usage, finish = [], {}, ""
    for line in lines:
        if deadline is not None and time.monotonic() > deadline:
            raise AIUnavailable(f"{model}: no full answer within {int(CALL_MAX_S)} seconds")
        if not line.startswith("data: "):
            continue                                     # keep-alive comments (": OPENROUTER PROCESSING") and blank lines
        payload = line[6:].strip()
        if payload == "[DONE]":
            break
        try:
            chunk = json.loads(payload)
        except ValueError:
            continue
        if chunk.get("error"):
            raise AIUnavailable(f"{model}: {str(chunk['error'])[:200]}")
        choice = (chunk.get("choices") or [{}])[0]
        piece = (choice.get("delta") or {}).get("content")
        if piece:
            parts.append(piece)
        if choice.get("finish_reason"):
            finish = choice["finish_reason"]
        if chunk.get("usage"):
            usage = chunk["usage"]
    return {"text": "".join(parts), "finish": finish, "tokens_in": usage.get("prompt_tokens", 0),
            "tokens_out": usage.get("completion_tokens", 0),
            "cached": (usage.get("prompt_tokens_details") or {}).get("cached_tokens", 0) or 0, "cost_usd": usage.get("cost")}


TRANSPORT = openrouter_transport


def parse_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        raise


def call(db: DB, *, event: dict, team_id: str, step: str, role: str, system: str, user: str | list,
         max_tokens: int = 4000, json_mode: bool = True, demo=None, models: list[str] | None = None) -> dict:
    """One model call, recorded with its cost. Returns {'data': dict, 'model': str, 'cost_paise': int}.
    Tries the role's models in order; a bad JSON answer gets one retry."""
    transport, demo_mode = TRANSPORT, False
    if transport is openrouter_transport and not os.getenv("OPENROUTER_API_KEY") and os.getenv("ARBITER_AI_DEMO") == "1" and demo:
        demo_mode = True                                     # no key on this laptop: a free answer built from the facts
        transport = lambda model, messages, max_tokens, json_mode: {"text": json.dumps(demo()), "tokens_in": 0, "tokens_out": 0,
                                                                     "cached": 0, "cost_usd": 0.0}
    content = user if isinstance(user, list) else [{"type": "text", "text": user}]
    messages = [{"role": "system", "content": system}, {"role": "user", "content": content}]
    errors = []
    for model in (["demo (no AI key)"] if demo_mode else (models or models_for(role))):
        if not demo_mode and not breaker_allows(model):
            errors.append(f"{model}: skipped, it failed {BREAKER_FAILS} times in a row (trying again within {int(BREAKER_COOL_S)} s)")
            continue                                         # 2 Dec: no waiting on a model that keeps failing
        for attempt in range(2):
            run = db.insert("agent_runs", {"id": new_id(), "event_id": event["id"], "team_id": team_id, "step": step,
                                           "model": model if transport is not None else "", "tokens_in": 0, "tokens_cached": 0,
                                           "tokens_out": 0, "cost_paise": 0, "status": "running", "error": "", "started_at": now(),
                                           "finished_at": ""})
            db.commit()                                  # a model can take a minute: other workers must keep writing meanwhile
            try:
                out = transport(model, messages, max_tokens, json_mode)
            except (AIUnavailable, OSError, TimeoutError) as exc:   # anything that stops the answer: the call is marked failed
                db.update("agent_runs", {"id": run["id"]}, {"status": "failed", "error": str(exc)[:300], "finished_at": now()})
                errors.append(str(exc))
                if not demo_mode and provider_down(str(exc)):
                    breaker_record(model, ok=False)
                break                                            # try the next model
            if not demo_mode:
                breaker_record(model, ok=True)                   # it answered (even a cut-off or bad-JSON answer means it is up)
            usd = out.get("cost_usd")
            if usd is None:
                usd = cost_usd(model, out.get("tokens_in", 0), out.get("tokens_out", 0), out.get("cached", 0))
            paise = int(round(float(usd) * INR_PER_USD * 100))
            db.update("agent_runs", {"id": run["id"]}, {"tokens_in": out.get("tokens_in", 0), "tokens_cached": out.get("cached", 0),
                                                        "tokens_out": out.get("tokens_out", 0), "cost_paise": paise,
                                                        "finished_at": now()})
            db.run("UPDATE events SET ai_spent_paise = ai_spent_paise + ? WHERE id = ?", (paise, event["id"]))
            if out.get("finish") == "length":
                # Found in the 23 Nov live test: answers cut off at the limit lost their last parts (the judges' questions,
                # strengths, weaknesses), and DeepSeek once spent the whole limit thinking. Never keep a cut-off answer:
                # ask once more with twice the room, then move to the next model.
                db.update("agent_runs", {"id": run["id"]}, {"status": "failed", "error": "answer ran out of room (max tokens)"})
                errors.append(f"{model}: ran out of room at {max_tokens} tokens")
                if attempt == 0:
                    max_tokens = min(max_tokens * 2, 32000)
                    continue
                break                                            # try the next model
            try:
                data = parse_json(out["text"]) if json_mode else {"text": out["text"]}
            except ValueError:
                db.update("agent_runs", {"id": run["id"]}, {"status": "failed", "error": "answer was not valid JSON"})
                messages = messages + [{"role": "assistant", "content": out["text"][:4000]},
                                       {"role": "user", "content": "That was not valid JSON. Reply again with ONLY the JSON object."}]
                errors.append(f"{model}: invalid JSON")
                continue
            db.update("agent_runs", {"id": run["id"]}, {"status": "ok"})
            _budget_alerts(db, event)
            return {"data": data, "model": model, "cost_paise": paise}
    raise AIUnavailable("; ".join(errors) or "no model answered")


def _budget_alerts(db: DB, event: dict) -> None:
    """Email the founders at 80% and 100% of the event's AI budget. Nothing is paused: the founders decide."""
    e = db.one("SELECT id, name, org_id, ai_budget_paise, ai_spent_paise FROM events WHERE id = ?", (event["id"],))
    if not e or not e["ai_budget_paise"]:
        return
    from . import mail, people
    for level in (100, 80):
        if e["ai_spent_paise"] * 100 >= e["ai_budget_paise"] * level:
            kind = f"budget_{level}"
            if not db.one("SELECT 1 AS x FROM outbox WHERE kind = ? AND event_id = ?", (kind, e["id"])):
                for founder in sorted(people.founder_emails()):
                    mail.send(db, founder, f"{e['name']}: {level}% of the AI budget used",
                              f"{e['name']} has used ₹{e['ai_spent_paise'] / 100:,.0f} of its ₹{e['ai_budget_paise'] / 100:,.0f} AI budget "
                              f"({level}%). Nothing has been paused. Founders' console: /founders", kind=kind, org_id=e["org_id"], event_id=e["id"])
            break


def image_part(png: bytes) -> dict:
    import base64
    from .files import image_mime
    return {"type": "image_url", "image_url": {"url": f"data:{image_mime(png)};base64," + base64.b64encode(png).decode()}}


def sleep(seconds: float) -> None:
    time.sleep(seconds)
