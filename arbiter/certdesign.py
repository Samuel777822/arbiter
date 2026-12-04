"""The certificate design (4 Dec, boss): one upload handles both a blank template and a finished certificate from another
service. Arbiter's vision model reads the design once (about 4 paise) and says where the name goes, which printed things must
be erased (a sample name, another site's QR code or verify link, a "2ND PLACE" block) and where Arbiter's QR and award fit.
The organizer or judge checks it on the preview and saves. Every certificate is then drawn by code: names are never written
by a model, so they are always spelled exactly, and 600 certificates cost nothing more than one."""
from __future__ import annotations

import json

from . import ai
from .db import DB, now

SYSTEM = """You look at a certificate design that a hackathon organizer uploaded. Arbiter will print each participant's name on
it, the award for winners, and its own QR code with a verification code. The upload is EITHER a blank template (space left
for the name) OR a finished certificate made for one person by another service.

Find, as percentages of the image width (x) and height (y), 0 at the top left:
- name: the centre of where the participant's name belongs, and its height (the cap height of the name, % of the image height).
- colour: the hex colour the name should be in, matching the design (the colour of a printed sample name if there is one).
- erase: every box that must be cleared because it belongs to one person or to another service: a printed sample name or
  placeholder like [Name] / John Doe, a place badge like "2ND PLACE" or "WINNER", a QR code, a "Verify at ..." link or
  certificate ID. Make each box a little bigger than the thing (about 1% each side). Never erase the event title, logos,
  signatures, the date, or the general wording.
- qr: the centre of a good empty spot for a QR code (where an old QR was, if there was one), and its size (% of the width).
- award: if the design had a place badge, the centre of that badge and its width (% of the width); else null.
- kind: "template" or "finished".
- notes: one short plain sentence for the organizer about what you found.

Reply with JSON only:
{"kind": "finished", "name": {"x": 50, "y": 56, "h": 4.5}, "colour": "#C2F924",
 "erase": [{"x0": 34, "y0": 52, "x1": 66, "y1": 60, "what": "sample name"}],
 "qr": {"x": 67.8, "y": 89, "size": 7.5}, "award": {"x": 12, "y": 47, "w": 16}, "notes": "..."}"""


def _pct(v, lo=0.0, hi=100.0, default=None):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def _colour(v, default=""):
    v = (v or "").strip()
    return v if len(v) == 7 and v.startswith("#") and all(c in "0123456789abcdefABCDEF" for c in v[1:]) else default


def clean_boxes(boxes) -> list[dict]:
    """Erase boxes from a model or a form: in percent, corners in order, at least a sliver big, at most 20 of them."""
    out = []
    for b in boxes or []:
        if not isinstance(b, dict):
            continue
        x0, x1 = sorted((_pct(b.get("x0"), default=0), _pct(b.get("x1"), default=0)))
        y0, y1 = sorted((_pct(b.get("y0"), default=0), _pct(b.get("y1"), default=0)))
        if x1 - x0 >= .3 and y1 - y0 >= .3:
            out.append({"x0": round(x0, 2), "y0": round(y0, 2), "x1": round(x1, 2), "y1": round(y1, 2),
                        "what": str(b.get("what") or "")[:40]})
    return out[:20]


def suggestion_to_layout(s: dict, image_h_over_w: float) -> dict:
    """The model's answer → the certificate settings the drawing code reads."""
    out: dict = {"suggested_kind": "finished" if s.get("kind") == "finished" else "template",
                 "suggested_notes": str(s.get("notes") or "")[:300]}
    name = s.get("name") or {}
    if _pct(name.get("x")) is not None and _pct(name.get("y")) is not None:
        out["name_x"], out["name_y"] = round(_pct(name["x"]), 1), round(_pct(name["y"]), 1)
        h = _pct(name.get("h"), .5, 30)
        if h:                                     # the drawing sizes the name by width; a cap height of h% of the height ≈
            out["name_size"] = round(max(1.5, min(12, h * image_h_over_w * 1.35)), 1)   # 1.35 h% of the width in font size
    if _colour(s.get("colour")):
        out["colour"] = _colour(s.get("colour"))
    out["erase"] = clean_boxes(s.get("erase"))
    qr = s.get("qr") or {}
    if _pct(qr.get("x")) is not None and _pct(qr.get("y")) is not None:
        out["qr_x"], out["qr_y"] = round(_pct(qr["x"]), 1), round(_pct(qr["y"]), 1)
        out["qr_size"] = round(_pct(qr.get("size"), 4, 16, 7), 1)
    award = s.get("award")
    if isinstance(award, dict) and _pct(award.get("x")) is not None and _pct(award.get("y")) is not None:
        out.update(award_mode="badge", award_x=round(_pct(award["x"]), 1), award_y=round(_pct(award["y"]), 1),
                   award_size=round(_pct(award.get("w"), 6, 30, 15), 1))
    elif out["suggested_kind"] == "finished" or out["erase"]:
        out.setdefault("award_mode", "line")
    out["show_team"] = False if out["suggested_kind"] == "finished" else True   # a finished design has no room left for it
    return out


