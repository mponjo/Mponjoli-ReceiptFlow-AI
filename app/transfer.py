"""Bank and mobile-money transfer slips (label on the left, value on the right, one large amount at the top).

The rule of the shop-receipt reader applies here too: a value is filled in only when independent readings agree.
A payment reference must also have a sensible shape. Everything else stays blank and is offered as a suggestion.
"""
import os
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from difflib import SequenceMatcher

# wording of the labels on the slip -> field
LABELS = {
    "aina ya muamala": "txn_type", "transaction type": "txn_type",
    "kutoka": "payer", "from": "payer",
    "kwenda": "vendor", "to": "vendor",
    "maelezo": "description", "lengo la muamala": "description", "description": "description", "narration": "description", "purpose": "description",
    "namba ya kumbukumbu": "receipt_no", "payment reference": "receipt_no", "transaction reference": "receipt_no", "reference number": "receipt_no",
    "tarehe ya muamala": "when", "transaction date": "when",
    "hali ya muamala": "txn_status", "transaction status": "txn_status",
}
ORDER = ("txn_type", "payer", "vendor", "description", "receipt_no", "when", "txn_status")      # as printed from top to bottom
STATUSES = ("Imewasilishwa Kuchakatwa", "Imekamilika Kwa Mafanikio")                            # exact wording used by the bank
SIDE_BY_SIDE = max(2, min(8, (os.cpu_count() or 4) // 2))      # readings at the same time; half of the computer stays free
SPLIT = 0.487           # labels end and values begin at this share of the width
AMOUNT = re.compile(r"\b[TI]ZS\W{0,3}(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2})(?![\d,.])", re.I)
EAT = timezone(timedelta(hours=3))


# ---------------------------------------------------------------- small helpers, also used by the server and report
def ref_key(s):
    return re.sub(r"[^A-Z0-9]", "", (s or "").upper())


def state(status):
    """done / failed / pending / unknown, from the wording printed on the slip."""
    s = (status or "").upper()
    if re.search(r"SHINDIKANA|HAIJA|HAUJA|HAIKU|HAUKU|KATALIWA|GHAIRI|FAIL|REJECT|REVERS|CANCEL|UNSUCCESS", s):
        return "failed"
    if re.search(r"WASILISHWA|CHAKATWA|SUBIRI|PENDING|PROCESS|SUBMITTED", s):
        return "pending"
    if re.search(r"KAMILIKA|MAFANIKIO|SUCCESS|COMPLETE", s):
        return "done"
    return "unknown"


def ref_time(ref):
    """References of 16 hexadecimal characters start with the creation time in milliseconds. None for other shapes."""
    if not re.fullmatch(r"[0-9a-f]{16}", (ref or "").lower()):
        return None
    t = datetime.fromtimestamp(int(ref[:11], 16) / 1000, EAT)
    return t if 2015 <= t.year <= 2060 else None


def ref_agrees(ref, day, time):
    """True / False when the reference can be compared with the printed date and time, otherwise None."""
    t = ref_time(ref)
    if not t or not day or not time:
        return None
    printed = datetime.strptime(f"{day} {time}", "%Y-%m-%d %H:%M").replace(tzinfo=EAT)
    return abs((t - printed).total_seconds()) <= 180


def when(text):
    """'05/03/2026, 02:15 Pm' -> ('2026-03-05', '14:15')"""
    m = re.search(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d\d)\b", text)
    day = clock = None
    if m:
        try:
            day = datetime(int(m[3]), int(m[2]), int(m[1])).strftime("%Y-%m-%d")
        except ValueError:
            pass
        text = text[m.end():]
    m = re.search(r"\b(\d{1,2})[:.](\d{2})(?::\d{2})?\s*([AP])\.?\s*M\b|\b(\d{1,2}):(\d{2})\b", text, re.I)
    if m:
        h, mi = int(m[1] or m[4]), int(m[2] or m[5])
        if m[3]:
            h = h % 12 + (12 if m[3].upper() == "P" else 0)
        if h < 24 and mi < 60:
            clock = f"{h:02d}:{mi:02d}"
    return day, clock


# ---------------------------------------------------------------- layout
def rows_of(words):
    if words and "line" in words[0]:             # Tesseract's own lines survive a slight tilt
        by = {}
        for w in words:
            by.setdefault(w["line"], []).append(w)
        rows = [dict(y=sum(v["y"] for v in ws) / len(ws), w=ws) for ws in by.values()]
        for x in rows:
            x["w"].sort(key=lambda v: v["x"])
            x["t"] = " ".join(v["t"] for v in x["w"])
        return sorted(rows, key=lambda x: x["y"])
    rows = []
    for w in sorted(words, key=lambda w: w["y"]):
        if rows and abs(rows[-1]["y"] - w["y"]) < max(6, 0.5 * w["h"]):
            r = rows[-1]
            r["w"].append(w)
            r["y"] = sum(v["y"] for v in r["w"]) / len(r["w"])
        else:
            rows.append(dict(y=w["y"], w=[w]))
    for r in rows:
        r["w"].sort(key=lambda v: v["x"])
        r["t"] = " ".join(v["t"] for v in r["w"])
    return rows


def flatten(img, colour=False):
    """Grey picture with even light: paper becomes white and the darkest ink black, also on faded or shaded pictures.
    With colour=True gold and green words come out nearly as dark as black ones."""
    import cv2
    import numpy as np
    g = np.asarray(img.convert("RGB")).min(axis=2) if colour else np.asarray(img.convert("L"))
    k = min(1.0, 700 / max(g.shape))
    small = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
    n = max(9, int(min(small.shape) / 14) | 1)
    paper = cv2.medianBlur(cv2.dilate(small, np.ones((n, n), np.uint8)), 2 * n + 1 if 2 * n + 1 < 255 else 255)
    paper = cv2.resize(paper, (g.shape[1], g.shape[0]), interpolation=cv2.INTER_LINEAR)
    f = cv2.divide(g, paper, scale=255).astype("float32")
    ink = min(170.0, float(np.percentile(f, 0.8)))
    return ((f - ink) / (250 - ink) * 255).clip(0, 255).astype("uint8")


def find_qr(g):
    """(text, corners in the order top-left, top-right, bottom-right, bottom-left of the code itself) or (None, None)"""
    import cv2
    q, corners = cv2.QRCodeDetector(), None
    for side in (1800, 2600, 1200, 3400):
        if side in (1200, 3400) and corners is None:
            break                                 # no trace of a code at the two usual sizes
        k = side / max(g.shape)
        z = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
        try:
            text, p, _ = q.detectAndDecode(z)
        except cv2.error:
            continue
        if text:
            return text.strip(), p.reshape(-1, 2) / k
        if p is not None and corners is None:
            corners = p.reshape(-1, 2) / k
    return None, corners


def quarter_turn(img):
    """Degrees (0, 90, 180, 270) that put a picture with a readable QR code upright, or None without one."""
    import math
    text, p = find_qr(flatten(img))
    if not text:
        return None
    a = math.degrees(math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0]))
    return int(round(a / 90) * 90) % 360


