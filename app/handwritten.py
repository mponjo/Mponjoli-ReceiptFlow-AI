"""Receipt forms filled in by hand (Kiswahili and English receipt books).

Reading handwriting is not reliable enough to be trusted with money. So this module fills in only what is printed on the form.
What the hand wrote is offered as a suggestion, and every field that matters is marked for a person. The one exception: a total
that the paper's own arithmetic proves (at least two lines that add up to it exactly) is filled in, still marked uncertain.
"""
import re

import numpy as np

from . import mobile, printed

rx = lambda p: re.compile(p, re.I)
# words printed on receipt books; each group counts once
FORM = [(w, rx(p)) for w, p in (
    (2.0, r"\bNIMEPOKEA\b|\bTUMEPOKEA\b|\bIMEPOKELEWA\b|\bRECEIVED (?:WITH THANKS )?FROM\b"), (2.0, r"\bKIASI CHA SH\w*|\bTHE SUM OF\b|\bSHILINGI\b|\bKWA MANENO\b|\bAMOUNT IN WORDS\b"), (1.5, r"\bSTAKABADHI\b|\bHATI YA MALIPO\b|\bRISITI\b|\bCASH (?:BILL|SALE|MEMO)\b|\bDELIVERY NOTE\b"),
    (1.5, r"\bKWA AJILI YA\b|\bBEING PAYMENT\b|\bIN RESPECT OF\b|\bMALIPO YA\b"), (1.0, r"\bSAHIHI\b|\bSIGNATURE\b|\bSIGNED\b|\bSIGN\b"), (1.0, r"\bIDADI\b|\bQTY\b|\bBEI\b|\bRATE\b|\bPARTICULARS\b|\bMAELEZO\b"), (0.7, r"\bJUMLA\b|\bTOTAL\b"), (1.0, r"\bTASLIMU\b|\bHUNDI\b|\bCHEQUE NO\b"), (1.0, r"\bBIDHAA ZIKIUZWA\b|\bGOODS ONCE SOLD\b|\bM/S\b|\bNDUGU\b"))]
NOT_A_FORM = rx(r"\bTHANK YOU FOR ORDERING\b|\bSUB ?TOTAL\b\W*[A-Z]{3} \d+\.\d\d|\bCASHIER\b|\bTILL\b|\bAPPROVAL\b|\bAUTH ?CODE\b|\bVISA\b|\bMASTERCARD\b|\bCHANGE DUE\b|\bTRA\b.*\bZ ?N(?:O|UMBER)\b|\bEFD\b")
LINES = re.compile(r"[.·…_]{4,}")
TOTAL = rx(r"\b(?:JUMLA(?: KUU)?|TOTAL|GRAND TOTAL|KIASI)\b")
NUMBER = re.compile(r"(?<![\w.,/-])(\d{1,3}(?:[,. ]\d{3})+|\d{1,9})(?:[./](\d\d)|/=|/-|=|-)?(?![\w,/]|\.\d)")


NUMBERED = re.compile(r"(?<![A-Za-z])(?:RISITI |RECEIPT |BILL )?N(?:A|O|0|AMBA)\s*[.:]*\s*(\d{2,7})(?![\d/.-])", re.I)
SHILLINGS = re.compile(r"\b(?:TSHS?|TZS|SHS?)\W{0,4}(\d{1,3}(?:[,. ]\d{3})+|\d{3,9})(?:[./](\d\d)|/=|/-|=|-)?(?!\d)", re.I)
WHY = rx(r"\bKWA AJILI YA\b[ .:]*([^\n]{3,60})")
GIVER = rx(r"\b(?:NIMEPOKEA|TUMEPOKEA)(?: KUTOKA)?(?: KWA)?\b[ .:]*([^\n]{3,50})")


def looks_filled_by_hand(rows):
    """0..: how much this page is a form with handwriting on it. Print is read with certainty and stands on straight lines of even height; a hand is not."""
    text = "\n".join(r.text for r in rows)
    form = sum(w for w, p in FORM if p.search(text))
    if form < 2.5 or NOT_A_FORM.search(text):
        return 0.0
    cells = [c for r in rows for c in r.cells if len(c["t"]) >= 2]
    if len(cells) < 6:
        return 0.0
    unsure = float(np.mean([c["c"] < 0.93 for c in cells]))
    hs = np.array([c["h"] for c in cells])
    uneven = float(np.std(hs) / np.median(hs))
    return form / 2.5 + 3.0 * unsure + 1.2 * min(1.0, uneven) + (0.8 if len(LINES.findall(text)) >= 2 else 0)


