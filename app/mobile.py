"""Swahili payment messages and slips of any provider (M-Pesa, Mixx by Yas / Tigo Pesa, Airtel Money, HaloPesa, bank apps).

app/transfer.py knows one bank's slip by heart. This module reads the others by the meaning of their words. The page is turned into one
stream of text in which a label always comes before its value: a sentence of an SMS, a label with the value at its right, or a
label with the value underneath. Every sum of money gets a role from the words next to it: amount, fee, total or balance.
A sum without a clear role is never filled in. A phone number is never accepted as a transaction number.
"""
import re
from datetime import date, datetime, timedelta

rx = lambda p: re.compile(p, re.I)
PROVIDERS = [(n, rx(p)) for n, p in (
    ("M-Pesa (Vodacom)", r"\bM-? ?PESA\b|\bVODACOM\b"), ("Mixx by Yas (Tigo Pesa)", r"\bMIXX\b|\bTIGO ?-?PESA\b|\bYAS\b"), ("Airtel Money", r"\bAIRTEL\b"),
    ("HaloPesa", r"\bHALO ?-?PESA\b|\bHALOTEL\b"), ("T-Pesa", r"\bT-? ?PESA\b|\bTTCL\b"), ("EzyPesa", r"\bEZY ?PESA\b|\bZANTEL\b"), ("AzamPesa", r"\bAZAM ?PESA\b"),
    ("Selcom", r"\bSELCOM\b"), ("CRDB Bank", r"\bCRDB\b|\bSIMBANKING\b"), ("NMB Bank", r"\bNMB\b"), ("NBC", r"\bNBC\b"), ("Azania Bank", r"\bAZANIA\b"), ("TCB", r"\bTCB\b"),
    ("Equity Bank", r"\bEQUITY\b"), ("Exim Bank", r"\bEXIM\b"), ("Stanbic Bank", r"\bSTANBIC\b"), ("Absa", r"\bABSA\b"), ("DTB", r"\bDTB\b"), ("KCB", r"\bKCB\b"), ("Akiba Bank", r"\bAKIBA\b"))]
EVIDENCE = [(w, rx(p)) for w, p in (
    (3, r"\bUMEPOKEA\b"), (3, r"\bUMETUMA\b|\bIMETUMWA\b|\bIMEHAMISHWA\b|\bUMEHAMISHA\b"), (3, r"\bUMELIPA\b|\bUMETOA\b|\bUMEWEKA\b"), (2, r"\bSALIO\b"), (2, r"\bMUAMALA\b"),
    (2, r"\bKUMBUKUMBU\b"), (2, r"\bIMETHIBITISHWA\b"), (1.5, r"\bMPOKEAJI\b|\bMTUMAJI\b"), (1, r"\bKIASI\b"), (1, r"\bADA\b|\bMAKATO\b|\bTOZO\b"), (1, r"\bHAMISHO\b|\bUHAMISHO\b"),
    (2, r"\bM-?PESA\b|\bTIGO ?PESA\b|\bMIXX\b|\bAIRTEL MONEY\b|\bHALO ?PESA\b"), (1, r"\bWAKALA\b|\bLIPA NAMBA\b"))]

MONEY = rx(r"(?:\b(?:TSHS?|TZS|TSH|SHS?|T5H|TSN|TZ5)[ .:]{0,3}|(?<=/)=?)(\d{1,3}(?:[, ]\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)(?![\d,]*\d)(?:/=|/-)?")
BARE = re.compile(r"(?<![\w.,/:+-])(\d{1,3}(?:,\d{3})+(?:\.\d{2})?|\d+\.\d{2})(?:/=|/-)?(?![\w,/:]|\.\d)")
ROLE = [(n, rx(p)) for n, p in (
    ("before", r"\bSALIO\s+(?:LA\s+)?(?:AWALI|KABLA|LA ZAMANI|LILILOPITA)|\bSALIO\b[^.;|]{0,20}\bKABLA\b"),
    ("after", r"\bSALIO\b|\bBALANCE\b|\bBAKI\b"),
    ("levy", r"\bTOZO\b|\bKODI\b|\bVAT\b"),
    ("total", r"\bJUMLA(?: YA MAKATO| ILIYOKATWA| KUU)?\b|\bTOTAL\b"),
    ("fee", r"\bADA\b|\bMAKATO\b|\bGHARAMA\b|\bCHARGES?\b|\bFEE\b|\bKAMISHENI\b"),
    ("limit", r"\bKIKOMO\b|\bMKOPO\b|\bDENI\b|\bSONGESHA\b|\bBONASI\b|\bZAWADI\b|\bFAIDA\b|\bMPAKA\b|\bHADI\b"),
    ("amount", r"\bKIASI\b|\bUMEPOKEA\b|\bUMETUMA\b|\bUMELIPA\b|\bUMETOA\b|\bUMEWEKA\b|\bUMEHAMISHA\b|\bUMENUNUA\b|\bPESA ILIYO\w+|\bAMOUNT\b|\bMALIPO YA\b"))]
