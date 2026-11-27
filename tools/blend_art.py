"""Fit the carved angels (made with ChatGPT as reliefs on a flat cream wall) into the page.

The wall colour (243,233,223) is shifted to the page's paper (#F3EEE6), and the flat wall itself becomes see-through:
only the carving (its light and shadow) stays, so the page's own paper continues under and around it with no edge.
    python tools/blend_art.py      reads arbiter/static/art/src/*-chatgpt.webp, writes arbiter/static/art/<name>.webp"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ART = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "art"
WALL = np.array([243, 233, 223], np.float32)
PAPER = np.array([243, 238, 230], np.float32)


def smooth(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def blend(name: str) -> None:
    im = Image.open(ART / "src" / f"{name}-chatgpt.webp").convert("RGB")
    w, h = im.size
    rgb = np.asarray(im, np.float32)
    diff = np.abs(rgb - WALL).max(axis=2)                       # how far each pixel is from the flat wall
    alpha = smooth(3, 22, diff)
    a_img = Image.fromarray((alpha * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.2))
    alpha = np.asarray(a_img, np.float32) / 255
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    border = np.minimum.reduce([xx / w, (w - 1 - xx) / w, yy / h, (h - 1 - yy) / h])
    alpha *= smooth(0.0, 0.05, border)                          # nothing can touch the picture's edge
    colour = rgb * (PAPER / WALL)                               # the carving's own colour, moved to the page's paper
    out = np.dstack([np.clip(colour, 0, 255), alpha[..., None] * 255]).astype(np.uint8)
    Image.fromarray(out, "RGBA").save(ART / f"{name}.webp", "WEBP", quality=90, method=6)
    print(name, (w, h), "edge alpha", int(max(out[0, :, 3].max(), out[-1, :, 3].max(), out[:, 0, 3].max(), out[:, -1, 3].max())))


if __name__ == "__main__":
    for n in ("angel-relief", "guardian"):
        blend(n)
