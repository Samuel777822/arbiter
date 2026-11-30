"""Close review: up to 4 pages side by side (dark desktop), the top `h` px of each, at half size."""
import pathlib, sys
from PIL import Image
out, h, files = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
ims = []
for f in files:
    im = Image.open(f).convert("RGB"); im = im.crop((0, 0, im.width, min(im.height, h)))
    ims.append(im.resize((im.width // 2, im.height // 2)))
W = sum(i.width for i in ims) + 8 * (len(ims) - 1); H = max(i.height for i in ims)
sheet = Image.new("RGB", (W, H), "#222"); x = 0
for i in ims: sheet.paste(i, (x, 0)); x += i.width + 8
sheet.save(out); print(out, sheet.size)