FOLLOWS = rx(r"^\W{0,3}(?:ZA?\s+)?(?:IMETUMWA|IMEHAMISHWA|IMELIPWA|IMEPOKELEWA|IMETOLEWA|IMEWEKWA|ZIMETUMWA|KWENDA KWA|KUTOKA KWA)\b")
PHONE = re.compile(r"(?<![\w])(\+?255[ -]?[67]\d{2}[ -]?\d{3}[ -]?\d{3}|0[67]\d{2}[ -]?\d{3}[ -]?\d{3}|(?:\+?255|0)[67]\d{0,3}[*Xx]{2,6}\d{2,4})(?!\w)")
_CODE = r"([A-Z0-9][A-Z0-9./_-]{4,34}[A-Z0-9])(?![\w/])"
TXN = [rx(p + _CODE) for p in (
    r"\b(?:NAMBA|NO|NUMBER|NAMBARI|ID)\W{0,3}(?:YA\s+)?MUAMALA\W{1,5}", r"\bMUAMALA\s*(?:NO|NAMBA|NA|ID|NUMBER|N[O0])?\W{1,5}", r"\b(?:TXN|TRANS(?:ACTION)?|TRX)\s*(?:ID|NO|NUMBER)?\W{1,5}", r"\bTID\W{1,5}", r"\bRISITI\s*(?:NO|NAMBA|NA)?\W{1,5}")]
REF = [rx(p + _CODE) for p in (r"\b(?:NAMBA|NO|NUMBER)\W{0,3}(?:YA\s+)?KUMBUKUMBU\W{1,5}", r"\bKUMBUKUMBU\s*(?:NO|NAMBA|NA|YA MUAMALA|YA MALIPO|N[O0])?\W{1,5}", r"\bREF(?:ERENCE)?\s*(?:NO|NUMBER)?\W{1,5}")]
FIRST = re.compile(r"(?:^|\s)([A-Z0-9]{8,12}?)\W{0,3}(?:IMETHIBITISHWA|CONFIRMED)\b", re.I)
_END = r"(?=\s*(?:[,;|(\n]|\.(?:\s|$)|-\s*\+?[\d*]|\+?\d[\d* ]{4,}|\bTAREHE\b|\bSAA\b|\bKWENYE\b|\bKWA\s+(?:AJILI|NAMBA|AKAUNTI)\b|\bLIMEKAMILIKA\b|\bIMEKAMILIKA\b|\bUMEKAMILIKA\b|\bIMEFANIKIWA\b|\bADA\b|\bSALIO\b|\bKIASI\b|\bKUMBUKUMBU\b|\bMUAMALA\b|\bAKAUNTI\b|\bNAMBA\b|\bTSHS?\b|\bTZS\b|$))"
_NAME = r"((?:[A-Z][\w'&./-]*\s+){0,6}?[A-Z][\w'&/-]*)" + _END
_LEAD = r"(?:\+?[\d*]{7,13}\s*[-–,]?\s*)?"
TO = [rx(p + r"\W{1,4}" + _LEAD + _NAME) for p in (r"\bJINA LA MPOKEAJI", r"\bMPOKEAJI", r"\bJINA LA (?:WAKALA|MFANYABIASHARA|BIASHARA|KAMPUNI)", r"\bKWENDA KWA", r"\b(?:IMETUMWA|IMELIPWA|UMETUMA|UMELIPA|UMEHAMISHA|IMEHAMISHWA|UMETOA)\b(?:[^.;\n]|\.(?=\d)){0,40}?\bKWA(?: WAKALA)?", r"\bKWENDA", r"\bWAKALA")]
FROM = [rx(p + r"\W{1,4}" + _LEAD + _NAME) for p in (r"\bJINA LA MTUMAJI", r"\bMTUMAJI", r"\bKUTOKA KWA", r"\bKUTOKA")]
WHY = [rx(p + r"\W{1,4}([^\n|;]{3,60}?)(?=\s*(?:[\n|;]|\.\s|\.?$|\bTAREHE\b|\bSALIO\b|\bADA\b|\bKUMBUKUMBU\b))") for p in (r"\bMAELEZO", r"\bLENGO(?: LA MUAMALA| LA MALIPO)?", r"\bSABABU", r"\bKWA AJILI YA", r"\bUJUMBE")]
MONTHS = {m: i for i, names in enumerate(("JAN JANUARI JANUARY", "FEB FEBRUARI FEBRUARY", "MAC MACHI MAR MARCH", "APR APRILI APRIL", "MEI MAY", "JUN JUNI JUNE", "JUL JULAI JULY", "AGO AGOSTI AUG AUGUST",
                                         "SEP SEPTEMBA SEPTEMBER SEPT", "OKT OKTOBA OCT OCTOBER", "NOV NOVEMBA NOVEMBER", "DES DESEMBA DEC DECEMBER"), 1) for m in names.split()}