def views(img):
    """[(picture, same picture for coloured words, QR text)]: first the slip cut out and straightened with the help of its
    QR code, then the whole picture."""
    import cv2
    import numpy as np
    both = np.dstack([flatten(img), flatten(img, True)])
    text, p = find_qr(both[:, :, 0])
    out = []
    if text:
        # usual phone-banking slip: the code is centred, 0.158 of the width, 1.687 widths from the top
        W, side, y = 900, 0.158 * 900, 1.687 * 900
        want = np.float32([[W / 2 - side / 2, y - side / 2], [W / 2 + side / 2, y - side / 2], [W / 2 + side / 2, y + side / 2], [W / 2 - side / 2, y + side / 2]])
        m, _ = cv2.estimateAffinePartial2D(np.float32(p), want, method=cv2.LMEDS)
        if m is not None:
            z = cv2.warpAffine(both, m, (W, int(2.09 * W)), flags=cv2.INTER_CUBIC, borderValue=(255, 255))
            z[:, :int(0.115 * W)] = z[:, int(0.885 * W):] = 255          # the edge of the card is not text
            out.append((z[:, :, 0].copy(), z[:, :, 1].copy(), text))
        a = np.degrees(np.arctan2(p[1][1] - p[0][1], p[1][0] - p[0][0]))
        if 0.4 < abs(a) < 20:
            h, w = both.shape[:2]
            both = cv2.warpAffine(both, cv2.getRotationMatrix2D((w / 2, h / 2), a, 1), (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255))
    out.append((both[:, :, 0].copy(), both[:, :, 1].copy(), text))
    if not text:                                                          # no code to go by: level the lines of print instead
        a = tilt(both[:, :, 0])
        if abs(a) >= 0.5:
            h, w = both.shape[:2]
            z = cv2.warpAffine(both, cv2.getRotationMatrix2D((w / 2, h / 2), a, 1), (w, h), flags=cv2.INTER_CUBIC, borderValue=(255, 255))
            out.insert(0, (z[:, :, 0].copy(), z[:, :, 1].copy(), None))
    return out


