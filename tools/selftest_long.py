"""Self-test of very long pictures and of the bulk tool's bookkeeping, with a receipt made up here (nobody's data).

    python tools/selftest_long.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from app import layout, ocr  # noqa: E402

bad = 0


def check(name, ok):
    global bad
    bad += not ok
    print(f"{'YES' if ok else 'NO ':4} {name}")


def font(size):
    for f in ("arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(f, size)
        except OSError:
            pass
    return ImageFont.load_default()


lines = ["MADE UP SUPERMARKET", "12 Example Road", "Invoice No: 7781234", "Date: 14/03/2024 10:15"]
goods = [(f"ITEM NUMBER {n:03d}", 125 + 5 * n) for n in range(1, 131)]
lines += [f"{d}|{v / 100:.2f}" for d, v in goods]
total = sum(v for _, v in goods)
lines += [f"TOTAL|{total / 100:,.2f}", f"CASH|{total / 100:,.2f}", "CHANGE|0.00", "THANK YOU"]
im = Image.new("RGB", (900, 60 * len(lines) + 120), "white")
d = ImageDraw.Draw(im)
for n, t in enumerate(lines):
    a, _, b = t.partition("|")
    d.text((60, 60 + 60 * n), a, fill="black", font=font(34))
    if b:
        d.text((840 - d.textlength(b, font=font(34)), 60 + 60 * n), b, fill="black", font=font(34))

small = ocr.normalise(im)
check("a long roll keeps its width", small.size[0] >= 850)
wide = ocr.normalise(Image.new("RGB", (4000, 3000), "white"))
check("an ordinary photograph is still reduced", max(wide.size) == 2600)
tall = ocr.normalise(Image.new("RGB", (2550, 33000), "white"))
check("thirteen pages under each other keep 1000 points across", 950 <= tall.size[0] <= 1050)
rows, turns, shape = layout.read_page(small)
text = "\n".join(r.text for r in rows)
found = [n for n in range(1, 131) if f"ITEM NUMBER {n:03d}" in text]
check(f"every line is found once, also where the picture was cut ({len(found)} of 130)", len(found) == 130 and all(text.count(f"ITEM NUMBER {n:03d}") == 1 for n in found))
res = ocr.understand(rows, shape)
F = res["fields"]
check("total", F["amount"] == total)
check("number", F["receipt_no"] == "7781234")
check("date", F["date"] == "2024-03-14")
check("seller", (F["vendor"] or "").upper() == "MADE UP SUPERMARKET")
side = ocr.normalise(im.crop((0, 0, 900, 1100)).rotate(90, expand=True))
sheet = ocr.look(side)
check("a page lying on its side is turned", "Invoice No" in sheet.text)
print("All YES" if not bad else f"{bad} NO")
sys.exit(bool(bad))