DAY = [re.compile(r"(?<![\d/.-])(\d{1,2})\s?[/.-]\s?(\d{1,2})\s?[/.-]\s?(20\d\d(?=\D|\d\d?:|$)|\d\d(?!\d))"), re.compile(r"(?<![\d/.-])(20\d\d)[/.-](\d{1,2})[/.-](\d\d(?=\d\d:)|\d{1,2}(?!\d))"),
       re.compile(r"(?<!\d)(\d{1,2})[ -]([A-Z]{3,9})[, -]{1,2}(20\d\d|\d\d)(?!\d)", re.I)]
CLOCK = re.compile(r"(?<![\d:.,])(\d{1,2}):(\d{2})(?::\d{2})?\s*([AP])?\.?(?:M\b)?\s*(ASUBUHI|MCHANA|JIONI|USIKU|ALFAJIRI)?", re.I)
STATUS = rx(r"\b((?:MUAMALA|MALIPO|HAMISHO)?\s*(?:WAKO\s+)?(?:HAU|HAI|HAYA|U|I|YA|LI)(?:ME|JA|KU)?(?:KAMILIKA|FANIKIWA|SHINDIKANA|THIBITISHWA|KATALIWA|GHAIRIWA)(?:\s+KWA\s+MAFANIKIO|\s+KIKAMILIFU)?|IMEWASILISHWA(?:\s+KUCHAKATWA)?|INASUBIRI\w*|INACHAKATWA)\b")
KIND = [(n, rx(p)) for n, p in (("Kupokea pesa", r"\bUMEPOKEA\b|\bIMEPOKELEWA\b"), ("Kutoa pesa", r"\bUMETOA\b|\bKUTOA PESA\b"), ("Kuweka pesa", r"\bUMEWEKA\b|\bKUWEKA PESA\b"), ("Malipo", r"\bUMELIPA\b|\bIMELIPWA\b|\bMALIPO\b|\bLIPA NAMBA\b"),
                                ("Kutuma pesa", r"\bUMETUMA\b|\bIMETUMWA\b|\bKUTUMA PESA\b|\bUMEHAMISHA\b|\bIMEHAMISHWA\b|\bU?HAMISHO\b"))]
NOT_NAME = rx(r"^(?:MTEJA|WAKO|YAKO|LAKO|NAMBA|AKAUNTI|BENKI|SIMU|MTANDAO|AJILI|MAFANIKIO|TAREHE|TSHS?|TZS|KIASI|MUAMALA|WAKALA|MSAADA|MAELEZO|HUDUMA)\b")


