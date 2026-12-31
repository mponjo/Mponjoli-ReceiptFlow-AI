"""Receipt reading.

Rule number one: a figure is filled in only when it was printed next to a recognised label and the reading is
corroborated (two independent readings agree, or Subtotal + VAT = Total). Anything else stays blank; what was seen
is offered to the reviewer as a suggestion, never as a value.
"""
import copy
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

from . import handwritten, layout, mobile, printed, transfer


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
    if (ratio := max(img.size) / min(img.size)) > 2.6:                # a long till roll, or several pages pasted under each other: 1000 pixels across, however long
        max_side = min(30000, int(max_side * ratio / 2.6))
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


MOST_PAGES = 6                    # of one invoice; later pages are terms and conditions


def join_pages(pages):
    """[(rows, shape)] of one document -> rows of all pages, one under the other, and the shape of the first page."""
    out, top = [], 0.0
    for n, (rows, shape) in enumerate(pages, 1):
        for r in rows:
            q = copy.copy(r)
            q.page, q.y = n, r.y + top
            q.cells = [dict(c, l=c["l"] + (0, top), r=c["r"] + (0, top)) for c in r.cells]
            out.append(q)
        top += shape[0] + 200
    return out, pages[0][1]


def from_rows(rows, shape):
    """Printed receipts and invoices, from the rows of text found by app/layout.py."""
    d = printed.extract(rows, shape)
    f, proof, cand = d["fields"], d["proof"], d["candidates"]
    conf, sugg, flags = {}, {}, []
    strong = proof & {"paid", "cash-change", "sum", "items", "litres x price"}
    if f["amount"] is not None:
        if "corrected" in proof:                     # one digit was misread, the other figures of the paper prove the right one: a person should still look
            conf["amount"] = "medium"
            flags.append("read_twice_amount")
        elif strong:
            conf["amount"] = "high" if len(strong) > 1 or "label" in proof else "medium"
        elif "label" in proof:
            conf["amount"] = "medium"
        elif "only figure" in proof or "same as subtotal" in proof:
            conf["amount"] = "medium"
            flags.append("amount_without_label")
        else:                                        # only a weak label and nothing that supports it
            f["amount"], sugg["amount"] = None, cand["amount"]
    if len(cand["amount"]) > 1 and conf.get("amount") != "high":
        sugg["amount"] = cand["amount"]
    for k in ("subtotal", "vat"):
        if f[k] is not None:
            conf[k] = "high" if "sum" in proof else "medium"
    if f["date"]:
        conf["date"] = "medium" if d["unclear_date"] else "high"
        if d["unclear_date"]:
            flags.append("day_or_month_first")
    if f["vendor"]:
        conf["vendor"] = "medium"
        sugg["vendor"] = [v for v in cand["vendor"] if v != f["vendor"]] or None
    if f["receipt_no"]:
        conf["receipt_no"] = "medium"
        if len(cand["receipt_no"]) > 1:
            sugg["receipt_no"] = cand["receipt_no"][1:]
    f["description"] = ", ".join(x["description"] for x in d["items"][:3]) or None
    if f["currency"] is None:
        flags.append("currency_not_printed")
    return dict(fields=f, category=d["kind"], confidence=conf, flags=flags, suggestions={k: v for k, v in sugg.items() if v}, text=d["text"], extra=d["extra"], items=d["items"])


# ---------------------------------------------------------------- a second look at the figures that matter
_plain = lambda t: re.sub(r"[^A-Z0-9]", "", str(t).upper())
LOOK_TWICE = ("date", "receipt_no", "amount", "subtotal", "vat")


def second_reading(big, quad, k, name=False):
    """Three more readings of one piece of print: two by the main reader from other pictures of it, one by Tesseract. A name is read from six pictures instead."""
    if name:
        return layout.read_name(big, quad, k)
    texts, grey = layout.read_again(big, quad, k)
    try:
        t = pytesseract.image_to_string(cv2.copyMakeBorder(grey, 14, 14, 14, 14, cv2.BORDER_REPLICATE), lang="eng", config="--psm 7").strip()
    except Exception:                              # Tesseract is a helper here; without it two readings remain
        t = ""
    return texts + [t]


