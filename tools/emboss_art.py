"""Turn the angel carvings (photos of grey stone) into blind embosses that press into the page's own paper.

Only the carving's light and shadow are kept: the flat stone, its vignette and its rectangle become fully transparent.
Highlights are the paper's own light, shadows a warm ink; both are faint, so the angel looks pressed into the page.
Run: python tools/emboss_art.py  (reads arbiter/static/art/src/*.webp, writes arbiter/static/art/*.webp)"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ART = Path(__file__).resolve().parent.parent / "arbiter" / "static" / "art"
SHADOW = np.array([92, 66, 50], dtype=np.float32)     # warm ink, a little lighter than the text
LIGHT = np.array([255, 252, 246], dtype=np.float32)   # the paper catching light


def blur(a: np.ndarray, radius: float) -> np.ndarray:
    img = Image.fromarray(np.clip(a * 255, 0, 255).astype(np.uint8))
    return np.asarray(img.filter(ImageFilter.GaussianBlur(radius)), dtype=np.float32) / 255


def smooth(edge0, edge1, x):
    t = np.clip((x - edge0) / (edge1 - edge0), 0, 1)
    return t * t * (3 - 2 * t)


def emboss(name: str, strength_light=0.55, strength_shadow=0.62) -> None:
    src = Image.open(ART / "src" / f"{name}.webp").convert("RGBA")
    w, h = src.size
    rgba = np.asarray(src, dtype=np.float32) / 255
    lum = rgba[..., :3] @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    # detail = the carving's own light and shadow, with the stone's flat tone and vignette taken away
    lum = blur(lum, 0.9)                                  # the stone's fine grain is not part of the carving
    detail = lum - blur(lum, max(w, h) / 60)
    detail = np.tanh(detail * 6)
    # where the carving is: enough detail nearby. The stone around it has none, so it drops out completely.
    energy = blur(np.abs(detail), max(w, h) / 90)
    figure = smooth(0.10, 0.24, energy)
    figure = blur(figure, max(w, h) / 120)
    # never a straight edge: fade the last part towards every side, along the carving rather than as a box
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    border = np.minimum.reduce([xx / w, (w - 1 - xx) / w, yy / h, (h - 1 - yy) / h])
    figure *= smooth(0.0, 0.16, border)
    light = np.clip(detail, 0, 1) * strength_light
    shade = np.clip(-detail, 0, 1) * strength_shadow
    alpha = np.maximum(light, shade) * figure
    colour = np.where((light >= shade)[..., None], LIGHT, SHADOW)
    out = np.dstack([colour, alpha[..., None] * 255]).astype(np.uint8)
    Image.fromarray(out, "RGBA").save(ART / f"{name}.webp", "WEBP", quality=88, method=6)
    print(name, (w, h), "mean alpha", round(float(alpha.mean()) * 255, 1),
          "edge alpha", round(float(max(alpha[0].max(), alpha[-1].max(), alpha[:, 0].max(), alpha[:, -1].max())) * 255, 1))


if __name__ == "__main__":
    for n in ("herald", "guardian", "angel-relief"):
        emboss(n)
