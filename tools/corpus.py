"""Builds the test corpus from REAL receipts only. Nothing on a receipt is ever invented: every document is a real picture,
or the same picture turned, resized, compressed, greyed, faded, photographed or scanned to PDF.

    .venv\\Scripts\\python.exe tools\\corpus.py build            make the documents
    .venv\\Scripts\\python.exe tools\\corpus.py add-approved     add receipts a person approved in the app (see below)
    .venv\\Scripts\\python.exe tools\\corpus.py confirm "Name"   a person confirms that they checked ground_truth.json

testing/ground_truth.json holds the correct answers. The engine never writes there from its own guesses: add-approved takes
only receipts approved in the app under a person's name, after that person compared them with the picture.
A receipt belongs to ONE split, and so do all pictures made from it, so nothing leaks from training into the test.
"""
import hashlib, io, json, random, shutil, sqlite3, sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / "testing"
TRUTH, ORIGINALS, DOCS = HOME / "ground_truth.json", HOME / "originals", HOME / "documents"
SPLITS = ("training", "validation", "test")


def load():
    return json.loads(TRUTH.read_text(encoding="utf-8"))


def save(d):
    TRUTH.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


# ---------------------------------------------------------------- controlled changes to a real picture
def edge(im):
    return im.getpixel((2, 2))


def rotate_small(im, r):
    return im.rotate(r.choice((-1, 1)) * r.uniform(1.5, 5), expand=True, resample=Image.BICUBIC, fillcolor=edge(im)), 85


def turned(im, r):
    return im.rotate(r.choice((90, 180, 270)), expand=True), 88


def small(im, r):
    w = r.randint(370, 430)
    return im.resize((w, round(im.height * w / im.width)), Image.LANCZOS), 80


def compressed(im, r):
    return im, r.randint(20, 35)


def grey(im, r):
    return im.convert("L").filter(ImageFilter.GaussianBlur(r.uniform(0.3, 0.6))).convert("RGB"), 80


def faded(im, r):
    return ImageEnhance.Brightness(ImageEnhance.Contrast(im).enhance(r.uniform(0.45, 0.6))).enhance(r.uniform(0.95, 1.1)), 85


def photo(im, r):
    """The slip on a printed sheet or another screen, photographed: perspective, uneven light, noise."""
    import cv2
    k = 900 / im.width
    a = np.asarray(im.resize((900, round(im.height * k)), Image.LANCZOS))
    h, w = a.shape[:2]
    pad = 90
    j = lambda: r.uniform(0, 45)
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = np.float32([[pad + j(), pad + j()], [pad + w - j(), pad + j()], [pad + w - j(), pad + h - j()], [pad + j(), pad + h - j()]])
    a = cv2.warpPerspective(a, cv2.getPerspectiveTransform(src, dst), (w + 2 * pad, h + 2 * pad), borderValue=(94, 88, 80)).astype(float)
    H, W = a.shape[:2]
    a *= np.linspace(r.uniform(0.7, 0.85), 1, W)[None, :, None] * np.linspace(1, r.uniform(0.8, 0.95), H)[:, None, None]
    a += np.random.default_rng(r.randrange(10 ** 6)).normal(0, 6, a.shape)
    return Image.fromarray(a.clip(0, 255).astype("uint8")).filter(ImageFilter.GaussianBlur(0.8)), 78


def on_page(im, dpi, share, r):
    """The slip printed on A4 and scanned at `dpi`; `share` is the part of the page height it takes."""
    W, H = round(8.27 * dpi), round(11.69 * dpi)
    page = Image.new("RGB", (W, H), "white")
    h = round(H * share)
    s = im.resize((round(im.width * h / im.height), h), Image.LANCZOS)
    page.paste(s, (r.randint(20, max(21, W - s.width - 20)), r.randint(20, max(21, H - h - 20))))
    return page.rotate(r.uniform(-0.8, 0.8), resample=Image.BICUBIC, fillcolor="white")