def _as_row(t):
    cell = dict(t=t, l=np.zeros(2), r=np.array([100.0, 0.0]), h=10.0, c=1.0)
    return layout.Row([cell])


def _dates(t):
    return {d for first in (True, False) for _, _, d, _ in printed.all_dates(printed.prepare([_as_row(t)]), first)}


def _other_date(t, value):
    """The date in this text, written in the same order as the one already read."""
    for first in (True, False):
        got = [d for _, _, d, _ in printed.all_dates(printed.prepare([_as_row(t)]), first)]
        if got and sum(a != b for a, b in zip(got[0], value)) <= 2:
            return got[0]
    return None


def _figures(t):
    return [f.v for f in printed.figures(printed.prepare([_as_row(t)])[0].text) if f.dec]


def _where(rows, field, value):
    """The pieces of print in which this value stands."""
    out = []
    for r in rows:
        for c in r.cells:
            t = c["t"]
            if len(re.findall(r"\d", t)) < 2 or "q" not in c:
                continue
            hit = (value in _dates(t)) if field == "date" else (_plain(value) in _plain(t)) if field == "receipt_no" else (abs(value) in [abs(v) for v in _figures(t)])
            if hit:
                out.append((c, getattr(r, "page", 1)))
    return sorted(out, key=lambda x: -x[0]["c"])[:3] if field == "receipt_no" else out[:3]


DATE_LIKE = re.compile(r"\b(?:JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\W{1,2}\w{1,2}\W{1,2}20\d\d\b|\b\d\d.?\d\d.?20[0-4]\d\s+\d\d:\d\d|\d{1,2}\s?[-/.]\s?\d{1,2}\s?[-/.]\s?\d{2,4}|\bDATE\W{0,3}\d|\d{1,2}[ -]?[A-Z]{3}[ -]?\d{2,4}", re.I)


def seek(res, rows, again):
    """No date was found, but something printed looks like one ('23/25/15'): it is read again from new pictures.
    It is taken when two of those readings give the same day, and a person is asked to look."""
    f = res["fields"]
    if f["date"] or res["category"] == "transfer":
        return
    first = printed.which_order(res["text"], f["currency"])
    found, looked = Counter(), 0
    for r in rows:
        for c in r.cells:
            if "q" in c and looked < 3 and DATE_LIKE.search(c["t"]) and not printed.NOT_DATE.search(r.text):
                looked += 1
                days = [max(got)[2] for t in again(c, getattr(r, "page", 1)) if t and (got := printed.all_dates(printed.prepare([_as_row(t)]), first))]
                found.update(days)
    if found:
        day, n = found.most_common(1)[0]
        if n >= 2 and len(found) == 1:
            f["date"], res["confidence"]["date"] = day, "medium"
        res["suggestions"]["date"] = [d for d in found if d != f["date"]][:3]
        res["flags"].append("read_twice_date")


def by_letter(name, readings):
    """'Diapond Sas' among 'Diasond Gas', 'Diamond Gas': each letter as most readings have it. Only when two letters or more change; one alone is as often wrong as right."""
    same = [x for x in readings if len(x) == len(name)]
    if len(same) < 4:
        return None
    out = ""
    for i, ch in enumerate(name):
        best, n = Counter(x[i] for x in same).most_common(1)[0]
        out += best if 2 * n > len(same) and best.isalpha() and ch.isalpha() else ch
    return out if sum(a.lower() != b.lower() for a, b in zip(out, name)) >= 2 else None


