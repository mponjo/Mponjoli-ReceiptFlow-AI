"""Draws made-up receipts (invented businesses) for testing. Usage: python tools/make_samples.py FOLDER [seed]"""
import random, sys
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def font(size, bold=False):
    for n in (("consolab.ttf", "consola.ttf")[not bold], ("DejaVuSansMono-Bold.ttf", "DejaVuSansMono.ttf")[not bold]):
        for p in (n, "C:/Windows/Fonts/" + n, "/usr/share/fonts/truetype/dejavu/" + n):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                pass
    raise SystemExit("No monospace font found")


def m(v):
    return f"{v:,}.00"


def efd(vendor, no, date, items, sw=False):
    total = sum(q * p for _, q, p in items)
    sub = round(total / 1.18)
    L = [("*** START OF LEGAL RECEIPT ***", 1), (vendor, 2), ("P.O. BOX 1234 DODOMA", 1), ("TIN: 100-200-300", 0), ("VRN: 40-012345-A", 0),
         (("NAMBA YA RISITI", "RECEIPT NUMBER")[0 if sw else 1] + f": {no}" if not sw else f"RISITI NA: {no}", 0), ("Z NUMBER: 77/20261201", 0),
         ((f"TAREHE: {date}" if sw else f"RECEIPT DATE: {date}") + "   " + ("MUDA" if sw else "TIME") + ": 14:22", 0), ("-", 0)]
    L += [((f"{n} {q} x {p:,}", m(q * p)), 0) for n, q, p in items]
    L += [("-", 0), (("JUMLA NDOGO" if sw else "TOTAL EXCL OF TAX", m(sub)), 0), (("KODI 18%" if sw else "TAX A-18.00%", m(total - sub)), 0),
          (("JUMLA KUU" if sw else "TOTAL INCL OF TAX", m(total)), 3), ("-", 0), ("*** END OF LEGAL RECEIPT ***", 1)]
    return L, total


def plain(vendor, no, date, items, total=None):
    t = total or sum(q * p for _, q, p in items)
    L = [(vendor, 2), ("TEL: 0700 000 000", 1), (f"Receipt No: {no}", 0), (f"Date: {date}", 0), ("-", 0)]
    L += [((f"{n} {q}", m(q * p)), 0) for n, q, p in items] + [("-", 0), (("TOTAL TZS", m(t)), 3), ("Asante, karibu tena", 1)]
    return L, t


def draw(lines, w=760):
    f, b, big = font(25), font(25, True), font(33, True)
    im = Image.new("RGB", (w, 70 + 43 * len(lines) + 60), "white")
    d, y = ImageDraw.Draw(im), 45
    for t, k in lines:
        if t == "-":
            d.text((35, y), "-" * 45, "black", f)
        elif isinstance(t, tuple):
            ff = b if k == 3 else f
            d.text((35, y), t[0], "black", ff)
            d.text((w - 35 - d.textlength(t[1], ff), y), t[1], "black", ff)
        else:
            ff = big if k == 2 else f
            x = (w - d.textlength(t, ff)) / 2 if k in (1, 2) else 35
            d.text((x, y), t, "black", ff)
        y += 43
    return im


def photo(im, rng, angle=1.5, noise=9, blur=0.7, fade=0.0):
    im = im.rotate(angle, expand=True, fillcolor=(236, 234, 229), resample=Image.BICUBIC).filter(ImageFilter.GaussianBlur(blur))
    a = np.asarray(im).astype(float)
    a = a + (225 - a) * fade
    h, w = a.shape[:2]
    shade = np.linspace(0.74, 1.0, w)[None, :, None] * np.linspace(1, 0.88, h)[:, None, None]
    a = a * shade + rng.normal(0, noise, a.shape)
    return Image.fromarray(a.clip(0, 255).astype("uint8"))


def make(out, seed=1):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    rng, r = np.random.default_rng(seed), random.Random(seed)
    j = lambda: r.uniform(-2.5, 2.5)
    truth = {}

    def keep(name, page, vendor, no, date, total):
        truth[(name, page)] = dict(vendor=vendor, receipt_no=no, date=date, amount=total * 100 if total else None)
    A, t = efd("KILIMA FUEL STATION", "48213", "03/12/2026", [("DIESEL", 40, 2950)])
    a = draw(A)
    photo(a, rng, j()).save(out / "01_fuel.jpg", quality=88)
    keep("01_fuel.jpg", 1, "KILIMA FUEL STATION", "48213", "2026-12-03", t)
    B, t = efd("PWANI STATIONERY LTD", "9071", "05/12/2026", [("PAPER A4 REAM", 10, 12500), ("BOX FILE", 6, 4500)])
    photo(draw(B), rng, j()).save(out / "02_stationery.png")
    keep("02_stationery.png", 1, "PWANI STATIONERY LTD", "9071", "2026-12-05", t)
    C, t = efd("MGAHAWA WA BAHARI", "00562", "08-12-2026", [("CHAKULA CHA MCHANA", 12, 8000), ("MAJI", 24, 1000)], sw=True)
    photo(draw(C), rng, j()).rotate(90, expand=True).save(out / "03_chakula_sideways.webp", quality=90)
    keep("03_chakula_sideways.webp", 1, "MGAHAWA WA BAHARI", "00562", "2026-12-08", t)
    D, t1 = plain("NURU PRINTING SERVICES", "INV-3307", "2026-12-10", [("BANNER PRINTING", 2, 85000)])
    E, t2 = plain("SALAMA BUS TICKETS", "T5519", "12 Dec 2026", [("DODOMA - DAR", 3, 35000)])
    pages = [photo(draw(D), rng, 0.4, 4), Image.new("RGB", (760, 1000), "white"), photo(draw(E), rng, -0.6, 4)]
    pages[0].save(out / "04_scans.pdf", save_all=True, append_images=pages[1:], resolution=100)
    keep("04_scans.pdf", 1, "NURU PRINTING SERVICES", "INV-3307", "2026-12-10", t1)
    keep("04_scans.pdf", 2, None, None, None, None)
    keep("04_scans.pdf", 3, "SALAMA BUS TICKETS", "T5519", "2026-12-12", t2)
    photo(a, rng, -j() + 1, 11).save(out / "05_fuel_photographed_again.jpg", quality=82)
    keep("05_fuel_photographed_again.jpg", 1, "KILIMA FUEL STATION", "48213", "2026-12-03", 118000)
    F, t = efd("MLIMANI HARDWARE", "7718", "15/12/2026", [("CEMENT 50KG", 5, 17000)])
    photo(draw(F), rng, 2, 24, 1.9, 0.72).save(out / "06_faded.jpg", quality=55)
    keep("06_faded.jpg", 1, "MLIMANI HARDWARE", "7718", "2026-12-15", t)
    G = draw(plain("DUKA LA MAMA ASHA", "221", "18/12/2026", [("USAFI WA OFISI", 1, 64000)])[0])
    dd = ImageDraw.Draw(G)
    y = G.height - 60 - 43 * 3 + 9                      # the line of the total itself (it used to lie under it and left the figures readable)
    for x in range(400, 740, 9):                       # total scribbled over: must stay blank
        dd.line([(x, y), (x + 14, y + 38)], fill="black", width=5)
    photo(G, rng, 0.5, 5).save(out / "07_total_scratched.jpg", quality=88)
    keep("07_total_scratched.jpg", 1, "DUKA LA MAMA ASHA", "221", "2026-12-18", None)
    return truth


if __name__ == "__main__":
    make(sys.argv[1] if len(sys.argv) > 1 else "sample_receipts", int(sys.argv[2]) if len(sys.argv) > 2 else 1)