def tilt(g):
    """Degrees by which the lines of print must be turned to be level."""
    import cv2
    import numpy as np
    k = 700 / g.shape[1]
    bw = (cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_AREA) < 130).astype("uint8")
    h, w = bw.shape

    def score(a):
        rows = cv2.warpAffine(bw, cv2.getRotationMatrix2D((w / 2, h / 2), a, 1), (w, h)).sum(axis=1, dtype=np.float64)
        return ((rows[1:] - rows[:-1]) ** 2).sum()
    return float(max(np.arange(-6, 6.1, 0.5), key=score))


def enhance(g, side, dark, light):
    """Enlarge to `side` pixels wide and stretch dark..light over the full range, which removes a faint background pattern."""
    import cv2
    k = side / g.shape[1]
    z = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA).astype("float32")
    z = ((z - dark) / (light - dark) * 255).clip(0, 255).astype("uint8")
    return cv2.copyMakeBorder(z, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255), k


def lines_in(g, read_words, side, dark, light, psm=6, only=""):
    """[(height on the original picture, text)]"""
    z, k = enhance(g, side, dark, light)
    words = [w for w in read_words(z, psm, only) if re.search(r"[A-Za-z0-9]", w["t"])]
    return [((r["y"] - 30) / k, r["t"]) for r in rows_of(words)]


def label_of(text):
    t = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if t in LABELS:
        return LABELS[t]
    if len(t) < 6:
        return None
    score, name = max((SequenceMatcher(None, t, n).ratio(), n) for n in LABELS if len(n) >= 6)
    return LABELS[name] if score >= 0.8 else None


def find_labels(g, read_words, at_once=False):
    """{field: height} of the grey labels in the left column of an evenly lit picture. at_once: try all settings side by side,
    for pictures without a QR code, most of which are no slips."""
    import numpy as np
    h, w = g.shape
    left = g[:, :int(SPLIT * w)]
    found, seen = {}, {}
    # last setting: as dark as the labels themselves are, for faded pictures
    body = left[int(0.3 * h):int(0.72 * h)]
    own = float(np.percentile(body, 1))
    hows = ((730, 97, 225), (970, 109, 237), (900, own, 244), (1200, own, min(250, own + 60)))
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(lambda how: lines_in(left, read_words, *how), hows)) if at_once else (lines_in(left, read_words, *how) for how in hows)
    for lines in results:
        for y, t in lines:
            if k := label_of(t):
                seen.setdefault(k, []).append(y)
        found = settle(seen)
        if len(found) >= len(ORDER):
            break
    # a word of the logo can look like a label: drop what stands far away from all others
    return {k: y for k, y in found.items() if any(abs(y - v) < 0.33 * w for q, v in found.items() if q != k)}


