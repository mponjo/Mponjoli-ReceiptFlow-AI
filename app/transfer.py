"""Bank and mobile-money transfer slips (label on the left, value on the right, one large amount at the top).

The rule of the shop-receipt reader applies here too: a value is filled in only when independent readings agree.
A payment reference must also have a sensible shape. Everything else stays blank and is offered as a suggestion.
"""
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


def enhance(g, side, dark, light):
    """Enlarge to `side` pixels wide and stretch dark..light over the full range, which removes a faint background pattern."""
    import cv2
    k = side / g.shape[1]
    z = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA).astype("float32")
    z = ((z - dark) / (light - dark) * 255).clip(0, 255).astype("uint8")
    return cv2.copyMakeBorder(z, 30, 30, 30, 30, cv2.BORDER_CONSTANT, value=255), k


def lines_in(g, read_words, side, dark, light, psm=6):
    """[(height on the original picture, text)]"""
    z, k = enhance(g, side, dark, light)
    words = [w for w in read_words(z, psm) if re.search(r"[A-Za-z0-9]", w["t"])]
    return [((r["y"] - 30) / k, r["t"]) for r in rows_of(words)]


def label_of(text):
    t = re.sub(r"[^a-z ]", "", text.lower()).strip()
    if t in LABELS:
        return LABELS[t]
    if len(t) < 6:
        return None
    score, name = max((SequenceMatcher(None, t, n).ratio(), n) for n in LABELS if len(n) >= 6)
    return LABELS[name] if score >= 0.8 else None


def find_labels(img, read_words):
    """{field: height} of the grey labels in the left column. Empty when the picture is not a slip."""
    import numpy as np
    g = np.asarray(img.convert("L"))
    left = g[:, :int(SPLIT * g.shape[1])]
    found = {}
    for dark, light, side in ((120, 225, 730), (130, 235, 970)):
        for y, t in lines_in(left, read_words, side, dark, light):
            k = label_of(t)
            if k and k not in found:
                found[k] = y
        if len(found) < 2:
            return {}
    return found if len(found) >= 4 else {}


def parse(lines, labels, height):
    """One reading of the value column -> raw fields. Each line belongs to the label nearest to it in height."""
    parts = {}
    for y, t in lines:
        k = min(labels, key=lambda k: abs(labels[k] - y))
        if abs(labels[k] - y) <= 0.035 * height:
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
            if not re.match(r"0[67]", number) or len(number) == 10:       # a mobile number has exactly 10 digits
                out["account"] = number
            out["vendor"] = text["vendor"][:m.start()].strip()
        else:
            out["vendor"] = text["vendor"]
    if text.get("receipt_no"):
        out["receipt_no"] = text["receipt_no"].replace(" ", "")
    if text.get("when"):
        out["date"], out["txn_time"] = when(text["when"])
    return {k: v for k, v in out.items() if v}


# ---------------------------------------------------------------- reading
def read_qr(img):
    """The reference inside the slip's QR code. QR codes carry their own error correction, so this is exact or nothing."""
    import cv2
    import numpy as np
    g = np.asarray(img.convert("L"))
    q = cv2.QRCodeDetector()
    for side in (1800, 2600, 1200, 3400):
        k = side / max(g.shape)
        z = cv2.resize(g, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC if k > 1 else cv2.INTER_AREA)
        for part, pad in ((z, 0), (z[z.shape[0] // 2:], 40)):
            if pad:
                part = cv2.copyMakeBorder(part, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=255)
            try:
                text = q.detectAndDecode(part)[0].strip()
            except cv2.error:
                continue
            if text:
                return text if re.fullmatch(r"[A-Za-z0-9-]{8,32}", text) else None   # a web address etc. is not a reference
    return None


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


def read(img, labels, read_words):
    """Reads the value column four times, and the amount and the coloured status line on their own.
    Returns fields, confidence, suggestions, flags, text."""
    import numpy as np
    g = np.asarray(img.convert("L"))
    h, w = g.shape
    right, first = g[:, int(SPLIT * w):], min(labels.values())
    with ThreadPoolExecutor(4) as pool:
        def many(part, *hows):
            return list(pool.map(lambda how: lines_in(part, read_words, *how), hows))
        readings = many(right, (770, 60, 205), (1030, 60, 205), (640, 40, 225), (900, 90, 215, 4))
        passes = [parse(x, labels, h) for x in readings]
        # the large amount: find its line first, then read that line alone so the logo cannot disturb it
        head = g[:max(40, int(first - 0.012 * h))]
        spots = [y for x in many(head, (1100, 60, 205), (1500, 60, 205)) for y, t in x if re.search(r"[TI]ZS|\d,\d{3}", t, re.I)]
        figures = []
        if spots:
            y = sorted(spots)[len(spots) // 2]
            strip = g[max(0, int(y - 0.035 * h)):int(y + 0.035 * h)]
            for x in many(strip, (1100, 60, 205), (1500, 60, 205), (900, 40, 225), (1300, 90, 215)):
                if m := AMOUNT.search(" ".join(t for _, t in x)):
                    whole, _, dec = m[1].partition(".")
                    figures.append(int(whole.replace(",", "")) * 100 + int(dec or 0))
        # the status is printed in gold or green, which needs a lighter setting than black text
        words = []
        if "txn_status" in labels:
            y = labels["txn_status"]
            top = max(0, int(y - 0.03 * h))
            for x in many(right[top:int(y + 0.03 * h)], (770, 110, 225), (1030, 120, 235), (900, 100, 230)):
                if t := " ".join(t for v, t in x if abs(v + top - y) <= 0.022 * h).strip(" |_-.,;:"):
                    words.append(t)
    fields, conf, sugg, flags = dict(kind="transfer", currency="TZS", subtotal=None, vat=None), {}, {}, []
    given = dict(amount=figures, txn_status=words)
    got = lambda k: given[k] if k in given else [p[k] for p in passes if p.get(k)]

    qr = read_qr(img)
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
        v = Counter(got("receipt_no")).most_common()
        sure = v and v[0][1] >= 2 and v[0][1] > sum(c for _, c in v) / 2
        fields["receipt_no"] = v[0][0] if sure else None
        if sure:
            conf["receipt_no"] = "medium"     # look-alike characters can fool every reading
        elif v:
            sugg["receipt_no"] = [x for x, _ in v]

    for k in ("amount", "date", "txn_time", "account"):       # figures: two readings agree and none says otherwise
        v = Counter(got(k)).most_common()
        fields[k] = None
        if len(v) == 1 and v[0][1] >= 2:
            fields[k], conf[k] = v[0][0], "high" if v[0][1] >= 3 else "medium"
        elif v:
            sugg[k] = [x for x, _ in v]
    t = ref_time(fields["receipt_no"])
    if t and qr:        # the exact reference carries the time of the payment, which settles a disputed reading
        for p in passes:
            if p.get("date") and p.get("txn_time") and ref_agrees(fields["receipt_no"], p["date"], p["txn_time"]):
                for k in ("date", "txn_time"):
                    fields[k], conf[k] = p[k], "high"
                    sugg.pop(k, None)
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