def cropped(im, r):
    """A screenshot cut off above the QR code, so the reference must be read from the print alone."""
    return im.crop((0, 0, im.width, round(im.height * r.uniform(0.71, 0.73)))), 88


VARIANTS = dict(cropped=cropped, rotate_small=rotate_small, turned=turned, small=small, compressed=compressed, grey=grey, faded=faded, photo=photo,
                scan200=lambda im, r: (on_page(im, 200, r.uniform(0.8, 0.92), r), "pdf200"), scan110=lambda im, r: (on_page(im, 110, r.uniform(0.86, 0.95), r), "pdf110"))


def build():
    d = load()
    shutil.rmtree(DOCS, ignore_errors=True)          # only documents this script made
    index = []
    for name, rec in d["receipts"].items():
        im = Image.open(ORIGINALS / name)
        im.load()
        im = im.convert("RGB")
        folder = DOCS / rec["split"]
        folder.mkdir(parents=True, exist_ok=True)
        stem = Path(name).stem
        shutil.copy(ORIGINALS / name, folder / f"{stem}__original{Path(name).suffix}")
        index.append(dict(file=f"{rec['split']}/{stem}__original{Path(name).suffix}", source=name, variant="original", split=rec["split"]))
        for v, make in VARIANTS.items():
            r = random.Random(f"{d['seed']}:{name}:{v}")
            out, q = make(im, r)
            if isinstance(q, str):
                f, dpi = folder / f"{stem}__{v}.pdf", int(q[3:])
                out.save(f, "PDF", resolution=dpi, quality=70)
            else:
                f = folder / f"{stem}__{v}.jpg"
                out.save(f, "JPEG", quality=q)
            index.append(dict(file=f"{rec['split']}/{f.name}", source=name, variant=v, split=rec["split"]))
    (DOCS / "index.json").write_text(json.dumps(index, indent=1), encoding="utf-8")
    for s in SPLITS:
        print(f"{s:11} {sum(r['split'] == s for r in d['receipts'].values()):3} real receipts, {sum(x['split'] == s for x in index):4} documents")


FIELDS = ("kind", "vendor", "receipt_no", "date", "amount", "subtotal", "vat", "currency", "description", "payer", "account", "txn_type", "txn_time", "txn_status")


def add_approved():
    """Receipts a person approved in the app become new answers. Those approved by an AI are refused."""
    d = load()
    db = sqlite3.connect(ROOT / "data" / "receiptflow.db")
    db.row_factory = sqlite3.Row
    n = 0
    for r in db.execute("SELECT * FROM receipts WHERE status='approved'"):
        p = ROOT / "data" / r["original_path"]
        if "(AI)" in r["approved_by"] or p.suffix == ".pdf" or not p.exists():
            continue
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        if any(x["sha256"] == sha for x in d["receipts"].values()):
            continue
        name = f"app_{sha[:12]}{p.suffix}"
        shutil.copy(p, ORIGINALS / name)
        k = int(sha[:6], 16) % 10                    # fixed by the file itself, so nobody chooses what lands in the test
        d["receipts"][name] = dict(split="training" if k < 5 else "validation" if k < 7 else "test", sha256=sha, seen_in_development=False,
                                   verified_by=r["approved_by"], human_verified=True, fields={f: r[f] for f in FIELDS})
        n += 1
    save(d)
    print(n, "receipts added. Run: corpus.py build")


def confirm(person):
    if not person.strip() or "(AI)" in person:
        raise SystemExit("Give the name of the person who compared every answer with its picture.")
    d = load()
    for r in d["receipts"].values():
        r["human_verified"], r["verified_by"] = True, person.strip()
    save(d)
    print(len(d["receipts"]), "answers are now marked as checked by", person)


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "build"
    {"build": build, "add-approved": add_approved, "confirm": lambda: confirm(" ".join(sys.argv[2:]))}[what]()