def cents(t):
    t = re.sub(r"[, ]", "", t)
    return round(float(t) * 100)


def evidence(text):
    return sum(w for w, r in EVIDENCE if r.search(text))


def stream(rows):
    """The page as one text. Lines of a message flow on; lines of a slip with labels stay apart."""
    lines = [" | ".join(c["t"] for c in r.cells) for r in rows]
    lines = [re.sub(r"(?<=\d{4})\.(?=\d{1,2}[/-]\d{1,2}[/-]\d{2}|[A-Z][a-z]{2,})", ". ", x) for x in lines]             # a full stop without a space behind a number
    text = "\n".join(lines)
    talk = len(re.findall(r"\b(?:umepokea|imetumwa|umetuma|umelipa|umetoa|imelipwa|limekamilika|imethibitishwa|umehamisha|lako|wako)\b", text, re.I))
    labels = sum(1 for t in re.split(r"\n| \| ", text) if re.fullmatch(r"(?:jina la \w+|kiasi|ada|makato|tarehe|muda|saa|hali|salio(?: \w+)?|mpokeaji|mtumaji|(?:namba|no)\W*(?:ya )?\w+|aina(?: ya \w+)?|maelezo|jumla(?: \w+)*|kutoka|kwenda|kumbukumbu)\W*", t.strip(), re.I))
    if talk >= 1 and labels < 3:
        text = re.sub(r"\s*\n\s*|\s\|\s", " ", text)
    return text


def money(text):
    """[(role, cents, position)]"""
    out, seen = [], set()
    for r in (MONEY, BARE):
        for m in r.finditer(text):
            if any(a <= m.start(1) < b for a, b in seen):
                continue
            seen.add((m.start(1), m.end(1)))
            before = text[max(0, m.start() - 70):m.start()]
            clause = re.split(r"[;]|\.\s|(?:TSHS?|TZS)[ .]{0,2}[\d,.]+", before, flags=re.I)[-1]
            hits = [(k.end(), n) for n, rr in ROLE for k in rr.finditer(clause)]
            role = max(hits, key=lambda h: (h[0], -[x for x, _ in ROLE].index(h[1])))[1] if hits else None
            if FOLLOWS.match(text[m.end():]) and role in (None, "amount"):
                role = "amount"
            if r is BARE and role is None:
                continue
            out.append((role, cents(m[1]), m.start(1)))
    return out


def day_of(text):
    out = []
    for i, r in enumerate(DAY):
        for m in r.finditer(text):
            try:
                if i == 0:
                    y = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
                    d = date(y, int(m[2]), int(m[1]))
                elif i == 1:
                    d = date(int(m[1]), int(m[2]), int(m[3]))
                else:
                    if m[2].upper() not in MONTHS:
                        continue
                    d = date(int(m[3]) + (2000 if len(m[3]) == 2 else 0), MONTHS[m[2].upper()], int(m[1]))
            except ValueError:
                continue
            if date(2005, 1, 1) <= d <= date.today() + timedelta(days=366):
                near = bool(re.search(r"\b(?:TAREHE|DATE|MNAMO)\W{0,4}$", text[max(0, m.start() - 14):m.start()], re.I))
                out.append((near, -m.start(), d.isoformat(), m.end()))
    return max(out) if out else None


def clock_of(text, start):
    """'10:45 AM' or '15:05' -> 24-hour time. A Swahili clock ('saa 4:45 asubuhi') is not converted: None."""
    ms = sorted(CLOCK.finditer(text), key=lambda m: (0 if 0 <= m.start() - start <= 15 else 1, abs(m.start() - start)))
    for m in ms:
        h, mi = int(m[1]), int(m[2])
        if h > 23 or mi > 59 or m[4]:
            continue
        if m[3]:
            if h > 12:
                continue
            h = h % 12 + (12 if m[3].upper() == "P" else 0)
        return f"{h:02d}:{mi:02d}"
    return None


def code_ok(v):
    """A transaction number has digits, a sensible length, and is neither a phone number, a date nor a sum of money."""
    s = re.sub(r"\W", "", v)
    return len(s) >= 6 and sum(c.isdigit() for c in s) >= 3 and not PHONE.fullmatch(v.strip()) and not re.fullmatch(r"(?:255|0)[67]\d{8}", s) and not re.fullmatch(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}", v)