def settle(seen):
    """'Aina ya muamala' (first line) and 'Hali ya muamala' (last line) differ by two letters, so their place decides."""
    other = [y for k, ys in seen.items() if k not in ("txn_type", "txn_status") for y in ys]
    out = {k: list(ys) for k, ys in seen.items()}
    if len(other) >= 2:
        both = out.pop("txn_type", []) + out.pop("txn_status", [])
        out["txn_type"] = [y for y in both if y < min(other)]
        out["txn_status"] = [y for y in both if y > max(other)]
    return {k: ys[0] for k, ys in out.items() if ys}


def fill_in(labels, lines, w):
    """Heights of labels too faint to read, taken from values that stand between two known labels. The order on the slip is fixed."""
    have = sorted(labels, key=labels.get)
    if [k for k in ORDER if k in labels] != have or len(have) == len(ORDER):
        return labels
    blocks = []
    for y, t in lines:                       # a value of two lines is one block
        if re.search(r"\d,\d{3}\b|\.00\b", t):
            continue
        if blocks and y - blocks[-1][-1] < 0.052 * w:
            blocks[-1].append(y)
        else:
            blocks.append([y])
    free = [m for m in ((b[0] + b[-1]) / 2 for b in blocks) if min(abs(m - v) for v in labels.values()) > 0.032 * w]
    out = dict(labels)
    for a, b in zip(have, have[1:]):
        gone = ORDER[ORDER.index(a) + 1:ORDER.index(b)]
        between = [y for y in free if labels[a] < y < labels[b]]
        if gone and len(gone) == len(between):
            out.update(zip(gone, between))
    y = labels[have[0]]
    for k in reversed(ORDER[:ORDER.index(have[0])]):
        above = [v for v in free if y - 0.125 * w < v < y]
        if not above:
            break
        y = out[k] = max(above)
    if "txn_status" not in out and "when" in out:
        out["txn_status"] = out["when"] + 0.094 * w
    return out


def locate(img, read_words):
    """(picture, picture for coloured words, labels, QR text) of the view on which the labels can be read, or None when this
    is not a slip."""
    best = None
    for g, m, qr in views(img):
        found = find_labels(g, read_words, not qr)
        if len(found) >= 4 and (best is None or len(found) > len(best[2])):
            best = (g, m, found, qr)
        if len(found) >= 5 or (not found and not qr):       # nothing like a slip: do not spend more time on it
            break
    return best


def value_column(g, labels):
    """The value column alone. Its left edge may lean, so the gap between label and value is measured on every row."""
    import numpy as np
    h, w = g.shape
    ys, xs = [], []
    for y in labels.values():
        strip = g[max(0, int(y - 0.011 * h)):int(y + 0.011 * h), int(0.38 * w):int(0.62 * w)]
        inked = (strip < 120).sum(axis=0) > 0        # black value text; the grey labels are lighter than this
        hit = np.flatnonzero(inked)
        if len(hit):
            ys.append(y)
            xs.append(int(0.38 * w) + hit[0])
    edge = np.full(h, int(SPLIT * w))
    if len(xs) >= 4:
        ys, xs = np.array(ys, float), np.array(xs, float)
        slopes = [(xs[j] - xs[i]) / (ys[j] - ys[i]) for i in range(len(xs)) for j in range(i) if abs(ys[j] - ys[i]) > 0.03 * h]
        b = float(np.median(slopes))
        a = float(np.median(xs - b * ys))
        if abs(b) < 0.08 and abs(a + b * float(ys.mean()) - 0.5 * w) < 0.06 * w:
            edge = (a + b * np.arange(h) - 0.012 * w).astype(int)
    out = g.copy()
    out[np.arange(w)[None, :] < edge[:, None]] = 255
    return out[:, max(0, int(edge.min())):]


