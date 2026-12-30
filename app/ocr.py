"""Receipt reading.

Rule number one: a figure is filled in only when it was printed next to a recognised label and the reading is
corroborated (two independent readings agree, or Subtotal + VAT = Total). Anything else stays blank; what was seen
is offered to the reviewer as a suggestion, never as a value.
"""
import os, re, shutil
from collections import Counter
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

os.environ.setdefault("OMP_THREAD_LIMIT", "2")
import cv2
import numpy as np
import pytesseract
from PIL import Image, ImageOps

from . import transfer


def find_tesseract():
    here = Path(__file__).resolve().parent.parent / "tesseract" / "tesseract.exe"      # copy kept inside this folder
    spots = [os.environ.get("TESSERACT_CMD"), str(here), shutil.which("tesseract"),
             r"C:\Program Files\Tesseract-OCR\tesseract.exe", r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
             os.path.expandvars(r"%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe")]
    for s in spots:
        if s and Path(s).exists():
            pytesseract.pytesseract.tesseract_cmd = s
            return s
    return None


_lang = None


def lang():
    global _lang
    if _lang is None:
        have = pytesseract.get_languages(config="")
        _lang = "eng+swa" if "swa" in have else "eng"
    return _lang


# ---------------------------------------------------------------- images
def normalise(img, max_side=2600):
    img = ImageOps.exif_transpose(img)
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bg = Image.new("RGBA", img.size, "white")
        img = Image.alpha_composite(bg, img)
    img = img.convert("RGB")
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.LANCZOS)
    return img


def is_blank(img):
    g = np.asarray(img.convert("L").resize((400, 560)))
    return float(g.std()) < 4 or float((g < g.mean() - 40).mean()) < 0.0012


def phash(img):
    g = np.float32(np.asarray(img.convert("L").resize((64, 64), Image.LANCZOS)))
    d = cv2.dct(g)[:16, :16].flatten()[1:]
    bits = d > np.median(d)
    return "".join("1" if b else "0" for b in bits)


def upright(img):
    """Fix pages photographed sideways or upside down: keep the direction in which real words can be read."""
    small = img.convert("L")
    small.thumbnail((1500, 1500), Image.LANCZOS)

    def words(im):
        d = pytesseract.image_to_data(im, lang="eng", config="--psm 6", output_type=pytesseract.Output.DICT, timeout=60)
        return sum(1 for t, c in zip(d["text"], d["conf"]) if float(c) > 70 and re.fullmatch(r"[A-Za-z]{4,}[:.,]?", t.strip()))
    start = words(small)
    if start >= 6:
        return img
    scores = {a: words(small.rotate(a, expand=True)) for a in (90, 270, 180)}
    best = max(scores, key=scores.get)
    return img.rotate(best, expand=True) if scores[best] >= max(4, 2 * start) else img


def deskew(gray):
    small = cv2.resize(gray, None, fx=700 / gray.shape[1], fy=700 / gray.shape[1])
    bw = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    h, w = bw.shape

    def score(a):
        m = cv2.getRotationMatrix2D((w / 2, h / 2), a, 1)
        rows = cv2.warpAffine(bw, m, (w, h)).sum(axis=1, dtype=np.float64)
        return ((rows[1:] - rows[:-1]) ** 2).sum()
    best = max(np.arange(-6, 6.1, 0.5), key=score)
    if abs(best) < 0.5:
        return gray
    h, w = gray.shape
    m = cv2.getRotationMatrix2D((w / 2, h / 2), best, 1)
    return cv2.warpAffine(gray, m, (w, h), flags=cv2.INTER_CUBIC, borderValue=255)


def variants(img):
    g = np.asarray(img.convert("L"))
    if g.shape[1] < 1000:
        f = min(3.0, 1100 / g.shape[1])
        g = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    g = deskew(g)
    # flatten shadows: divide by the local paper brightness
    bg = cv2.medianBlur(cv2.dilate(g, np.ones((15, 15), np.uint8)), 31)
    flat = cv2.divide(g, bg, scale=255)
    soft = cv2.GaussianBlur(flat, (3, 3), 0)
    bw = cv2.threshold(soft, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)[1]
    return [(g, 4), (soft, 6), (bw, 4)]