def first_name(patterns, text):
    for r in patterns:
        for m in r.finditer(text):
            v = re.sub(r"\s+", " ", m[1]).strip(" .,-")
            if len(re.sub(r"[^A-Za-z]", "", v)) >= 3 and not NOT_NAME.match(v):
                return v, m.start()
    return None, None


def extract(rows):
    """dict(fields, confidence, flags, suggestions, text, extra) or None when the page is no payment message."""
    text = stream(rows)
    if evidence(text) < 4.5:
        return None
    conf, sugg, flags, extra = {}, {}, [], {}
    found = {}
    for role, v, _ in money(text):
        found.setdefault(role, [])
        if v not in found[role]:
            found[role].append(v)
    one = lambda k: found[k][0] if len(found.get(k, [])) == 1 else None
    f = dict.fromkeys(("vendor", "receipt_no", "date", "amount", "subtotal", "vat", "description", "payer", "account", "txn_type", "txn_time", "txn_status"))
    f["currency"], f["kind"] = "TZS", "transfer"
    fee, levy, total, before, after = (one(k) for k in ("fee", "levy", "total", "before", "after"))
    if (a := one("amount")) and a > 0:
        f["amount"], conf["amount"] = a, "medium"
        cost = (fee or 0) + (levy or 0)
        if total and total == a + cost and cost or before is not None and after is not None and abs(before - after) in (a, a + cost):
            conf["amount"] = "high"                         # the paper's own arithmetic proves it
    elif (bare := [v for v in found.get(None, []) if v > 0]) and not found.get("amount") and len(bare) == 1:
        f["amount"], conf["amount"] = bare[0], "medium"            # the one large figure on top of a slip
        flags.append("amount_without_label")
    else:
        sugg["amount"] = [v for v in found.get("amount", []) + bare if v][:3] or None
    extra.update(fee=fee, levy=levy, total_deducted=total, balance_before=before, balance_after=after)
    ids = [m[1] for r in TXN for m in r.finditer(text) if code_ok(m[1])]
    refs = [m[1] for r in REF for m in r.finditer(text) if code_ok(m[1])]
    if (m := FIRST.search(text)) and code_ok(m[1]) and re.search(r"[A-Z]", m[1], re.I):
        ids.insert(0, m[1])
    nums = list(dict.fromkeys(ids + refs))
    if nums:
        f["receipt_no"], conf["receipt_no"] = nums[0], "medium"
        if len(nums) > 1:
            extra["reference"] = nums[1]
            sugg["receipt_no"] = nums[1:4]
    if d := day_of(text):
        f["date"], conf["date"] = d[2], "medium"
        f["txn_time"] = clock_of(text, d[3])
    else:
        f["txn_time"] = None
    kind = next((n for n, r in KIND if r.search(text)), None)
    if kind:
        f["txn_type"], conf["txn_type"] = kind, "medium"
    to, at_to = first_name(TO, text)
    sender, at_from = first_name(FROM, text)
    f["vendor"], f["payer"] = to, sender
    for k in ("vendor", "payer"):
        if f[k]:
            conf[k] = "medium"
    if kind == "Kupokea pesa":
        flags.append("money_received")                      # income, not spending: a person must decide
    phones = [(m.start(), re.sub(r"[ -]", "", m[1])) for m in PHONE.finditer(text)]
    if phones:
        at = at_to if at_to is not None else at_from
        f["account"] = min(phones, key=lambda p: abs(p[0] - (at or 0)))[1]
        conf["account"] = "medium"
    if m := STATUS.search(text):
        f["txn_status"], conf["txn_status"] = re.sub(r"\s+", " ", m[1]).strip().capitalize(), "medium"
    for r in WHY:
        if m := r.search(text):
            f["description"] = re.sub(r"\s+", " ", m[1]).strip(" .,:-")
            break
    extra["provider"] = next((n for n, r in PROVIDERS if r.search(text)), None)
    return dict(fields=f, category="transfer", confidence=conf, flags=flags, suggestions={k: v for k, v in sugg.items() if v}, text=text, extra=extra, items=[])