def parse(lines, labels, w):
    """One reading of the value column -> raw fields. Each line belongs to the label nearest to it in height."""
    parts = {}
    for y, t in lines:
        k = min(labels, key=lambda k: abs(labels[k] - y))
        if abs(labels[k] - y) <= 0.06 * w:
            parts.setdefault(k, []).append(t)
    return split({k: re.sub(r"\s+", " ", " ".join(v)).strip(" |_-.,;:") for k, v in parts.items()})


def capital_i(text):
    """In a typeface where I and l look the same, 'lringa' among capitalised words is 'Iringa'."""
    words = text.split()
    if all(w[0].isupper() or not w[0].isalpha() or re.match(r"l[a-z]", w) for w in words):
        words = [("I" + w[1:]) if re.match(r"l[a-z]", w) else w for w in words]
    return " ".join(words)


def split(text):
    text = {k: v if k in ("receipt_no", "when") else capital_i(v) for k, v in text.items() if v}
    out = {k: text[k] for k in ("txn_type", "txn_status", "payer", "description") if text.get(k)}
    if text.get("vendor"):
        m = re.search(r"[+\d][\d ]{6,}$", text["vendor"])
        if m:
            number = m[0].replace(" ", "")
            if account_ok(number):
                out["account"] = number
            out["vendor"] = text["vendor"][:m.start()].strip()
        else:
            words = text["vendor"].split()
            if len(words) > 1 and len(words[-1]) >= 7 and sum(c.isdigit() for c in words[-1]) >= 5:
                words.pop()                       # a misread number is not part of the name
            out["vendor"] = " ".join(words)
    if text.get("receipt_no"):
        out["receipt_no"] = text["receipt_no"].replace(" ", "")
    if text.get("when"):
        out["date"], out["txn_time"] = when(text["when"])
    return {k: v for k, v in out.items() if v}


# ---------------------------------------------------------------- reading
def text_vote(vals):
    """(value, confidence, suggestion) for wording. Spacing and capitals are ignored when readings are compared."""
    if not vals:
        return None, None, None
    n = Counter(re.sub(r"\W", "", v).casefold() for v in vals)
    key, count = n.most_common(1)[0]
    same = [v for v in vals if re.sub(r"\W", "", v).casefold() == key]
    best = Counter(same).most_common(1)[0][0]
    if count >= 2 and count > len(vals) / 2:
        return best, "high" if count == len(vals) else "medium", None
    close = sum(SequenceMatcher(None, best.casefold(), v.casefold()).ratio() > 0.9 for v in vals)
    if close >= 3:
        return best, "medium", None
    return None, None, list(dict.fromkeys(vals))[:3]


def known_status(text):
    """The bank's exact wording when the reading differs from it by a few letters only, otherwise the reading itself.
    Swahili negatives start with Ha-, so a reading with h or a at its start is left as it is: 'Haikamilika' must never
    become 'Imekamilika'."""
    flat = lambda t: re.sub(r"\W", "", t).casefold()
    t = flat(text)
    if re.search(r"[ha]", t[:3]):
        return text
    for s in STATUSES:
        f, n = flat(s), len(s.split()[0])
        if SequenceMatcher(None, t, f).ratio() >= 0.8 and SequenceMatcher(None, t[:n], f[:n]).ratio() >= 0.8:
            return s
    return text


def hex_ref(v):
    """'01234S67809abcdO' -> '01234567809abcd0'. In a number of 16 hexadecimal figures an S can only be a 5, and so on.
    None when the text is no such number."""
    v = (v or "").translate(str.maketrans({"¢": "c", "O": "0", "o": "0", "S": "5", "s": "5", "l": "1", "I": "1", "i": "1", "|": "1"}))
    return v if re.fullmatch(r"[0-9a-f]{16}", v) else None


def account_ok(v):
    """A mobile number has exactly 10 figures; account numbers differ in length."""
    return bool(re.fullmatch(r"\d{8,20}", v)) and (not re.match(r"0[67]", v) or len(v) == 10)