def read_words(arr, psm):
    d = pytesseract.image_to_data(arr, lang=lang(), config=f"--oem 1 --psm {psm} -c preserve_interword_spaces=1",
                                  output_type=pytesseract.Output.DICT, timeout=120)
    words = [dict(t=t.strip(), c=float(c), x=x, y=y + h / 2, h=h) for t, c, x, y, h in
             zip(d["text"], d["conf"], d["left"], d["top"], d["height"]) if t.strip() and float(c) >= 0]
    return sorted(words, key=lambda w: w["y"])


def lines_of(words):
    rows = []
    for w in words:  # a label and its amount may be far apart, so group by height on the page
        if rows and abs(rows[-1]["y"] - w["y"]) < max(8, 0.55 * min(w["h"], rows[-1]["h"])):
            r = rows[-1]
            r["w"].append(w)
            r["y"] = sum(v["y"] for v in r["w"]) / len(r["w"])
        else:
            rows.append(dict(y=w["y"], h=w["h"], w=[w]))
    out = []
    for r in rows:
        ws = sorted(r["w"], key=lambda v: v["x"])
        out.append((" ".join(v["t"] for v in ws), sum(v["c"] for v in ws) / len(ws)))
    return out


# ---------------------------------------------------------------- fields
MONEY = re.compile(r"(?<![\w.,/-])(\d{1,3}(?:[.,]\d{3})+(?:[.,]\d{2})?|\d+(?:[.,]\d{2})?)(?:/=|/-|=)?(?![\w%/-]|[.,]\d)")
GRAND = re.compile(r"\b(TOTAL\s*INCL\w*|GRAND\s*TOTAL|TOTAL\s*AMOUNT|AMOUNT\s*(PAID|DUE)|NET\s*TOTAL|JUMLA\s*KUU|KIASI\s*KILICHOLIPWA)\b", re.I)
PLAIN = re.compile(r"\b(TOTAL|JUMLA)\b", re.I)
SUB = re.compile(r"\b(TOTAL\s*EXCL\w*|SUB\s*-?\s*TOTAL|JUMLA\s*NDOGO)\b", re.I)
VAT = re.compile(r"\b(TOTAL\s*TAX|TOTAL\s*VAT|VAT|TAX\s*[A-E]?|KODI)\b", re.I)
NOT_TOTAL = re.compile(r"\b(ITEMS?|QTY|QUANTITY|IDADI|DISCOUNT|PUNGUZO)\b", re.I)
IDLINE = re.compile(r"\b(TIN|VRN|UIN|SERIAL|TAX\s*OFFICE|MOBILE|TEL|SIMU|BOX|S\.?L\.?P)\b", re.I)
STOP = re.compile(r"LEGAL\s*RECEIPT|REVENUE\s*AUTH|^\W*(TRA|EFD|ISO|FISCAL|RECEIPT|TAX\s*INVOICE|INVOICE|CASH\s*SALE|RISITI|STAKABADHI|WELCOME|KARIBU)\W*$", re.I)
RNO = re.compile(r"\b(?:RECEIPT|RCPT|RISITI|INVOICE|STAKABADHI)\s*(?:NUMBER|NO|NUM|NAMBA|NA|#)?\s*[.:#]*\s*([A-Z0-9][A-Z0-9/-]{1,24})\b", re.I)
MONTHS = {m: i for i, names in enumerate(
    ["JAN JANUARY JANUARI", "FEB FEBRUARY FEBRUARI", "MAR MARCH MACHI", "APR APRIL APRILI", "MAY MEI", "JUN JUNE JUNI",
     "JUL JULY JULAI", "AUG AUGUST AGOSTI AGO", "SEP SEPT SEPTEMBER SEPTEMBA", "OCT OCTOBER OKTOBA OKT",
     "NOV NOVEMBER NOVEMBA", "DEC DECEMBER DESEMBA DES"], 1) for m in names.split()}


