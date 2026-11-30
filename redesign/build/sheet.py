"""Contact sheet: shots/<name>-<theme>-<size>.png → one image per theme+size, many pages side by side (top 1800 px of each)."""
import pathlib, sys
from PIL import Image
d = pathlib.Path(sys.argv[1]); theme, size = sys.argv[2], sys.argv[3]; names = sys.argv[4:]
files = [d / f"{n}-{theme}-{size}.png" for n in names if (d / f"{n}-{theme}-{size}.png").exists()]
W, H = (480, 600) if size == "desktop" else (195, 600)
cols = 4 if size == "desktop" else 8
rows = (len(files) + cols - 1) // cols
sheet = Image.new("RGB", (cols * W, rows * (H + 4)), "white")
for i, f in enumerate(files):
    im = Image.open(f).convert("RGB")
    im = im.crop((0, 0, im.width, min(im.height, int(im.width * H / W))))
    im = im.resize((W, int(im.height * W / im.width)))
    sheet.paste(im, ((i % cols) * W, (i // cols) * (H + 4)))
out = d.parent / f"sheet-{theme}-{size}-{names[0]}.png"; sheet.save(out); print(out)