def figures_vote(column, alone):
    """(value, confidence, suggestions) for a number. `column` are readings of the whole column, `alone` of its line only."""
    v = Counter(column + alone).most_common()
    if not v:
        return None, None, None
    if len(v) == 1 and v[0][1] >= 2:
        return v[0][0], "high" if v[0][1] >= 3 else "medium", None
    return None, None, [x for x, _ in v]


def read(g, m, labels, qr, read_words):
    """Reads the value column four times, and the amount, the reference and the coloured status line on their own.
    Returns fields, confidence, suggestions, flags, text."""
    import numpy as np
    h, w = g.shape
    right = value_column(g, labels)
    with ThreadPoolExecutor(SIDE_BY_SIDE) as pool, ThreadPoolExecutor(4) as parts:       # parts: whole jobs, each waiting for its own readings
        def many(part, *hows):
            return list(pool.map(lambda how: lines_in(part, read_words, *how), hows))

        def line(part, y, half, *hows):
            top = max(0, int(y - half * w))
            return [[(v + top, t) for v, t in x] for x in many(part[top:int(y + half * w)], *hows)]
        first, last = min(labels.values()), max(labels.values())
        begin = max(0, int(first - 0.85 * w))
        heading = parts.submit(many, g[begin:max(40, int(first - 0.025 * w))], (1100, 20, 190), (1500, 20, 190))
        top, end = max(0, int(first - 0.13 * w)), int(last + 0.13 * w)       # room for a label that was not found
        readings = [[(y + top, t) for y, t in x] for x in many(right[top:end], (770, 20, 190), (1030, 20, 190), (640, 0, 225), (900, 60, 205, 4))]
        labels = fill_in(labels, readings[1], w)
        passes = [parse(x, labels, w) for x in readings]

        def read_amount():
            """The large amount: its line is found first, then read alone so the logo cannot disturb it."""
            spots = [y + begin for x in heading.result() for y, t in x if re.search(r"[TI]ZS|\d,\d{3}", t, re.I)]
            out = []
            if spots:
                for x in line(g, sorted(spots)[len(spots) // 2], 0.073, (1100, 20, 190), (1500, 20, 190), (900, 0, 225), (1300, 60, 205)):
                    if hit := AMOUNT.search(" ".join(t for _, t in x)):
                        whole, _, dec = hit[1].partition(".")
                        out.append(int(whole.replace(",", "")) * 100 + int(dec or 0))
            return out

        def read_status():
            """Printed in gold or green: taken from the picture on which colours are dark, as dark as the words themselves are."""
            if "txn_status" not in labels:
                return []
            y = labels["txn_status"]
            part = m[:, int(SPLIT * w):]
            strip = part[max(0, int(y - 0.045 * w)):int(y + 0.045 * w)]
            own = float(np.percentile(strip, 1.5)) if strip.size else 0
            out = [" ".join(t for v, t in x if abs(v - y) <= 0.046 * w).strip(" |_-.,;:")
                   for x in line(part, y, 0.063, (770, own, own + 120), (1030, own, 235), (900, own, own + 90), (1200, own, own + 150))]
            return [known_status(t) for t in out if t]

        def on_its_own(label, only, *hows):
            """The line with the figures of a label, read alone and limited to the characters it can hold."""
            ys = [y for x in readings for y, t in x if len(re.sub(r"\W", "", t)) >= 9 and sum(c.isdigit() for c in t) >= 5 and abs(y - labels.get(label, -h)) < 0.05 * w]
            if not ys:
                return []
            return ["".join(t for _, t in x).replace(" ", "") for x in line(right, sorted(ys)[len(ys) // 2], 0.022, *[(*how, 7, only) for how in hows])]
        if qr and not re.fullmatch(r"[A-Za-z0-9-]{8,32}", qr):
            qr = None                             # a web address etc. is not a reference
        column = [p["receipt_no"] for p in passes if p.get("receipt_no")]
        hexadecimal = [v for v in map(hex_ref, column) if v]
        figures, words = parts.submit(read_amount), parts.submit(read_status)
        number = parts.submit(on_its_own, "vendor", "0123456789", (1200, 20, 190), (700, 40, 205))
        alone = []
        if not qr and len(hexadecimal) >= 2:
            alone = [v for v in on_its_own("receipt_no", "0123456789abcdef", (700, 40, 205), (900, 20, 190), (1200, 20, 190), (1500, 0, 225)) if hex_ref(v)]
        figures, words, number = figures.result(), words.result(), [v for v in number.result() if account_ok(v)]
    fields, conf, sugg, flags = dict(kind="transfer", currency="TZS", subtotal=None, vat=None), {}, {}, []
    given = dict(amount=figures, txn_status=words)
    got = lambda k: given[k] if k in given else [p[k] for p in passes if p.get(k)]
    clocks = Counter((p["date"], p["txn_time"]) for p in passes if p.get("date") and p.get("txn_time"))

    printed = [ref_key(v) for v in got("receipt_no")]
    if qr:
        ref = qr.lower() if re.fullmatch(r"[0-9A-Fa-f]{16}", qr) else qr
        fields["receipt_no"], conf["receipt_no"] = ref, "high"
        if printed and max(SequenceMatcher(None, ref_key(qr), v).ratio() for v in printed) < 0.6:
            flags.append("qr_mismatch")       # the code and the printed number are not the same payment
            fields["receipt_no"] = None
            sugg["receipt_no"] = [ref, *dict.fromkeys(v.lower() for v in printed)]
            conf.pop("receipt_no")
    else:
        votes = got("receipt_no")
        if hexadecimal:                           # its first figures are the time of the payment, so the printed time weeds out misreadings
            day = clocks.most_common(1)[0][0] if clocks else (None, None)
            votes = [v for v in hexadecimal + alone if ref_agrees(v, *day) is not False]
        v = Counter(votes).most_common()
        fields["receipt_no"] = None
        if v and v[0][1] >= 3 and v[0][1] >= 0.75 * len(votes):
            fields["receipt_no"], conf["receipt_no"] = v[0][0], "medium"      # look-alike characters can fool every reading
        elif got("receipt_no"):
            sugg["receipt_no"] = [x for x, _ in v][:3] or list(dict.fromkeys(got("receipt_no")))[:3]

    for k in ("amount", "date", "txn_time", "account"):       # figures: two readings agree and none says otherwise
        fields[k], c, s = figures_vote(got(k), number if k == "account" else [])
        if c:
            conf[k] = c
        elif s:
            sugg[k] = s
    if qr and ref_time(fields["receipt_no"]):    # the exact reference carries the time of the payment, which settles a disputed reading
        for d, c in clocks:
            if ref_agrees(fields["receipt_no"], d, c):
                fields.update(date=d, txn_time=c)
                conf.update(date="high", txn_time="high")
                sugg.pop("date", None), sugg.pop("txn_time", None)
                break
    for k in ("vendor", "payer", "description", "txn_type", "txn_status"):
        fields[k], c, s = text_vote(got(k))
        if c:
            conf[k] = c
        elif s:
            sugg[k] = s
    text = "\n".join([f"{k}: {fields[k]}" for k in ("txn_type", "payer", "vendor", "account", "description", "receipt_no", "date", "txn_time", "txn_status") if fields.get(k)]
                     + ["", *(t for _, t in sorted(readings[0]))])
    return fields, conf, sugg, flags, text


def checks(r):
    """(hard, soft) problems that only transfer slips can have."""
    hard, soft = [], []
    st = state(r["txn_status"])
    if st == "failed":
        hard.append("txn_failed")
    elif not (r["txn_status"] or "").strip():
        soft.append("missing_status")
    elif st != "done":
        soft.append("not_completed")
    if not (r["description"] or "").strip():
        soft.append("missing_purpose")
    if not (r["receipt_no"] or "").strip():
        soft.append("missing_ref")
    elif ref_agrees(r["receipt_no"], r["date"], r["txn_time"]) is False:
        soft.append("ref_time_mismatch")
    return hard, soft