def suggest(db: DB, event: dict, png: bytes) -> dict | None:
    """Ask the vision model where everything goes. None when no model could answer (no AI key on this laptop, provider down):
    the organizer then places everything by hand, exactly as before."""
    import io
    from PIL import Image
    im = Image.open(io.BytesIO(png))
    ratio = im.height / im.width
    im.thumbnail((1600, 1600))                    # plenty for a model to read; keeps the call at about 2,000 tokens
    buf = io.BytesIO()
    im.convert("RGB").save(buf, "JPEG", quality=88)
    try:
        out = ai.call(db, event=event, team_id="", step="cert_design", role="vision", system=SYSTEM, max_tokens=1500,
                      user=[{"type": "text", "text": f"The design is {im.width} x {im.height} pixels (scaled). JSON only."},
                            ai.image_part(buf.getvalue())])
    except ai.AIUnavailable:
        return None
    data = out.get("data") or {}
    if not isinstance(data, dict) or not data:
        return None
    layout = suggestion_to_layout(data, ratio)
    if "name_x" not in layout:                    # no place for the name: not a usable reading, place it by hand instead
        return None
    layout["suggested_at"] = now()
    layout["suggested_cost_paise"] = out.get("cost_paise", 0)
    return layout


def apply_erase_colours(db: DB, cert: dict) -> dict:
    """Each erase box gets its fill colour once, when saved (the ring of pixels around it), so drawing 600 certificates is
    just filling rectangles."""
    import io
    from PIL import Image
    from . import cards, files
    boxes = cert.get("erase") or []
    data = files.get(db, cert.get("template_key")) if cert.get("template_key") and boxes else None
    if not data:
        return cert
    im = Image.open(io.BytesIO(data)).convert("RGB")
    if im.width > 3000:
        im = im.resize((3000, round(im.height * 3000 / im.width)), Image.LANCZOS)
    for b in boxes:
        b["c"] = cards.erase_colour(im, cards._box_px(b, *im.size))
    return cert


def layout_from_form(form, cert: dict) -> dict:
    """The design editor's form → the certificate settings (shared by the organizers' page and the judges' page)."""
    cert = dict(cert)
    num = lambda k, lo, hi, default: _pct(form.get(k), lo, hi, default)
    cert.update(name_x=num("name_x", 0, 100, 50), name_y=num("name_y", 0, 100, 50), name_size=num("name_size", 1.5, 12, 5),
                colour=_colour(form.get("colour"), "#1E1917"),
                font=form.get("font") if form.get("font") in ("display", "serif") else "book",
                show_team=form.get("show_team") == "1",
                award_mode=form.get("award_mode") if form.get("award_mode") in ("line", "badge", "none") else "line",
                award_x=num("award_x", 0, 100, 12), award_y=num("award_y", 0, 100, 47), award_size=num("award_size", 6, 30, 15),
                qr_x=num("qr_x", 0, 100, None), qr_y=num("qr_y", 0, 100, None), qr_size=num("qr_size", 4, 16, 7))
    cert["show_award"] = cert["award_mode"] != "none"
    if cert["qr_x"] is None or cert["qr_y"] is None:
        cert.pop("qr_x", None), cert.pop("qr_y", None)
    try:
        cert["erase"] = clean_boxes(json.loads(form.get("erase") or "[]"))
    except ValueError:
        pass
    return cert


def version(cert: dict) -> str:
    """A short tag that changes whenever the design or its layout changes: images can be cached until it does."""
    import hashlib
    keep = {k: v for k, v in cert.items() if k not in ("published_at", "published_by", "enabled")}
    return hashlib.sha1(json.dumps(keep, sort_keys=True, default=str).encode()).hexdigest()[:10]


PER_DESIGN = ("erase", "qr_x", "qr_y", "qr_size", "award_mode", "award_x", "award_y", "award_size", "award_colour",
              "suggested_kind", "suggested_notes", "suggested_at", "suggested_cost_paise")


def read_upload(db: DB, event: dict) -> str:
    """Right after an upload: Arbiter reads the design once and places everything. Returns the message to show."""
    from . import files, student
    conf = student.settings(event)
    cert = dict(conf.get("cert") or {})
    data = files.get(db, cert.get("template_key")) if cert.get("template_key") else None
    s = suggest(db, event, data) if data else None
    if s is None:
        return ("Your design is uploaded. Click on it where each person's name goes, place Arbiter's QR code, and erase anything "
                "printed for one person (a sample name, another site's QR code). Then save.")
    cert.update(s)
    apply_erase_colours(db, cert)
    conf["cert"] = cert
    db.update("events", {"id": event["id"]}, {"settings": json.dumps(conf), "updated_at": now()})
    event["settings"] = json.dumps(conf)
    if s["suggested_kind"] == "finished":
        found = ", ".join(sorted({b["what"] for b in s["erase"] if b.get("what")})) or "things printed for one person"
        return (f"This looks like a finished certificate, so Arbiter marked what to erase ({found}) and placed the name and its "
                "QR code. Check the sample below, adjust anything, then save.")
    return "Arbiter placed the name and its QR code on your design. Check the sample below, adjust anything, then save."