def confirm(res, rows, again):
    """Reads the date, the number and the amounts a second time, each from new pictures of the same print and with another reader.
    again(cell, page) -> [text, ...]. When the readings differ the field is marked uncertain, and the other reading is offered to the person.
    The first reading stays: on 2,700 receipts the later ones were seldom the better ones."""
    f, conf, sugg, flags = res["fields"], res["confidence"], res["suggestions"], res["flags"]
    votes = {}
    seek(res, rows, again)
    for k in LOOK_TWICE:
        v = f.get(k)
        if v in (None, "", 0):
            continue
        yes, other = 0, Counter()
        for c, page in _where(rows, k, v):
            yes += 1
            for t in again(c, page):
                if not t:
                    continue
                if k == "date":
                    got = v if v in _dates(t) else _other_date(t, v)
                elif k == "receipt_no":
                    a, b, n = _plain(c["t"]), _plain(t), _plain(v)
                    at = a.find(n)
                    got = v if n in b else None
                    if got is None and len(a) == len(b) and sum(x != y for x, y in zip(a, b)) <= 2:
                        new = iter(b[at:at + len(n)])
                        got = "".join(next(new) if ch.isalnum() else ch for ch in v)
                else:
                    fs = [abs(x) for x in _figures(t)]
                    got = v if abs(v) in fs else next((x for x in fs if len(str(x)) == len(str(abs(v))) and sum(p != q for p, q in zip(str(x), str(abs(v)))) == 1), None)
                if got == v:
                    yes += 1
                elif got is not None:
                    other[got] += 1
        votes[k] = (yes, dict(other))
        if not other:
            if yes >= 3 and k in ("date", "receipt_no"):
                conf[k] = "high" if k == "date" and conf.get(k) != "medium" or k == "receipt_no" else conf[k]
            continue
        best, n = other.most_common(1)[0]
        if k in ("amount", "subtotal", "vat") and conf.get(k) == "high":          # arithmetic on the paper has already proved it
            continue
        conf[k] = "low"
        sugg[k] = [x for x in dict.fromkeys([best] + list(other) + (sugg.get(k) or [])) if x != f[k]][:3]
        flags.append("read_twice_" + k)
    if f.get("vendor"):                                 # a name read with doubt: four of six new pictures must agree on another wording
        n = _plain(f["vendor"])
        c = next(((c, getattr(r, "page", 1)) for r in rows[:30] for c in r.cells if "q" in c and len(n) >= 3 and n == _plain(printed.clean_name(c["t"]))), None)
        if c and c[0]["c"] < 0.95:
            names = [printed.clean_name(t) for t in again(*c, name=True) if t.strip()]
            best = Counter(_plain(v) for v in names if v).most_common(1)
            if best and best[0][0] != n and best[0][1] >= 4 and len(best[0][0]) >= 3 and SequenceMatcher(None, best[0][0], n).ratio() >= 0.5:
                new = next(v for v in names if _plain(v) == best[0][0])
            else:
                new = by_letter(f["vendor"], names)
            if new:
                old, f["vendor"] = f["vendor"], new
                sugg["vendor"] = [old] + [v for v in (sugg.get("vendor") or []) if v != f["vendor"]][:2]
    res["votes"] = votes
    return res


def understand(rows, shape):
    """What kind of paper this is and what it says, from the rows of all its pages."""
    return mobile.extract(rows) or handwritten.extract(rows, shape) or from_rows(rows, shape)


def known_slip(img):
    """The bank's own slip, whose layout app/transfer.py knows by heart. None for every other paper."""
    slip = transfer.locate(img, read_words)
    if not slip:
        return None
    fields, conf, sugg, flags, text = transfer.read(*slip, read_words)
    return dict(fields=fields, confidence=conf, flags=flags, suggestions=sugg, text=text, category="transfer", extra={}, items=[])


class Sheet:
    """One page: the picture turned upright, and the lines of print found on it (None without the newer reader)."""
    def __init__(self, img, rows, shape):
        self.img, self.rows, self.shape = img, rows, shape
        self.text = "\n".join(r.text for r in rows) if rows else ""


_seen = {}                       # the last few pages, so that an invoice of several pages is not read twice


