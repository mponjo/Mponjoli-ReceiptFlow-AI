"""Receipt reading.

Rule number one: a figure is filled in only when it was printed next to a recognised label and the reading is
corroborated (two independent readings agree, or Subtotal + VAT = Total). Anything else stays blank; what was seen
is offered to the reviewer as a suggestion, never as a value.
"""
import os, re, shutil
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from pathlib import Path

os.environ.setdefault("OMP_THREAD_LIMIT", "1")       # several readings run side by side instead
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
    turn = transfer.quarter_turn(img)              # a QR code shows which way is up, faster and surer than reading words
    if turn is not None:
        return img.rotate(turn, expand=True) if turn else img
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
    """Five versions of the picture with the page layout setting for each. Chosen by measurement (see testing/reports)."""
    g = np.asarray(img.convert("L"))
    if g.shape[1] < 1000:
        f = min(3.0, 1100 / g.shape[1])
        g = cv2.resize(g, None, fx=f, fy=f, interpolation=cv2.INTER_CUBIC)
    g = deskew(g)
    flat = transfer.flatten(Image.fromarray(g))                 # shadows and fading removed
    size = lambda a, k: cv2.resize(a, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
    return [(g, 4), (flat, 6), (size(flat, 0.75), 6), (size(cv2.GaussianBlur(flat, (3, 3), 0), 1.4), 6), (size(cv2.GaussianBlur(flat, (0, 0), 1.6), 0.7), 6)]


def read_words(arr, psm, only=""):
    """Words with their place. `only` limits the reading to certain characters, for lines known to hold figures."""
    d = pytesseract.image_to_data(arr, lang="eng" if only else lang(), config=f"--oem 1 --psm {psm} -c preserve_interword_spaces=1" + (f" -c tessedit_char_whitelist={only}" if only else ""),
                                  output_type=pytesseract.Output.DICT, timeout=120)
    words = [dict(t=t.strip(), c=float(c), x=x, y=y + h / 2, h=h, line=(b, p, n)) for t, c, x, y, h, b, p, n in
             zip(d["text"], d["conf"], d["left"], d["top"], d["height"], d["block_num"], d["par_num"], d["line_num"]) if t.strip() and float(c) >= 0]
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
# numbers, by how surely the label means "the number of this receipt"
_NO = r"\s*(?:NUMBER|NO|NUM|NAMBA|NA|N°|#)?\s*[.:#=-]*\s*"
_CODE = r"([A-Z0-9][A-Z0-9/-]{1,24})\b"
RNO = re.compile(r"\b(?:RECEIPT|RCPT|RCT|RISITI|STAKABADHI|CASH\s*SALE)" + _NO + _CODE, re.I)
INO = re.compile(r"\b(?:INVOICE|BILL|VOUCHER|ANKARA|HATI\s*YA\s*MALIPO)" + _NO + _CODE, re.I)
WEAK = re.compile(r"\b(?:REF(?:ERENCE)?|TRANSACTION|TRANS|TXN|TRX|KUMBUKUMBU(?:\s*YA\s*MALIPO)?|MUAMALA|ORDER|CONTROL|UDHIBITI)\s*(?:ID|CODE)?" + _NO + _CODE, re.I)
ALONE = re.compile(r"\b(RECEIPT|RCPT|RCT|RISITI|STAKABADHI|INVOICE)\s*(?:NUMBER|NO|NUM|NAMBA|NA|#)?\s*[.:#]*\s*$", re.I)
PURPOSE = re.compile(r"\b(?:BEING(?:\s+PAYMENT)?(?:\s+(?:OF|FOR))?|PAYMENT\s+(?:OF|FOR)|IN\s+RESPECT\s+OF|KWA\s+AJILI\s+YA|MALIPO\s+YA|LENGO(?:\s+LA\s+\w+)?|"
                     r"PURPOSE|NARRATION|MAELEZO|DESCRIPTION|PARTICULARS)\b\s*[:.-]*\s*(.*)", re.I)
HEADING = re.compile(r"\b(QTY|QUANTITY|PRICE|AMOUNT|RATE|UNIT|IDADI|BEI|KIASI|JUMLA|TOTAL)\b", re.I)
GENERIC = set("TZS TSH TSHS SHS PURCHASE PURCHASES PAYMENT RECEIPT TRANSACTION CASH CARD CHANGE TOTAL AMOUNT PAID ITEM ITEMS QTY PRICE MALIPO MANUNUZI MUAMALA "
              "RISITI KIASI BEI IDADI JUMLA TASLIMU CHENJI SALE SALES INVOICE AND FOR THE".split())
KEYWORDS = ("RECEIPT", "NUMBER", "INVOICE", "RISITI", "STAKABADHI", "NAMBA", "TOTAL", "JUMLA", "TAREHE", "REFERENCE", "TRANSACTION", "KUMBUKUMBU", "MAELEZO", "DESCRIPTION")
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


def plain_labels(text):
    """'RECElPT N0' -> 'RECEIPT N0': words within a letter of a known label are read as that label. Used to find labels only,
    never for a value; the recognised text itself is stored as it was read."""
    def one(m):
        w = m[0].upper()
        if w in KEYWORDS:
            return m[0]
        score, k = max((SequenceMatcher(None, w, k).ratio(), k) for k in KEYWORDS)
        return k if score >= 0.85 and abs(len(w) - len(k)) <= 1 else m[0]
    return re.sub(r"[A-Za-z01|]{5,12}", one, text)


def number_ok(v):
    """A receipt number has a figure in it, and is neither a date nor an amount."""
    return bool(re.search(r"\d", v)) and not re.fullmatch(r"\d{1,4}[-/]\d{1,2}[-/]\d{1,4}", v)


def numbers(lines):
    """(numbers whose label says receipt or invoice, numbers with a label that may mean something else)"""
    best, second, weak = [], [], []
    for i, (t, _) in enumerate(lines):
        t = plain_labels(t)
        if re.search(r"LEGAL|VERIFICATION|Z\s*N(O|UM)", t, re.I):
            continue
        for rx, out in ((RNO, best), (INO, second), (WEAK, weak)):
            hits = [m[1].upper() for m in rx.finditer(t) if number_ok(m[1])]
            if hits:
                out += hits
                break
        else:
            if ALONE.search(t) and i + 1 < len(lines):               # the number is printed on the line below its label
                nxt = lines[i + 1][0].strip(" .:-")
                if re.fullmatch(r"[A-Z0-9][A-Z0-9/-]{2,24}", nxt, re.I) and number_ok(nxt):
                    best.append(nxt.upper())
    return list(dict.fromkeys(best or second)), [n for n in dict.fromkeys(second + weak) if n not in (best or second)]


def meaningful(text):
    """The wording without figures and currency, or None when only general words such as 'Payment' or 'TZS' are left."""
    words = [w for w in re.sub(r"^\W*(?:[a-z_]{1,2} )+(?=[A-Z])|[^\w&'()/ .-]|_", " ", text).split() if not re.fullmatch(r"[\d.,@=/*xX()-]+", w) and not re.fullmatch(r"TZS|TSHS?|SHS?", w.strip("."), re.I)]
    if not any(len(re.findall(r"[A-Za-z]", w)) >= 3 and re.sub(r"\W", "", w).upper() not in GENERIC for w in words):
        return None
    return " ".join(words).strip(" .-")


def describe(lines):
    """What was paid for: the written purpose if there is one, otherwise the first items bought."""
    for i, (t, c) in enumerate(lines):
        m = PURPOSE.search(plain_labels(t))
        if not m or c < 50:
            continue
        tail = m[1]
        if HEADING.search(tail) or HEADING.search(t[:m.start()]):
            continue                                                   # heading of a table of items
        if not tail.strip() and i + 1 < len(lines) and not amounts(lines[i + 1][0]):
            tail = lines[i + 1][0]
        if tail := meaningful(tail):
            return tail
    items = []
    for t, c in lines:
        p = plain_labels(t)
        if any(x.search(p) for x in (GRAND, SUB, PLAIN)):
            break
        if IDLINE.search(p) or RNO.search(p) or INO.search(p) or WEAK.search(p) or re.search(r"\b(DATE|TAREHE|TIME|MUDA|Z\s*NUMBER|CUSTOMER|MTEJA)\b", p, re.I):
            continue
        a = amounts(t)
        if a and a[-1] >= 10000 and c >= 55:
            if name := meaningful(t):
                items.append(name)
    return ", ".join(items[:3]) or None


def parse_pass(lines):
    f = {}
    plain = [(plain_labels(t), c) for t, c in lines]
    f["subtotal"] = labelled(plain, SUB)
    f["vat"] = labelled(plain, VAT, lambda t: bool(re.search(r"INCL|EXCL|INVOICE", t, re.I)))
    f["amount"] = labelled(plain, GRAND)
    if f["amount"] is None:
        f["amount"] = labelled(plain, PLAIN, lambda t: SUB.search(t) or VAT.search(t) or NOT_TOTAL.search(t))
    f["date"] = find_date(lines)
    sure, f["other_no"] = numbers(lines)
    f["receipt_no"] = sure[0] if len(sure) == 1 else None
    if len(sure) > 1:                              # two different receipt numbers on one page: a person must choose
        f["other_no"] = sure + f["other_no"]
    f["vendor"] = None
    for t, c in lines[:9]:
        clean = re.sub(r"^(?:[a-z_]{1,2} )+(?=[A-Z])", "", re.sub(r"[^\w&'.,()\- ]+", " ", t).strip(" .,-_"))     # specks at the edge read as a letter
        if STOP.search(t) or IDLINE.search(t) or c < 55 or len(re.findall(r"[A-Za-z]", clean)) < 4 or re.search(r"\d{5}", clean):
            continue
        f["vendor"] = re.sub(r"\s+", " ", clean)
        break
    f["description"] = describe(lines)
    return f


def read(img):
    """Returns dict(fields, confidence, flags, suggestions, text)."""
    slip = transfer.locate(img, read_words)
    if slip:                                        # a bank or mobile-money slip, not a shop receipt
        fields, conf, sugg, flags, text = transfer.read(*slip, read_words)
        return dict(fields=fields, confidence=conf, flags=flags, suggestions=sugg, text=text)
    with ThreadPoolExecutor(transfer.SIDE_BY_SIDE) as pool:
        pages = list(pool.map(lambda v: lines_of(read_words(*v)), variants(img)))
    passes = [parse_pass(lines) for lines in pages]
    texts = ["\n".join(t for t, _ in lines) for lines in pages]
    fields, conf, flags, sugg = {}, {}, [], {}

    def vote(k):
        return Counter(p[k] for p in passes if p[k] is not None).most_common()

    def settled(k, v):
        """At least three of five readings agree. Dates and numbers: none may say otherwise. Amounts: three quarters must agree;
        a total with odd cents (60, 08) is nearly always a misread '.00', so only arithmetic can prove it (see below)."""
        if k in ("amount", "subtotal", "vat"):
            v = [x for x in v if x[0] and (k != "amount" or x[0] % 100 == 0)]
            return v if v and v[0][1] >= 3 and v[0][1] >= 0.75 * sum(n for _, n in v) else None
        return v if len(v) == 1 and v[0][1] >= 3 else None
    other = list(dict.fromkeys(n for p in passes for n in p.pop("other_no")))
    for k in ("amount", "subtotal", "vat", "date", "receipt_no"):
        v = vote(k)
        fields[k] = None
        if good := settled(k, v):
            fields[k], conf[k] = good[0][0], "high" if len(v) == 1 and v[0][1] >= 4 else "medium"
        elif v:
            sugg[k] = [x for x, _ in v if x or k == "vat"][:3]
    # Subtotal + VAT = Total, each figure read at least twice, and only one such set: that proves all three
    often = {k: [x for x, n in vote(k) if n >= 2] for k in ("amount", "subtotal", "vat")}
    proven = {(t, u, v) for t in often["amount"] for u in often["subtotal"] for v in often["vat"] if t and u and v and abs(u + v - t) <= (100 if t % 100 == 0 else 0)}
    if len(proven) == 1 and fields["amount"] in (None, next(iter(proven))[0]):
        for k, v in zip(("amount", "subtotal", "vat"), next(iter(proven))):
            fields[k], conf[k] = v, "high"
            sugg.pop(k, None)
    if other and not fields["receipt_no"]:         # a reference or transaction number is shown to the person, never filled in as receipt number
        sugg["receipt_no"] = (sugg.get("receipt_no") or []) + [n for n in other if n not in (sugg.get("receipt_no") or [])][:3]
        flags.append("ambiguous_number")
    if fields["amount"] == 0:
        fields["amount"] = None
    for k in ("vendor", "description"):
        vals = [p[k] for p in passes if p[k]]
        best = max(vals, key=lambda v: sum(SequenceMatcher(None, v.upper(), o.upper()).ratio() for o in vals), default=None)
        support = sum(SequenceMatcher(None, best.upper(), o.upper()).ratio() > 0.85 for o in vals) if best else 0
        fields[k] = best if support >= (3 if k == "vendor" else 2) and support > len(vals) / 2 else None
        if fields[k]:
            conf[k] = "high" if support >= 4 else "medium"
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