def cents(s):
    """'25,000.00' -> 2500000. Returns None for anything that is not plainly a number."""
    s = re.sub(r"(/=|/-|=)$", "", str(s).strip()).replace(" ", "")
    m = re.fullmatch(r"(\d{1,3}(?:[.,]\d{3})+|\d+)(?:[.,](\d{1,2}))?", s)
    if not m:
        return None
    return int(re.sub(r"[.,]", "", m.group(1))) * 100 + int((m.group(2) or "0").ljust(2, "0"))


def amounts(text):
    text = re.sub(r"\b(TZS|TSHS?|SH)\b\.?", " ", text, flags=re.I)
    return [c for c in (cents(m.group(1)) for m in MONEY.finditer(text)) if c is not None]


def labelled(lines, rx, skip=None):
    for i, (t, _) in enumerate(lines):
        if not rx.search(t) or IDLINE.search(t) or (skip and skip(t)):
            continue
        tail = t[rx.search(t).end():]
        a = amounts(tail)
        if a:
            return a[-1]
        if not re.search(r"\d", tail) and i + 1 < len(lines):      # amount printed on the line below
            nxt = lines[i + 1][0]
            if not re.search(r"[A-Za-z]{4,}", nxt) and amounts(nxt):
                return amounts(nxt)[-1]
    return None


def find_date(lines):
    def parse(t):
        for rx, order in ((r"\b(20\d\d)[-/.](\d{1,2})[-/.](\d{1,2})\b", "ymd"), (r"\b(\d{1,2})[-/.](\d{1,2})[-/.](20\d\d|\d\d)\b", "dmy")):
            m = re.search(rx, t)
            if m:
                p = dict(zip(order, map(int, m.groups())))
                y = p["y"] + 2000 if p["y"] < 100 else p["y"]
                try:
                    return date(y, p["m"], p["d"]).isoformat()
                except ValueError:
                    return None
        m = re.search(r"\b(\d{1,2})[\s-]+([A-Za-z]{3,9})[\s,.-]+(20\d\d)\b", t)
        if m and m.group(2).upper() in MONTHS:
            try:
                return date(int(m.group(3)), MONTHS[m.group(2).upper()], int(m.group(1))).isoformat()
            except ValueError:
                return None
    ranked = sorted(lines, key=lambda l: 0 if re.search(r"\b(DATE|TAREHE)\b", l[0], re.I) else 1)
    for t, _ in ranked:
        d = parse(t)
        if d:
            return d
    return None


def parse_pass(lines):
    f = {}
    f["subtotal"] = labelled(lines, SUB)
    f["vat"] = labelled(lines, VAT, lambda t: bool(re.search(r"INCL|EXCL|INVOICE", t, re.I)))
    f["amount"] = labelled(lines, GRAND)
    if f["amount"] is None:
        f["amount"] = labelled(lines, PLAIN, lambda t: SUB.search(t) or VAT.search(t) or NOT_TOTAL.search(t))
    f["date"] = find_date(lines)
    f["receipt_no"] = None
    for t, _ in lines:
        m = RNO.search(t)
        if m and re.search(r"\d", m.group(1)) and not re.search(r"LEGAL", t, re.I):
            f["receipt_no"] = m.group(1).upper()
            break
    f["vendor"] = None
    for t, c in lines[:9]:
        clean = re.sub(r"[^\w&'.,()\- ]+", " ", t).strip(" .,-_")
        if STOP.search(t) or IDLINE.search(t) or c < 55 or len(re.findall(r"[A-Za-z]", clean)) < 4 or re.search(r"\d{5}", clean):
            continue
        f["vendor"] = re.sub(r"\s+", " ", clean)
        break
    items = []
    for t, c in lines:
        if any(r.search(t) for r in (GRAND, SUB, PLAIN)):
            break
        if IDLINE.search(t) or RNO.search(t) or re.search(r"\b(DATE|TAREHE|TIME|MUDA|Z\s*NUMBER|CUSTOMER)\b", t, re.I):
            continue
        a = amounts(t)
        name = re.sub(r"[\d.,@=/*]+|\b[xX]\b", " ", t)
        name = re.sub(r"\s+", " ", re.sub(r"[^\w&'() -]", " ", name)).strip(" -")
        if a and a[-1] >= 10000 and len(re.findall(r"[A-Za-z]", name)) >= 3 and c >= 55:
            items.append(name)
    f["description"] = ", ".join(items[:3]) or None
    return f