def look(img):
    """Reads the print of one page. Pages lying on their side are turned."""
    key = phash(img) + str(img.size)
    if key in _seen:
        return _seen[key]
    if not layout.available():
        return Sheet(upright(img), None, None)
    if turn := transfer.quarter_turn(img):               # a QR code shows which way is up, surer than anything else
        img = img.rotate(turn, expand=True)
    rows, turns, shape = layout.read_page(img)
    if turns:
        img = img.rotate(90 * turns, expand=True)
    while len(_seen) >= MOST_PAGES:
        _seen.pop(next(iter(_seen)))
    _seen[key] = Sheet(img, rows, shape)
    return _seen[key]


PAGE_OF = re.compile(r"\bPAGE\W{0,3}(\d{1,2})\s*(?:OF|/)\s*(\d{1,2})\b|\bUKURASA\W{0,3}(?:WA\s*)?(\d{1,2})\s*(?:KATI YA|/)\s*(\d{1,2})\b|(?:^|\n|\s)(\d{1,2}) OF (\d{1,2})(?=\s|$)", re.I)


def page_number(text):
    m = PAGE_OF.search(text or "")
    n = [int(x) for x in m.groups() if x] if m else []
    return tuple(n) if len(n) == 2 and 1 <= n[0] <= n[1] else None


PAGE_ALONE = re.compile(r"\bPAGE\W{0,3}(\d{1,2})\s*(?=\n|$)", re.I)
INVOICE_NO = re.compile(r"\bINVOICE\s*(?:NO|NUM(?:BER)?)?\W{0,3}([A-Z]{0,4}\d[A-Z0-9-]{3,})\b", re.I)


def next_leaf(before, text):
    """'Page: 2' that does not say of how many: it must come after the pages already read, and carry the same invoice number."""
    a, b = [int(x) for x in PAGE_ALONE.findall(before or "")], PAGE_ALONE.findall(text or "")
    same = any(re.search(rf"(?<!\d){re.escape(no)}(?!\d)", text or "", re.I) for no in INVOICE_NO.findall(before or ""))
    return bool(a and b and int(b[-1]) == max(a) + 1 and same)


def goes_on(before, text):
    """True when this page belongs to the invoice of the page before: it says 'Page 2 of 3', and what identifies the paper is the same."""
    a, b = page_number(before), page_number(text)
    if not a and not b:
        return next_leaf(before, text)
    if not b or b[0] < 2 or (a and a[1] != b[1]):
        return False
    codes = lambda t: {c for c in re.findall(r"\b[A-Z]*\d[A-Z0-9-]{4,}\b", (t or "").upper())}
    return bool(codes(before) & codes(text)) or bool(a)


def read_sheets(sheets):
    """The meaning of one document of one or more pages."""
    if sheets[0].rows is None:
        return read(sheets[0].img)
    if (mobile.evidence(sheets[0].text) >= 2 or len(sheets[0].rows) < 5) and (res := known_slip(sheets[0].img)):
        return res
    rows, shape = join_pages([(s.rows, s.shape) for s in sheets])
    res = understand(rows, shape)
    big = {}

    def again(cell, page, name=False):
        if page not in big:
            big[page] = layout.upright_picture(sheets[page - 1].img, 0)
        return second_reading(big[page], cell["q"], big[page].shape[1] / sheets[page - 1].shape[1], name)
    return confirm(res, rows, again)


def read(img):
    """The reader of version 2.1, used for slips and wherever the newer reader is not installed."""
    if res := known_slip(img):                      # a bank or mobile-money slip, not a shop receipt
        return res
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
    return dict(fields=fields, confidence=conf, flags=flags, suggestions=sugg, text=text, category="", extra={}, items=[])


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
    if "currency" in r and not r["currency"]:                        # never assumed: the person who approves confirms that it is shillings
        soft.append("currency_not_printed")
    if r["kind"] == "transfer":
        more = transfer.checks(r)
        hard, soft = hard + more[0], soft + more[1]
    return hard, soft