def whole(m):
    return int(re.sub(r"\D", "", m[1])) * 100 + int(m[2] or 0)


def extract(rows, shape):
    """dict(fields, ...) or None when this is no form filled in by hand."""
    if looks_filled_by_hand(rows) < 2.2:
        return None
    rows = printed.prepare(rows)
    text = "\n".join(r.text for r in rows)
    d = printed.extract(rows, shape)
    f = dict.fromkeys(("vendor", "receipt_no", "date", "amount", "subtotal", "vat", "description"))
    conf, sugg, flags = {}, {}, ["handwriting"]
    currency, _ = printed.find_currency(text)
    f["currency"] = currency or ("TZS" if printed.re.search(r"\b(?:NIMEPOKEA|JUMLA|SHILINGI|STAKABADHI|RISITI)\b", text, re.I) else None)
    # the name at the top of the form is print, not handwriting
    top = [c for r in rows[:4] for c in r.cells]
    if d["fields"]["vendor"] and any(c["c"] >= 0.93 and printed.clean_name(c["t"])[:12] == d["fields"]["vendor"][:12] for c in top):
        f["vendor"], conf["vendor"] = d["fields"]["vendor"], "medium"
    elif d["fields"]["vendor"]:
        sugg["vendor"] = [d["fields"]["vendor"]]
    for k in ("date", "receipt_no"):
        if d["fields"][k]:
            sugg[k] = [d["fields"][k]] + [x for x in d["candidates"].get(k, []) if x != d["fields"][k]][:2]
    clean = [re.sub(r"[.·…_]{2,}|(?<!\d)[.·](?=\s?\d{1,2}[/-])", " ", r.text) for r in rows]                       # the dotted line under the writing
    for r in rows:                                                             # written over a dotted line: 'Tarehe: .21/6./.2026'
        if m := re.search(r"\b(?:TAREHE|DATE)\W*(\d[\d./\s·…_]{5,24}\d)", r.text, re.I):
            written = re.sub(r"/+", "/", re.sub(r"[.\s·…_]", "", m[1]))
            if re.fullmatch(r"\d{1,2}/\d{1,2}/(?:20)?\d\d", written) and (day := mobile.day_of("Tarehe: " + written)):
                sugg["date"] = [day[2]]
    if not sugg.get("date") and (day := mobile.day_of("\n".join(clean))):
        sugg["date"] = [day[2]]
    if not sugg.get("receipt_no"):
        got = [m[1] for t in clean[:8] for m in NUMBERED.finditer(t)]
        if got:
            sugg["receipt_no"] = list(dict.fromkeys(got))[:3]
    if m := WHY.search("\n".join(clean)):
        sugg["description"] = [m[1].strip(" .,")]
    if m := GIVER.search("\n".join(clean)):
        sugg["payer"] = [re.sub(r"[.\s]+", " ", m[1]).strip()]
    # amounts: the last figure of each line, and the figure beside the word for the total
    lines, total = [], []
    for r in rows:
        ms = [m for m in NUMBER.finditer(re.sub(r"(?<=,\d{3})[1Il|]\s?=", "/=", r.text))]                          # '18,0001=' is 18,000/=
        ms = [m for m in ms if whole(m) > 0]
        if not ms:
            continue
        (total if TOTAL.search(r.text) else lines).append(whole(ms[-1]))
    proved = [t for t in dict.fromkeys(total) for i in range(len(lines)) for j in range(i + 2, len(lines) + 1) if sum(lines[i:j]) == t]
    if proved and len(set(proved)) == 1:
        f["amount"], conf["amount"] = proved[0], "low"
        flags.append("sum_proved")
    elif said := [whole(m) for t in clean for m in SHILLINGS.finditer(t) if whole(m) > 0]:
        sugg["amount"] = list(dict.fromkeys(said + total))[:3]
    elif total:
        sugg["amount"] = list(dict.fromkeys(total))[:3]
    elif d["fields"]["amount"]:
        sugg["amount"] = [d["fields"]["amount"]]
    return dict(fields=f, category="handwritten", confidence=conf, flags=flags, suggestions={k: v for k, v in sugg.items() if v}, text=text, extra={}, items=[])