def read(img):
    """Returns dict(fields, confidence, flags, suggestions, text)."""
    labels = transfer.find_labels(img, read_words)
    if labels:                                      # a bank or mobile-money slip, not a shop receipt
        fields, conf, sugg, flags, text = transfer.read(img, labels, read_words)
        return dict(fields=fields, confidence=conf, flags=flags, suggestions=sugg, text=text)
    passes, texts = [], []
    for arr, psm in variants(img):
        lines = lines_of(read_words(arr, psm))
        passes.append(parse_pass(lines))
        texts.append("\n".join(t for t, _ in lines))
    fields, conf, flags, sugg = {}, {}, [], {}

    def vote(k):
        return Counter(p[k] for p in passes if p[k] is not None).most_common()
    for k in ("amount", "subtotal", "vat", "date", "receipt_no"):
        v = vote(k)
        fields[k] = None
        if len(v) == 1 and v[0][1] >= 2:       # at least two readings, and none that says otherwise
            fields[k], conf[k] = v[0][0], "high" if v[0][1] == 3 else "medium"
        elif v:
            sugg[k] = [x for x, _ in v]
    adds_up = [p for p in passes if p["amount"] and p["subtotal"] and p["vat"] is not None and abs(p["subtotal"] + p["vat"] - p["amount"]) <= 100]
    good = {p["amount"] for p in adds_up}
    if len(good) == 1:
        proven = adds_up[0]
        for k in ("amount", "subtotal", "vat"):
            fields[k] = proven[k]
            conf[k] = "high"
            sugg.pop(k, None)
    if fields["amount"] == 0:
        fields["amount"] = None
    for k in ("vendor", "description"):
        vals = [p[k] for p in passes if p[k]]
        best = max(vals, key=lambda v: sum(SequenceMatcher(None, v.upper(), o.upper()).ratio() for o in vals), default=None)
        support = sum(SequenceMatcher(None, best.upper(), o.upper()).ratio() > 0.85 for o in vals) if best else 0
        fields[k] = best if support >= 2 else None
        if fields[k]:
            conf[k] = "high" if support == 3 else "medium"
        elif best:
            sugg[k] = [best]
    text = max(texts, key=len)
    fields["currency"] = "TZS"
    if re.search(r"\b(USD|EUR|KES|GBP|UGX)\b|\bUS\$", text):
        flags.append("foreign_currency")
    return dict(fields=fields, confidence=conf, flags=flags, suggestions=sugg, text=text)


def checks(r):
    """Problems a person must resolve or knowingly confirm. Same rules for OCR values and typed values."""
    hard, soft = [], []
    if not r["amount"] or r["amount"] <= 0:
        hard.append("missing_amount")
    if not (r["vendor"] or "").strip():
        hard.append("missing_vendor")
    if not r["date"]:
        hard.append("missing_date")
    else:
        try:
            d = datetime.strptime(r["date"], "%Y-%m-%d").date()
            if d > date.today() + timedelta(days=1):
                soft.append("future_date")
            elif d < date.today() - timedelta(days=730):
                soft.append("old_date")
        except ValueError:
            hard.append("missing_date")
    if r["amount"] and r["subtotal"] and r["vat"] is not None and abs(r["subtotal"] + r["vat"] - r["amount"]) > 100:
        soft.append("sum_mismatch")
    if r["amount"] and r["vat"] and r["vat"] >= r["amount"]:
        soft.append("vat_too_big")
    if r["kind"] == "transfer":
        more = transfer.checks(r)
        hard, soft = hard + more[0], soft + more[1]
    return hard, soft
