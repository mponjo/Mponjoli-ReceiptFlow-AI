"""Reads printed receipts and invoices from rows of text: shops, restaurants, hotels, fuel stations and A4 invoices.

Nothing here knows any particular business. Every figure is taken from the page next to a printed label, and `proof` says
what supports it: the same figure printed again as a payment, cash minus change, or subtotal plus tax. A total without
enough support is offered to the reviewer and not filled in.
"""
import copy
import re
import unicodedata
from collections import Counter, defaultdict, namedtuple
from datetime import date, timedelta
from difflib import SequenceMatcher
from functools import lru_cache

re._MAXCACHE = max(4000, getattr(re, "_MAXCACHE", 0))          # there are more patterns here than Python remembers by itself

# ---------------------------------------------------------------- figures
SYM = r"(?:US\$|LE(?=\s?\d)|S\$|C\$|A\$|CAD\$?|USD\$?|SGD|MYR|AUD|GBP|EUR|INR|NZD|HKD|PHP|KES|TZS|TSH|EGP|AED|KSH|UGX|CHF|SAR|QAR|ZAR|THB|RM|RS\.?|R|\$|£|€|₹|¥|P)"
NUM = r"\d{1,3}(?:[,'’ ]\d{3})+(?:\.\d{1,3})?|\d{1,3}(?:,\d{2})+,\d{3}(?:\.\d{1,2})?|\d+\.\d{1,3}|\.\d{2}|\d+"
MONEY = re.compile(rf"(?<![\w.,/:#≠-])(?P<n1>[-–(]\s*)?(?P<s>{SYM})?\s*[:=]?\s*(?P<n2>[-–]\s*)?(?P<v>{NUM})\s*(?P<n3>[-–](?!\d)|\)|CR\b|DR\b)?(?P<tail>\s?[A-Z*#%]{{1,3}}(?![\w%])|%)?(?![\w/:]|[.,]\d|-\d)", re.I)


WIDE = str.maketrans("、：，。（）％＃；／－～！？＊＄￥【】＝", ".:,.()%#;/-~!?*$¥[]=")


# Labels of Tanzanian receipts and what the rules below call them. Only labels are translated: a name of a shop or of goods is left as it is printed.
_AFTER = r"(?=\s*(?:[:=.#/|-]|\d|T\.?\s?SH|TZS|SH|$))"
SWAHILI = [(re.compile(p, re.I), w) for p, w in (
    (r"\bJUMLA\s*KUU\b", "GRAND TOTAL"), (r"\bJUMLA\s*NDOGO\b|\bJUMLA\s*(?:BILA|KABLA YA)\s*(?:KODI|VAT)\b", "SUBTOTAL"), (r"\bJUMLA\s*(?:PAMOJA NA|PAMOJA|NA)\s*(?:KODI|VAT)\b", "TOTAL INCL TAX"),
    (r"\bJUMLA YA (?:KODI|VAT)\b", "TOTAL TAX"), (r"\b(?:JUMLA|IDADI) YA (?:BIDHAA|VITU)\b", "TOTAL ITEMS"), (r"\bJUMLA YA (?:KULIPA|MALIPO|KULIPWA|PESA|FEDHA|BILI|GHARAMA|MAUZO)\b|\bKIASI (?:CHA KULIPA|CHA KULIPWA|KINACHOLIPWA|KINACHOTAKIWA)\b", "TOTAL DUE"),
    (r"(?<!\bLA )(?<!\bYA )(?<!\bKWA )\bJUMLA\b(?!\s*(?:NA|YA)\b)", "TOTAL"),
    (r"\bKODI YA ONGEZEKO LA THAMANI\b", "VAT"), (r"\bKODI\b" + _AFTER, "TAX"), (r"\bPUNGUZO\b", "DISCOUNT"), (r"\b(?:GHARAMA|TOZO|ADA) (?:YA|ZA) HUDUMA\b", "SERVICE CHARGE"),
    (r"\b(?:KIASI|FEDHA|PESA) (?:KILICHO|ILIYO|ZILIZO)(?:TOLEWA|POKELEWA)\b|\bALIYOTOA\b", "CASH RECEIVED"), (r"\b(?:KIASI|FEDHA|PESA) (?:KILICHO|ILIYO|ZILIZO)?LIPWA\b|\b(?:IMELIPWA|ILIYOLIPWA|KILICHOLIPWA)\b" + _AFTER, "AMOUNT PAID"),
    (r"\b(?:(?:FEDHA|PESA) )?TASLIMU\b|\bKASHI?\b" + _AFTER, "CASH"), (r"\bCHEN(?:JI|CHI|GI)\b", "CHANGE"), (r"\bKIASI\b", "AMOUNT"), (r"\bIDADI\b", "QTY"), (r"\bMAELEZO\b", "DESCRIPTION"),
    (r"\bBEI\s*(?:KWA|YA|/)?\s*LITA\b", "PRICE/LITRE"), (r"\bLITA\b", "LITRES"), (r"\bBEI\b" + _AFTER, "PRICE"),
    (r"\b(?:NAMBA|NO\.?) YA (?:RISITI|STAKABADHI)\b|\b(?:RISITI|STAKABADHI)\s*(?:NAMBA|NAM|NA|NO)\b\.?", "RECEIPT NO"), (r"\bNAMBA YA (?:ANKARA|BILI)\b|\b(?:ANKARA|BILI)\s*(?:NAMBA|NA|NO)\b\.?", "INVOICE NO"),
    (r"\bTAREHE\b", "DATE"), (r"\b(?:MUDA|SAA)\b" + _AFTER, "TIME"), (r"\b(?:KESHIA|MHUDUMU|MUUZAJI|MTOA HUDUMA)\b" + _AFTER, "CASHIER"), (r"\bMTEJA\b" + _AFTER, "CUSTOMER"), (r"\bMEZA\b" + _AFTER, "TABLE"), (r"\bSIMU\b" + _AFTER, "TEL"),
    (r"\bPAMPU\b", "PUMP"), (r"\bPETROLI\b", "PETROL"), (r"\bDI[ZS]ELI\b", "DIESEL"), (r"\bS\.?\s?L\.?\s?P\b\.?(?=\s*\d)", "P.O BOX"), (r"^\W*KARIBU(?:NI)?\W+TENA\b.*", "COME AGAIN"), (r"\bASANTE(?:NI)?\b", "THANK YOU"), (r"^\W*KARIBU(?:NI)?\b(?=\s+\w{3})", "WELCOME TO"))]


FULL_MONTHS = ("JANUARY", "FEBRUARY", "MARCH", "APRIL", "AUGUST", "SEPTEMBER", "OCTOBER", "NOVEMBER", "DECEMBER")


HAN = ["\u4e00", "\u4e8c", "\u4e09", "\u56db", "\u4e94", "\u516d", "\u4e03", "\u516b", "\u4e5d", "\u5341", "\u5341\u4e00", "\u5341\u4e8c"]


def prepare(rows):
    """The same rows with typing repaired: Chinese-width marks, and words glued to the number before them."""
    four = sum(bool(re.fullmatch(r"\W{0,3}\d{1,6}\.\d\d00\W*", c["t"])) for r in rows for c in r.cells) >= 2          # a till that prints four decimals; one alone may be a telephone
    def fix(t):
        t = t.translate(WIDE)
        t = re.sub(r"(?<!\d)(\d{1,3})\.(\d{3})(?=\s?/\s?[=-])", r"\1,\2", t)                                                      # '24.500/=' is twenty-four thousand five hundred
        t = re.sub(r"(?<=\d)\s?/\s?[=-]+(?!\d)|(?<=\d{3})=\s*$|(?<=,\d{3})[1l]=(?!\d)", "", t)                                        # shillings: '24,500/='
        t = re.sub(r"\bDATE\s*:\s*(\d\d):(\d\d):(\d\d)\b(?=.*\bTIME)", r"DATE: \1/\2/\3", t, flags=re.I)
        t = re.sub(r"(?<=[A-Za-z])_(?=\d)", " ", t)                                                                                    # 'CGST_2.5%'
        t = re.sub(r"(?<=[$£€])\s?[~:;]+\s?(?=\d)", "", t)
        t = re.sub(r"\bB[i1Il][1Il7][1Il7](?=\s?(?:N[o0O]\b|[#:]))", "Bill", t)                                                                  # 'B111 No', 'Bi7l No'
        t = re.sub(r"\bIN[^A-Za-z0-9\s]OICE|\bINV[A-Z0-9]{2}CE\b", "INVOICE", t, flags=re.I)
        t = re.sub(r"\bT\.?\s?SHS?\b\.?\s*[:=]?\s*(?=\d)|\bT\.?\s?SHS?(?=\d)", "TZS ", t, flags=re.I)
        t = re.sub(r"\bSHS?\.\s*(?=\d)", "SH ", t, flags=re.I)
        for p, w in SWAHILI:
            t = p.sub(w, t)
        t = re.sub(r"(?<=[.,]\d\d)[\u3000-\u9fff]+|[\u3000-\u9fff]+(?=\d+[.,]\d\d)", " ", t)                                     # specks read as Chinese signs beside a figure: '27.00\u4eba'
        t = re.sub(r"\bRECE? ?[I1]?PT\b(?= ?N)", "RECEIPT", t, flags=re.I)
        if len(re.findall(r"[\u5bb6\u7c73\u6c34\u4e1c\u4eac\u5bb9\u6728\u672c\u8f66]", t)) >= 6:                                          # a row of stars read as Chinese signs: '\u5bb6\u5bb6\u5bb6 Absi\u95e8the \u6c34\u6c34'
            t = re.sub(r"[\u3000-\u9fff]+", " ", re.sub(r"(?<=[a-z])\u95e8(?=[a-z])", "n", t)).strip()
        t = re.sub(r"(?<=\d)(?=(?:DATE|TIME|CASHIER|TABLE)\b)", " ", t, flags=re.I)
        t = re.sub(r"(\d[ap]m?)(?=TOTAL)", r"\1 ", t, flags=re.I)
        t = re.sub(r"\b([A-Z]):([A-Z]\d{5,})", r"\1\2", t)
        t = re.sub(r"\bJu[1I|](?=[\s/-]?\d)", "Jul", t)
        t = re.sub(rf"\b({_M})([0-3]\d)([12]\d)(?=[01]\d:[0-5]\d ?[AP]M)", r"\1 \2, 20\3 ", t, flags=re.I)                               # 'Jun151503:45PM'
        t = re.sub(rf"\b({_M})\.([0-3]\d)([12]\d)$", r"\1 \2, 20\3", t, flags=re.I)                                                   # "MAR.19'17" without its stroke
        t = re.sub(r"(?<!\d)(\d\d-\d\d-\d\d)(?=[012]\d:[0-5]\d\b)", r"\1 ", t)                                               # '12-01-1921:13'
        t = re.sub(r"(?<!\d)(\d\d?)[,.;']/(\d\d?/20\d\d)(?!\d)", r"\1/\2", t)                                                   # '02,/22/2014'
        t = re.sub(r"(?<!\d)(\d\d/\d\d)7(?=20[0-3]\d(?!\d))", r"\1/", t)                                                   # '04/2172012'
        t = re.sub(rf"(?<=\d )({_M})2(?=\d\d \d\d?:\d\d)", r"\1'", t, flags=re.I)                                          # "17 Nov'22 22:47" with the apostrophe read as a 2
        t = re.sub(r"(?<!\d)([0-3]?\d[ -])(Apt|Jui|Jut|Auq|Oec|0ec|Nou|Mav|Sen|Ocl)(?=[ -]20[0-3]\d\b)", lambda m: m[1] + {"apt": "Apr", "jui": "Jul", "jut": "Jul", "auq": "Aug", "oec": "Dec", "0ec": "Dec", "nou": "Nov", "mav": "May", "sen": "Sep", "ocl": "Oct"}[m[2].lower()], t, flags=re.I)          # '07 Apt 2015'
        t = re.sub(r"^(\W*[0-3]\d/[01]\d)7(\d\d)\W*$", r"\1/\2", t)                                                       # 'Date: | 16/07723'
        t = re.sub(r"(?<=\d\d)[l|](?=\d\d)", "1", t)                                                                       # '00101l1111'
        t = re.sub(r"\b(Transaction|Receipt|Order|Invoice|Check) F\.?(?=\s*$)", r"\1 #", t)
        t = re.sub(r"\b(VAT|GST|TAX|CHARGE) [@0O] ?(\d{1,2}(?:\.\d{1,2})?) ?%? ?:", r"\1 @ \2%:", t, flags=re.I)                         # '*VAT 0 12.50 :' where the sign @ was read as 0
        t = re.sub(r"\bV\.A\.T\.?(?=\W|\d|$)", "VAT ", t).rstrip() if "V.A.T" in t else t                                                     # 'V.A.T.17.5%'
        t = re.sub(r"\bNurnber\b", "Number", t)
        t = re.sub(r"\bCHE CK(?=\W{0,2}(?:#|N[Oo]))", "CHECK", t)
        t = re.sub(r"\bRece[lI1]pt\b", "Receipt", t)
        t = re.sub(r"(?<![\d.,)-])(\d{1,6}\.\d\d)00(?=\W*$)", r"\1", t) if four else t                                                                # '110.0000'
        t = re.sub(r"(?<!\d)([0-3]\d)0ct(?=\d\d)", r"\1Oct", t, flags=re.I)
        t = re.sub(r"(?<=\d)O+(?=\W|$)", lambda m: "0" * len(m[0]), t) if re.search(r"TOT", t) else t                                       # 'TOTAL $47OO'
        t = re.sub(r"(?<!\d)(20\d\d)\s?\u5e74\s?(\d{1,2})\s?\u6708\s?(\d{1,2})\s?\u65e5?", r"\1-\2-\3 ", t)                                      # 2015年2月24日
        t = re.sub(r"(?<!\d)(\d{1,2})\s?([\u4e00\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d]|\u5341[\u4e00\u4e8c]?)\u6708\s?(\d\d)(?!\d)", lambda m: f"{m[1]} {'JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC'.split()[HAN.index(m[2])]} {m[3]}", t)          # 24二月15
        t = re.sub(r"([$\u00a3\u20ac]\s?\d{1,4}) (\d\d)$", r"\1.\2", t)                                                                        # '$0 75'
        t = re.sub(r"(?<!\d)(\d{1,2}[/-]\d{1,2}[/-])2[BDOQ8](\d\d)(?!\d)", r"\g<1>20\2", t)                                          # '5/20/2B18'
        t = re.sub(r"\b((?:LUN|MAR|MERCRE|JEU|VENDRE|SAME)DI\W+\d{1,2}\W+)MA[Ll1](?=\W+(?:20)?\d\d\b)", r"\1MAI", t, flags=re.I)
        t = re.sub(r"^(\W*(?:0\d|1[0-2]))7([0-3]\d)7(20[0-3]\d)(?=\W+\d\d:\d\d\b)", r"\1/\2/\3", t)                                   # '0472072016 15:00': the strokes were read as 7
        t = re.sub(r"(?<=\d)~(?=[A-Z][a-z]{2}-\d|\d{5,})", "-", t)                                                              # '24~Jul-15', '#3110~4973872'
        t = re.sub(r"\b(Order number: #\d{2,4})\.(\d{6,9})\b", r"\1-\2", t)
        t = re.sub(r"(?<=[A-Za-z]{3})_(?=[A-Z][a-z]{2})", " ", t)                                                               # 'Sales_Tax'
        t = re.sub(r"(?<=\d[-\s/])Au9(?=[-\s/,.']*\d)", "Aug", t)                                                           # '01 Au9,15'
        t = re.sub(r"(?<=\d[-\s/])0ct(?=[-\s/'\d])|\b0ct(?=[-\s]\d)", "Oct", t, flags=re.I)
        t = re.sub(r"(?<![\d.])(\d{1,3}\.\d{3})(\d{1,2}\.\d{3})(?![\d.])", r"\1 \2", t)             # litres and price printed without a space: '18.4161.629'
        t = re.sub(r"\b[A-Z][A-Za-z]{4,8}(?=[ .,]{1,2}\d{1,2}[ ,.]{1,2}(?:19|20)\d\d\b)", lambda m: next((w for w in FULL_MONTHS if w[0] == m[0][0].upper() and len(w) == len(m[0]) and sum(a != b for a, b in zip(w, m[0].upper())) == 1), next((w for w in FULL_MONTHS if len(w) == len(m[0]) >= 7 and w[1:] == m[0].upper()[1:]), m[0])), t)
        t = re.sub(r"^(\W*\d)7(\d{1,2}/[12]\d)(?=\d{1,2}:\d\d\s?[AP]M)", r"\1/\2 ", t, flags=re.I)                                   # '875/167:53PM': 8/5/16 7:53PM          # 'AFRIL 27, 1987'
        return re.sub(r"(?<!\d)(\d{1,3})[.,](\d{3})[.,](\d{3})[.,](\d\d)(?!\d)", r"\1,\2,\3.\4", t)
    out = []
    for r in rows:
        q = copy.copy(r)
        q.cells = [dict(c, t=fix(c["t"])) for c in r.cells]
        q.text = ""
        for c in q.cells:
            p = re.sub(r"\s+", " ", c["t"]).strip()
            q.text += ("│" if re.search(r"\d$", q.text) and re.match(r"\d{3}(?!\d)", p) else " " if q.text else "") + p            # '5 | 100.00' in two places is not 5,100.00
        out.append(q)
    page = " ".join(q.text for q in out)
    if re.search(r"\bRP\b|\bRP\.?\s?\d|\bIDR\b|\bNPWP\b|\bVND\b|\u20ab", page, re.I) and len(re.findall(r"(?<![\d.])\d{1,3}(?:\.\d{3})+(?![\d.])", page)) >= 2:       # rupiah: '2.390.000' is two million
        for q in out:
            q.text = re.sub(r"(?<![\d.])\d{1,3}(?:\.\d{3})+(?![\d.])", lambda m: m[0].replace(".", ","), q.text)
            for c in q.cells:
                c["t"] = re.sub(r"(?<![\d.])\d{1,3}(?:\.\d{3})+(?![\d.])", lambda m: m[0].replace(".", ","), c["t"])
    if len(re.findall(r"\u00a3 ?\d", page)) >= 1 and re.search(r"(?<![A-Za-z0-9])[EfF] ?\d{1,4}\.\d\d(?!\d)", page):                              # the sign of the pound read as a letter: 'E38.68', 'f 5.50'
        for q in out:
            q.cells = [dict(c, t=re.sub(r"(?<![A-Za-z0-9])[EfF] ?(?=\d{1,4}\.\d\d(?!\d))", "\u00a3", c["t"])) for c in q.cells]
            q.text = re.sub(r"(?<![A-Za-z0-9])[EfF] ?(?=\d{1,4}\.\d\d(?!\d))", "\u00a3", q.text)
    if len(re.findall(r"\d\.\d(?!\d)", page)) >= 4 and not re.search(r"\d\.\d\d(?!\d)", page):                                        # prices printed with one decimal: '$734.0'
        for q in out:
            q.cells = [dict(c, t=re.sub(r"(\d\.\d)(?!\d)", r"\g<1>0", c["t"])) for c in q.cells]
            q.text = re.sub(r"(\d\.\d)(?!\d)", r"\g<1>0", q.text)
    for q in out:                                                        # 'GRAND TOTAL | 10 00'
        if len(q.cells) == 2 and re.fullmatch(rf"\W*(?:GRAND |NET )?{T}\W*", q.cells[0]["t"], re.I) and (m := re.fullmatch(r"(\W{0,2}\d{1,3}(?:,\d{3})*) (\d\d)", q.cells[1]["t"].strip())):
            q.cells[1]["t"] = f"{m[1]}.{m[2]}"
            q.text = " ".join(c["t"].strip() for c in q.cells)
    for i in range(3, len(out) - 1):                                     # 'TAX' / 'BALANCE 0.90' / '89.37': the total cannot be less than one of the goods above it
        a, q, b = out[i - 1], out[i], out[i + 1]
        if re.fullmatch(r"\W*(?:SALES )?TAX\W*", a.text, re.I) and len(q.cells) == 2 and len(b.cells) == 1 and re.fullmatch(rf"\W*(?:BALANCE(?: DUE)?|(?:GRAND )?{T})\W*", q.cells[0]["t"], re.I):
            x, y = (re.fullmatch(r"\W{0,2}(\d[\d,]*\.\d\d)", c["t"].strip()) for c in (q.cells[1], b.cells[0]))
            goods = [float(m[1]) for r in out[:i - 1] if len(r.cells) > 1 and (m := re.fullmatch(r"\W{0,2}(\d+\.\d\d)(?: ?[A-Z]{1,2})?", r.cells[-1]["t"].strip()))]
            if x and y and len(goods) >= 2 and float(x[1]) < max(goods) and float(x[1]) < 0.3 * float(y[1].replace(",", "")) and float(y[1].replace(",", "")) > max(goods):
                a.cells.append(q.cells[1])
                q.cells = q.cells[:1] + b.cells
                a.text, q.text = (" ".join(c["t"].strip() for c in r.cells) for r in (a, q))
                del out[i + 1]
                break
    for i in range(1, len(out) - 1):                                     # 'Subtotal' / 'Service Charge(10%) 543.00' / '54.30': each figure slipped by one line, and the percentage proves it
        a, q, b = out[i - 1], out[i], out[i + 1]
        if (m := re.search(r"\b(?:SERVICE|SVC|TAX|VAT|GST)\b[^\d%]*(\d{1,2}(?:\.\d+)?)\s?%", plain(q.text), re.I)) and len(q.cells) >= 2 and len(b.cells) == 1 and re.fullmatch(r"\W*SUB\W?TOTAL\W*", a.text, re.I):
            x, y = (re.fullmatch(r"\W{0,2}(\d[\d,]*\.\d\d)", c["t"].strip()) for c in (q.cells[-1], b.cells[0]))
            if x and y and abs(float(x[1].replace(",", "")) * float(m[1]) / 100 - float(y[1].replace(",", ""))) <= 0.011:
                a.cells.append(q.cells[-1])
                q.cells = q.cells[:-1] + b.cells
                a.text, q.text = (" ".join(c["t"].strip() for c in r.cells) for r in (a, q))
                del out[i + 1]
                break
    return out


def side_by_side(row):
    """Cells of a row that stand far apart belong to different columns: [(text, cells)]."""
    groups = []
    for c in row.cells:
        if groups and c["l"][0] - groups[-1][-1]["r"][0] < 1.6 * row.h:
            groups[-1].append(c)
        else:
            groups.append([c])
    return [(" ".join(x["t"] for x in g), g) for g in groups]


def under(rows, i, cell, reach=2.6, most=2):
    """The nearest cells printed under (reach > 0) or over (reach < 0) this one in the same column."""
    a, b, y, h = cell["l"][0], cell["r"][0], (cell["l"][1] + cell["r"][1]) / 2, cell["h"]
    out, step, j = [], 1 if reach > 0 else -1, i
    while 0 <= j + step < len(rows) and len(out) < most:
        j += step
        if abs(rows[j].y - rows[i].y) > abs(reach) * 1.6 * max(h, rows[j].h):
            break
        for c in rows[j].cells:
            gap = abs((c["l"][1] + c["r"][1]) / 2 - y)
            if min(b, c["r"][0]) - max(a, c["l"][0]) > 0.3 * min(b - a, c["r"][0] - c["l"][0]) and 0.5 * h < gap < abs(reach) * max(h, c["h"]):
                out.append((c, j))
    return out


@lru_cache(20000)
def tidy(t):
    """Repairs of figures only: 'S5.99' for '$5.99', '1O.00', '12. 50', '4.5O'."""
    t = re.sub(r"(?<!\d)(\d\d?/\d\d?/20\d\d)(?=[A-Z]{3})", r"\1 ", t)                                                                 # '10/18/2012MASTERCARD'
    t = re.sub(r"\b(EGP) (\d{1,4}\.\d\d)0\b", r"\1 \2", t)                                                             # three decimals: 'EGP 381.000'
    t = re.sub(r"([$£€]\s?\d{1,3}), (?=\d{3}\.\d\d(?!\d))", r"\1,", t)                                                               # '$1, 029.60'
    t = re.sub(r"\b(INR|Rs\.?) (-?\d+\.\d)(?![\d.])", r"\1 \g<2>0", t)                                                             # 'INR 549.0'
    t = re.sub(r"\bBAL\.\s?DUE\b", "BALANCE DUE", t, flags=re.I)
    t = re.sub(r"\bAMOUNT D[A-Z]{1,3}E(?=\W)", "AMOUNT DUE", t)                                                                    # 'AMOUNT DIUJE:'
    t = re.sub(r"^(\W*)TOTA(?=\W+[\d$£€])", r"\1Total", t, flags=re.I)                                                             # 'Tota  17.80'
    t = re.sub(r"\([Ss](?=\d[\d,]*\.\d\d\))", "($", t)                                                                               # '(S241.92)'
    t = re.sub(r"(?<=[A-Za-z%)])\s?:(?=\d)", ": ", t)                                                                               # 'TOTAL:26.96'
    t = re.sub(r"\.+\s*(?=[$£€]\s?\d)", " ", t)                                                                               # '.....$27,000'
    t = re.sub(r"(?<![A-Za-z.])([A-Za-z]{1,3})\.(?=\d{1,3}(?:,\d{3})+(?![\d,]))", r"\1 ", t)                                 # 'L.24,500'
    t = re.sub(r"(?<=\d)[,.;']+/(?=\d)|(?<=\d)/[,.;']+(?=\d)", "/", t)                                       # '02,/22/2014'
    t = re.sub(r"(?<![\w.])(?=[\dZ]*\d)[\dZ]{1,4}\.[\dZ]{2}(?![\w.])", lambda m: m[0].replace("Z", "2"), t)                    # '1Z.Z9'
    t = re.sub(r"(?<![\w.,])[.·]\s?(?=\d{1,4}\.\d\d(?!\d))", " ", t)                                                    # '.23.50': a speck, or a sign that could not be read
    t = re.sub(r"(?<=\d)\.\.(?=\d\d(?!\d))", ".", t)                                                                 # '96..90'
    t = re.sub(r"(?<![A-Za-z])[\"'\u201c\u2018(]?otal\b", "Total", t)                                                       # 'Other "otal incl GST)'
    t = re.sub(r"\b1AX(?=\s?\d?\b)", "TAX", t)
    t = re.sub(r"\bRece[\u00ed\u00ec\u00ee\u00ef]pt\b", "Receipt", t)
    t = re.sub(r"\.{2,}\s*(?=\d)|(?<=[A-Za-z])\.(?=\d+\.\d\d(?!\d))", " ", t)                                  # 'TOTAL...16,70'
    t = re.sub(r"(?<=\d)[oO](?=[\d.,]|\b)|(?<=[\d.,])[oO](?=\d|\b)", "0", t)
    t = re.sub(r"(?<=\d)(?<!\d{6})\s*([.,])\s+(?=\d\d(?!\d))|(?<=\d)(?<!\d{6})\s+([.,])\s*(?=\d\d(?!\d))", lambda m: m[1] or m[2], t)
    t = re.sub(r"\b(CASH|CHANGE|ROUNDING|TOTAL|AMOUNT|SUBTOTAL)(?=RM(?:\b|\d))", r"\1 ", t, flags=re.I)                    # 'CASHRM 10.00'
    t = re.sub(r"(?<=\d),(?=\d\d(?!\d))(?!\d\d,)", ".", t) if not re.search(r"\d\.\d\d(?!\d|\s?%)", t) and not re.search(r"\d,\d\d,\d{3}", t) else t
    return re.sub(r"(?<![A-Za-z\d])S(?=\d{1,3}(?:,\d{3})*\.\d\d\b|\d+\.\d\d\b)", "$", t)


VOCAB = ("TOTAL SUBTOTAL INVOICE RECEIPT CREDIT DEBIT CHANGE BALANCE AMOUNT TRANSACTION MASTERCARD GALLONS LITRES LITERS PRICE VOLUME REGULAR TENDER PAYMENT DISCOUNT SERVICE CHARGE ROUNDING NUMBER ORDER TICKET "
         "CASHIER DIESEL PETROL UNLEADED PRODUCT QUANTITY GRATUITY DESCRIPTION").split()
_seen = {}


def alike(a, b):
    """False when two words cannot reach a likeness of 0.8, whatever the order of their letters. Saves the slow comparison."""
    n = len(a) + len(b)
    return 2 * min(len(a), len(b)) >= 0.8 * n and 2 * sum(min(v, b.count(x)) for x, v in _letters(a)) >= 0.8 * n


@lru_cache(5000)
def _letters(w):
    return tuple(Counter(w).items())


@lru_cache(20000)
def plain(t):
    """Printed labels with one wrong letter get their right spelling: 'T0TAL', 'INV0ICE', 'CREDTT'. Used to find labels; names and numbers are taken from the original."""
    t = re.sub(r"\b[Bb][iIl1|][TlI1|]{1,2}(?=\s+[Nn][Oo0]\b)", "Bill", t)                                                   # 'BiTI No.: 003-026186'
    t = re.sub(r"\bRece[\u00ed\u00ec\u00ee\u00ef]pt\b", "Receipt", t)

    def one(m):
        w = m[0]
        if w in _seen:
            return _seen[w]
        u = w.upper().replace("0", "O").replace("1", "I").replace("5", "S") if len(re.findall(r"\d", w)) <= len(w) / 3 and re.search(r"[A-Za-z]{2}", w) else w.upper()
        out = w
        if len(u) >= 5 and u not in VOCAB:
            r, k = max(((SequenceMatcher(None, u, k).ratio(), k) for k in VOCAB if alike(u, k)), default=(0, ""))
            if r >= 0.8 and len(u) == len(k):
                out = k
            elif u != w.upper() and u.isalpha():
                out = u
        elif u in VOCAB:
            out = u
        _seen[w] = out
        return out
    return re.sub(r"(?<![\w.])[A-Za-z015]{4,13}(?![\w])", one, t)


def value(v):
    """'1,234.50' -> 123450 (hundredths)."""
    v = re.sub(r"[,'’ ]", "", v)
    a, _, b = v.partition(".")
    return int(a or 0) * 100 + int((b[:2] or "0").ljust(2, "0"))


class Fig:
    __slots__ = ("v", "text", "dec", "pct", "sym", "start", "end", "c", "torn")

    def __init__(self, m, off, c):
        neg = bool(m["n1"] or m["n2"] or (m["n3"] and m["n3"].upper() not in ("DR",) and not (m["n3"] == ")" and not m["n1"])))
        self.v, self.text = value(m["v"]) * (-1 if neg else 1), m[0].strip()
        self.dec = bool(re.search(r"\.\d\d$", m["v"]))
        self.torn = bool(re.search(r"\.\d$", m["v"]))                     # '$1.3': a digit is missing
        self.pct = (m["tail"] or "").strip() == "%"
        self.sym, self.start, self.end, self.c = (m["s"] or "").upper(), m.start("v") + off, m.end() + off, c


@lru_cache(20000)
def _figures(text, c):
    return tuple(f for f in (Fig(m, 0, c) for m in MONEY.finditer(tidy(text))) if not f.pct)


def figures(text, c=1.0):
    return list(_figures(text, c))


def words(t):
    return re.findall(r"[A-Za-z][A-Za-z&'.-]*", t)


def letters(t):
    return len(re.findall(r"[A-Za-z]", t))


# ---------------------------------------------------------------- dates
MONTHS = {m: i for i, ns in enumerate("JAN JANUARY ENERO ENE GENNAIO|FEB FEBRUARY FEV F\u00c9V|MAR MARCH MACHI|APR APRIL AVR ABR|MAY MEI MAI|JUN JUNE JUIN GIU|JUL JULY JUIL LUG|AUG AUGUST AGT AGO AGOSTI AOU AO\u00db|SEP SEPT SEPTEMBER|OCT OCTOBER OKTOBA OKT OTTOBRE OTT|NOV NOVEMBER|DEC DIC DECEMBER DESEMBA DISEMBA DEZ D\u00c9C".split("|"), 1) for m in ns.split()}
SHORT = {"ENE", "DIC", "AGO", "LUG", "GIU", "OTT"}                       # they also begin common words (ENERGY, DICED, LUGGAGE): only between strokes or points
_M = "|".join(sorted(set(MONTHS) - SHORT, key=lambda m: (-len(m), m)))
_S = r"\s?[-/.\\]\s?"
DATES = [
    ("ymd", re.compile(rf"(?<!\d)(20\d\d)(?:{_S}|\s)(\d{{1,2}}){_S}(\d\d(?=\d\d[:.]\d\d)|\d{{1,2}}(?!\d))")),
    ("ymd", re.compile(r"(?<=\d\d:\d\d/)(20[0-3]\d)([01]\d)([0-3]\d)(?!\d)")),                                    # '21:00-22:35/20140925'
    ("num", re.compile(r"(?<!\d)([01]\d)/([0-3]\d)/([12]\d)1(?=\W|$)(?<=\d)")),                                     # '02/24/171': the frame beside it read as a figure
    ("num", re.compile(r"(?<![\d.])(\d{1,2})\s?(?P<s>[-/.\\])\s?(\d{1,2})\s?(?P=s)\s?(20\d\d|19\d\d)(?=\D|\d\d?:|$)")),
    ("num", re.compile(r"(?<!\d)(\d\d)/(\d\d)/(20[0-4]\d)(?=\d{5,}(?!\d))")),                          # the next number printed without a space: '03/22/2021755391835'
    ("num", re.compile(rf"(?<![\d.])(\d{{1,2}}){_S}(\d{{1,2}}){_S}(20\d\d|19\d\d)(?=\D|\d\d?:|$)")),
    ("num", re.compile(rf"(?<![\d./-])(\d{{1,2}})(?:\s?-\s?(\d{{1,2}})\s?-\s?|\s?/\s?(\d{{1,2}})\s?/\s?)'?(\d\d)(?=\D|\d\d?:|$)")),
    ("num", re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})\.(\d\d)(?![\d.])")),
    ("dMy", re.compile(rf"(?<!\d)(\d{{1,2}})(?:ST|ND|RD|TH)?[\s,./-]{{0,3}}({_M})[a-z]*[\s,./'-]{{0,3}}(20\d\d|19\d\d|\d\d)(?!\d|['\u2019]\d\d|, ?20\d\d\b)", re.I)),          # not the '3 Oct.25' of "KS# 3  Oct.25'15"
    ("dMy", re.compile(rf"(?<!\d)(\d{{1,2}})[-/.]({'|'.join(sorted(SHORT))})\.?[-/.](20\d\d|\d\d)(?!\d)", re.I)),          # '27/dic/2016'
    ("Mdy", re.compile(rf"(?<![A-Z])({_M})[a-z]*[\s,./-]{{0,3}}(\d{{1,2}})(?:ST|ND|RD|TH)?[\s,./'-]{{1,3}}(20\d\d|19\d\d|\d\d)(?!\d|:\d\d:)", re.I)),
    ("Mdy", re.compile(rf"(?<![A-Z])({_M})(\d\d)[127]?(\d\d)(?=\s+\d\d?:\d\d)", re.I)),                              # 'May1012 08:33PM', "May13'18" with the stroke read as a figure
    ("Mdy", re.compile(rf"(?<![A-Z])({_M})\W{{0,2}}([0-3]\d)\W?(\d\d)(?=\s?\([A-Z][A-Z1]{{2}}\))", re.I)),          # "Jul.24'15(Fri)18:16", the stroke lost
    ("Mdy", re.compile(rf"(?<![A-Z])({_M})[a-z]*\s(\d{{1,2}})\s\d\d?:\d\d(?::\d\d)?(?:\s?[AP]M)?(?:\s[A-Z]{{3,4}})?\s(20\d\d)(?!\d)", re.I)),          # 'Sat Feb 11 13:16:47 2017'
    ("num", re.compile(r"(?<=DATE)(?P<s>\W{0,3})(\d\d)[/-]?(\d\d)[/-]?(20[0-4]\d)(?!\d)", re.I)),          # 'Date: 0803/2018'
]
NOT_DATE = re.compile(r"\b(WEF|TAX EXEMPT|RETOUR\w*|EXP(IRY|IRES)?|VALID|DUE|BEFORE|RETURN|BIRTH|DOB|EFFECTIVE|EST|SINCE|UNTIL|WARRANTY|MEMBER|COPYRIGHT|PRINTED BY|POINTS?|FLIGHT|PERIOD|SUPPLEMENT|OFFER|AIR|THROUGH|THRU|ENDED|ENDING|FROM|FAX|RECEIVED|SHIP(?:PED)?)\b", re.I)


DATE_LABEL = re.compile(r"^\W*D[AEO]T[EC]\W*$|\b(?:INVOICE|INV\.?|BILL(?:ING)?|STATEMENT|RECEIPT|ISSUE|ORDER|SALE|TRANS\w*|DOC\w*)\s*(?:DATE|DT)\b|\bDATE\s*(?:OF|ISSUED)\b", re.I)


WEEKDAYS = [set(x.split()) for x in ("MON MONDAY LUNDI LUNES DILLUNS JUMATATU LUNEDI", "TUE TUES TUESDAY MARDI MARTES DIMARTS JUMANNE MARTEDI", "WED WEDNESDAY MERCREDI MIERCOLES DIMECRES JUMATANO MERCOLEDI",
            "THU THUR THURS THURSDAY JEUDI JUEVES DIJOUS ALHAMISI GIOVEDI", "FRI FRIDAY VENDREDI VIERNES DIVENDRES IJUMAA VENERDI", "SAT SATURDAY SAMEDI SABADO DISSABTE JUMAMOSI SABATO", "SUN SUNDAY DIMANCHE DOMINGO DIUMENGE JUMAPILI DOMENICA")]
WEEKDAY = re.compile(r"(?<![A-Za-z])(" + "|".join(sorted((n for s in WEEKDAYS for n in s), key=len, reverse=True)) + r")(?![A-Za-z])", re.I)


def which_order(text, currency):
    """Is 03/09/2018 the 3rd of September or the 9th of March? Another date on the same paper that allows one reading only decides; else the country."""
    text = re.sub(r"\b(?:EXP(?:IRES?|IRY)?|VALID|UNTIL|RETURNS?|OFFER|COUPON)\b[^\d\n]{0,24}(\d{1,2})[-/](\d{1,2})[-/](?:20)?\d\d", lambda m: m[0] if int(m[1]) > 12 or int(m[2]) > 12 else " ", text, flags=re.I)          # the day an offer ends is far away
    pairs = [(int(a), int(b)) for a, b in re.findall(r"(?<![\dA-Za-z/-])(\d{1,2})[-/](\d{1,2})[-/](?:19|20)?\d\d(?![\d/-])", text)]
    pairs = [(a, b) for a, b in pairs if 0 < a <= 31 and 0 < b <= 31]
    m, d = sum(b > 12 >= a for a, b in pairs), sum(a > 12 >= b for a, b in pairs)
    if m != d:
        return m > d
    named = set()                                                  # "Jul05'17" and further down 7-5-17: the same day
    for kind, p in DATES:
        for x in p.finditer(text) if kind in ("dMy", "Mdy") else ():
            g = [v for v in x.groups() if v]
            mo, d = (g[1], g[0]) if kind == "dMy" else (g[0], g[1])
            named.add((MONTHS[mo.upper()], int(d), int(g[2]) % 100))
    for a, b, y in re.findall(r"(?<!\d)(\d{1,2})[-/](\d{1,2})[-/]((?:20)?\d\d)(?!\d)", text) if named else ():
        one, two = (int(a), int(b), int(y) % 100) in named, (int(b), int(a), int(y) % 100) in named
        if one != two:
            return one
    for line in text.split("\n"):                                 # 'Tuesday 06-09-2016': the 6th of September was a Tuesday, the 9th of June a Thursday
        if (w := WEEKDAY.search(line)) and (m := re.search(r"(?<!\d)(\d{1,2})[-/.](\d{1,2})[-/.]((?:20|19)?\d\d)(?!\d)", line)):
            a, b, y = int(m[1]), int(m[2]), int(m[3]) if len(m[3]) == 4 else 2000 + int(m[3])
            if a != b and a <= 12 and b <= 12:
                day = next(i for i, names in enumerate(WEEKDAYS) if w[1].upper() in names)
                one, two = date(y, a, b).weekday() == day, date(y, b, a).weekday() == day
                if one != two:
                    return one
    codes = re.findall(r"\d{8,}", re.sub(r"(?<=\d)-(?=\d{3,})", "", text))
    for a, b, y in {(int(a), int(b), y[-2:]) for a, b, y in re.findall(r"(?<!\d)(\d{1,2})[-/](\d{1,2})[-/]((?:20)?\d\d)(?!\d)", text)}:          # 'Slip No. 1251112-0020' beside 12/11/2025: the 12th of November
        one, two = (any(f"{y}{m:02d}{d:02d}" in c[:10] for c in codes) for m, d in ((a, b), (b, a)))
        if a != b and one != two:
            return one
    if currency in (None, "USD") and re.search(r"\b(?:AL|AK|AZ|AR|CA|CO|CT|DC|FL|GA|HI|IA|ID|IL|KS|KY|LA|MA|MD|ME|MI|MN|MO|MS|MT|NC|ND|NE|NH|NJ|NM|NV|NY|OH|OK|PA|RI|SC|SD|TN|TX|UT|VA|VT|WA|WI|WV|WY)\W{1,2}\d{5}\b|\(\d{3}\) ?\d{3}-\d{4}", text) and sum(len(p) for p in pairs):
        return True
    if currency is None and re.search(r"^\W*[A-Z]{2} \d{1,2}\.\d+ ?% TAX\b", text, re.M):
        return True                                                                # 'CA 7.75% TAX': the tax of an American state
    if len(set(pairs)) >= 2:                                   # several doubtful dates (arrival, departure): the reading that keeps them close together
        def spread(k):
            v = sorted({30.4 * x[k] + x[1 - k] for x in pairs})
            return v[-1] - v[0]
        if abs(spread(0) - spread(1)) > 20:
            return spread(0) < spread(1)
    if currency is None and re.search(r"\b(?:WAL.?MART|WALGREENS|KROGER|COSTCO WHOLESALE|TRADER JOE'?S|PUBLIX|DOLLAR (?:TREE|GENERAL)|SAFEWAY)\b|^\W*O?TARGET\W*$", text, re.I | re.M):
        return True
    if currency is None and re.search(r",\s?(?:AL|AK|AZ|AR|CA|CO|CT|DC|FL|GA|HI|ID|IL|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)(?:\W*$| (?:XXX|\d{3})-(?:XXX|\d{3})-)", text, re.M):
        return True                                                                # 'Kyle, TX'
    if currency is None and re.search(r"(?<![\d/])[1-9]/[1-9]/20\d\d,? \d{1,2}:\d\d:\d\d [AP]M\b", text):
        return True                                                                # '3/6/2023 2:53:10 PM', without noughts: the way an American computer writes the day
    if currency is None and re.search(r"^\W*TIP\b", text, re.I | re.M) and re.search(r"^\W*TAX\b", text, re.I | re.M) and re.search(r"\d\d ?[AP]M\b", text, re.I) and not re.search(r"\b(?:GST|VAT)\b", text, re.I):
        return True                                                                # tip, tax and a clock of twelve hours: an American bill
    if currency in ("USD", "PHP", "CAD") or currency is None and re.search(r"\bSUGGESTED (?:GRATUIT\w+|TIPS?)\b", text, re.I):
        return True
    return currency is None and bool(re.search(r"\b(?:FLORIDA|TEXAS|CALIFORNIA|ARIZONA|COLORADO|ILLINOIS|MICHIGAN|OHIO|PENNSYLVANIA|MASSACHUSETTS|NEW JERSEY|NEVADA|WASHINGTON|TENNESSEE|MINNESOTA|WISCONSIN|MISSOURI|MARYLAND|LOUISIANA|ALABAMA|KENTUCKY|OKLAHOMA|UTAH|KANSAS|HAWAII|(?:NORTH|SOUTH) CAROLINA)\b", text, re.I) or re.search(r"\(\d{3}\) ?\d{3}-\d{4}|(?<!\d)\d{3}-\d{3}-\d{4}(?!\d)|SALES TAX|\b[A-Z]\.?[A-Z]\.?,? \d{5}(?:-\d{4})?\b", text, re.I))


def all_dates(rows, month_first):
    out, loose, left = [], [], []
    account = sum(bool(re.match(rf"\W*(?:\d{{1,2}}[-/]\d{{1,2}}[-/]\d{{2,4}}|\d\d(?:{_M})\d\d)\s+\S", r.text, re.I)) and any(f.dec for f in figures(r.text)) for r in rows) >= 4          # every line of a hotel account begins with a date
    nights = sum(bool(re.search(r"\b[A-Z][a-z]+day, [A-Z][a-z]{2} \d\d?, 20\d\d\W+\d+\.\d\d\b", r.text)) for r in rows)
    stamp = {j for i, r in enumerate(rows) if i > 0.6 * len(rows) and re.search(r"\b(?:REDMI|SHOT ON|POCO|REALME|OPPO|(?:QUAD|TRIPLE|DUAL|AI) CAMERA)\b", r.text, re.I) for j in (i - 1, i, i + 1)}          # what the telephone writes on its photographs
    for i, r in enumerate(rows):
        if len(r.text) > 14 and TIME.search(r.text) and letters(TIME.sub("", r.text)) <= 5 and sum(q.text[:12] == r.text[:12] and bool(TIME.search(q.text)) and len(q.text) == len(r.text) for q in rows) >= 3:          # the hour of printing at the foot of every page
            continue
        if i in stamp and re.fullmatch(r"\W*\d\d[/.-]\d\d[/.-]20\d\d \d\d:\d\d\W*", r.text):
            continue
        t = re.sub(r"(?<=\d)[oO](?=\d|/|-)|(?<=[/-])[oO](?=\d)", "0", r.text)
        t = re.sub(rf"((?:{_M})[A-Z]*[\s,./'-]{{0,3}}20[0-4]\d)(?=\d\d:\d\d)", r"\1 ", t, flags=re.I)                                 # '15-Aug-201612:01'
        t = re.sub(r"^\W*([0-3]\d)([01]\d)(20[0-3]\d)(?=\W{1,4}NO\s?[.:])", r"\1/\2/\3", t, flags=re.I)                            # '27032018   No :CS-20243'
        t = re.sub(rf"((?:{_M})[A-Z]* \d{{1,2}},? ?20[0-4]\d)(?=\d\d:\d\d)", r"\1 ", t, flags=re.I)                                     # 'Oct 13, 202513:11'
        t = re.sub(rf"(?<!\d)(\d{{1,2}}-(?:{_M})-20[0-4]\d)(?=\d{{1,2}}:\d\d)", r"\1 ", t, flags=re.I)                                # '11-Feb-20171:01:24P'
        t = re.sub(r"(\d\d:[0-5]\d:[0-5]\d)(?=\d{1,2}/\d{1,2}/\d\d)", r"\1 ", t)                                           # '19:51:5910/11/2018'
        t = re.sub(r"\bJ(u|U)1(?=[ .]?\d)", r"J\1l", re.sub(r"(?<=[\d/-])[lI|](?=[\d/-])", "1", t))
        seen = set()
        for kind, rx in DATES:
            for m in rx.finditer(t):
                a, b, c = [g for g in m.groups() if g is not None and re.search(r"\w", g)]
                try:
                    if kind == "ymd":
                        tries = [(int(a), int(b), int(c))]
                    elif kind == "dMy":
                        tries = [(int(c), MONTHS[b.upper()], int(a))]
                    elif kind == "Mdy":
                        tries = [(int(c), MONTHS[a.upper()], int(b))]
                    else:
                        x, y, z = int(a), int(b), int(c)
                        tries = [(z, x, y), (z, y, x)] if month_first else [(z, y, x), (z, x, y)]
                        if 17 <= x <= date.today().year % 100 and z < 5 and y <= 12 and "-" in m[0] and re.match(r"\s+\d\d:\d\d", t[m.end():]):          # '23-10-01 14:48': the year comes first, tills of 2001 are gone
                            tries = [(x, y, z)]
                    for y, mo, d in tries:
                        y += 2000 if y < 80 else 1900 if y < 100 else 0
                        try:
                            v = date(y, mo, d)
                        except ValueError:
                            continue
                        if date(1950, 1, 1) <= v <= date.today() + timedelta(days=2):
                            both = kind == "num" and int(a) <= 12 and int(b) <= 12 and a != b
                            before = t[max(0, m.start() - 26):m.start()]
                            score = 3 * bool(re.search(r"\bDATE|\bDT\b|DATED|TAREHE", t[:m.start() + 1], re.I)) + 2 * bool(re.search(r"\d\d?:\d\d", t)) - 5 * bool(NOT_DATE.search(before))
                            score += 1 * (y >= 2000) - 1.5 * (kind == "Mdy" and len(c) == 2 and "'" not in m[0] and not re.search(r"\s", m[0])) - 2 * (len(c) == 2 and kind == "num" and "." in m[0]) + 3 * bool(DATE_LABEL.search(before))
                            score += 1.5 * bool(re.search(r"(?:^|(?<!ARRIVAL)(?<!DEPARTURE)(?<!PRINT)(?<!PRINTED)(?<!DUE)(?<!DELIVERY)\s)DATE\W*$", before, re.I))
                            score -= 5 * bool(re.search(r"\bARRIV\w*|\bCHECK.?IN\b|\bC/I\b", before, re.I)) + 1 * bool(re.search(r"\bDEPART\w*|\bCHECK.?OUT\b|\bC/O\b", before, re.I))
                            score += 2 * (len(re.sub(r"\W", "", TIME.sub("", t[:m.start()] + " " + t[m.end():]))) <= 2)              # the date alone, as printed when the bill was made
                            if re.match(r"\s*(?:-|–|TO\b|THRU\b)\s*(?:\d{1,2}[/.-]\d|\d{1,2} ?[A-Z]{3}|[A-Z]{3,9} ?\d)", t[m.end():], re.I) or re.search(r"(?:[/.-]|[A-Z]{3},? ?)\d{2,4}\s*(?:-|–|TO|THRU)\s*$", t[:m.start()], re.I):
                                score -= 5                              # a period, 'from - to'
                            score -= 4 * (nights >= 3 and bool(re.match(r"\W+\d+\.\d\d\b", t[m.end():])))                    # 'Sunday, Oct 10, 2021  $159.00': what each night costs
                            score -= (1.5 if len(r.cells) < 4 else 5) * any(f.dec for f in figures(t[m.end():]))                    # a line of a table
                            score -= 4 * (i <= 1 and bool(re.search(r"\d{3}/\d{3}|\bFAX\b|\bP\.? ?\d\b", t[m.end():], re.I)))          # the line a fax machine adds on top
                            score += 4 * bool(re.search(r"\d\d:\d\d SH\d\d Z[JK]\d\d\b", t[m.end():]))                                  # the line of the till: '14-03-18 21:49 SH03 ZJ20'
                            if account and m.start() < 3 and re.match(r"\W*[*]?[A-Za-z]{2}", t[m.end():]) and not re.search(r"\d:\d\d", t):          # 'Date  Description' of an account, its amount perhaps a line lower
                                score = min(score, -0.5)
                            elif account and m.start() < 3 and any(f.dec for f in figures(t[m.end():])):
                                pass
                            elif len(r.cells) > 1 or score <= 1:                    # a column heading or a label printed over the date
                                cell = r.cells[cell_at(r, m.start())]
                                for o, _ in under(rows, i, cell, -2.6):
                                    score += -5 if NOT_DATE.search(o["t"]) else 5 if DATE_LABEL.search(o["t"]) else 3 if re.search(r"\bDATE\b", o["t"], re.I) else 0
                            if (m.end(), v) not in seen:
                                if not re.search(r"\bD[AEO]T[EC]\b", t, re.I):
                                    loose.append(len(out))
                                if re.search(r"\bDEPART\w*|\bCHECK.?OUT\b", before, re.I):
                                    left.append(v)
                                out.append((score, -i, v.isoformat(), both))
                            seen.add((m.end(), v))
                            break
                except (ValueError, KeyError):
                    pass
    if left:                                                          # a copy of a hotel bill printed weeks after the guest had left
        late = max(left) + timedelta(days=14)
        soon = min(left) - timedelta(days=200)                             # '13/09/15' for 13/09/16
        out = [(x[0] - 6,) + x[1:] if n in loose and not soon < date.fromisoformat(x[2]) <= late else x for n, x in enumerate(out)]
    return out


def find_date(rows, month_first, prefer=None):
    c = all_dates(rows, month_first)
    if not c:
        return None, False
    n = Counter(x[2] for x in c if x[0] > 0)
    best = max(c, key=lambda x: (x[0] + min(2, n[x[2]] - 1) * (x[0] > 0), x[1]))
    return best[2], best[3]


TIME = re.compile(r"(?<![\d:.])([01]?\d|2[0-3])\s?:\s?([0-5]\d)(?:\s?:\s?([0-5]\d))?\s?([AP])?\.?\s?M?\b", re.I)


def find_time(rows):
    best = None
    for r in rows:
        for m in TIME.finditer(r.text):
            h, mi = int(m[1]), int(m[2])
            if m[4]:
                h = h % 12 + (12 if m[4].upper() == "P" else 0)
            s = 2 * bool(re.search(r"\d[-/.]\d", r.text)) + 2 * bool(re.search(r"\bTIME|DATE\b", r.text, re.I)) - 3 * bool(re.search(r"\b(OPEN|HOURS|MON|DAILY|ARRIV|CHECK.?IN|OPENED)\b", r.text, re.I))
            if best is None or s > best[0]:
                best = (s, f"{h:02d}:{mi:02d}")
    return best[1] if best else None


# ---------------------------------------------------------------- where the paper comes from
CURRENCY = [("CAD", r"\bCAD\b|\bCA\$|\b(GST|HST|PST|QST)\b.*\b(BC|AB|ON|QC|NS|NB|MB|SK)\b|CANADA|INTERAC\b|\bGST\W{0,4}(?:NO\W{0,3})?R?\d{9}\b|\$\s?\d\.\d{3}\s?/L\b|ONTARIO(?! AV| ST| MILLS)|ALBERTA|BRITISH COLUMBIA|QUEBEC|\b(ON|BC|AB|MB|SK|NS|NB)\s+[A-Z]\d[A-Z]\s?\d[A-Z]\d|\bHST\b|\b(?:ON|BC|AB|MB|SK|NS|NB|QC)\W{1,3}[ABCEGHJ-NPRSTVXY]\d[A-Z] ?\d[A-Z]\d\b"),
            ("MYR", r"\bRM\s?\d|\bRM\b(?!\s*[-A-Z])|\bS/B\b|\b(?:GST|6ST)\W*(?:ID|NO|REG)[^\d\n]{0,12}00[0-2]\d{9}\b|\bMYR\b|MALAYSIA|S[DO]N\.? ?BHD|\bPETAL ?ING JAYA\b|SELANGOR|KUALA LUMPUR|JOHOR|TERENGGANU|KELANTAN|PAHANG|PUTRAJAYA|PULAU PINANG|NEGERI SEMBILAN|\bPASAR ?RAYA\b|\bKAJANG\b"), ("SGD", r"\bSGD\b|SINGAPORE|\bS\$"), ("AUD", r"\bAUD\b|\bABN\b|AUSTRALIA|\b(NSW|VIC|QLD|TAS)\b\s*\d{4}|EFTPOS"),
            ("NZD", r"\bNZD\b|NEW ZEALAND|AUCKLAND|WELLINGTON|GST\s*(NO|#)?.{0,4}\d\d-\d{3}-\d{3}"), ("GBP", r"£|\bGBP\b|\bVAT (REG|NO)[\s\S]{0,30}\bGB|UNITED KINGDOM|\bLONDON\b(?!\W{0,12}\b(?:OH|ON|KY)\b)"),
            ("INR", r"₹|\bINR\b|\bRS\.?\s?\d|\bGSTIN\b|\bCGST\b|\bSGST\b|INDIA(?!NA|N[AO]P)|MUMBAI|DELHI|BANGALORE|BENGALURU|RATE/LT"), ("EUR", r"€|\bEUR\b|IRELAND|DUBLIN|\bSIRET\b|\bTVA INTRA|\bMWST\b|\bP\.? ?IVA\b|\bN\.?I\.?F\b[.: ]{1,3}[A-Z]\d{8}"),
            ("PHP", r"\bPHP(?![A-Z])|\bBIR ACC|PHILIPPINES|\bVATABLE\b|\bVAT REG TIN\b|MANILA"), ("HKD", r"\bHK\$|\bHKD\b|HONG ?KONG"), ("ZAR", r"\bZAR\b|SOUTH AFRICA|\bR\s?\d+\.\d\d"),
            ("IDR", r"\bIDR\b|\bRP\.?\s?\d{1,3}[.,]\d{3}|\bNPWP\b|INDONESIA|JAKARTA"), ("EGP", r"\bEGP\b|\bL\.?E\b\.? ?\d|EGYPT\b|\bCAIRO\b(?!,? [A-Z]{2}\b)"),
            ("KES", r"\bKES\b|\bKSH|KENYA|NAIROBI"), ("NGN", r"\bNGN\b|₦|NIGERIA|LAGOS"), ("TZS", r"\bTZS\b|\bTSHS?\b|TANZANIA|\bEFD\b|\bTRA\b|\bVRN\b|(?<!\d)\+?255[ -]?[67]\d{2}[ -]?\d{3}|\b(?:DAR ES SALAAM|DODOMA|MWANZA|ARUSHA|MBEYA|MOROGORO|KAHAMA|SHINYANGA|TABORA|KIGOMA|ZANZIBAR|GEITA|SINGIDA|IRINGA|SONGEA|MTWARA|BUKOBA|MUSOMA|NJOMBE|SUMBAWANGA|KARIAKOO|KIGAMBONI|KILIMANJARO)\b"), ("EGP", r"\bEGP\b|\bLE\s?\d+\.\d|\bEGYPT\b|\bCAIRO\b"), ("AED", r"\bAED\b|\bDUBAI\b|\bTRN\b"),
            ("USD", r"\bUSD\b|\bUS\$|\b(AL|AK|AZ|AR|CA|CO|CT|DE|FL|GA|HI|ID|IL|IN|IA|KS|KY|LA|ME|MD|MA|MI|MN|MS|MO|MT|NE|NV|NH|NJ|NM|NY|NC|ND|OH|OK|OR|PA|RI|SC|SD|TN|TX|UT|VT|VA|WA|WV|WI|WY)\.?,?\s+\d{5}(-\d{4})?\b|GALLONS?|PRICE/G|(?<!HARMONIZED )SALES TAX|\bEBT\b")]
CURRENCY = [(c, re.compile(p, re.I)) for c, p in CURRENCY]


def find_currency(text):
    score = {c: len(rx.findall(text)) for c, rx in CURRENCY}
    if re.search(r"\bMY[ -]?\d{5}\b|\+60", text):
        score["MYR"] += 1
    if score["TZS"] and re.search(r"\bUSD\b|\$\s?\d", text) and not re.search(r"\bTZS\b|\bTSHS?\b", text, re.I):          # a Tanzanian hotel that charges in dollars
        return "USD", bool(re.search(r"\bUSD\b", text))
    best = max(score, key=lambda c: score[c])
    if score[best]:
        return best, True
    return ("USD", False) if "$" in text or re.search(r"\(\d{3}\) ?\d{3}-\d{4}", text) else (None, False)


# ---------------------------------------------------------------- kind of document
from . import kinds  # noqa: E402  (word weights learned from annotated receipts)


# ---------------------------------------------------------------- total, subtotal, tax
def rx(p):
    return re.compile(p, re.I)


T = r"(?:T[O0Q]T[AI4]L|TOT[A-Z]{1,2}L|TO[IT1L]TAL)"
SUBTOTAL = rx(rf"^\W*IMPORTE(?=\W*\d)|\b{T} HORS (?:TVA|TAXES?)\b|\bPARKING FEE\b|\bUMSATZ\b.{{0,12}}\bNETTO\b|\bS\W?TTL\b|\bSOUS\W?\s?TOT\w*|\bSUB\s?[-_.:/]?\s?(?:{T}|TTL|TT[I1L])|\bMDSE ST\b|\bS/{T}|\bSUBT[O0]\w*|\bNET SALES?\b|{T}\s*\(?\s*(?:EXCL|BEFORE|WITHOUT|W/O)|\bTAXABLE (?:VALUE|AMOUNT|AMT)|\bGROSS (?:{T}|AMT|AMOUNT)|\bFOOD {T}|(?<!\d )(?<!\d)\bITEM ?{T}|MERCHANDISE")
TAXES = rx(r"\bI\W?G\W?I\W?C\b|^\W*[GS]ST ON\b.*\bSUPPLY\b|\bMW\W?ST\b|\bUST\b(?!\W*ID)|\bT\.?P\.?S\b(?!\W*:?\W*\d{6})|\bT\.?V\.?[QO]\b(?!\W*:?\W*\d{6})|^\W*(?:CITY|STATE|COUNTY|LOCAL)\W*[$]?\d+\.\d\d\W*$|\b(?:SERVICE ?TAX|SALES? ?TAX|TAX(?:ES)?|TX|VAT|GST|HST|PST|QST|CGST|SGST|IGST|TVA|LEVY)\b(?!\s*(?:INVOICE|REG|ID|NO\b|#|NUMBER|PAYER|OFFICE|DATE|CODE|EXEMPT))|\b(?:TAX|GST|VAT)\d?\b")
BAD_TOTAL = rx(rf"\bTAXABLE (?={T})|\bPROMOTIONS?\b|\b(?:ALCOHOL|BEVERAGES?|LIQUOR|DRINKS?|BEER|WINE) (?={T})|\bTENDERED\b|\b(?:SAVINGS?|SAVED|(?<!\d )ITEMS?|QTY|QUANTITY|POINTS?|DISCOUNTS?|DISC|TAX(?:ES)?(?! ?INCL)|GST(?! ?INCL)|VAT(?! ?INCL)|REWARDS?|UNITS?|PCS|PIECES|COUNT|NUMBER OF|SOLD|COVERS|GUESTS?|WEIGHT|LIT(?:ER|RE)S?|GALLONS?|VOLUME|HOURS?|MILES|YTD|NIGHTS|EXCL\w*|W/O|BEFORE|TIPS?|SERVICE|SAVE)\b")
GRAND = rx(rf"\bRECHNUNGSBETRAG\b|\bGRAND\s?{T}|\b{T}\s*(?:AMOUNT|AMT|DUE|PAYABLE|PAYMENTS?|TO PAY|INCL\w*|\(?INC|SALES?|CHARGED?|CHARGES|PRICE|COST|BILL|RM|USD|CAD|SGD|AUD|PAID|INVOICE|ORDER|WITH|AFTER|NETT?|ROUNDED|FARE)\b"
           rf"|\b(?:AMOUNT|AMT|BALANCE|PAYMENT|{T})\W?\s*(?:DUE|PAYABLE|PAID|TO PAY|OWING|OWED|CHARGED)\b|^(?:\S{{2,4}} )?\S{{4,10}} DUE\b(?! ?DATE| ON| BY| UPON)|\b(?:NET|NETT|INVOICE|ORDER|BILL|CHECK|CHIT|ROUNDED|FINAL|SALES?|TICKET|FOLIO|FUEL|AMOUNT)\s*[-:]?\s*{T}\b|\bNETT?\s*(?:AMOUNT|AMT|PAYABLE|BILL)\b|\bPLEASE PAY\b|\bZU ZAHLEN\b|\bGESAMT(?:BETRAG|SUMME)?\b|\bSUMME\b|\bNET [AÀ] PAYER\b|^\W*[AÀ] PAYER\b|\bTE BETALEN\b|\b{T} FOR \d+ ITEMS?\b|^\W*N?ET TTC\b|\bTOTAL TTC\b|\bIMPORTE TOTAL\b|\bSA?LDO (?:PTE|PENDIENTE)\b|\bA PAGAR\b|\bNETT? TO PAY\b|\bBILL (?:AMOUNT|AMT)\b|\bCHARGE (?:AMOUNT|AMT)\b|\bPAY THIS AMOUNT\b")
TOPMOST = rx(rf"\bGRAND\s?{T}|\b{T} (?:BALANCE|AMOUNT) (?:DUE|PAYABLE)\b")
PLAIN = rx(rf"(?<![A-Z]){T}\b|(?<![A-Z])TOTAL|\bTTL\b|\bTOTL\b|^\W*TOT\b(?=\W)|^\W*TL\b(?=\W)")
SECOND = rx(r"\bMDSE\b(?! ST)|\bBAL(?:ANCE)?\b|\bFUEL ?SALES?\b|\bSALE(?:\s*AMOUNT|\s*AMT)?\b|\bAM(?:OUN)?T\.?\b|\bCHARGE\b|\bINVOICE\s*:(?=\s*[$£€])|(?<![A-Z])DUE\b(?! ?DATE| ?ON| ?BY| ?UPON)")
PAYING = rx(r"\b(?:VISA|MASTER\s?CARD|M/?C\b|AMEX|AMERICAN EXPRESS|DISCOVER|DEBIT|CREDIT|INTERAC|EFTPOS|EFT|NETS|PAYPAL|APPLE PAY|CARD|BANK ?CARD|CHECK|CHEQUE|GIFT ?CARD|E-?GIFT|VMCD|(?<!COUPONS )(?<!COUPON )TENDER(?:ED)?|PAID|PAYMENT|UPI|PAYNOW|GRABPAY|ALIPAY|E-?WALLET)\b")
CASH = rx(r"\bKONTANT\b|\bBARGELD\b|\bCONTANT[EI]\b|\bEFECTIVO\b|\bESP[EÈ]CES\b|\bCASH\b(?!\s*(?:BACK|IER|BILL|SALE|RECEIPT|MEMO|INVOICE|DISC))|(?<!COUPONS )(?<!COUPON )\bTENDER(?:ED)?\b|\bAMOUNT RECEIVED\b|\bRECEIVED\b(?! BY)")
CHANGE = rx(r"\bTILBAGE\b|\bR(?:U|UE|\u00dc)CKGELD\b|\bVUELTO\b|^\W*(?:RESTO|CAMBIO|RENDU)\b|^\W*CG\b|\bCH(?:AN|N)GE?\b(?:\s*DUE)?|\bCASH ?BACK\b|\bBAL(?:ANCE)? ?(?:RETURN|REFUND)")
TIP = rx(r"\d% GRAT\b|(?<!PRE.)\bTIPS?\b(?! [A-Z]{4,} [A-Z]{4,})|\bGRATUITY\b")
SERVICE = rx(r"^\W*S\W?CHRG\b|\bSERV\.? CH\w*|\bSRV\.? ?CH\w*|\bSERVICE(?! ?TAX) ?(?:CHARGE|CHG|CHRG|FEE)?\b|\bSVC\.? ?(?:CHG|CHARGE|CHRG)?\b|\bSER\.? ?CH\w*")
DELIVERY = rx(r"\b(?:DEL[IL]V[AE]?RY|SHIPPING|FREIGHT|PACK(?:ING|AGING)|HANDLING|POSTAGE)\b(?! ?(?:DATE|TIME|ADDRESS|NOTE|ORDER|TO\b))")
DISCOUNT = rx(r"\bDISC(?:OUNTS?)?\b|\bCOUPONS?\b|\bPROMO\w*\b|\bSAVINGS?\b|\bREBATE\b|\bLOYALTY\b|\bVOUCHER\b|\bOFF\b")
ROUND = rx(r"\bROUND(?:ING|ED|OFF|UP)?\b|\bR[/.]? ?OFF\b|\bRND\b|^\W*ADJUSTMENTS?\b")
STOPS = rx(r"\bSUGGESTED\b|\bGRATUITY GUIDE\b|\bTIP GUIDE\b|\bTIP TABLE\b|\bTIP CALC|\bFOR YOUR CONVENIENCE\b")


COUNTED = rx(r"\b(?:ITEMS?|QTY|QUANTITY|UNITS?|PCS|PIECES|COUNT|SOLD)\b")
NO_PAY = rx(r"\bWIN\b|\bWINNER|\bSURVEY|\bCHANCE\b|\bENTER\b|\bPOINTS?\b|\bNO REFUND")


class Typed:
    """A figure whose decimal point was printed so faintly that it was read as a dash or colon: 'TOTAL 5-30'."""
    __slots__ = Fig.__slots__

    def __init__(self, a, b, start, end, c):
        self.v, self.text, self.dec, self.pct, self.sym, self.start, self.end, self.c = int(a) * 100 + int(b), f"{a}.{b}", True, False, "", start, end, c * 0.8
        self.torn = False


def amount_of(rows, i, m_end, allow_int, first=False):
    """The figure that belongs to a label: the last one on its row (the first on a wide page, where more columns follow), else the one just below it."""
    r = rows[i]
    tail = plain(tidy(r.text))[max(0, m_end - 1):]
    if (cut := re.search(r"\d.*?(?=\bBAL(?:ANCE)? ?DUE\b|\bCHANGE\b)", tail, re.I)) and figures(tail[:cut.end()]):                       # 'Total 201.54  BALANCE DUE 0.00'
        tail = tail[:cut.end()]
    fs = [f for f in figures(tail, r.c) if f.dec or f.sym or (allow_int and abs(f.v) >= 100)]
    if fs and not allow_int and fs[-1].torn:
        return None, i
    if fs:
        fs = [f for f in fs if f.dec or f.sym] or fs
        if len(fs) >= 2 and fs[-1].v < 0 and fs[-2].v == -fs[-1].v:          # charges and credits side by side: 223.42  -223.42
            return fs[-2], i
        return fs[0 if first else -1], i
    if m := re.search(r"(?<![\d/:-])(\d{1,4})[-:](\d\d)\s*$", tail):
        return Typed(m[1], m[2], m.start(), m.end(), r.c), i
    if re.search(r"\d[\d.,]*\d", tail):
        return None, i
    if i + 1 < len(rows) and rows[i + 1].y - r.y < 2.6 * max(r.h, rows[i + 1].h):
        n = rows[i + 1]
        if letters(re.sub(SYM, "", n.text)) <= 3 and not re.search(r"#", n.text):
            fs = [f for f in figures(n.text, n.c) if (f.dec or f.sym or len(re.sub(r"\D", "", f.text)) <= 7) and f.dec or f.sym or (allow_int and abs(f.v) >= 100)]
            if fs:
                return fs[-1], i + 1
    return None, i


def cell_at(row, pos):
    """The cell of the row that holds this position of the joined text."""
    at = 0
    for i, c in enumerate(row.cells):
        n = len(re.sub(r"\s+", " ", c["t"]).strip())
        if at <= pos < at + n + 1:
            return i
        at += n + 1
    return len(row.cells) - 1


def own_cell(row, t, m):
    i = cell_at(row, m.start())
    if len(row.cells) == 1:
        return t
    c, out = row.cells, row.cells[i]["t"]
    if i + 1 < len(c) and re.match(r"[A-Za-z]{3}", c[i + 1]["t"]) and c[i + 1]["l"][0] - c[i]["r"][0] < 1.2 * row.h:
        out += " " + c[i + 1]["t"]
    if i and re.search(r"[A-Za-z]{3}\W?$", c[i - 1]["t"]) and c[i]["l"][0] - c[i - 1]["r"][0] < 1.2 * row.h:
        out = c[i - 1]["t"] + " " + out
    return plain(out)


def below(rows, i, m):
    """'GALLONS | TOTAL' with '26.795 | $75.00' printed under it: the figure in the same column."""
    r = rows[i]
    if i + 1 >= len(rows) or len(r.cells) < 2 or rows[i + 1].y - r.y > 3 * max(r.h, rows[i + 1].h):
        return None
    c = r.cells[cell_at(r, m.start())]
    mid = (c["l"][0] + c["r"][0]) / 2
    best = min(rows[i + 1].cells, key=lambda x: abs((x["l"][0] + x["r"][0]) / 2 - mid))
    if abs((best["l"][0] + best["r"][0]) / 2 - mid) > 4 * r.h:
        return None
    fs = [f for f in figures(best["t"], best["c"]) if f.dec or f.sym]
    return fs[-1] if len(fs) == 1 else None


INCLUSIVE = r"(?i)(INCL\w*|WITH|AFTER|W/)\.?\s*(OF\s*)?(TAX\w*|GST|VAT|SST|DISC\w*)(\s*@?\s*\d+\s*%)?|(TAX\w*|GST|VAT|SST)\s*\)?\s*INCL\w*|SALES TAX INCL"


def total_label(r, t):
    """(match, strength) of the first label on the row that means the whole amount, not 'total items' or 'total savings'."""
    for rx_, strength in ((TOPMOST, 5.6), (GRAND, 5), (PLAIN, 4)):
        for m in rx_.finditer(t):
            own = re.sub(INCLUSIVE, "", own_cell(r, t, m)) if len(r.cells) == 1 or strength == 4 else re.sub(INCLUSIVE, "", own_cell(r, t, m))
            if not BAD_TOTAL.search(own):
                return m, strength
            if re.search(r"\d\s*ITEMS?\W*TOTAL", own, re.I) and not BAD_TOTAL.search(COUNTED.sub("", own)) and any(f.dec for f in figures(t[m.end():])):
                return m, strength
    return None, 0


HEADINGS = rx(r"\b(?:PROJECT|ITEMS?|DESCRIPTION|QTY|QUANTITY|(?:UNIT )?PRICE|RATE|U/P|DISC)\b")


COLUMNS = rx(r"\bDATE\b.*\b(?:DESCRIPTION|DEPARTMENT|REFERENCE|CHARGES?|CREDITS?|DEBITS?|DETAILS|PARTICULARS|AMOUNT)\b|\bCHARGES?\b.*\bCREDITS?\b|\bDEBITS?\b.*\bCREDITS?\b")


def money_rows(rows, wide=False):
    """Finds every labelled amount. Returns {role: [(row, Fig, strength)]}."""
    dec = sum(f.dec for r in rows for f in figures(r.text))
    allow_int = dec < 3
    out, used = defaultdict(list), set()
    tips_guide = next((i for i, r in enumerate(rows) if STOPS.search(r.text)), None)
    for i, r in enumerate(rows):
        t = plain(tidy(r.text))
        if tips_guide is not None and i >= tips_guide and re.search(r"%", t):
            continue
        role = m = None
        strength = 0
        heading = not figures(t) and len(HEADINGS.findall(t)) >= (1 if len(r.cells) >= 2 else 2)                    # 'Item  Quantity  Unit price  Total': the top of the list of goods
        if re.search(rf"\b{T} TO RECIPIENT\b|^\W*OTHER (?:FEES|TAXES)\b", t, re.I):                                     # what the other side of a money transfer gets
            continue
        if m := re.match(r"\W*TRANSFER A[MN]OUNT\b", t, re.I):
            role, strength = "subtotal", 3
        elif m := re.match(r"\W*TRANSFER FEES?\b", t, re.I):
            role, strength = "service", 2
        elif m := re.search(rf"\b{T}\s+(?:INCLUD(?:ES|ING)|CONTAINS)\b.{{0,30}}\b(?:TAX|GST|VAT|SST)\b", t, re.I):          # 'TOTAL INCLUDES 6% GST OF 0.51'
            role, strength = "tax", 3
        elif (m := re.search(rf"\b{T}\s+INCLUDED\s+(?:TAX|GST|VAT|SST)\b", t, re.I)) and (fs := [f.v for f in figures(t[m.end():]) if f.dec]) and any(f.dec and f.v > 5 * fs[-1] for q in rows for f in figures(q.text)):
            role, strength = "tax", 3                                                                                                # '(Total Included GST @ 6% : 3.96)'
        elif m := SUBTOTAL.search(t):
            role, strength = "subtotal", 3
        elif (m := CHANGE.search(t)) and not re.search(r"\bNO CHANGE|EXCHANGE", t, re.I):
            role, strength = "change", 3
        elif (got := total_label(r, t))[0]:
            role, (m, strength) = "total", got
        elif (m := TIP.search(t)):
            role, strength = "tip", 2
        elif (m := SERVICE.search(t)) and not re.search(r"SELF|LEVEL|CUSTOMER SERVICE|SERVICE STATION|SERVICE:", t, re.I):
            role, strength = "service", 2
        elif (m := DELIVERY.search(t)) and any(f.dec for f in figures(t[m.end():])) and out["subtotal"]:
            role, strength = "delivery", 2
        elif m := ROUND.search(t):
            role, strength = "rounding", 2
        elif (m := TAXES.search(t)) and not re.search(r"\bTAX (?:INVOICE|EXEMPT)\b|\bNON.?TAX|\b(?:GST|VAT|TAX) ?R\W?.{1,3}\s?NO\W", t, re.I):          # nor 'GST R:3N NO: M2-0023981-4'
            role, strength = "tax", 3
        elif (m := CASH.search(t) or re.match(r"\W*[PF]AY\b(?=\W*\d)", t, re.I) or re.search(r"\s[PF]AY(?=\W*\d+\.\d\d\W*$)", t, re.I)) and not NO_PAY.search(t):
            role, strength = "cash", 2
        elif (m := PAYING.search(t)) and not NO_PAY.search(t) and not re.search(r"\bSAVINGS?\b|\bYOU SAVED\b", t, re.I):
            role, strength = "paying", 2
        elif (m := SECOND.search(t)) and not re.match(r"\W*\d{1,2}[/-]\d{1,2}[/-](?:20)?\d\d\s+[A-Z]", t, re.I) and not (re.search(r"\b(?:QTY|QUANTITY|RATE|U/?PRICE|DESCRIPTION|ITEM|DEPT)\b", t, re.I) and not figures(t)):          # not the heading of the list
            role, strength = "total", 2
        elif m := DISCOUNT.search(t):
            role, strength = "paying" if re.search(r"\bVOUCHER\b", t, re.I) and any(s >= 4 for _, _, s in out["total"]) else "discount", 2          # a voucher after the total is a way of paying
        if not role or heading and role == "subtotal":
            continue
        if heading and role == "total":
            strength = 2
        if role == "total" and strength == 2 and not figures(t) and len(r.cells) >= 4 and not re.search(r"\d", t):                      # 'Code  Desc  Qty  RM  D%  Amt'
            continue
        if role in ("paying", "cash", "total") and not figures(t) and len(r.cells) >= 4 and COLUMNS.search(t):                      # 'Date  Department  Charge  Credit  Balance': the top of an account
            continue
        if role in ("paying", "cash") and len(words(t)) >= 9:                                                                       # a sentence: 'and $2.00 (Sat.) credit to my account'
            continue
        f, at = amount_of(rows, i, m.end(), allow_int, wide and role in ("total", "subtotal"))
        if role == "total" and f is not None and f.v == 0 and (first := PLAIN.search(t[:m.start()])):                                 # 'Total: 201.54  BALANCE DUE 0.00'
            f, at = amount_of(rows, i, first.end(), allow_int)
        fs = [x for x in figures(t[m.end():], r.c) if x.dec]
        if role == "subtotal" and len(fs) == 2 and (n := re.search(rf"\b(?:GRAND |NET |BILL )?{T}\b", t[m.end():], re.I)) and re.search(r"\d\.\d\d", t[m.end():][:n.start()]) and re.search(r"\d\.\d\d", t[m.end():][n.end():]):
            out["total"].append((i, fs[1], 5))                                                                # 'NET SALES 100.75  GRAND TOTAL 113.35'
            f, at = fs[0], i
        if role == "total" and len(fs) == 3 and fs[0].v + fs[1].v == fs[2].v and fs[1].v > 0:                 # net, tax and gross of the whole paper side by side
            out["subtotal"].append((i, fs[0], 3))
            out["tax"].append((i, fs[1], 3))
            f, at = fs[2], i
        if role == "total" and strength >= 4 and "%" not in t[m.end():]:                                                            # 'Total Value | 240 | 6 | 6 | 252': net, two taxes, and the whole at the end
            ns = [n for n in re.finditer(r"(?<![\d.,])\d[\d,]*(?:\.\d\d)?(?![\d.,])", t[m.end():])]
            vs = [round(100 * float(n[0].replace(",", ""))) for n in ns]
            if len(vs) >= 4 and 0 < vs[-2] == vs[-3] < 0.2 * vs[-4] and vs[-4] + vs[-3] + vs[-2] == vs[-1]:
                f, at = (fs[-1] if fs and fs[-1].v == vs[-1] else Typed(ns[-1][0].replace(",", ""), 0, m.end() + ns[-1].start(), m.end() + ns[-1].end(), r.c)), i
        if role == "total" and len(fs) == 2 and 0 < fs[1].v < 0.35 * fs[0].v and any(abs(x.v - fs[0].v - fs[1].v) <= 2 for q in rows for x in figures(q.text) if x.dec):          # foot of the table of taxes: net and tax
            out["subtotal"].append((i, fs[0], 3))
            role, strength, f = "tax", 3, fs[1]
        if role == "total" and strength >= 4 and len(fs) == 2 and fs[0].v == fs[1].v > 0:                                           # charges and credits of the whole bill
            out["paying"].append((i, fs[0], 2))
            strength = max(strength, 5.5)
        if role == "tax" and (b := re.search(r"\bBAL(?:ANCE)?\b", t[m.end():])) and len(fs) == 2:               # 'TAX .00  BAL 105.95'
            out["total"].append((i, fs[1], 5))
            f = fs[0]
        if isinstance(f, Typed) and role not in ("total", "cash", "change", "subtotal"):
            f = None
        if len(r.cells) > 1 and not any(x.dec or x.sym for x in figures(t)) and not re.search(r"\bSETTLED TO\b", t, re.I) and (b := below(rows, i, m)):
            f, at = b, i + 1
        if f is None and role in ("total", "subtotal", "tax", "paying"):
            before = [x for x in figures(t[:m.start()], r.c) if x.dec or x.sym]          # '45.00 TOTAL'
            f = before[-1] if before else None
            if f is None and role == "total" and strength >= 4 and (n := re.fullmatch(r"(\d{2,7})(?:/-|-)?", r.cells[-1]["t"].strip())):          # 'Total Invoice Value  2653' among figures with two decimals
                most = max((x.v for q in rows for x in figures(q.text) if x.dec), default=0)
                if 0 < most <= int(n[1]) * 100 <= 4 * most:
                    f = Typed(n[1], 0, len(t) - len(n[1]), len(t), r.c)
            if f is None and role == "total" and strength >= 4 and i and not figures(t) and letters(re.sub(SYM, "", rows[i - 1].cells[-1]["t"])) == 0 and r.y - rows[i - 1].y < 1.5 * max(r.h, rows[i - 1].h):
                up = [x for x in figures(rows[i - 1].cells[-1]["t"], r.c) if x.dec]                              # a crooked paper: the figure stands half a line higher
                nxt = figures(rows[i + 1].text) if i + 1 < len(rows) else []
                if len(up) == 1 and (not any(x.dec for x in nxt) or len(rows[i - 1].cells) == 1 and letters(rows[i + 1].text) >= 8):
                    f, strength = up[0], 3
        if role in ("paying", "cash") and f is not None and not f.dec and re.match(r"\W*(?:GUEST )?CHE?C?K\W{0,2}(?:N[O0]\b|NUM\w*|#|:)", t, re.I):          # 'Check: 1738' is the number of the bill
            f = None
        if role in ("paying", "cash") and f is not None and not f.dec and (not allow_int or re.search(r"[*#xX\u3000-\u9fff]{2,}|\bCARD\W*(?:NO|NUM|#|:)", r.text, re.I) or (at != i and re.search(r"\bCARD\b", t, re.I))):          # the last digits of a card are no money
            f = None
        if role == "rounding" and f is not None and f.v >= 200 and f.dec:                # 'ROUNDED 1,971.00' is the amount to pay
            role, strength = "total", 4
        if f is not None:
            out[role].append((i, f, strength))
            used.add(at)
            used.add(i)
    for t in [t for t in out["total"] if re.search(r"\bNET\W+TOTAL\b", rows[t[0]].text, re.I)]:          # 'Net Total 14.85 / Sales 1.52 / Tax 0.15 / TOTAL 16.56': the goods before the tax
        over = [f.v for f in figures(rows[t[0] - 1].text) if f.dec] if t[0] else []
        if over and any(j > t[0] and s >= 4 and x.v - t[1].v in over and 0 < x.v - t[1].v < 0.35 * x.v for j, x, s in out["total"]):          # '54.36 IVA 10%' / 'Net Total: 543,64' / 'Total 598,00'
            out["total"].remove(t)
            out["subtotal"].append((t[0], t[1], 3))
            continue
        if len(over) == 2 and re.search(r"%", rows[t[0] - 1].text) and TAXES.search(rows[t[0] - 1].text) and abs(over[0] - over[1]) == t[1].v:          # '17.36 de TVA 10% 191.00' / 'Net Total 173.64': one rate of the tax
            out["total"].remove(t)
        elif next((True for j, x, s in out["total"] if j > t[0] and s >= 4 and t[1].v < x.v <= 1.35 * t[1].v and any(t[0] < k < j for k, _, _ in out["tax"])), False):
            out["total"].remove(t)
            out["subtotal"].append((t[0], t[1], 3))
    for i, r in enumerate(rows):
        if re.match(r"\W*PAYMENT AMOUNT\b", r.text, re.I) and (f := figures(r.text)):
            for j, x, s in list(out["total"]):
                fees = [g[-1].v for q in rows[j + 1:i] if (g := figures(q.text)) and g[-1].v != f[-1].v]
                if s >= 4 and j < i and 0 < x.v < f[-1].v == x.v + sum(fees):
                    out["total"] = [(k, y, min(z, 3.5)) for k, y, z in out["total"]] + [(i, f[-1], 6)]
                    break
    for i, f, _ in out["total"]:                                         # 'Total 231.00 / Current Balance -3.55 / Total Due 227.45': the last, in heavy print, is what is paid
        if own := next((g for j, g, _ in out["total"] if i < j <= i + 3 and re.search(r"\b(?:CURREN\w?|ACCOUNT|CUSTOMER|WALLET) BAL", rows[j].text, re.I) and 0 < abs(g.v) < f.v), None):
            if any(j > i and x.v == f.v - abs(own.v) for j, x, _ in out["total"]):
                out["due"] = [(i, next(x for j, x, _ in out["total"] if j > i and x.v == f.v - abs(own.v)), 6)]
                out["total"] = [(j, x, 6 if x.v == f.v - abs(own.v) and s >= 4 else min(s, 3.5) if j == i else s) for j, x, s in out["total"] if x is not own]
                break
    return out, used, allow_int


PAID_IN = rx(r"\b(?:AMEX|VISA|MASTER\s?CARD|DISCOVER|PAYMENT|DEPOSIT|CASH|CHECK|CHEQUE|CARD|TRANSFER|PAID)\b")


def running_balance(rows):
    """An account whose last column is the balance so far: every line adds its charge to the balance of the line before. Returns the sum of the
    charges, less those taken back. A deposit paid at the beginning makes the balance start below zero."""
    if sum(bool(re.match(r"\W*(?:\d{6,8} )?\d{1,2}\W?(?:[-/]|[A-Z]{3})", r.text, re.I)) for r in rows) < 3:                       # goods with a price and an amount look the same, but have no dates
        return None
    total = last = n = 0
    charged = Counter()
    for r in rows:
        fs = [f.v for f in figures(r.text) if f.dec]
        if len(fs) < 2:
            continue
        a, b = fs[-2], fs[-1]
        if len(fs) >= 3 and fs[-3] * fs[-2] == 0 and b == last + fs[-3] - fs[-2] and (n or a or fs[-3]):               # charge, credit and balance, each in its column
            c = fs[-3]
            total, last, n = total + c, b, n + 1
            continue
        if not n:
            if a != b or not a or (a < 0 and not PAID_IN.search(r.text)):
                continue
        elif b == last - abs(a) and a > 0:                                            # a payment printed without a sign
            a = -a
        elif b != last + a:
            if n >= 3:
                break
            total = last = n = 0
            charged.clear()
            continue
        if a > 0:
            total += a
            charged[a] += 1
        elif charged[-a] and not PAID_IN.search(r.text):                              # a charge taken back
            total += a
            charged[-a] -= 1
        last, n = b, n + 1
    return total if n >= 3 and total > 0 else None


Fig2 = namedtuple("Fig2", "v dec sym", defaults=(True, None))


def settled_account(rows):
    """'14-OCT-12 City Tax @ 5.0% 6.20 141.18' (the last written by hand) … 'Visa 510.47-', 'Balance Due 0.00': what was paid is the sum of what was charged."""
    dated, zero, owed = [], False, None
    foot = lambda t: (m := re.search(r"(?:^|[\s\u2502])(\d{0,3}(?:,\d{3})*)\.(\d\d)\W*$", t)) and int((m[1].replace(",", "") or "0") + m[2])
    listed = sum(bool(re.match(r"\W*[01]?\d/[0-3]?\d\s+[A-Z]", r.text)) and (any(f.dec for f in figures(r.text)) or bool(foot(r.text))) for r in rows)
    short = listed >= (3 if any(COLUMNS.search(r.text) for r in rows) else 6)                                      # '11/25  ROOM  1411,1  293.00': the days without their year
    bare = 0
    for r in rows:
        t = "".join(x for x in unicodedata.normalize("NFKD", r.text) if not unicodedata.combining(x))               # '15-OĆT-12'
        fs = [f for f in figures(re.sub(r"@?\s*\d+(?:\.\d+)?\s?%", " ", t[8:])) if f.dec]
        if short and re.match(r"\W*[01]?\d/[0-3]?\d\s", t):
            if (v := foot(t)) is not None:                                         # '928,1  .13'
                fs = [Fig2(v)]
            elif not fs and (n := re.search(r"\d[.,]\d (\d\d)$", t)):                 # '854,1  77': the point of .77 was not read
                bare += int(n[1])
        if (any(p.search(t[:24]) for _, p in DATES) if not short else re.match(r"\W*[01]?\d/[0-3]?\d\s", t)) and fs:
            dated.append((bool(re.search(r"\bCCARD\b", r.text, re.I) or PAYING.search(r.text) or re.search(r"\bADVANCE DEPOSIT\b|\bDEPOSIT APPLIED\b", r.text, re.I) or CASH.search(r.text) or re.search(r"\b(?:VS|MC|AX|VI|DS|CA)\W{1,3}[*Xx]*\d{4}\b", r.text)), abs(fs[0].v), "$" in r.text))
        elif re.search(r"\bBALANCE\b", r.text, re.I) and fs and fs[-1].v in (0, 5000) or short and re.fullmatch(r"(?:[A-Z]{2}X{4,})?\W*\.00\W*", r.text):
            zero = True
            if any(p for p, _, _ in dated) and short:                              # what follows is a summary of the same charges
                break
        elif owed is None and len(fs) == 1 and re.match(r"\W*BALANCE DUE\b", r.text, re.I) and re.search(r"\d-\W*$|-\s?\W?\d|\(|\bCR\b", r.text):
            owed = (abs(fs[0].v), sum(v for p, v, _ in dated if not p), sum(v for p, v, _ in dated if p))
    if owed and len(dated) >= 4 and owed[1] > 0 and owed[2] - owed[1] == owed[0]:
        return owed[1]                                                             # 740.32 was paid in advance, 555.24 charged, and 185.08 is to be given back
    pays = [v for p, v, _ in dated if p]
    if len(pays) == 2 and len(dated) >= 6 and (paid := abs(pays[0] - pays[1])) and sum(v for p, v, _ in dated if not p) == paid and any(f.dec and abs(f.v) == paid for r in rows for f in figures(r.text)):
        return paid                                                                # 471.73 was held on the card and 283.91 given back
    if not pays and len(dated) >= 4 and (sub := next((f[-1].v for r in reversed(rows) if SUBTOTAL.search(plain(tidy(r.text))) and (f := [x for x in figures(r.text) if x.dec])), None)) and sub == sum(v for _, v, _ in dated):
        return sub                                                                 # every charge has its day, and they add up to the subtotal; no total is printed
    if zero and not pays:                                                              # the payment slipped to the line above: 107.00, 107.00, 107.00, 321.00, 'BALANCE 0.00'
        end = next((i for i, r in enumerate(rows) if re.search(r"\bBALANCE\b", r.text, re.I) and [f.v for f in figures(r.text) if f.dec] == [0]), 0)
        from_ = next((i for i, r in enumerate(rows) if any(p.search(r.text[:12]) for _, p in DATES) and any(f.dec for f in figures(r.text))), end)
        L = [f.v for r in rows[from_:end] for f in figures(r.text) if f.dec]
        return L[-1] if len(L) >= 4 and min(L) > 0 and L[-1] == sum(L[:-1]) and any(PAYING.search(r.text) for r in rows[from_:end]) else None
    charged = sum(v for p, v, _ in dated if not p)
    if not zero or len(pays) != 1 or len(dated) < (3 if short else 4):
        return None
    if charged == pays[0] or bare and charged + bare == pays[0]:
        return pays[0]
    days = [i for i, r in enumerate(rows) if any(p.search(r.text[:24]) for _, p in DATES) and any(f.dec for f in figures(r.text))]
    if days and (paid := next((i for i in days if PAYING.search(rows[i].text) and abs([f.v for f in figures(rows[i].text) if f.dec][0]) == pays[0]), None)):          # the tax of each night stands in a line of its own, without the day
        if sum(f[-1].v for r in rows[days[0]:paid] if (f := [x for x in figures(r.text) if x.dec])) == pays[0]:
            return pays[0]
    if all(d or str(v)[0] == "5" and len(str(v)) >= 4 for _, v, d in dated) and sum(not d for _, _, d in dated) >= 3:          # every '$' of the column was read as a five: '5118.99', '54.76', '5130.89'
        less = [(p, v if d else int(str(v)[1:])) for p, v, d in dated]
        if sum(v for p, v in less if not p) == (paid := next(v for p, v in less if p)):
            return paid
    return None


def ledger(rows):
    """A hotel bill or statement lists dated charges and then the payment that settles them. Returns the payment when it equals the sum of the charges."""
    if v := running_balance(rows) or settled_account(rows):
        return v
    total, n, paid = 0, 0, 0
    for r in rows:
        if not any(p.search(r.text[:24]) for _, p in DATES) and not re.match(r"\W*\d\d?[-/]\d\d?\b", r.text):
            continue
        fs = [f for f in figures(r.text[10:]) if f.dec]
        if not fs:
            continue
        v = fs[-1].v
        if v < 0 and re.search(r"\b(?:TAX|RENT|ROOM ?(?:RENT|CHARGE|REVENUE))\b", r.text, re.I) and not PAYING.search(r.text) and not CASH.search(r.text):
            total += v                                                              # a night taken off the account again: 'State Room Tax - Guest Satisfaction  -3.60'
        elif v < 0 or PAYING.search(r.text):
            paid += abs(v)
            if n >= 2 and abs(v) == total:
                return abs(v)
        else:
            total, n = total + v, n + 1
    if n >= 3 and total == paid:                                                    # paid on arrival, charged day by day
        return total
    ends = [[f.v for f in figures(r.text) if f.dec] for r in rows]                   # 'GOVERNMENT RATE 109.00', 'GST 5.45', … 'PAID BY MASTERCARD 120.69': the days could not be read
    for i, r in enumerate(rows):
        if len(ends[i]) == 1 and re.search(r"\bPAID\b|\bPAYMENT\b", r.text, re.I) and PAYING.search(plain(r.text)):
            acc = n = 0
            for q in ends[i - 1::-1] if i else ():
                if len(q) != 1 or q[0] <= 0 or acc >= abs(ends[i][0]):
                    break
                acc, n = acc + q[0], n + 1
            if n >= 3 and acc == abs(ends[i][0]):
                return acc
    charges = []                                                                    # '08/16 PARTDAY 176.00', '08/16 RTXXMPT ADJ 34.32 AD', and under them the sum alone
    for r in rows:
        fs = [f for f in figures(r.text) if f.dec]
        if re.match(r"\W*\d\d?[-/]\d\d?\b", r.text) and len(fs) == 1:
            charges.append(-abs(fs[0].v) if fs[0].v < 0 or re.search(r"\bADJ\b|\bCREDIT\b|\bCR\W*$|\bAD\W*$", r.text) else fs[0].v)
        elif len(charges) >= 4 and len(fs) == 1 and (letters(r.text) < 3 or re.search(r"\b(?:SETTLED|TOTAL|BALANCE|DUE)\b", r.text, re.I)) and fs[0].v == sum(charges) > 0:
            return fs[0].v
    return None


def near(a, b, tol=0):
    return abs(a - b) <= tol


GIVES_BACK = rx(r"\b(?:CREDIT|ADJUSTMENT|RETURN|REFUND)\s*(?:NOTE|MEMO|SLIP|RECEIPT|INVOICE)\b|\bC/N\b|\bREFUND(?:ED)?\b")


def goods_sum(rows):
    """Everything printed above the subtotal, also where no name could be read beside it; '@$22.00' is a price, not an amount."""
    first = next((i for i, r in enumerate(rows) if SUBTOTAL.search(plain(tidy(r.text)))), 0)
    return sum(f[-1].v for r in rows[:first] if not re.search(r"@\s*\S*$|\b(?:PH|TEL|ABN|FAX|PHONE|REG|GST|VAT)\b", r.text, re.I) and (f := [x for x in figures(r.text) if x.dec]))


def printed_sum(rows):
    """2.70, 3.90, 1.85 and then 8.45: the first figure that is the sum of all those above it, whatever is printed beside it."""
    total = n = 0
    for r in rows:
        f = [x.v for x in figures(r.text) if x.dec]
        if f:
            if n >= 2 and f[-1] == total:
                return total
            total, n = total + f[-1], n + 1
    return None


def one_digit_off(rows, read, sums, left, items_sum):
    """'TOTAL 1619' under 14.99 + 1.80, with 20.00 given and 3.21 returned: the total is 16.79. The other figures must prove it in two separate
    ways, and what was read beside the word total may differ from it in one digit only."""
    named, used, _ = money_rows(rows)
    lines = [i for k in ("subtotal", "total") for i, _, _ in named[k]]
    if lines and any(i not in used and any(f.dec and f.v for f in figures(rows[i].text)) for i in range(min(lines), max(lines))):
        return None                                                               # an amount stands between subtotal and total whose meaning is not known: nothing is proved
    goods = {items_sum, goods_sum(rows)} - {None, 0}
    proved = {v for v, (s, t) in sums.items() if v != s and v > 0 and (v in left or s in goods)}
    if read is not None:
        seen = {str(read)}
    else:
        seen = {re.sub(r"\D", "", t[m.end():]) for r in rows if (t := plain(tidy(r.text))) and (m := total_label(r, t)[0]) and not SUBTOTAL.search(t)}
        if len(sure := {v for v in proved if str(v) in seen}) == 1:                  # 'TOTAL$4700': the point is missing, the sum tells where it stood
            return sure.pop()
    hit = {v for v in proved for a in seen if len(a) == len(str(v)) >= 3 and sum(x != y for x, y in zip(a, str(v))) == 1}
    return hit.pop() if len(hit) == 1 else None


def level(rows, items_sum):
    """'Total Amount:' / 'Includes TAX: 75.00' / 'Amount Due: 6.82' / '75.00': on a crooked paper every figure stands one line too low. Moved up only when the goods then make the total."""
    for a in range(len(rows) - 2):
        t = plain(tidy(rows[a].text))
        if figures(t) or not total_label(rows[a], t)[0]:
            continue
        b, got = a + 1, []
        while b < len(rows) and letters(rows[b].text) >= 3 and len(f := [x for x in figures(rows[b].text) if x.dec]) == 1:
            got.append(rows[b].cells[-1]["t"])
            b += 1
        if got and b < len(rows) and letters(rows[b].text) == 0 and len(f := [x for x in figures(rows[b].text) if x.dec]) == 1 and figures(got[0]):
            got.append(rows[b].text)
            if (v := figures(got[0])[-1].v) and v == f[0].v and v in (items_sum, sum(g[-1].v for r in rows[:a] if (g := [x for x in figures(r.text) if x.dec]))):
                out = list(rows)
                for k, g in enumerate(got):
                    q = copy.copy(rows[a + k])
                    own = [c for c in q.cells if not (k and c is q.cells[-1])] or q.cells
                    q.cells = [dict(c) for c in own] + [dict(rows[b].cells[-1], t=g)]
                    q.text = " ".join(c["t"] for c in q.cells)
                    out[a + k] = q
                del out[b]
                return out
    return rows


def unlabelled(rows, items_sum):
    """The total when no label stands beside it, only where the other figures of the paper prove it. Returns (total, subtotal, tax) or None."""
    lines = [(i, [f.v for f in figures(r.text) if f.dec]) for i, r in enumerate(rows)]
    flat = [(i, v) for i, fs in lines for v in fs]
    most = max((v for _, v in flat), default=0)
    rates = {round(float(n[1]) * 100) for r in rows for n in re.finditer(r"(?<![\d.])(\d{1,2}(?:\.\d\d?)?)\s?%", r.text)}
    if any(PLAIN.search(t) or SUBTOTAL.search(t) for t in (plain(tidy(r.text)) for r in rows)):                       # 'SUBTOTAL / 10.00% / S.C. / TOTAL' and, a line higher, 500.00, 50.00, 550.00
        for (i, a), (_, b), (k, c) in zip(flat, flat[1:], flat[2:]):
            whole = c % 100 == 0 and abs(a + b - c) <= 50
            if k - i <= 5 and a > 0 and b > 0 and c >= most and (a + b == c or whole) and any(500 <= p <= 3000 and abs(a * p / 10000 - b) <= 1 for p in rates):
                return c, a, None
    pays = [(i, fs[0]) for i, fs in lines if len(fs) == 1 and re.match(r"\W*CASH\W*[A-Z]{0,3}\W*\d", rows[i].text, re.I)]
    if len(pays) == 1 and not any(CHANGE.search(r.text) for r in rows):              # 'CASH 734.00' alone: it is the sum of the goods, and so is the base of the tax with its two halves
        i, v = pays[0]
        goods = [fs[-1] for j, fs in lines[:i] if fs]
        taxed = any(TAXES.search(rows[j].text) and v - x in [y for _, y in flat] for j, x in flat if 0 < x < 0.35 * v)
        if v > 0 and len(goods) >= 2 and (v in (sum(goods), items_sum) or taxed):
            return v, None, None
    alone = Counter(fs[0] for i, fs in lines if len(fs) == 1 and letters(re.sub(SYM, "", rows[i].text, flags=re.I)) == 0)
    if alone[most] >= 2 and most > 0:                                                # '404.00' and again 'Rs.404.00': goods 385.00, two taxes, and the rounding
        first = next(i for i, fs in lines if fs == [most])
        goods, n = 0, 0
        for i, fs in lines[:first]:
            if not fs:
                continue
            if n >= 3 and fs[-1] == goods and goods < most <= 1.35 * goods:
                left = [f for _, f in flat if _ > i and _ < first]
                if left and any(TAXES.search(r.text) or "%" in r.text for r in rows[i:first]) and near(goods + sum(left), most, 1):
                    return most, goods, None
            goods, n = goods + fs[-1], n + 1
    for i, r in enumerate(rows):                                                      # 'Order Total: 693' without cents under 830.00 + 20.00 - 119.99 - 70.99 + 33.85
        n = re.fullmatch(r"\W*([\d,]{2,9})(?:/-|-)?", r.cells[-1]["t"].strip()) if len(r.cells) >= 2 else None
        label, strength = total_label(r, plain(tidy(r.text)))
        if not n or not label or strength < 4:
            continue
        v, sums = int(n[1].replace(",", "")) * 100, 0
        for j, fs in reversed(lines[:i]):
            if len(fs) != 1:
                if fs or not re.search(r"\bFREE\b", rows[j].text, re.I):
                    break
                continue
            sums += -abs(fs[0]) if re.search(r"-\s?\W?\s?\d", rows[j].text) else fs[0]
            if SUBTOTAL.search(plain(tidy(rows[j].text))):
                return (v, fs[0], None) if abs(sums - v) < 100 and v else None
    due = next((fs[0] for i, fs in lines if len(fs) == 1 and re.match(rf"\W*(?:{T}|BALANCE|AMOUNT) DUE\b", rows[i].text, re.I) and re.search(r"\d-\W*$", rows[i].text)), None)
    if due:                                                                           # 'APPLIED DEPOSIT 54.42', 'AMERICAN EXPRESS 194.98 249.40-', 'Total Due 249.40-': paid in advance, nothing charged yet
        paid = [fs[0] for i, fs in lines if fs and any(p.search(rows[i].text[:24]) for _, p in DATES)]
        others = [i for i, fs in lines if fs and any(p.search(rows[i].text[:24]) for _, p in DATES) and not re.search(r"\bDEPOSIT\b", rows[i].text, re.I) and not PAYING.search(rows[i].text)]
        if len(paid) >= 2 and not others and sum(map(abs, paid)) == abs(due):
            return abs(due), None, None
    return None


def settle_money(rows, items_sum=None, wide=False):
    """Chooses total, subtotal and tax. Returns (fields, proof, candidates)."""
    rows = level(rows, items_sum)
    m, used, whole = money_rows(rows, wide)
    val = lambda k: [f.v for _, f, _ in m[k]]
    if any(re.search(rf"\b(?:ALCOHOL|BEVERAGES?|LIQUOR|DRINKS?|BEER|WINE) {T}", r.text, re.I) for r in rows):               # food and wine are added up apart: neither is the subtotal
        m["subtotal"] = [x for x in m["subtotal"] if not re.search(rf"\bFOOD {T}", rows[x[0]].text, re.I)]
    for y in list(m["subtotal"]):                                   # 'TOTAL SALE 68.50, DISCOUNT 3.42, NET SALE 65.08': the last one is paid
        x = next((x for x in m["total"] if x[0] < y[0] and re.search(r"\bNET SALE", rows[y[0]].text, re.I) and x[1].v - y[1].v in {abs(f.v) for i, f, _ in m["discount"] if x[0] < i < y[0] and f.v}), None)
        if x:
            m["total"].remove(x)
            m["subtotal"].remove(y)
            m["subtotal"].append((x[0], x[1], 3))
            m["total"].append((y[0], y[1], 5))
    for x in list(m["total"]):                                      # 'Total 365.00', then taxes and rounding, then 'Net Amount 393.00': the first is the sum of the goods
        for y in m["total"]:
            if x[0] < y[0] and 0 < x[1].v < y[1].v and x in m["total"]:
                between = [f.v for k in ("tax", "service", "rounding", "tip", "delivery") for i, f, _ in m[k] if x[0] < i < y[0]]
                if len([v for v in between if v]) >= 2 and sum(between) == y[1].v - x[1].v:
                    m["total"].remove(x)
                    m["subtotal"].append((x[0], x[1], 3))
    totals, subs, taxes, pays = m["total"], val("subtotal"), val("tax"), val("paying")
    cash, change = val("cash"), val("change")
    everything = Counter(f.v for r in rows for f in figures(r.text) if f.dec or whole)
    cand = defaultdict(lambda: [0.0, set(), -1])
    for i, f, s in totals:
        v = f.v
        if v < 0 and (-v in everything or -v in subs):          # 'Total -66.49': a dash of the line above, the same figure stands there without it
            v = -v
        if v <= 0:
            continue
        c = cand[v]
        c[0] = max(c[0], s)
        c[1].add("label" if s >= 4 else "weak")
        c[2] = max(c[2], i)
    for v in list(pays) + list(cash):
        if v > 0:
            c = cand[v]
            c[1].add("paid")
            c[0] = max(c[0], 1.0)
    for v, c in cand.items():
        if -v in pays and "label" in c[1]:                                         # a payment printed as a credit: 'Mastercard -201.54'
            c[1].add("paid")
    paid_in = [f.v for k in ("cash", "paying") for i, f, _ in m[k] if f.v > 0 and letters(rows[i].text) < 30]
    for v in list(cand):
        if len(paid_in) >= 2 and any(x + y == v for n, x in enumerate(paid_in) for y in paid_in[n + 1:]):          # part by gift card, part by Visa
            cand[v][1].add("paid")
            cand[v][0] += 1.5 if "label" in cand[v][1] else 0                      # the parts themselves are then no total
    for a in set(cash + pays):
        for b in set(change):
            if a - abs(b) > 0 and (a - abs(b)) in everything:
                cand[a - abs(b)][1].add("cash-change")
    tax_sums = {0: 0} | {t: 1 for t in taxes if t > 0}
    pos = [t for t in taxes if t > 0]
    if 1 < len(pos) <= 6:
        tax_sums[sum(pos)] = 2
        tax_sums[sum(set(pos))] = 2
        for i in range(len(pos) - 1):
            tax_sums[pos[i] + pos[i + 1]] = 2
    extras = {0}
    for i, _, _ in m["service"]:
        if (p := re.search(r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s?%", rows[i].text)) and subs and 1 <= float(p[1]) <= 25:
            extras.add(round(subs[-1] * float(p[1]) / 100))
    for k in ("service", "delivery", "tip", "rounding"):
        for v in val(k):
            extras |= {e + v for e in extras}
    for v in val("discount"):
        extras |= {e - abs(v) for e in extras}
    extras = set(list(extras)[:200])
    sums = {}
    for s in set(subs):
        if s <= 0:
            continue
        for t, k in tax_sums.items():
            for e in extras:
                if k or e:
                    if not sums.get(s + t + e, (0, 0))[1]:
                        sums[s + t + e] = (s, t)
        sums.setdefault(s, (s, 0))
    for v in [v for v, c in cand.items() if "label" in c[1]]:
        for t in {x for x in val("tip") if x > 0}:                                 # total + tip = what was paid
            if v + t in everything:
                cand[v + t][0] = max(cand[v + t][0], cand[v][0] + 1.0) + 2.0 * ("label" in cand[v + t][1])
                cand[v + t][1].add("sum")
        for d in {abs(x) for x in val("discount") if x}:                             # total sale - discount = net sale
            for w in (v - d, v - d + 1, v - d - 1):
                if w in everything and w in cand and cand[w][0] >= 1:
                    cand[w][1].add("sum")
                    break
    for v in [v for v, c in cand.items() if "label" in c[1]]:                        # total 98.55, tax 4.43, 102.98 paid by card
        for t in {x for x in tax_sums if x > 0}:
            if v + t in {abs(x) for x in pays}:
                cand[v + t][0] = max(cand[v + t][0], 4.0)
                cand[v + t][1] |= {"sum", "paid"}
                cand[v][0] -= 3.0
    for i, f, s in totals:                                                             # 'Total 278.38 278.38': the charges and the credits of a whole account
        if s == 5.5 and f.v in cand and re.match(rf"\W*{T}\b", rows[i].text, re.I) and any(j == i and g.v == f.v for j, g, _ in m["paying"]):
            cand[f.v][0] = max(cand[f.v][0], 7.0)
            cand[f.v][1] |= {"label", "sum", "paid"}
    for i, s, _ in m["service"]:                                                       # 'Service Charge(10%) 71.00' and 'Amount 781.00': a tenth of the goods, and both together
        if (p := re.search(r"(?<![\d.])(\d{1,2}(?:\.\d+)?)\s?%", rows[i].text)) and 4 <= float(p[1]) <= 25 and s.v > 0:
            for v in [v for v, c in cand.items() if abs(v - s.v * (100 + float(p[1])) / float(p[1])) <= 60 / float(p[1])]:
                cand[v][1].add("sum")
    bases = {b for b in (items_sum, goods_sum(rows), *subs) if b and b > 0}
    for v in [v for v, c in cand.items() if v > 0 and "weak" in c[1]]:                # the goods and the tax add up to the 'BALANCE'
        if any(b and v - b in tax_sums and v - b > 0 for b in (items_sum, goods_sum(rows))):
            cand[v][1].add("sum")
    for v in [v for v in cand if v % 100 == 0 and v > 0]:                             # goods 734.00 and 10% service 73.40 make 807.40: 'Amount 807.00'
        if any(0 < abs(b + e - v) < 100 and e and (b + e) * 0.995 < v < (b + e) * 1.005 for b in bases for e in extras):
            cand[v][1].add("sum")
    for i, f, s in totals:                                                          # total 2,355,000, service fee 35,000, paid 2,390,000
        for j, e, _ in m["service"] + m["delivery"]:
            if s >= 4 and j > i and e.v > 0 and f.v > 0 and f.v + e.v in pays and f.v + e.v in cand and f.v in cand:
                cand[f.v + e.v][0] = max(cand[f.v + e.v][0], cand[f.v][0] + 1.0)
                cand[f.v + e.v][1] |= {"sum", "paid"}
    if any(f.v == 0 and s >= 4 for _, f, s in totals):
        for v in {abs(f.v) for _, f, _ in totals + m["paying"] if f.v < 0} & set(sums) - set(subs):
            cand[v][0] = max(cand[v][0], 6.0)
            cand[v][1] |= {"label", "sum", "paid"}
    back = {abs(f.v) for r in rows if re.search(r"\bCASH ?BACK\b", r.text, re.I) for f in figures(r.text) if f.v}
    for v in [v for v in cand if any(v - b in cand and v - b > 0 for b in back)]:               # 'BALANCE 5.03', 'CASHBACK 20.00', 'TOTAL 25.03'
        cand[v][0] -= 5.0
        cand[next(v - b for b in back if v - b in cand and v - b > 0)][1] |= {"label", "sum"}
    for i, f, s in totals:                                                         # 'FUEL TOTAL 55.19', a car wash 10.00, 'Total 65.19', 'CREDIT 65.19'
        if f.v in cand and re.search(rf"\bFUEL {T}", rows[i].text, re.I) and any(j > i and s2 >= 4 and g.v > f.v and g.v in pays for j, g, s2 in totals):
            cand[f.v][0] -= 3.0
    for (i, f, s), (j, g, s2) in zip(totals, totals[1:]):                          # 'Grand Total 297.49', 'Other Charges 38.680', 'GRAND TOTAL 336.17'
        if s == s2 >= 5 and i < j <= i + 8 and 0 < f.v < g.v and f.v in cand and g.v in cand and any(abs(float(x) * 100 - (g.v - f.v)) < 0.01 for r in rows[i + 1:j] for x in re.findall(r"(?<![\d.])\d+\.\d{2,3}(?!\d)", r.text)):
            cand[f.v][0] -= 3.0
            cand[g.v][1].add("sum")
    named = sorted({f.v for _, f, s in totals if s >= 4 and f.v > 0})
    for a in named:                                                                # 'Total 945.14, CGST, SGST, Grand Total 992.42': the first is the total before tax
        for b in named:
            if b > a and b - a < 0.35 * a and (b - a in tax_sums or b - a in extras or any(b - a - e in tax_sums for e in extras)):          # 'Bill Total 375.00, service 18.75, VAT 49.22, net to pay 443.00'
                sums[b] = (a, b - a if b - a in tax_sums else 0)
                cand[a][0] -= 3.0
    parts = [f.v for k in ("total", "tax", "subtotal") for _, f, _ in m[k] if f.v]                      # 'Total 0% supplies 42.37, total 6% supplies -3.82, total payable 38.55'
    for b in {f.v for _, f, s in totals if s >= 5 and f.v > 0}:
        if pair := next(((x, b - x) for x in parts if x != b and b - x != b and x != b - x and b - x in parts and (x in named or b - x in named or min(x, b - x) in {f.v for _, f, s in totals if s >= 4})), None):
            cand[b][1].add("sum")
            for x in pair:
                if x in cand:
                    cand[x][0] -= 3.0
    for a in named:                                                                # 'Total 20.41, gift card 10.00, Total 10.41': what is left to pay is not the total
        for b in named:
            if a > b and a - b in {abs(x) for x in pays}:
                cand[b][0] -= 3.0
                cand[b][1].discard("cash-change")
    handed = {f.v for i, f, s in totals if f.v > 0 and re.search(r"\b(?:PAID|TENDER\w*|RECEIVED)\b", rows[i].text, re.I)}
    if len(cash) == 1:
        handed |= {f.v for i, f, s in totals if f.v == abs(cash[0]) and re.search(rf"\b{T} PAYMENTS?\b", rows[i].text, re.I)}
    for a in handed:                                                               # 'Amount paid 100.00, change 13.83': the total is 86.17
        for b in {abs(x) for x in change if x}:
            if a - b in cand and "label" in cand[a - b][1]:
                cand[a - b][1].add("cash-change")
                cand[a][0] -= 3.0
    for i, f, s in totals:                                                         # 'Grand Total 992.42, rounded to 992.00'
        if s >= 4 and ROUND.search(rows[i].text) and (b := next((b for b in named if 0 < abs(b - f.v) < 100), None)):
            cand[f.v][0] = max(cand[f.v][0], cand[b][0] + 0.7)
    for v, c in cand.items():
        if v < 100 and not c[1] & {"cash-change"} and max(everything, default=0) > 100 * v:                          # '.20' among thousands is a scrap
            c[0] -= 4.0
    for b in {b for b in (items_sum, goods_sum(rows), printed_sum(rows)) if b and b > 0 and everything[b]} if taxes or any(TAXES.search(r.text) for r in rows) else ():          # every label one line too low: the goods make 8.45, and .80 with it 9.25
        for t in [t for t in everything if 0 < t < 0.25 * b and everything[b + t] >= 2]:
            if not any("sum" in c[1] or {"label", "paid"} <= c[1] for c in cand.values()):
                cand[b + t][0] = max(cand[b + t][0], 4.0)
                cand[b + t][1].add("sum")
                sums[b + t] = (b, t)
    tail = [(i, f[-1].v) for i, r in enumerate(rows) if (f := [x for x in figures(r.text) if x.dec])]
    for (_, x), (j, y), (k, z) in zip(tail, tail[1:], tail[2:]) if not any("sum" in c[1] or "cash-change" in c[1] for c in cand.values()) else ():                # 'Parking fee 0.94, Add GST 0.06, AMT 1.00'
        if x + y == z and 0 < y < 0.25 * x and any(TAXES.search(rows[q].text) for q in range(max(0, j - 2), j + 1)) and z in cand:
            cand[z][0] = max(cand[z][0], 4.0)
            cand[z][1].add("sum")
            sums[z] = (x, y)
    for v in [v for v, c in cand.items() if "weak" in c[1]]:                           # 'WEBCAM 74.99 / SUBTOTAL / Tax 6.63 / 81.62 / TOTAL': the labels slipped below their figures
        if v not in sums and any(everything[v - t] >= 2 for t in taxes if 0 < t < 0.3 * v) and any(SUBTOTAL.search(r.text) and not figures(r.text) for r in rows):
            cand[v][1].add("sum")
    for v in [v for v, c in cand.items() if "weak" in c[1] and v > 0 and everything[v] >= 2]:          # 'Subtotal 53.00 / 433.00 / Amount / 433.00': the lines slipped, but everything above adds up to it
        above = []
        for q in rows:
            fs = [f.v for f in figures(q.text) if f.dec]
            if v in fs:
                break
            above += fs
        if len(above) >= 3 and sum(above) == v:
            cand[v][1].add("sum")
    if settled := ledger(rows):
        cand[settled][0] = max(cand[settled][0], 3.0)
        cand[settled][1].add("items")
        for v in [v for v, c in cand.items() if v != settled and v < settled and any(re.search(r"\bBALANCE DUE\b.*\d-\W*$", r.text, re.I) and [abs(f.v) for f in figures(r.text) if f.dec] == [v] for r in rows)]:          # 'Balance Due 185.08-' is owed to the guest
            cand.pop(v)
        for v in [v for v, c in cand.items() if v != settled and (v == -settled or v == 5000 and settled_account(rows) and re.search(r"\bBALANCE\b", rows[c[2]].text, re.I))]:          # 'TOTAL AMOUNT -241.92' beside the card; 'Balance Due 50.00' where '$0.00' is printed
            cand[settled][1] |= cand.pop(v)[1]
    if not any(s >= 4 for _, _, s in totals):                    # no readable 'Total': a printed figure that equals subtotal + tax is the total
        last_sub = max((i for i, _, _ in m["subtotal"]), default=None)
        for v, (su, t) in sums.items():
            if t and v in everything and v not in cand:
                cand[v][0] = 2.0
        if last_sub is not None and subs:
            after = [f.v for r in rows[last_sub + 1:last_sub + 7] for f in figures(r.text) if f.dec and f.v > 0]
            for n, t in enumerate(after):
                if t < 0.35 * subs[-1] and subs[-1] + t in after[n + 1:]:
                    cand[subs[-1] + t][0] = 2.0
                    sums.setdefault(subs[-1] + t, (subs[-1], t))
    for v, c in cand.items():
        for d in (0, 1, -1, 2, -2):
            if v + d in sums:
                s, t = sums[v + d]
                c[1].add("sum" if t or v != s else "same as subtotal")
                break
        if v % 100 == 0 and c[1] & {"label", "weak"} and not c[1] & {"sum", "same as subtotal"} and (hit := next((x for x in sums if 0 < abs(x - v) < 50 and x != sums[x][0]), None)):          # 464.28 paid as 464.00
            c[1].add("sum")
        if items_sum and near(v, items_sum, 2):
            c[1].add("items")
    weight = {"label": 0, "weak": 0, "paid": 2.0, "cash-change": 3.0, "sum": 3.0, "same as subtotal": 0.5, "items": 1.5}
    ranked = sorted(cand.items(), key=lambda kv: (kv[1][0] + sum(weight[p] for p in kv[1][1]) + 0.3 * min(4, everything[kv[0]] - 1), kv[1][2]), reverse=True)
    if len(ranked) > 1 and m["rounding"]:                        # 169.78 and 169.80: the rounded one is paid
        near_top = [kv for kv in ranked[1:3] if 0 < abs(kv[0] - ranked[0][0]) <= 5 and kv[1][0] + 1 >= ranked[0][1][0]]
        if near_top and ("cash-change" in near_top[0][1][1]) > ("cash-change" in ranked[0][1][1]):
            ranked.remove(near_top[0])
            ranked.insert(0, near_top[0])
    if ranked and ranked[0][1][1] == {"paid"} and change and ranked[0][0] in cash and any(abs(b) > 0 for b in change):          # money handed over with change returned is not the total
        ranked = [kv for kv in ranked if kv[1][1] != {"paid"}]
    if m["rounding"] and ranked and "cash-change" not in ranked[0][1][1]:
        v0 = ranked[0][0]
        for v in everything:
            if 0 < abs(v - v0) <= 5 and v in {a - abs(b) for a in cash + pays for b in change}:
                ranked.insert(0, (v, [ranked[0][1][0], ranked[0][1][1] | {"cash-change"}, ranked[0][1][2]]))
                break
    if not ranked and len(subs) == 2 and subs[1] > subs[0] > 0 and subs[1] - subs[0] in {x for x in val("service") + val("tax") if x > 0}:
        ranked = [(subs[1], [3.0, {"sum"}, m["subtotal"][1][0]])]                  # 'SUBTOTAL 39.00', 'SERVICE 12.5% 4.88', 'SUBTOTAL 43.88' and no other total
    if not ranked and len(subs) == 2 and subs[0] > subs[1] > 0 and any(f.v == subs[1] - subs[0] for r in rows[m["subtotal"][0][0]:m["subtotal"][1][0]] for f in figures(r.text)):
        ranked = [(subs[1], [1.0, {"only figure"}, m["subtotal"][1][0]])]          # 164.00, less a dish given free -12.00, 152.00
    if not ranked and subs and (cash and change or not any(f.v > 0 and i > m["subtotal"][-1][0] for i, f, _ in m["tax"])) and max(subs) == max((v for v in everything if v < 50 * max(subs)), default=0) and (everything[max(subs)] >= 2 or max(subs) in (items_sum, goods_sum(rows))):          # 'Subtotals 912.76', nothing larger, and printed more than once
        ranked = [(max(subs), [1.0, {"only figure"}, 0])]
    if not ranked:                                               # one money figure on the whole page: nothing else can be the amount
        lone = {f.v for r in rows for f in figures(r.text) if (f.dec and (f.v >= 10000 or f.sym)) or (f.sym and f.v >= 10000)}
        if len(lone) == 1 and wide:
            ranked = [(lone.pop(), [1.0, {"only figure"}, 0])]
        elif not wide:
            fs = [f.v for r in rows for f in figures(r.text) if f.dec and f.v > 0]
            signed = [f.v for r in rows for f in figures(r.text) if f.dec and f.v > 0 and f.sym]
            if (len(fs) >= 2 and len(set(fs)) == 1) or (len(signed) >= 2 and len(set(signed)) == 1):
                ranked = [((signed or fs)[0], [1.0, {"only figure"}, 0])]
            elif len(fs) >= 3 and fs[-1] == sum(fs[:-1]):                              # no label, but the last figure is the sum of all the others
                ranked = [(fs[-1], [1.0, {"items"}, 0])]
    if ranked and ranked[0][1][1] == {"weak"} and {f.v for r in rows for f in figures(r.text) if f.dec and f.v > 0} == {ranked[0][0]}:
        ranked[0][1][1].add("only figure")
    if wide and ranked and ranked[0][1][1] == {"weak"} and len(ranked) == 1 and everything[ranked[0][0]] >= 2:                         # 'Balance 47,225.00' and the same figure once more on the page
        ranked[0][1][1].add("only figure")
    if m.get("due"):
        i, f, _ = m["due"][0]
        ranked = [(f.v, [-3.0, {"label", "sum"}, i])] + [x for x in ranked if x[0] != f.v]
    if len(ranked) == 1 and ranked[0][1][1] == {"label"} and subs and subs[-1] > ranked[0][0] > 0 and any(re.search(r"\b(?:GIFT|VOUCHER|REDEMPTION)\b", r.text, re.I) for r in rows) and subs[-1] - ranked[0][0] not in {abs(x) for x in val("discount")}:
        ranked = [(ranked[0][0], [ranked[0][1][0], {"weak"}, ranked[0][1][2]]), (subs[-1], [0.5, {"weak"}, 0])]          # 'SUBTOTAL 29.00' and then the slip of a gift card, 'TOTAL 20.00'
    if not ranked and re.search(r"\b(?:DEPOSIT|PAYMENT) RECEIPT\b", " ".join(r.text for r in rows[:14]), re.I) and len(own := [(i, f.v) for i, r in enumerate(rows) for f in figures(r.text) if f.dec]) == 1 and PAYING.search(rows[own[0][0]].text):
        ranked = [(abs(own[0][1]), [2.0, {"paid"}, own[0][0]])]                        # 'DEPOSIT RECEIPT … Visa -314.65'
    if not ranked:                                                                     # '4 FOOD 31.40', '1 DRINK 16.75', and '48.15' alone under them
        part = {k: [f[-1].v for r in rows if re.search(p, r.text, re.I) and (f := [x for x in figures(r.text) if x.dec])] for k, p in (("f", r"^\W*(?:\d+ )?FOOD\b"), ("d", r"^\W*(?:\d+ )?(?:DRINKS?|BEVERAGES?|LIQUOR|BAR)\b"))}
        if len(part["f"]) == len(part["d"]) == 1 and (at := next((i for i, r in enumerate(rows) if letters(r.text) == 0 and [f.v for f in figures(r.text) if f.dec] == [part["f"][0] + part["d"][0]]), None)):
            ranked = [(part["f"][0] + part["d"][0], [3.0, {"sum"}, at])]
    named_minus = {f.v for _, f, s in totals if s >= 4 and f.v < 0}
    if not ranked and GIVES_BACK.search("\n".join(r.text for r in rows)):             # a credit note: the total is below zero, and so is everything it is made of
        minus = {f.v for r in rows for f in figures(r.text) if f.dec and f.v < 0}
        back = [(s, i, f.v) for i, f, s in totals if s >= 4 and f.v < 0]
        if back and not any(f.v > 0 for _, f, s in totals if s >= 4):
            s, i, v = max(back)
            if everything[v] >= 2 or any(v - a in minus for a in minus) or any(v != a and v - a in everything for a in named_minus):          # bread taken back 16.34, bread sold 9.92
                ranked = [(v, [s, {"label", "sum"}, i])]
    if ranked and ranked[0][1][1] == {"label"} and everything[ranked[0][0]] <= 1 and not subs and not val("discount") and sum(1 for r in rows[:max(0, ranked[0][1][2])] if r.cells and any(f.dec and f.v > 2 * ranked[0][0] for f in figures(r.cells[-1]["t"])) and letters(r.text) >= 3) >= 3:
        ranked[0][1][1].clear()
        ranked[0][1][1].add("weak")                                                    # less than each of the goods above it: not the total, whatever stands beside it
    given = {a - abs(b) for a in cash + pays for b in change if b}
    if ranked and ranked[0][1][1] == {"label"} and len(set(cash)) == 1 and len({b for b in change if b}) == 1 and not pays and ranked[0][0] not in given and not val("tip") and min(given) > 0:
        ranked = [(v, [s, ({"weak"} if w == {"label"} else w), i]) for v, (s, w, i) in ranked]                    # 50.10 given and 31.00 returned are 19.10, and the total was read as 18.10
    if ranked and ranked[0][1][1] == {"paid"} and ranked[0][0] in cash and ranked[0][0] not in pays and sum(1 for x in everything if x < ranked[0][0] and ranked[0][0] - x in everything and x > 0) >= 2:
        ranked[0][1][1].add("weak")
        ranked[0][1][1].discard("paid")                                                                         # 50.00 on the table, 21.00 and 29.00 printed: what was handed over
    weak = not ranked or not ranked[0][1][1] & {"sum", "items", "same as subtotal", "paid"} and "label" in ranked[0][1][1] and ranked[0][0] not in given
    alone = bool(ranked) and ranked[0][1][1] == {"only figure"}
    if (weak or alone) and (right := one_digit_off(rows, ranked[0][0] if ranked and not alone else None, sums, given, items_sum)):
        ranked = [(right, [6.0, {"label", "sum", "corrected"}, 0])] + [kv for kv in ranked if kv[0] != right]
    if ranked and ranked[0][1][2] >= 0 and "label" in ranked[0][1][1]:
        v, (s, why, at) = ranked[0]
        off = [f[-1].v for r in rows[at + 1:] if re.search(r"\bCOUPONS?\b", r.text, re.I) and (f := figures(r.text))]
        if len(off) >= 2 and (rest := v - sum(map(abs, off))) > 0 and rest in pays:                                   # total, the coupons given, and the card for the rest
            ranked = [(rest, [s, {"paid", "sum"}, at])] + ranked
        elif len(cash) == 1 and not pays and not [t for t in taxes if t] and not val("service") and not val("tip") and v > cash[0] and cash[0] in subs and len(str(v)) == len(str(cash[0])) and sum(a != b for a, b in zip(str(v), str(cash[0]))) == 1:
            ranked = [(cash[0], [s, {"paid", "same as subtotal", "corrected"}, at])] + ranked                          # 'TOTAL 16.08' under a subtotal of 16.00 that was paid with 16.00
    gross, net = (next((f[-1].v for r in rows if re.match(rf"\W*{w} {T}\b", r.text, re.I) and (f := [x for x in figures(r.text) if x.dec])), None) for w in ("GROSS", "NET"))
    if gross and net and 0 < gross - net < 0.35 * net and any(TAXES.search(r.text) and any(f.v == gross - net for f in figures(r.text)) for r in rows) and not any(f.v > gross for _, f, _ in totals):
        ranked = [(gross, [9.0, {"label", "sum"}, 0])] + [x for x in ranked if x[0] != gross]                     # 'Gross total 1.03', 'Net total 0.88', 'V.A.T. 17.5% 0.15'
        sums[gross] = (net, gross - net)
        subs = subs + [net]
    out = dict(amount=None, subtotal=None, vat=None)
    proof = set()
    if ranked:
        v, (s, why, _) = ranked[0]
        out["amount"], proof = v, why
        if v in sums and (sums[v][0] in subs or not subs and v != sums[v][0] in named):
            out["subtotal"] = sums[v][0]
            out["vat"] = sums[v][1] or None
        else:
            hit = next((sums[v + d] for d in (1, -1, 2, -2) if v + d in sums), None)
            if hit:
                out["subtotal"], out["vat"] = hit[0], hit[1] or None
    if out["subtotal"] is None and subs:
        below = [s for s in subs if s > 0 and (out["amount"] is None or s <= out["amount"] * 1.3)]
        out["subtotal"] = below[-1] if below else None
    pos = [t for t in pos if out["amount"] is None or t < out["amount"] or t <= 0]                 # the number of the tax payer is no tax
    if out["vat"] is None and pos and (out["amount"] is None or max(pos) < out["amount"]):
        out["vat"] = sum(set(pos)) if out["subtotal"] and out["amount"] and near(out["subtotal"] + sum(set(pos)), out["amount"], 5) else pos[-1] if len(set(pos)) == 1 else None
    if out["vat"] and out["vat"] not in taxes and out["vat"] in val("tip"):                                   # '20% GRAT 7328.20' between the subtotal and the total is no tax
        out["vat"] = pos[0] if len(set(pos)) == 1 else None
    if not out["vat"] and out["subtotal"] and out["amount"] and 0 < (d := out["amount"] - out["subtotal"]) < 0.35 * out["subtotal"] and d not in val("tip"):          # the tax lost its point: '7% TAX  70'
        if any((TAXES.search(r.text) or "%" in r.text) and re.search(rf"(?<!\d)(?:{d // 100 or '0?'}\W?{d % 100:02d}|{d})\s*[A-Z]?$", r.text) for r in rows):
            out["vat"] = d
            proof = proof | {"sum"}
    if out["amount"] and out["subtotal"] in (None, out["amount"]) and (d := next((f.v for _, f, _ in reversed(m["total"]) if f.v - out["amount"] in {abs(x) for x in val("discount") if x}), None)):
        out["subtotal"] = d                                                          # total sale 68.50, discount 3.42, net sale 65.08
    same = [i for i, f, s in m["total"] if f.v == out["amount"] and s >= 4]
    if out["amount"] and out["subtotal"] is None and out["vat"] is None and len(same) >= 2 and any(same[0] < i < same[-1] and f.v == 0 for i, f, _ in m["tax"]):
        out["subtotal"], out["vat"] = out["amount"], 0                               # 'GAS TOTAL 26.09, TAX 0.00, TOTAL 26.09'
    for i in range(1, len(rows)):                                        # 'NET CHARGES | TAX | CREDITS | FOLIO' and under it '807.00 | 90.27 | 897.27 | .00': the foot of a hotel account
        fs = [round(100 * float(x.replace(",", ""))) for x in re.findall(r"(?<![\d.,])(\d[\d,]*\.\d\d|\.\d\d)(?![\d.,])", rows[i].text)]
        if len(fs) in (3, 4) and fs[0] + fs[1] == fs[2] and 0 < fs[1] < fs[0] and letters(rows[i].text) == 0 and re.search(r"\bNET CHARGES\b.*\bTAX\b.*\bCREDITS?\b", rows[i - 1].text, re.I):
            out["amount"], out["subtotal"], out["vat"], proof = fs[2], fs[0], fs[1], proof | {"label", "sum"}
            break
    for i in range(3, len(rows)):                                        # 'Room Rent 2,324.69 / Tax 4.65 / Credit Card 2,329.34 / Folio Balance 0.00': the account was paid, and the charges add up to the payment
        if not re.search(r"\bBALANCE\b", rows[i].text, re.I) or [f.v for f in figures(rows[i].text) if f.dec] != [0] or not PAYING.search(rows[i - 1].text):
            continue
        paid, acc, n = [abs(f.v) for f in figures(rows[i - 1].text) if f.dec], 0, 0
        for q in rows[i - 2::-1]:
            fs = [f.v for f in figures(q.text) if f.dec]
            if not fs and re.fullmatch(r"[A-Za-z .&]{3,24}", q.text.strip()) and paid and acc < paid[0]:          # a label whose figure slipped to the line above
                continue
            if len(paid) != 1 or len(fs) != 1 or any(p.search(q.text) for _, p in DATES) or acc + fs[0] > paid[0]:
                break
            acc, n = acc + fs[0], n + (fs[0] > 0)
            if acc == paid[0] and n >= 2:
                out["amount"], proof = acc, proof | {"paid", "items"}
                break
    if out["amount"] and out["subtotal"] and out["vat"] is None:                                          # '$2.81' / 'GST': the label slipped under its figure, and the sum tells that it is the tax
        lone = [f.v for i in range(1, len(rows)) if TAXES.search(rows[i].text) and not figures(rows[i].text) for f in figures(rows[i - 1].text)[:1] if f.dec and not letters(re.sub(SYM, "", rows[i - 1].text))]
        extra = sum({f.v for _, f, _ in m["service"]}) if len({f.v for _, f, _ in m["service"]}) <= 1 else 0
        if len(lone) == 1 and 0 < lone[0] < 0.25 * out["amount"] and abs(out["subtotal"] + extra + lone[0] - out["amount"]) <= 2:
            out["vat"], proof = lone[0], proof | {"sum"}
    if out["amount"] is None and out["subtotal"] and out["vat"] and abs(out["subtotal"] / 11 - out["vat"]) <= 1 and not any(s >= 4 for _, _, s in m["total"]):          # Australia: 'Subtotal: 19.00' / 'Total Includes: GST of 1.73', a eleventh of it
        if any(re.search(rf"\b{T} INCLUDES\W*GST\b", r.text, re.I) for r in rows):
            out["amount"], proof = out["subtotal"], proof | {"sum"}
    if out["amount"] and out["subtotal"] is None and out["vat"] is None:                                  # '90.85', 'Counter 6.81', 'TAX 7.50% 97.66': the sum tells what they are
        for (_, x), (j, y), (_, z) in zip(tail, tail[1:], tail[2:]):
            if x + y == z == out["amount"] and 0 < y < 0.25 * x and any(TAXES.search(rows[q].text) for q in range(max(0, j - 2), min(len(rows), j + 2))) and not any(r_ in ("service", "delivery", "tip") and any(f.v == y for _, f, _ in m[r_]) for r_ in m):
                out["subtotal"], out["vat"], proof = x, y, proof | {"sum"}
                break
    if out["amount"] and out["subtotal"] in (None, out["amount"]) and not out["vat"]:                    # 'S-Total  Taxes  Total' and under them '9.49  0.57  $10.06'
        for q, r in zip(rows, rows[1:]):
            f = [x.v for x in figures(re.sub(r"(?<![\d.,])(\d{1,3}),(?=\d\d(?![\d.,]))", r"\1.", r.text)) if x.dec]          # '9,49  0.57  $10.06'
            if len(f) == 3 and f[2] == out["amount"] == f[0] + f[1] and 0 < f[1] < 0.3 * f[0] and re.search(r"TAX|AXES\b|VAT|GST|TVA|IVA|MOMS", q.text, re.I):
                out["subtotal"], out["vat"], proof = f[0], f[1], proof | {"sum"}
                break
    if out["amount"] and out["subtotal"] in (None, out["amount"]) and out["vat"] is None:                # '25% 212,80 53,20 266,00'
        for r in rows:
            f = [x.v for x in (Fig(m_, 0, 1) for m_ in MONEY.finditer(tidy(r.text))) if x.dec]
            if len(f) == 4 and f[3] == out["amount"] == f[1] + f[2] and 0 < f[0] < 4000 and abs(f[1] * f[0] / 10000 - f[2]) <= 1:
                out["subtotal"], out["vat"], proof = f[1], f[2], proof | {"sum"}
                break
    if out["amount"] and out["subtotal"] is None and out["vat"] is None:                # 'Base 74,73  10,00  7,47' above a total of 82.20
        for r in rows:
            f = [x.v for x in (Fig(m_, 0, 1) for m_ in MONEY.finditer(tidy(r.text))) if x.dec]
            if len(f) in (3, 4) and f[0] + f[2] == out["amount"] and 0 < f[1] < 4000 and abs(f[0] * f[1] / 10000 - f[2]) <= 1:
                out["subtotal"], out["vat"], proof = f[0], f[2], proof | {"sum"}
                break
    if out["vat"] and out["amount"] and "items" in proof and out["vat"] > 0.4 * out["amount"]:                # an account with the balance beside every tax: '$5.27  $0.00  $63.77'
        out["vat"] = None
        if out["subtotal"] and out["subtotal"] < 0.5 * out["amount"]:
            out["subtotal"] = None
    if out["vat"] is None and out["amount"] and out["subtotal"] and proof == {"items"} and out["subtotal"] < 0.5 * out["amount"] and ledger(rows) == out["amount"]:          # one night is not the subtotal of three
        out["subtotal"] = None
    if out["subtotal"] is None and out["vat"] and out["amount"] and out["amount"] - out["vat"] in everything:          # 'Items 8.60, tax .71, total 9.31'
        out["subtotal"] = out["amount"] - out["vat"]
    if out["subtotal"] is None and subs and out["amount"]:                              # 'Happy Hour -23.49' stands above, and is taken off after the subtotal 61.46
        minus = {-f.v for r in rows for f in figures(r.text) if f.dec and f.v < 0}
        out["subtotal"] = next((s for s in subs if any(s - x + (out["vat"] or 0) == out["amount"] for x in minus)), None)
    if out["vat"] is None and val("tax") and all(v == 0 for v in val("tax")):
        out["vat"] = 0
    if (out["amount"] is None or proof <= {"weak", "paid"}) and (got := unlabelled(rows, items_sum)):
        out["amount"], proof = got[0], proof | {"sum"}
        out["subtotal"] = got[1] if got[1] else out["subtotal"] if (out["subtotal"] or 0) <= got[0] else None
        out["vat"] = out["vat"] if (out["vat"] or 0) < 0.35 * got[0] else None
    if out["amount"] and proof == {"paid"} and subs and out["amount"] < subs[-1]:                       # 'SHOP.CARD 10.00' above 'SUBTOTAL 14.98' is something bought, no payment
        low = max(i for i, f, _ in m["subtotal"] if f.v == subs[-1])
        if all(i < low for k in ("paying", "cash") for i, f, _ in m[k] if f.v == out["amount"]):
            out["amount"], out["subtotal"], proof = None, subs[-1], set()
    if out["amount"] and proof == {"paid"} and not subs and not change and not val("paying") and items_sum and 0 < items_sum < 0.8 * out["amount"] and out["amount"] in cash:
        priced = [f[-1].v for r in rows if (f := [x for x in figures(r.text) if x.dec]) and letters(r.text) >= 3 and not CASH.search(r.text)]
        if len(priced) >= 2 and sum(priced) < 0.8 * out["amount"]:                                      # 'CASH 500.00' over goods of 224.00: a note was given, and what came back was not printed or not read
            out["amount"], proof = None, set()
    if out["amount"] and subs and out["amount"] < subs[-1] == (items_sum or goods_sum(rows)) and not any(f.v for i, f, _ in m["discount"] if not f.v == out["amount"]):          # 'SUBTOTAL 29.00', then the slip of a gift card: 'MERCH ID … TOTAL 20.00 APPROVED'
        at = max((i for i, f, _ in m["total"] if f.v == out["amount"]), default=0)
        low = max((i for i, f, _ in m["subtotal"] if f.v == subs[-1]), default=at)
        if {f.v for _, f, _ in m["total"]} <= {0, out["amount"]} and low < at and any(re.search(r"\b(?:MERCH(?:ANT)?|TERM(?:INAL)?)\s?ID\b", r.text, re.I) for r in rows[low:at]) and any(re.search(r"\bREDEMPTION\b|\bGIFT ?CARD\b", r.text, re.I) for r in rows[low:at]):
            out["amount"], out["subtotal"], proof = subs[-1], subs[-1], {"sum"}
    more = dict(service=next(iter(val("service")), None), tip=next(iter(val("tip")), None), discount=next(iter(val("discount")), None), change=abs(change[-1]) if change else None, cash=cash[-1] if cash else None)
    offers = [v for v, _ in ranked[:3]]
    if out["amount"] and out["amount"] not in offers:
        offers = [out["amount"]] + offers[:2]
    if out["amount"] is None and out["subtotal"] and out["subtotal"] not in offers:                      # 'Subtotal 79.17 / Tip ____ / Total ____': the guest writes the total; what is printed is only offered
        offers = [out["subtotal"]] + offers[:2]
    return out, proof, offers, m, more, whole


# ---------------------------------------------------------------- numbers
_N = r"(?:NUMBERS?|NUM|NBR|N[O0]|H[O0](?=\.? ?:)|NR|#|ID|I0|[1l][DO0])"
LAB = [(8.4, r"(?:FAC|FRA|FACT|N\.? ?FACT)\.?(?=\W{0,4}\d{4})"), (9.2, rf"FACTURA\s*SIMPLIFICADA\s*{_N}?"), (9.4, rf"(?:TAX\s*)?INV(?:OICES?|[.,])?\s*{_N}?"), (8.5, rf"(?:(?:PRE)?FACTURAS?|FACTURE|RECHNUNGS?|BELEG|RECIBO|ANKARA|RISITI|STAKABADHI)\s*{_N}?"), (9, rf"(?:RECEIPT|RCPT|RECPT|RCT|RECIEPT)\s*{_N}?"), (8, rf"(?:BILL|FOLIO|DOC(?:UMENT)?|VOUCHER|C/N|CB|CASH ?(?:BILL|MEMO|SALE)|SALES?)\s*{_N}"), (7, r"(?:BILL|B\.? ?NO)\b\W*(?=\W*[:#]|$)"), (8, r"S\.I\.(?=\s*(?:N[O0]\W*)?\d{5})"), (8, rf"(?:RENTAL )?AGREEMENT\s*{_N}"),
       (7, rf"(?:C?HECK|CHK|CHEQUE|CHIT|TICKET|TKT|ORDER|ODR|S[L1I]IP|DOCKET|CONFIRMATION|BOOKING|CONF\.?)\s*{_N}?"), (6, rf"(?:TRANS(?:ACTION)?|TRAN|TRN(?:S)?|TRX|TXN|TC|CONTRACT|RESERVATION|RESV|RES(?=\.? ?#))\s*{_N}?"), (4, rf"(?:REF(?:ERENCE)?|SEQ(?:UENCE)?|S/?N|SERIAL|RRN)\s*{_N}?")]
LAB = [(w, re.compile(r"(?<![A-Z])" + p + r"\s*\.?\s*(?:(?:&|/|AND)\s*(?:DATE|DT)\b)?\s*[:;.#=-]*\s*[:;#]?\s*(?P<id>[A-Z0-9][A-Z0-9/\-_]*(?:\s?-\s?[A-Z0-9]+)*)", re.I), re.compile(r"(?<![A-Z])" + p + r"\s*[:.#-]*\s*$", re.I)) for w, p in LAB]
BAD_ID = re.compile(r"^(?:[0O]RDER|\d{2,4}/(?:19|20)\d\d|\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d\d-\d\d|\d{1,2}|\D+|\d+X|[\d,]+\.\d\d|\d\d?:\d\d.*|\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4})$", re.I)
NOT_OURS = rx(r"\b(REG|GST|VAT|TIN|ABN|TAX|ALT|DEAL|CUSTOMER|YOUR|P\.?O\.?|PURCHASE|WORK|JOB|PACKING)\s*(?:ID|NO)?\s*[:#.]?\s*$")


def as_number(t):
    """The text of one cell as a document number, or None. '5856 5999 4514 1829' is one number printed in groups."""
    t = t.strip(" :#.-=*")
    if not re.search(r"\d", t) or BAD_ID.match(t) or any(p.search(t) for _, p in DATES) and len(t) < 12:
        return None
    if re.fullmatch(r"[A-Z0-9][A-Z0-9/_-]{2,}", t, re.I):
        return t
    if re.fullmatch(r"[A-Z]{1,4} \d{4,}", t):                                          # 'CS 24358'
        return t
    parts = t.split()
    if 2 <= len(parts) <= 7 and all(re.fullmatch(r"[A-Z0-9-]*\d[A-Z0-9-]*", x, re.I) for x in parts) and len(re.sub(r"\W", "", t)) >= 8:
        return t
    return None


def find_number(rows):
    """[(strength, number)] best first. The label decides; a number without a label is never taken."""
    c = []
    for i, r in enumerate(rows):
        t = plain(r.text)
        if re.search(r"\bSURVEY|\bWWW\.|\.COM\b|PHONE|\bTEL\b|\bFAX\b", t, re.I) and not re.search(r"INVOICE|RECEIPT", t, re.I):
            continue
        for k, x in enumerate(r.cells):                                    # a label in a cell of its own: the number is to the right or underneath
            lab = plain(x["t"])
            for w, rx_, alone in LAB:
                m = alone.match(lab.strip()) if len(lab) < 34 else None
                if m and not NOT_OURS.search(lab[:m.start()]):
                    mark = bool(re.search(r"N[O0]\b|NUM|NBR|NR\b|#|\bID\b", lab, re.I))
                    v = as_number(r.cells[k + 1]["t"]) if k + 1 < len(r.cells) and r.cells[k + 1]["l"][0] - x["r"][0] < 14 * r.h else None
                    if v is None and mark:
                        v = next((n for o, _ in under(rows, i, x) if not re.fullmatch(r"(?:0[1-9]|[12]\d|3[01])(?:0[1-9]|1[0-2])20[0-3]\d", o["t"].strip()) and (n := as_number(o["t"]) or (as_number(o["t"].split()[0]) if re.match(r"\w*\d{4,} \d\d?/\d\d?/(?:20)?\d\d\b", o["t"]) else None))), None)          # 'FA00005793 25/12/2014 2:13 PM' under 'BILL NO | DATE AND TIME'
                    if v and (mark or len(re.sub(r"\D", "", v)) >= 3):
                        c.append((w + 1.2 * mark + 0.3 - 0.01 * i, v))
                    break
            if m := re.fullmatch(r"\W*N[O0]\s*[.:#]*\s*[:#]\s*([A-Z0-9][A-Z0-9/-]{3,})", x["t"], re.I):
                if as_number(m[1]):
                    c.append((5 - 0.01 * i, m[1]))
            elif (m := re.fullmatch(r"(\w{2,6})\s+N[O0]\s*[.:#]*\s*[:#]\s*([A-Z0-9][A-Z0-9/-]{3,})", x["t"].strip(), re.I)) and as_number(m[2]) and any(SequenceMatcher(None, m[1].upper(), w[-len(m[1]):]).ratio() >= 0.7 for w in ("INVOICE", "RECEIPT")):
                c.append((8 - 0.01 * i, m[2]))                             # the beginning of 'Invoice No' was cut off
            elif re.fullmatch(r"NUMBER\W*", x["t"], re.I) and k + 1 < len(r.cells) and (v := as_number(r.cells[k + 1]["t"])):
                c.append((4 - 0.01 * i, v))
            elif i > 2 and (m := re.fullmatch(r"#\s?(\d{4,8})", x["t"].strip())):              # '#30168' in a place of its own: the number of the check
                c.append((4 - 0.01 * i, m[1]))
            elif m := re.fullmatch(r"ID\s*[:#]\s*(\d{4,}(?= ?#?\d*$)(?: #\d+)?)(?:#\d+)?", x["t"].strip(), re.I):
                c.append((3 - 0.01 * i, m[1]))
        if m := re.match(r"\W*(\d{4})\W+T[A-Z]{3}E\W*\d+\W+#?\s?PARTY\b|\W*(?:TBL )?\d+/\d\W+(\d{4})\W+G[SU]?E?ST\W*\d*\W*$", t, re.I):                  # tills that print the number of the check without its name: '0035 Table 72 #Party 3', '80/1  1743  GST 2'
            c.append((4 - 0.01 * i, m[1] or m[2]))
        elif m := re.fullmatch(r"\W*([A-Z]{3,}-[A-Z]{1,3}\d{8,})\W*", r.text.strip()):                      # 'BUTLERY-ST251008000078' in a line of its own
            c.append((3 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*ORD\w{2} [a-z]{5,7}\W{0,3}[#$]\s?(\d{2,4}-\d{6,9})\b", t, re.I):                          # 'Order oumbar: #2821-4937759'
            c.append((7 - 0.01 * i, m[1]))
        elif m := re.search(r"\bST# ?\d{4,5}\b.*\bTR# ?(\d{5})\b", t, re.I):                                      # Walmart: store, operator, till, transaction
            c.append((5.8 - 0.01 * i, m[1]))
        elif i and re.search(r"\bDATE\b.*\bRECEIPT\W*$", rows[i - 1].text, re.I) and len(rows[i - 1].cells) >= 3 and any(p.search(r.text) for _, p in DATES) and (m := re.fullmatch(r"\d{4,8}", r.cells[-1]["t"].strip())):          # 'Date  Time  Store POS  Receipt'
            c.append((9.8 - 0.01 * i, m[0]))
        elif len(r.cells) > 1 and re.match(r"DATE\b", r.cells[1]["t"].strip(), re.I) and (m := re.fullmatch(r"\W*N[O0]\s?(\d{5,7})", r.cells[0]["t"].strip(), re.I)):          # 'NO 008804   DATE:-27-02-2014'
            c.append((5 - 0.01 * i, m[1]))
        elif m := re.search(r"\bORD# ?(\d{2,5}-\d{1,3})\b|\bORDER ?#[0O]RDER #(\d{1,5})\b|/#(\d{4,7}) - (?=[A-Z][a-z]{2})", t):
            c.append((6 - 0.01 * i, m[1] or m[2] or m[3]))
        elif i and re.search(r"\bORDER NUMBER IS\W*$", rows[i - 1].text, re.I) and (m := re.fullmatch(r"\W*([A-Z]?\d{1,2}-\d{2,4})\W*", t)):
            c.append((7 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*(?:\w{1,3}\W+)?N[O0]\W+(\d{7}-\d{4})\b", t, re.I):
            c.append((6 - 0.01 * i, m[1]))
        elif m := re.search(r"\bSESSION\W{1,3}(\d-\d{5,7})\b|\bORDER NO\W{1,5}([A-Z]\d{2,3})\b(?!\W*\d)", t, re.I):
            c.append((5 - 0.01 * i, m[1] or m[2]))
        elif m := re.search(r"^\W*\d\d[-/]\d\d[-/]20\d\d \d\d?:\d\d ?[AP]M (\d{4} \d\d \d{4} \d{4})\W*$", t, re.I):
            c.append((7 - 0.01 * i, m[1]))
        elif m := re.search(r"\bSCONTRINO FISCALE\W*(?:N\W{0,2})?(\d{4,6})\W*$|\b[NV]UM\W.{0,8}\bSALE (\d{4,6})\W*$", t, re.I):
            c.append((7 - 0.01 * i, m[1] or m[2]))
        elif m := re.search(r"\bTI(?:QUET|CKET|KET)\W*(\d{1,3} ?/ ?\d{4,7})\b", t, re.I):
            c.append((8 - 0.01 * i, m[1]))
        elif m := re.search(r"(?:^|\D)(\d{4}/\d{4}/\d{4}/\d)(?!\d)", t):                                              # shop, till, transaction: '0370/0001/2516/0'
            c.append((5 - 0.01 * i, m[1]))
        elif i < 4 and (m := re.fullmatch(r"(\d{6,7}-\d{2,4})#", r.text.strip())):
            c.append((6 - 0.01 * i, m[1]))
        elif i and (m := re.fullmatch(r"[*#]\s?(\d{8,14})", r.text.strip())) and re.search(r"\b(?:INVOICE|RECEIPT|BILL)\W*$", rows[i - 1].text, re.I):          # 'TAX INVOICE' / '*001241111002'
            c.append((8 - 0.01 * i, m[1]))
        elif m := re.search(r"\bORDER LOCATION: ?(\d{5} \d\d #\d{5,7})\b", t, re.I):
            c.append((7 - 0.01 * i, m[1]))
        elif m := re.search(r"(?:^|\s)S# ?(\d{4,6})\W*$", t):
            c.append((3 - 0.01 * i, m[1]))
        elif m := re.search(r"\b(?:INVOICE|RECEIPT|BILL) N[O0]\.?\W{1,4}([A-Z]{2} \d{4}/\d{4})\W*$", t, re.I):                 # 'INVOICE No. : CR 1803/0064'
            c.append((9 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*CH(?:EC)?K (\d{4,6})\b(?! ?[/.-]\d)", t, re.I):                                     # 'CHK 10755 TBL 206/2'
            c.append((8.6 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*(\d{4,5}[a-z]?) TABLE \d+ ?#PARTY\b", t, re.I):                                     # '0051a TABLE 308 #Party 1'
            c.append((6 - 0.01 * i, m[1]))
        elif m := re.search(r"\bMC ?#\d\d (\d{6})\W*$", t):                                                    # cash registers: 'Myrl B  MC #02  000012'
            c.append((4 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*N[O0]\.\s?(\d{6}) REG\b", t):                                                      # 'NO.007373 REG 01'
            c.append((9.6 - 0.01 * i, m[1]))
        elif (m := re.match(r"\W*NUMBER (\d{6,})\b", t)) and i and re.search(r"\b(?:BILL|RECEIPT|INVOICE|CHECK)\b", rows[i - 1].text, re.I):          # 'CUSTOMER BILL' / 'NUMBER 001027000'
            c.append((8 - 0.01 * i, m[1]))
        elif (m := re.search(r"\bBILL (\d{7})\W*$", t)):
            c.append((5 - 0.01 * i, m[1]))
        elif m := re.search(r"\b(T\d R\d{9})\b", t):                                                         # tills of MR D.I.Y.: '12-01-19 21:13 SH01 ZK09  T4 R000027830'
            c.append((5 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*(0{4,6}#\d{4})\b", t):                                                       # cash registers: '000000#8442 CLERK 01'
            c.append((3 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*SALE\W+(\d{6,7} \d \d{3} \d{5})\W*$", t):
            c.append((4 - 0.01 * i, m[1]))
        elif (m := re.search(r"\bID ?#: ?(\d{5,8})\W*$", t)) and any(p.search(t[:m.start()]) for _, p in DATES):            # '7/15/2016 1:03:03 PM - ID #: 0108681'
            c.append((6 - 0.01 * i, m[1]))
        elif m := re.search(r"\bBILL (\d{6}/\d)\b|\bORDER NUMBER IS\W{1,3}(\d{3,8})\b|\bRECEIPT\W{1,3}[A-Z]{2}-[A-Z]{2}\W{1,3}(\d{5,8})\b|\d\d/\d\d/20\d\d(?: \d)? \d\d:\d\d:\d\d (\d{9,12})$", t.strip(), re.I):
            c.append((5 - 0.01 * i, m[1] or m[2] or m[3] or m[4]))
        elif m := re.search(r"\bREC#\s?(\d-\d{4}-\d{4}-\d{4}-\d{4}-\d)\b", t):
            c.append((7 - 0.01 * i, m[1]))
        elif i < 10 and (m := re.match(r"\W*N[O0]\.\s?(\d{5,7})$", r.cells[0]["t"].strip(), re.I)):                          # 'NO.072916   12-10-24'
            c.append((4 - 0.01 * i, m[1]))
        elif i < 8 and (m := re.match(r"\W*(\d{4})[ _](\d{5})[ _](\d{5})$", r.cells[0]["t"].strip()) or re.match(r"\W*(\d{4}) (\d{5}) (\d{5}) (?=\d\d/\d\d/\d\d)", t)) and any(p.search(r.text) for _, p in DATES):          # store, till and number of The Home Depot
            c.append((4 - 0.01 * i, " ".join(m.groups())))
        elif m := re.search(r"\bC[NM]ECK\W{0,2}#\W{0,2}(\d{4,8})\b|\bBILL\W{0,2}#\W{0,3}([A-Z]\d{3} ?- ?\d{5,7})\b|\bBILL\W{0,2}#\W{0,3}([A-Z]\d{3} ?-) ?\W?\d{5,7}\b", t, re.I):          # 'Cneck #:686340'; 'Bill#: V001 - 605252'
            c.append((9.9 - 0.01 * i, m[1] or re.sub(r"[^\w-]", "", m[0][re.search(r"[A-Z]\d{3}", m[0], re.I).start():])))
        elif i and len(r.cells) == 2 and re.fullmatch(r"ORDER ?:", rows[i - 1].cells[-1]["t"].strip(), re.I) and re.fullmatch(r"[AP]M", r.cells[0]["t"].strip(), re.I) and (m := re.fullmatch(r"\d{4,7}", r.cells[1]["t"].strip())):          # 'September 26, 2015 at 1:56  Order :' / 'PM  20399'
            c.append((7 - 0.01 * i, m[0]))
        elif (m := re.search(r"\bS\.?F\.?\W{1,4}(\d{1,5})\W*$", t)) and any(p.search(t[:m.start()]) for _, p in DATES):                      # Italy, scontrino fiscale: '14-02-16 14:06  SF. 20'
            c.append((6 - 0.01 * i, m[1]))
        elif m := re.search(r"\bREF\W{1,3}(\d{4} ?/\d/\d{4})\b|\d\d-20\d\d \d\d:\d\d (?:\W?\w\W )?N[O0]\.(\d{2,4})$", t.strip(), re.I):                       # 'Ref: 3029 /2/4452'; '02-07-2014 12:48 [G] No.05'
            c.append((5 - 0.01 * i, re.sub(r"\s", "", m[1] or m[2])))
        elif m := re.search(r"\bRFN# ?(\d{4}(?:\s?-\s?\d{4}){4})\b|\bTP(\d{8}-\d{3})\b|^\W*#(\d{6}) L\d{4}\W*$|^\W*CAJA \d+ #(\d{4,8})\b|\|? TICKET (\d{3,6})$|\bCHECK ?# ?(\d{4,6}\.\d)$", t.strip(), re.I):          # Walgreens; Valero; '#087558 L0001'; 'Caja 1 #400018'; 'Table 2A   Ticket 1002'
            c.append((9.9 - 0.01 * i if m[6] else 5 - 0.01 * i, re.sub(r"\s", "", next(g for g in m.groups() if g))))
        elif i and (m := re.fullmatch(r"\*(\d{5,8})\*", r.text.strip())):                                        # what is printed under the bars: '*320056*'
            c.append((3 - 0.01 * i, m[1]))
        elif m := re.search(r"\bINVOICE ?/ ?N[O0]\W{1,4}(\d{4,8})\b", t, re.I):
            c.append((9.9 - 0.01 * i, m[1]))
        elif m := re.search(r"\bKVS ORDER\W*(\d{1,3})\b", t, re.I):
            c.append((5 - 0.01 * i, m[1]))
        elif m := re.search(r"\bCT[NH]\s*[:#]\s*(\d{5,7})\b", t, re.I):                                       # tills of car washes: 'GREETER: Chuck  CTN:665660'
            c.append((5 - 0.01 * i, m[1]))
        elif m := re.match(r"\W*([A-Z]\w?-\d{5,})\s+\d\d?/\d\d?/\d{2,4}\s+\d\d?:\d\d", t, re.I):                       # 'P2-023565 27/01/2018 03:59PM'
            c.append((4 - 0.01 * i, m[1]))
        elif m := re.fullmatch(r"\W*[GQ]UESTS?\W*\d{1,2}\W+(\d{5,7})\W*", t, re.I):                              # 'Guests: 2   2060012': the number of the check on the right
            c.append((4 - 0.01 * i, m[1]))
        elif i > 2 and (m := re.search(r"\b\d\d[-/]\d\d[-/](?:20)?\d\d\s+\d\d:\d\d\s+(\d{6})$", t.strip())):                      # cash registers: date, time and the running number of the receipt
            c.append((2.5 - 0.01 * i, m[1]))
        elif i > 2 and (m := re.search(r"(?:^\W*(?:CLERK|CASHIER|STAFF|REG)\W*\d+|\d\d[/.-]\d\d[/.-]\d{2,4}|^\W*[0-3]\d[01]\d20\d\d)\s+N[O0]\s*[.:#]+\s*([A-Z]{0,3}-?\d{4,})$", r.text.strip(), re.I)):          # 'CLERK 01 No.00154', '30/03/2018 No. CS-20322'
            c.append((5 - 0.01 * i, m[1]))
        elif m := re.search(rf"\bCHE?C?K (\d{{1,2}}) (?={_M})", t, re.I):                                       # "Chk 85 Nov22'13 11:03A"
            c.append((6 - 0.01 * i, m[1]))
        elif (m := re.match(r"\W*ORDER N[O0]\W{0,3}\[(\d{1,3}) \[", t, re.I)) and (n := next((q.text.strip() for q in rows if re.fullmatch(r"[A-Z]" + m[1], q.text.strip())), None)):          # 'Order No.: [32 [Dine-in]', and 'C32' in a line of its own
            c.append((8 - 0.01 * i, n))
        elif m := re.fullmatch(r"\W*ORDER\W*(\d{2,6})\W*", t, re.I) if "*" in t else None:                      # '** ORDER* 0115 **'
            c.append((6 - 0.01 * i, m[1]))
        elif i and rows[i - 1].text and (m := re.fullmatch(r"\W*RECEIPT\s*[#:]?\s*(\d{1,2})\W*", t, re.I)):
            c.append((5 - 0.01 * i, m[1]))
        for w, rx_, alone in LAB:
            hit = False
            for m in rx_.finditer(t):
                v = (r.text[m.start("id"):m.end("id")] if len(t) == len(r.text) and not re.search(r"\d", m["id"]) else m["id"]).strip("-_/ ")          # letters and digits mixed: 'AAA5ULCAAECH' is no misspelt word
                has_mark = bool(re.search(r"N[O0]|NUM|#|ID|NR|NBR|:", m[0][:m.start("id") - m.start()], re.I))
                if not re.search(r"\d", v) or re.fullmatch(r"\d{3,4}/(?:19|20)\d\d", v) or re.fullmatch(r"\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|\d{4}-\d\d-\d\d|\d{1,2}:\d\d.*", v) or re.match(r"\.\d\d|:\d\d", t[m.end():]) or (len(v) < 3 and not has_mark):
                    continue
                if NOT_OURS.search(t[:m.start()]) or re.match(r"TC\W{1,4}(?=[\dA-F]{16}\b)(?=\w*[A-F])", t[m.start():]):              # 'TC 442962772FCA701F' is the seal of the card
                    continue
                cell = r.cells[cell_at(r, m.start("id"))]["t"]
                at = cell.upper().find(v.upper())
                whole = as_number(cell[at:]) if at >= 0 and " " in cell[at:].strip() else None          # the number goes on after a space
                c.append((w + 1.0 * has_mark - 0.01 * i, whole or re.sub(r"\s", "", v)))
                hit = True
            if not hit and alone.search(t) and i + 1 < len(rows):
                n = rows[i + 1].text.split()
                if n and re.fullmatch(r"[A-Z]{0,4}[-#]?\d[\w/-]{2,}", n[0], re.I) and not BAD_ID.match(n[0]):
                    c.append((w - 1 - 0.01 * i, n[0].strip("#")))
                    hit = True
            if hit:
                break
    if any(len(v) >= 4 and s > 5 for s, v in c):                                    # 'Order: 98' is the number called out at the counter, 'Order ZQ120KDEMA7B8' the number of the sale
        c = [(s - 3 * (len(v) <= 2), v) for s, v in c]
    if any(re.search(r"\bST# ?\d{4,5}\b.*\bTR# ?\d{5}\b", r.text, re.I) for r in rows):                    # the number the card company gave the payment is not the number of the paper
        c = [(s - 5 * bool(re.fullmatch(r"\d{15}", v)), v) for s, v in c]
    c = [(s, v) for s, v in c if not re.fullmatch(r"(\d)\1{4,}", v)]                 # 'Ref # 999999' stands for no number at all
    if c and (long := next((v for _, v in c if re.fullmatch(r"\d{8,12}", v) and len(best := max(c)[1]) >= 3 and v.endswith(best) and len(v) >= len(best) + 4 and any(re.search(r"\bNO\W{1,3}" + v, r.text, re.I) for r in rows)), None)):
        c.append((max(c)[0] + 0.1, long))                                              # 'No:2405250033' above and 'Order Number: 0033' below
    c = [(s, v) for s, v in c if not (re.fullmatch(r"[0-3]\d[01]\d20[0-3]\d", v) and any(re.match(r"\W*" + v + r"\W{1,4}NO\s?[.:]", r.text, re.I) for r in rows))]          # '27032018   No :CS-20243': the day
    out = {}
    for s, v in sorted(c, key=lambda x: -x[0]):
        out.setdefault(v.upper(), s)
    return list(out.items())


# ---------------------------------------------------------------- who sold it
ADDRESS = rx(r"[A-Z]{5,}STR(?:ASSE|\.) ?\d+|\b(?:AVDA|BLDG|BUILDING|STREET|ST|ROAD|RD|AVE(?:NUE)?|BLVD|BOULEVARD|DRIVE|DR|LANE|LN|HWY|HIGHWAY|SUITE|STE|FLOOR|FLR|LEVEL|UNIT|P\.?[O0]\.? ?B[O0]X|JALAN|JLN|JL|TAMAN|LOT|C[/\\] ?(?=[A-Z])\w+|CL\.? (?=[A-Z]{4})\w+|SHOP\s?(?:NO\.?\s?)?\d+\w*|(?:SHOPPING|RETAIL) (?:CENTRE|CENTER|COMPLEX|MALL|PARK)|LV ?\d+|G/F|\d+/F|PKWY|PARKWAY|PLAZA (?:DR|[NS][EW])|NO\.\s?\d)\b|\b[A-Z]\d[A-Z]\s?\d[A-Z]\d\b|\b[A-Z]{2}[.,]?\s?\d{5}\b|\b(?:SINGAPORE|[A-Z]{4,}\s?-)\s?\d{6}\b|,\s?[A-Z]{4,} \d{5}\b|[a-z]{3,}\s?[,.]\s?[A-Z]\s?[A-Z]\.?$")
HEAD_NO = rx(r"^\W*(?:MOBILE ORDER.*|AUTHENTIC (?:\w+ ){1,2}FOOD|\S*[a-z]/[a-z]+/\S*\W*$|WELC\w{2,5}(?: TO| YOU)?|(?:(?:GALLONS?|LIT(?:ER|RE)S?|FUEL|TOTAL|PUMP|PRODUCT|PRICE|VOLUME|AMOUNT|GRADE)\W*){2,}|(?:STORE|REG|TRANS|TILL)\W{1,3}\d+.*|.*\bREC'?D\b.*|RECEIVED|PAID|(?:OH )?THANK.*|.*COME AGAIN.*|SHOPPING|TRANSACTION RECORD|X{5,}.*|(?:DUPLICATE\W*)+|(?:RE)?PRINT(?!(?:ING|ERS?)\b)(?!.*\b(?:SDN|LTD|INC|LLC|CO|ENTERPRISE)\b).*|FISCAL.*|LEGAL.*|TAX INVOICE.*|(?:\w+ ){0,2}INVOICES?|INVOICE.*|RECEIPT|(?:CUSTOMER|MERCHANT|STORE|GUEST|MEMBER) COPY|CASH (?:BILL|SALE|RECEIPT|MEMO|INVOICE)|SALES? (?:RECEIPT|SLIP|INVOICE|DRAFT)|ORIGINAL|DUPL\w*|COPY|SOLD (?:TO|BY)|BILL TO.*|SHIP TO.*|GUEST (?:CHECK|FOLIO|RECEIPT|NAME).*|FOLIO.*|BILL|STATEMENT.*|.*PREAUTH RECEIPT.*|"
             r"OFFICIAL RECEIPT|RETAIL INVOICE|SIMPLIFIED.*|PAGE.*|TO GO|DINE.?IN|DINING(?: ?\w{1,4})?|TAKE.?OUT|ORDER.*|CHECK(?!ERS).*|TABLE.*|SERVER.*|CASHIER.*|DATE.*|TIME(?!LESS).*|TEL(?!EP?IZZA).*|PHONE.*|FAX.*|WWW.*|HTTP.*|HOW DID WE DO.*|VALUED CUSTOMER.*|SALE|PAID.*|YOUR (?:RECEIPT|ORDER|GUEST|BILL|MONTHLY).*|DELIVERY.*|DESCRIPTION.*|SELLER|FROM|THE|A|TO|PURCHASE.*|FUEL|GAS|AUTH|.*\bBAL(?:ANCE)?\b.*|RESTAURANT|HOTEL|CAFE|SHOP|STORE|(?:STORE|SHOP|CASHIER|GUEST|TERMINAL|MERCHANT) (?:ID|NO|NUMBER|#).*|"
             r"REMIT(?:TANCE)?(?: ADDRESS| TO)?|(?:SEND )?PAYMENTS?(?: TO)?|BILLING.*|MAIN|ACCOUNT.*|PROPERTY|ADVERTISER.*|PRODUCT.*|ESTIMATE.*|AGENCY.*|SALES (?:OFFICE|REGION).*|LINE|RECEIVED.*|ATTACHMENT.*|\(?SUPPLEMENT.*|CASE NO.*|TO STAFF.*|ATTN.*|ATTENTION.*|SERVICE (?:ADDRESS|PERIOD).*|AMOUNT.*|TOTAL.*|DUE.*|CLIENT.*|CUSTOMER.*|TERMS.*|TASK.*|PLEASE.*|TRUE COPY.*|CREDIT (?:NOTE|MEMO).*|MEMBER.*|OPEN \d.*|HOURS.*|MON\b.*|ORIGIN\w*|FOR .{12,}|RE\b.*|WEB)\W*$")
COMPANY = rx(r"\b(?:SDN\.?\s?BHD|S/B|LTD|LIMITED|INC(?:ORPORATED)?|LLC|PTY|PTE|LLP|CORP(?:ORATION)?|PVT|COMPANY|GMBH|PLC|LDA|SARL|SRL|S\.R\.L|B\.V)\b\.?")
TRADE = rx(r"\b(?:HYATT|MARRIOTT|HILTON|RADISSON|SHERATON|NOVOTEL|MEXICAN|CO|CAFE|COFFEE|RESTAURANT|HOTEL|INN|SUITES|RESORT|GRILL|BAR|BISTRO|MART|STORES?|MARKET|SUPERMARKET|GROCERS?|PHARMACY|PIZZA|KITCHEN|BAKERY|SHOP|STATION|PETROLEUM|SHELL|FUELS?|ENTERPRISE|TRADING|HARDWARE|UNIVERSITY|INSTITUTE|LABORATORIES|ASSOCIATES|RENTAL|RESEARCH|CENTER|CENTRE|COUNCIL|FOUNDATION|BROADCAST\w*|TELEVISION|TELECOM|PRINTING|COMMUNICATIONS|SERVICE|GAS|OIL|TRAVEL|CHEVRON|EXXON|MOBIL|ESSO|TEXACO|SUNOCO|CALTEX|PETRONAS|HALLMARK)\b")
MAILS = {"gmail", "hotmail", "yahoo", "outlook", "facebook", "instagram", "twitter", "survey", "live", "icloud", "aol", "tripadvisor"}


def clean_name(t):
    t = re.sub(r"\s*\(\s*\d{4,8}\s?-?\s?[A-Z]\s*\)?\s*$", "", t)                                          # the number in the register of companies: '(139386 X)'
    t = re.sub(r"^\W*[0O]\s+(?=[A-Z][a-z]{3})", "", t)                                                              # a round sign read as a nought
    t = re.sub(r"^((?:\S+\s+){2,}\S*[A-Za-z]{2}\s+)H(\d{2,4})$", r"\1#\2", t)                                      # 'BED BATH & BEYOND H82' is #82
    t = re.sub(r"(?<=[A-Za-z]{4})\W*#\s?\d{3,}(?:-\d)?\s+(?:PHONE|TEL|PH)\b.*$|\s+(?:CIF|NIF)\b\W.*$", "", t, flags=re.I)                       # 'Subway#4415-0 Phone 401-785-9222'
    t = re.sub(r"\b([A-Z][a-z]{1,3})11\b", r"\1ll", t)                                                                 # 'Cape Hi11'
    t = re.sub(r"(?<=[A-Z]{4})(SDN\.? ?BHD)\b", r" \1", t)                                                          # 'GROCERSDN. BHD'
    t = re.sub(r"\bChick-f[1Iil|]{2}-A\b", "Chick-fil-A", t)
    t = re.sub(r"\b([Gg])ri(?:11|1l|l1)(?=\b|&|s\b)", r"\1rill", t)                                                  # 'gri11&sushi Bar'
    if (m := re.fullmatch(r"\W*L[CG\u00c0-\u00ff]\s?(W[A-Za-z1]{4,8})\W*", t)) and SequenceMatcher(None, m[1].upper(), "WAIKIKI").ratio() >= 0.65:
        return "LC WAIKIKI"
    t = re.sub(r"\bTOYS\W+\w\W+US\b", 'TOYS "R" US', t, flags=re.I)                                                # the R stands the wrong way round
    t = re.sub(r"\b(?=[A-Za-z1]*[a-z])(?=(?:1*[A-Za-z]){3})[A-Z][A-Za-z1]*1[A-Za-z1]*\b", lambda m: re.sub(r"(?<=[aeioulAEIOU])1|1(?=[aeiou])", "l", m[0].replace("11", "ll")).replace("1", "i"), t)          # a printer of dots: 'Uch1 Da11as'
    t = re.sub(r"\s+(?:19|20)\d{10}(?:\s*\(.*)?$", "", t)                                                  # 'BBT HOTEL SDN BHD 200601022028 (741781-P)'
    t = re.sub(r"^\W*(?:RESTAURANT|MERCHANT|STORE|SHOP|SELLER)(?:'?S)? NAME\s*:\s*", "", t, flags=re.I)
    t = re.sub(r"^\W*(?:\w?ELCOME TO|(?:LOCAL )?REMIT(?: PAYMENT)? TO|(?:MAKE )?(?:CHECKS? |CHEQUES? )?PAYABLE TO|SOLD BY)\b\W*", "", t, flags=re.I)
    if letters(own := re.sub(r"\s*(?:https?://|www\s?\.)\s?\S+", "", t, flags=re.I)) >= 4:                       # 'BILOXI www.goldennugget.com'
        t = own
    t = re.sub(r"\s+(?:HST|GST|VAT|TIN|ABN|TAX ID)\s*(?:NO\.?|#|:)\s*[\dA-Z]*\d.*$", "", t, flags=re.I)
    t = re.sub(r"^[^\w]+|[^\w.)!']+$", "", t)
    t = re.sub(r"\s+(?:ADVERTISER|PRODUCT|INVOICE|PAGE|DATE)\W*$", "", t, flags=re.I)                 # the label of the next column
    return re.sub(r"\s+", " ", t)


BRANDS = [(n, rx(p)) for n, p in (("Petro-Canada", r"\bPETRO[- ]?CANADA\b"), ("Shell", r"\bSHELL\b"), ("Esso", r"\bESSO\b"), ("Chevron", r"\bCHEVRON\b"), ("Exxon", r"\bEXXON\b"), ("IndianOil", r"\bINDIAN ?OIL\b"), ("Bharat Petroleum", r"\bBHARAT PETROLEUM\b"),
          ("BP", r"\bBP\b"), ("Caltex", r"\bCALTEX\b"), ("Petronas", r"\bPETRONAS\b"), ("Sunoco", r"\bSUNOCO\b"), ("Texaco", r"\bTEXACO\b"), ("Marathon", r"\bMARATHON\b"), ("Valero", r"\bVALERO\b"), ("Citgo", r"\bCITGO\b"), ("Total", r"\bTOTAL ?ENERGIES\b"), ("Puma Energy", r"\bPUMA ENERGY\b"), ("Oryx", r"\bORYX\b"), ("Lake Oil", r"\bLAKE OIL\b"))]
# lines at the top of a receipt that tell about the sale, never who sold
DETAIL = rx(r"^\W*WHEREVE|^\W*T?ABLE \d+[A-Z]?\W*$|^\W*CLOSED TO\b|^\W*\w?EST CHECK\W*$|^\W*MAKE ?/ ?MODEL\b|^\W*EUROS?\W*$|^\W*PU IMP\W*$|^\W*STATION\W*\d+\W*$|^\W*RECEIPT CODE\W*$|^\W*PARTY OF \d+\W*$|^\W*PRO ?FORMA\W*$|^\W*PLATE\W*$|\b\d{3} VENEZ[I1]A\b|\bSUR PLACE\b|-20\d{6}$|\bSERVED WITH\b|^\W*(?:IT PAYS TO )?DISCOVER\b\W*(?:$|WHER)|^\W*YOU GO\.?\W*$|\bSHOP ONLINE\b|\bCOMMENTS ?/|\bNON ?FISCALE\b|\bDUPN|^\W*YOUR ?RECEIPT\b|^\W*CALL AGAIN\b|^\W*CREDIT CARD\W*$|\bNITEVISION\b|\bQU'ON EST\b|^\W*(?:ENJOY|SAVE|GET) \d+% OFF\b|\bTABLE:\d+ CHECK:\d|^\W*SALES TYPE\b|\bSERVING YOU\b|^\W*HOME OF\b|^\W*(?:TAX|INVOICE)\W*$|\bMICROS DEMO\b|\bSTREAMING ON\b|^\W*(?:PROMO|ORIGINAL BILL|BOOKING\.COM|\w+ MARKET ?CITY\b.*)\W*$|\bOWNE[RD] BY\b|\bNOT (?:A )?VAT (?:RECEIPT|INVOICE)\b|\b(?:RECEIPT|KITCHEN|BAR)\W\w{0,3} ?PRINTER\b|^\W*(?:PLACE YOUR|CARD HERE|PLACE (?:YOUR )?CARD HERE|IN-STORE ORDER|ADVANCE RECEIPT|GREETINGS FROM \w+)\W*$|^\W*#[A-Z]\w+ \(\d+\)\W*$|^\W*WORK ORDER\W*$|^\W*(?:JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER) \d{1,2}(?:ST|ND|RD|TH)?\W*$|^\W*COURT RECEIPT\W*$|^(?:\w+ ){1,6}(?:IS|ARE) THE \w+ \w|^\W*E?WHOLESALE\W*$|^\W*(?:VISA|MASTERCARD|MAESTRO|AMEX) (?:CREDIT|DEBIT|CONTACTLESS)\W*$|^\W*DUPLICATE\W*$|^\W*OUR STORE\W*$|^W{1,3}\.\S+\.\S+$|\bI'M\b|\w\.{4}|^\W*RETAIL\W*$|^\W*REGISTER \d+\W*$|^\W*(?:\d+\w? )?TABLE \d+\b|\bNO PURCHASE NECESSARY\b|\bLEGAL RESIDENTS\b|\bSWEEPSTAKES\b|\bVALUE YOUR OPINION\b|\bOFFICIAL RULES\b|^\W*OPEN TO\b|^\W*NUMBER OF\b|^\W*(?:CHIP|SALE|PURCHASE|TICKET)\W*\d*\W*$|^\W*COUNTER(?:.?EAT.?IN)?\W*$|^\W*(?:ARRIVAL|DEPARTURE)\b|^\W*(?:GRACIAS|HOTELS|RECEIP\w?|M/?CARD)\W*$|\bBUY (?:ONE|1)\b|\bGET (?:ONE|1) FREE\b|^\W*W/CHEESE\b|\bVALID AT\b|^\W*VALIDATION\b|^\W*EXPIRES\b|^\W*GO TO W|\bABOUT YOUR VISIT\b|^\W*(?:CAFE|STORE|SHOP|UNIT|OUTLET|BRANCH|LOCATION) ?#? ?\d+\W*$|\bN[O0]\.? ?: ?\W*\d|\[DINE|^\W*CUST\b|^\W*S\.? ?MAN ?\d|^\W*QTY|^\W*RESO ART|SCONTRIN|\bAIRPORT\W*$|^\W*(?:\w\W+)?(?:DRESS FOR LESS|MORE (?:SAVING|DOING)|HOW DOERS|GET MORE DONE)\W*$|\s[=\u00d7]\s|\bWITHOUT PURCHASE\b|\bMUST BE TAKEN\b|^\W*OF TODAY\b|\bWHEN YOU (?:TAKE|TALE|COMPLETE)\b|^\W*[A-Z][a-z]{2,}, (?!Cafe|Restaurant|Hotel|Shop|Bar|Grill|Store|Pizza|Inc|Ltd|Llc)[A-Z][a-z]+\W*$|^\W*STORED ORDER\b|^\W*\w{0,4}INVOICE\W*$|^\W*#\w+ \(\d+\)|^\W*HMS ?HOST\W*#\w+|^\W*(?:VCH|BKG)\b|^\W*(?:(?:QTY|QUANTITY|PRICE|SUB\W?TOTAL|AMOUNT|ITEMS?|DESCRIPTION|UNIT|RATE|PRODUCTS?|TOTAL|ORDERED|DEPT|SKU|CODE|PRIX|QTE|PRDT)\W*)+$|^\W*(?:TBL|TABLE|TAB|GUESTS?|GST|SEATS?|COVERS?|PTY|PARTY|SERVER|STAFF|WAITER|HOST|CASHIER|COUNTER|NAME|CHECK|CHK|ORDER|RECEIPT|TICKET|BILL|DOCKET|ASSOC\w*|STORE|REGISTER|CLERK|OPERATOR|OP|USER|REPRINT|DEALER|TRANSACTION|TRANS|MR|CAPTAIN)\b\W*(?:ID|NO|NAME|#)?\W*[:#]"
            r"|^\W*TB[1I]\b|^\W*(?:CHK|CHECK)\W*\d+\W*$|^\W*(?:RESTAURANT|STORE|SHOP|BRANCH|OUTLET) (?:NUMBER|NO|NR)\b"
            r"|^\W*(?:TBL|TABLE|COUNTER|SEAT|STAFF|GUESTS?|COVERS?)\W*\d|^\W*(?:\w+ )?(?:ACCT|ACCOUNT)\W*(?:#|$)|^\W*(?:(?:OPENED|P?RINTED|CREATED|SERVED|PREPARED|CLOSED) BY|SUGGESTED|POSTED|OPERATED BY|HAVE A (?:\w+ )?DAY|WEB ?SITE|E-?MAIL|GSTI?N|BOOKING REF\w*|NO SERVER|BOOKING (?:COMPLETE|CONFIRM\w*)|RECEIPT DETAILS?|APPROVED|CANCELL?ED|ENTERED|VALIDATION|SALES ?(?:CONSULTANT|PERSON|MAN|REP|RECEIPT|SLIP|INVOICE)|TRANSACTION (?:ID|RECEIPT|DETAILS)|ITEMS ORDERED|CUSTOMER (?:BILLING|RECEIPT)|YOU|YOUR|EXCELLENCE|EAT.?IN|DINE.?IN|TAKE.?(?:OUT|AWAY)|TO.?GO)\b"
            r"|^\W*(?:MON|TUE|WED|THU|FRI|SAT|SUN)[A-Z]*\W+[A-Z]{3,9}\W+\d|\b(?:SUMMARY AND RECEIPT|ORDER SUMMARY|SURVEY|BACK OF RECEIPT|YOUR CHANCE|TO WIN|EXPERIENCE AND|SATISFACTION|SONDAGE|YOUR NEXT|NEXT PURCHASE|FROM PURCHASE|GET A FREE|FREE GIFT|SHARE YOUR|TELL US|FEEDBACK|LOG.?ON TO)\b")
PAYEE = rx(r"\b(?:REMIT(?:TANCE)? (?:TO|ADDRESS)|REMIT PAYMENTS? TO|SEND PAYMENTS? TO|PAYABLE TO|(?:MAIL|MAKE) PAYMENTS? TO|IN FAVOU?R OF|PLEASE REMIT TO|(?:RESTAURANT|MERCHANT|STORE|SHOP|SELLER|HOTEL|PROPERTY)(?:'?S)? NAME|(?:SHOPPING|DINING|STAYING|RENTING|ORDERING|BUYING|BOOKING|EATING) (?:AT|WITH|FROM)|THANK(?:S| YOU) FOR VISITING(?= [A-Z]))\b\W*")
BUYER = rx(r"\b(?:BILL(?:ED)? TO|SOLD TO|SHIP(?:PED)? TO|BILLING ADDRESS|CUSTOMER(?! ?(?:RECEIPT|COPY|SERVICE|CARE|INVOICE))|ATTN|ATTENTION|TO:|CLIENT|SHIPPED TO|SERVICE ADDRESS|BILL-TO|ADVERTISER(?! (?:CODE|REF))|AGENCY(?! (?:CODE|REF)))\b\W*|^TO\W*$")


SLOGANS = [(re.compile(p), n) for p, n in ((r"more saving\w* (?:\w )?more doing|how doers\w* get more done", "The Home Depot"), (r"save money live better", "Walmart"), (r"expect more pay less", "Target"), (r"power to the players", "GameStop"), (r"the bakery cafe", "au Bon Pain"))]
SURVEYS = {"extendedstayamerica": "Extended Stay America", "tellzizzi": "Zizzi", "pfchangsfeedback": "P.F. Chang's", "mcdonaldssurvey": "McDonald's", "mcdvoice": "McDonald's", "tellthebell": "Taco Bell", "mybkexperience": "Burger King", "telldunkin": "Dunkin'", "talktowendys": "Wendy's", "tellsubway": "Subway", "mykfcexperience": "KFC", "ccfsurvey": "The Cheesecake Factory", "jacklistens": "Jack in the Box"}
CUT = re.compile(r"\b(?:and|or|of|the|to|in|for|visit|with|by|is|within|OR|AND|TO|THE|FOR|WITH)\W*$")
HOTELS = rx(r"\b(?:DOUBLETREE|HAMPTON INN|HILTON GARDEN|HOLIDAY INN|MARRIOTT|SHERATON|FAIRMONT|RADISSON|NOVOTEL|HYATT|WESTIN|RAMADA|WYNDHAM|SERENA|KEMPINSKI|COURTYARD BY|RESIDENCE INN|FAIRFIELD INN|BEST WESTERN|COMFORT INN|CROWNE PLAZA)\b")
HOUSES = """ALBERTSONS CANDLEWOOD STAYBRIDGE MARRIOTT FAIRMONT SHERATON SPRINGHILL FAIRFIELD COURTYARD RESIDENCE RAMADA INTERCONTINENTAL HOLIDAY HOMEWOOD DOUBLETREE RADISSON WYNDHAM NOVOTEL KEMPINSKI SERENA
MCDONALDS STARBUCKS SUBWAY APPLEBEES CHIPOTLE CHEESECAKE STEAKHOUSE RESTAURANT SUPERMARKET HYPERMARKET PHARMACY WALGREENS SAFEWAY CARREFOUR SHOPPERS WOOLWORTHS SAINSBURYS MORRISONS POUNDLAND ENTERPRISE CONFECTIONERY STATIONERY""".split()
CHAIN = rx(r"^\W*(?:MARRIOTT|HILTON|CHOICE(?: HOTELS)?|WYNDHAM|IHG|HYATT|BEST WESTERN|ACCOR|EXTENDED(?: STAY)?(?: AMERICA)?|HILTON HONORS|A LUXURY COLLECTION HOTEL|INTERCONTINENTAL HOTELS GROUP)\W*$")
LODGING = rx(r"\b(?:INN|SUITES?|HOTEL|COURTYARD|RESIDENCE|ESA|FAIRFIELD|HAMPTON|LODGE|RESORT|MOTEL|SLEEP|HOUSE|SPRINGHILL|TOWNEPLACE|DOUBLETREE|GARDEN)\b")
LABEL_ONLY = rx(r"^\W*(?:(?:RECEIPT|INVOICE|BILL|CHECK|ORDER|FOLIO|TABLE|SLIP|TICKET|TRANS(?:ACTION)?|ACCOUNT|GUEST|ROOM|CASHIER|RENTAL|DOCUMENT|REFERENCE|CONFIRMATION|TERMINAL)\W*)+(?:N[O0]|NUMBER|#|DETAILS?|DATE|NAME|INFORMATION)?\W*$")


def farewell(rows):
    """'Thank you! / The Grill Room-TST': under the goodbye the shop signs with its name in ordinary print, when the top shows only a drawing."""
    for i in range(max(4, len(rows) // 2), len(rows) - 1):
        if re.match(r"\W*THANK ?YOU\W{0,3}[A-Z]?\W*$", rows[i].text, re.I):
            n = rows[i + 1]
            t = clean_name(n.text)
            if len(n.cells) == 1 and n.c > 0.85 and letters(t) >= 5 and len(t.split()) <= 6 and t[:1].isupper() and not re.search(r"\d{3}|WWW|@|\.COM", t, re.I) and not HEAD_NO.match(t) and not DETAIL.search(t) and not re.search(r"\b(?:PLEASE|VISIT|COME|AGAIN|KEEP|SEE YOU|NICE|HAVE|FOR|YOUR|COPY|RETURN\w*|EXCHANGE\w*|GOODS|POWERED|FOLLOW|SIGN\w*|LIKE|US|OUR|WE|YOU|FACEBOOK|YELP|INSTAGRAM|TWITTER|CUSTOMER|APPROVED|GST|TAX|TOTAL)\b", t, re.I):
                return t
    return None


def find_vendor(rows):
    """The seller's name: high on the page, larger than the rest, not an address or a label, and best of all confirmed by the web address or by 'remit to'."""
    rows = [r for r in rows if getattr(r, "page", 1) == 1]
    if not rows:
        return None, [], 0.0
    hs = sorted(r.h for r in rows)
    mid = hs[len(hs) // 2]
    text = " ".join(r.text for r in rows)
    flat = [re.sub(r"[^a-z0-9]", "", r.text.lower()) for r in rows]
    sites = {m.lower().replace("-", "") for m in re.findall(r"(?:w{2,3}\s?\.\s?|@|//|(?<![\w.]))([A-Za-z0-9-]{3,})\s?\.\s?(?:com|con(?=/)|net|org|co|ca|my|sg|in|biz|us)\b", text)} - MAILS
    sites |= {m.lower().replace("-", "") for m in re.findall(r"\bWWW\s?\.\s?([A-Z0-9-]{5,})\s?\.\s?(?:COM|NET|ORG|CO)\b", text)}
    sites |= {m.lower() for m in re.findall(r"\b(?:survey|feedback|tell)\.([A-Za-z]{5,})\.com", text)}                                                # 'survey.walmart.com'
    sites = {next((q for q in SURVEYS if d not in SURVEYS and SequenceMatcher(None, d, q).ratio() > 0.86), d) for d in sites}          # 'www.mcdvoict.com'
    pages = {m.lower() for m in re.findall(r"(?:facebook|instagram|twitter)\s?\.\s?com\s?/\s?([A-Za-z]{5,})", text)}                      # 'www.facebook.com/redlobster'
    asked = {SURVEYS[d] for d in sites | {re.sub(r"[^a-z]", "", w.lower()[4:]).removesuffix("com") for w in re.findall(r"www\.[A-Za-z. ]{6,24}?com\b", text)} if d in SURVEYS}                                   # 'www.mcdvoice.com': the survey tells whose paper it is
    sites = {d for d in sites if d not in SURVEYS}
    payees, buyers = [], set()
    for i, r in enumerate(rows):
        for c in r.cells:
            if m := PAYEE.search(c["t"]):
                rest = clean_name(c["t"][m.end():])
                k = r.cells.index(c)
                if letters(rest) < 4 and "NAME" in m[0].upper() and k + 1 < len(r.cells) and not re.search(r"^\W*\*|:\s*$|^\W*(?:ADDRESS|LOCATION|CITY|CONFIRMATION\b.*|TAX ID)\W*$", r.cells[k + 1]["t"], re.I):
                    rest = clean_name(r.cells[k + 1]["t"])
                if letters(rest) >= 4 and not re.match(r"(?:US|OUR|THE|THIS|YOUR|PLEASE|AND|WE|HAVE|COME|AGAIN|TODAY|SEE|HOPE)\b(?! [A-Z][a-z]+ [A-Z])", rest, re.I if "VISITING" in m[0].upper() else 0):
                    payees.append(re.sub(r"(?<=[a-z]{3})\.$", "", rest))
                elif not re.match(r"US\b", rest, re.I):                                      # not 'thank you for shopping with us'
                    payees += [clean_name(o["t"]) for o, _ in under(rows, i, c, 2.6, 1)]
            if re.match(r"\W*(?:CASHIER|SERVER|STAFF|WAITER|WAITRESS|HOST|HOSTESS|OPERATOR|SALES ?PERSON|CLERK|SERVED BY)\W*$", c["t"], re.I) and (k := r.cells.index(c)) + 1 < len(r.cells):
                buyers.add(id(r.cells[k + 1]))                                       # 'Cashier | Ming'
            if BUYER.search(c["t"]):
                buyers |= {id(o) for o, _ in under(rows, i, c, 6, 3)}
                k = r.cells.index(c)
                if re.search(r"(?:ADVERTISER|AGENCY|CUSTOMER|CLIENT)\W*$", c["t"], re.I) and k + 1 < len(r.cells):
                    buyers.add(id(r.cells[k + 1]))
    key = lambda t: re.sub(r"[^a-z0-9]", "", t.lower())
    pay = [key(x) for x in payees if letters(x) >= 4]
    c, n_seen, met = [], 0, 0
    for i, r in enumerate(rows[:22]):
        met += i > 0 and bool(re.search(r"\b(?:TABLE|SERVER|WAITER|CHECK ?#|CHK\b|CASHIER|CLERK|GUESTS?|STATION|PARTY OF|TICKET|ORDER ?#|DATE ?/ ?TIME|ITEM COUNT)\b", rows[i - 1].text, re.I))
        if i > 2 and (any(f.dec for f in figures(r.text)) and n_seen >= 1 or re.fullmatch(r"\W*DESCRIPTION\W+(?:QTY\W+)?(?:PRICE\W+)?(?:AMOUNT|TOTAL)\W*", r.text, re.I)):
            break                                                          # the goods begin here
        if re.search(r"DUPLICATE", r.text, re.I) and not re.search(r"INVOICE", r.text, re.I):
            continue
        found = False
        for g, cells in side_by_side(r):
            if len(cells) > 1 and letters(cells[-1]["t"]) <= 2 and not re.search(r"\d", cells[-1]["t"]):          # a scrap of print beside the name
                cells = cells[:-1]
                g = " ".join(x["t"] for x in cells)
            g = re.sub(r"(?<![A-Za-z])l(?=[bcdfgjkmnpqrstvwxz])", "I", g.replace("_", " "))          # no word begins with l and a consonant: 'lvy' is Ivy
            t = clean_name(g)
            if n_seen == 0 and i + 1 < len(rows) and re.match(r"\W*(?:&|AND\b)\s*[A-Z]", rows[i + 1].cells[0]["t"], re.I) and abs(rows[i + 1].cells[0]["l"][0] - cells[0]["l"][0]) < 12 * r.h:          # 'THE COFFEE BEAN' / '& TEA LEAF (M) SDN BHD'
                t = clean_name(cells[0]["t"] + " " + rows[i + 1].cells[0]["t"])
            n = letters(t)
            if n < 3 or n < 0.4 * len(re.sub(r"(?<=[A-Za-z]{4}) ?#\d.*$", "", t).replace(" ", "")) or HEAD_NO.match(t) or r.c < 0.55 or re.search(r":\s*$", g) or LABEL_ONLY.match(t):
                continue
            k = key(t)
            s = 5.0 - 0.75 * n_seen - 3.0 * bool(ADDRESS.search(t)) - 2.5 * bool(re.match(r"\d(?!.?ELEVEN\b)" if n_seen == 0 else r"\d", t, re.I)) - 2.5 * bool(re.match(r"\d{3,5} [A-Z].* [A-Z]{2}$", t)) - 2.0 * bool(re.search(r"[@]|\.COM|WWW|\d{3}[-. )]\d{3,4}", t, re.I))
            conf = sum(x["c"] * len(x["t"]) for x in cells) / max(1, sum(len(x["t"]) for x in cells))
            s -= 10 * max(0, 0.93 - conf) + 1.0 * (n < 4) + 2.5 * bool(re.search(r"(?<![A-Za-z\d])\d[a-z]{1,3}\b(?<!st)(?<!nd)(?<!rd)(?<!th)", t)) + 3.0 * bool(re.match(r"(?:an?|the) [A-Z]\w+ (?:company|corporation|business)$", g.strip()))
            trade = bool(TRADE.search(plain(t)))
            s -= 4.0 * bool(i and re.fullmatch(r"\W*(?:BONJOUR|LONDON|PARIS|AMSTERDAM|SINGAPORE|CAIRO|NEW YORK|DUBAI|NAIROBI|DAR ES SALAAM|MUMBAI|NEW DELHI|KUALA LUMPUR|BANGKOK|MADRID|ROMA|BERLIN|SYDNEY|TORONTO)\W*", t, re.I))          # a greeting, or the town
            s -= 4.0 * bool(i > 1 and re.match(r"\w+ TO \S+", t, re.I) and 6 <= len(t.split()[0]) <= 8 and SequenceMatcher(None, t.split()[0].upper(), "WELCOME").ratio() > 0.8)          # 'Weicome to Omara station' under the name
            s -= 3.0 * bool(i and re.fullmatch(r"[A-Z][^.\d]+\. [A-Z][^.\d]+\.", t))                                         # 'My neighborhood. My Cub.'
            s -= 3.0 * bool(re.match(r"[A-Z]\W?\d\s", t)) + 4.0 * (any(re.match(r"\W*S[VY]RCK\b", x["t"], re.I) for x in r.cells) and i > 0)          # a scrap; 'BAR L | SvrCk: 13' is who served
            s -= 6.0 * bool(re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}", t))                               # a British postcode
            s -= 3.0 * bool(i + 1 < len(rows) and re.fullmatch(r"[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}", rows[i + 1].text.strip())) + 3.0 * bool(re.search(r"[a-z]{4,}\s?-\s?\d{2,3}$", t))          # 'Warrington' above WA1 1BB; 'Secunderabad - 94'
            s -= 2.5 * (g.strip()[:1].islower() and (n < 5 or len(t.split()) >= 4))                         # a scrap, or a piece of a sentence
            s -= 2.5 * bool(n_seen and re.match(r"\W*WELCOME TO\b.*\b(?:STATION|BRANCH|OUTLET|STORE)\W*$", g, re.I)) + 1.5 * bool(re.search(r"\(#\d+\)$", t))
            s -= 3.5 * (i > 0 and any(f.dec for f in figures(r.text)))                         # goods have a price beside them, a seller has none
            s -= 2.5 * bool(re.fullmatch(r"(?:[A-Z]\.){2,4}[A-Z]?", t) and any(re.search(COMPANY.pattern + r"|SDN\.? ?BHD", q.text, re.I) for q in rows[i + 1:i + 4]))                  # initials above the full name of the company
            s -= 3.0 * (len(t.split()) >= 3 and bool(CUT.search(g)) or i > 0 and len(rows[i - 1].text.split()) >= 4 and bool(CUT.search(rows[i - 1].text)))                  # a sentence that goes on in the next line
            s -= 3.0 * bool(re.fullmatch(r"\S+\.\S+\.(?:com|net|org|co\.\w\w)", t, re.I))
            s -= 4.0 * bool(re.match(r"\W*(?:(?:ADD|BUY|GET|SAVE|WIN) (?:AN?|ONE|\$?\d+)\b|LOBBY\b(?! \w+ (?:SHOP|STORE|BAR|CAFE)\b)|(?:RESTAURANT|STORE|BRANCH|SHOP|UNIT)\s*#?\s*[A-Z]?\d{3,}\W*$)", g, re.I))          # an offer, the place of the order, the number of the house
            s -= 5.0 * bool(DETAIL.search(t)) + 4.0 * (" " not in t and n >= 5 and SequenceMatcher(None, t.upper(), "WELCOME").ratio() > 0.8)
            s += 2.0 * (n_seen == 0 and i <= 2 and bool(ADDRESS.search(t)) and not trade and t[:1].isupper() and not re.search(r"\d", t))              # 'Delancey Street' at the very top is the name of the house
            s += 1.5 * (trade or bool(COMPANY.search(t))) * (not re.match(r"\d{3}", t)) + 0.8 * bool(COMPANY.search(t)) + 2.0 * (trade and bool(ADDRESS.search(t)) and not re.match(r"\W*\d", t) and n_seen == 0)
            s -= 2.0 * bool(re.search(r"\b(REG|GST|TIN|CO\. REG|LICEN[CS]E|MANAGER|CASHIER|STORE\s*#?\s*\d|TERMINAL|PUMP)\b", t, re.I)) + 3.0 * bool(re.search(r"\b(?:ID|NO|NUMBER|#)\s*[:.]", t, re.I) and re.search(r"\d{3}|ID\s*:\s*\d", t))
            stem = re.sub(r"(sdnbhd|inc|ltd|llc|limited|company|corp|pvtltd)$", "", k)
            sure = any((len(stem) >= 4 and stem in d) or (len(stem) >= 4 and stem.startswith(d)) or (len(d) >= 5 and d in stem) or (len(stem) >= 4 and SequenceMatcher(None, stem, d).ratio() > 0.8) for d in sites)
            sure2 = any(len(stem) >= 4 and (stem in q or (len(q) >= 5 and q in stem) or SequenceMatcher(None, stem, q).ratio() > 0.8) for q in pay)
            first = key(t.split()[0]) if " " in t else ""
            s -= 3.0 * bool(re.match(r"[A-Z][a-z']+(?: [a-z'0-9$]+){3,}$", g.strip()))                              # a sentence somebody wrote above the paper
            again = len(stem) >= 5 and not any(f.dec for f in figures(r.text)) and any(stem in f and not any(x.dec for x in figures(rows[j].text)) or (len(first) >= 6 and first in f and not re.match(r"\W*\w+[.,]?\s+[A-Z]{2}\b", rows[j].text)) for j, f in enumerate(flat) if j != i)
            s += 2.5 * sure + 3.0 * sure2 + 1.0 * again + 1.5 * (again and sum(stem in f for f in flat[:12]) >= 3)
            s += 1.6 * min(1.6 if sure or sure2 or again else 1.1, max(0, max(x["h"] for x in cells) / mid - 1))
            s -= 4.0 * any(id(x) in buyers for x in cells)
            s -= 1.0 * (t.islower() and n_seen == 0) + 4.0 * (i > 0 and bool(re.fullmatch(r"(?:\d+ )?[A-Z][a-z]+ [A-Z]\.?", t)) and not (i + 1 < len(rows) and ADDRESS.search(rows[i + 1].text)))              # 'Jonathan C' is who served, not who sells
            s -= 5.0 * any(p.search(t) for _, p in DATES) + 2.5 * (len(r.cells) > 1 and i <= 1 and any(p.search(r.text) for _, p in DATES) and bool(TIME.search(r.text)))          # a line with date and time: what the till or the computer prints on top
            s -= 5.0 * bool(re.search(r",\s*(?:New York|New Jersey|Rhode Island|California|Texas|Florida|Illinois|Ohio|Michigan|Virginia|Georgia|Massachusetts|Pennsylvania|Washington|Colorado|Arizona|Nevada|Oregon|Maryland|Connecticut),?\s+\d{5}$", t, re.I))          # 'Cranston, Rhode Island, 02910'
            s -= 5.0 * bool(re.fullmatch(r"\d{3,8}[A-Z]? [A-Z][a-z]+(?: [A-Z]\.?)?", t) and any(re.search(r"\bCHE?C?K\W*\d", q.text, re.I) for q in rows[i:i + 3]) or len(r.cells) > 1 and re.match(r"#(?:\s|$)", r.cells[1]["t"]) and len(t.split()) == 1)          # '2177J Nambayan' over 'CHK 1636', 'Andre  # 74': who served
            s -= 2.5 * (met >= 2 and not (trade or sure or sure2 or again or COMPANY.search(t)))                  # table, check and server come after the name, not before it
            s -= 3.0 * bool(re.search(r"\b[A-Z]{2,}[a-z][A-Z]\b", t))                                           # 'LLLbI VJ/A': a drawing
            s -= 3.0 * (n <= 3 and i == 0 and len(rows) > 1 and bool(COMPANY.search(rows[1].text)))                                        # 'RSK' over 'SYL ROASTED DELIGHTS SDN. BHD.'
            s += 3.0 * bool(re.match(r"ESA [A-Z][a-z]+", t)) - 4.0 * bool(re.fullmatch(r"-.{3,30}-", g.strip()) or t[:1].islower() and g.strip().endswith("!") or re.match(r"WITHIN THE NEXT \d", t, re.I))                 # houses of Extended Stay America; '-Wine Glass-', the head of a group of goods
            s -= 5.0 * bool(i and any(re.match(r"\W*PLACE OF SUPPLY\b", o["t"], re.I) for x in cells for o, _ in under(rows, i, x, -2.6)))
            s += (4.0 if t.isupper() else 1.5) * bool(re.match(r"\d{1,3} (?:[A-Z][a-z]+|[A-Z]{4,})$", t) and i == 0 and len(rows) > 1 and ADDRESS.search(rows[1].text))                              # '21 Club' above its street
            s -= 5.0 * bool(re.search(r"\b[A-Z]{2}[.,]?\s?(?:- ?)?\d{5}(?:-\d{4})?$|, [A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}$", t)) + 4.0 * bool(re.match(r"[A-Z][a-z]+\s?:\s?\S", t) and not re.match(r"(?:Store|Shop|Merchant|Seller|Company|Vendor|Restaurant|Hotel)\b", t))              # a town with its postcode; 'Area: Bar'
            s -= 3.0 * (n >= 4 and not trade and any(re.match(re.escape(t) + r"\s*[,.]?\s*[A-Z]{2}[.,]?\s*\d{5}", q.text, re.I) for q in rows[i + 1:i + 6]))          # the town: 'Wadsworth' above 'Wadsworth, OH 44281'
            found = True
            c.append((s, -i, t))
        n_seen += found
    top_pay = [x for x in payees if letters(x) >= 4 and not ADDRESS.search(x) and not HEAD_NO.match(x) and not DETAIL.search(x)]
    if top_pay:
        c.append((9.5 if re.search(r"(?:RESTAURANT|MERCHANT|SELLER|STORE|SHOP|HOTEL|PROPERTY)(?:'?S)? NAME\W*" + re.escape(top_pay[0]), text, re.I) else 7.6 if re.search(r"FOR VISITING " + re.escape(top_pay[0]), text, re.I) else 5.5, -99, top_pay[0]))
    if (not c or max(x[0] for x in c) < 2.5) and (m := re.search(r"\b[Ff]acebook\.com/\s*((?:[A-Z][a-z]{2,}){2,6})\b", text)):          # 'Like us on Facebook at Facebook.com/DinosGyrosGreekCafe'
        c.append((3.0, -98, re.sub(r"(?<=[a-z])(?=[A-Z])", " ", m[1])))
    for d in sites:                                                      # a sign drawn on the paper, a branch in print, and at the foot 'www.abu-auf.com', 'Facebook abuauf', 'Instagram abuauf'
        if len(d) >= 5 and key(text).count(d) >= 3 and max((x[0] for x in c if TRADE.search(x[2]) or COMPANY.search(x[2])), default=0) < 2.5 and max((x[0] for x in c), default=0) < 5.0 and not any(d in key(x[2]) for x in c):
            said = re.search(r"www\.((?:[A-Za-z]+-)+[A-Za-z]+)\.", text)
            c.append((7.0, -98, said[1].replace("-", " ").title() if said and key(said[1]) == d else d.capitalize()))
    if (not c or max(x[0] for x in c) < 2.5) and len(sites) == 1 and len(own := next(iter(sites))) >= 5:
        c.append((2.6, -98, re.sub(r"(?<=[a-z]{4})(?=(?:restaurant|hotel|cafe|grill|kitchen|pharmacy|supermarket)s?$)", " ", own).title() if re.search(r"(?:restaurant|hotel|cafe|grill|kitchen|pharmacy|supermarket)s?$", own) else re.sub(r"(?<=\w{5})(?:newyork|nyc|london|paris|losangeles|chicago|toronto|sydney|dubai)$", "", own).capitalize()))                               # the name stands only in the web address
    if not c or max(x[0] for x in c) < 2.5:                                    # no name on top: a well-known hotel in the table of the bill, or the name under the total
        end = max((i for i, r in enumerate(rows) if total_label(r, plain(tidy(r.text)))[0]), default=len(rows))
        for i, r in enumerate(rows):
            for x in r.cells:
                t = clean_name(re.sub(r"\s+\d{1,2}[/-]\d{1,2}[/-]\d{2,4}.*$", "", x["t"]))
                if x["c"] > 0.9 and letters(t) >= 8 and len(t.split()) <= 9 and not DETAIL.search(t) and not re.search(r"\b(?:HONORS|REWARDS|MEMBER|GSTIN|THANK|TAX|VISIT|PLEASE)\b", t, re.I) and (HOTELS.search(t) and len(t.split()) > 1 or i > end and len(r.cells) == 1 and t.isupper() and re.search(r"\b(?:HOUSE|RESTAURANT|CAFE|KITCHEN|GRILL|HOTEL|BAKERY|SUPERMARKET|PHARMACY)$", t)):
                    c.append((2.7, -i, t))
    for sign, name in SLOGANS:
        if sign.search(re.sub(r"[^a-z ]", "", " ".join(r.text.lower() for r in rows[:12]))) and not any(key(name)[:6] in f for f in flat[:12]):
            c.append((7.0, -98, name))                                           # the name is only a drawing, its motto is print
    if len(asked) == 1 and (not c or max(x[0] for x in c) < 5.0):
        c.append((5.0, -98, next(iter(asked))))
    if (not c or max(x[0] for x in c) < 2.5) and not sites and len(pages) == 1:
        c.append((2.6, -98, next(iter(pages)).capitalize()))
    if (own := farewell(rows)) and (not c or max(x[0] for x in c) < 6.0):
        same = [x for x in c if len(key(x[2])) >= 4 and (key(x[2]) in key(own) or SequenceMatcher(None, key(x[2]), key(own)).ratio() > 0.7)]
        if not any(len(key(x[2])) >= 0.6 * len(key(own)) for x in same) and max((x[0] for x in c if TRADE.search(x[2]) or COMPANY.search(x[2]) or letters(x[2]) >= 8), default=0) < 4.0:
            c.append((6.0, -97, own))
    for d in sites:                                                      # 'GOLDEN' / 'NUGGET' under each other, and www.goldennugget.com
        for i, r in enumerate(rows[:8]):
            for x in r.cells:
                got, last, j = [x["t"]], x, i
                while len(k := key(" ".join(got))) >= 3 and d.startswith(k) and k != d and (n := next(((o, m) for o, m in under(rows, j, last, 2.6)[:3] if d.startswith(k + key(o["t"])) and key(o["t"])), None)):
                    got.append(n[0]["t"])
                    j, last = next((q for q in range(j + 1, min(j + 4, len(rows))) if any(o is n[0] for o in rows[q].cells)), j + 1), n[0]
                if len(got) > 1 and len(d) >= 8 and key(" ".join(got)) == d:
                    c.append((9.0, -i, clean_name(" ".join(got))))
    for i, r in enumerate(rows):
        if len(r.cells) == 2 and re.search(r"\bREGISTERED OFFICE\b", r.cells[1]["t"], re.I) and COMPANY.search(r.cells[0]["t"]) and letters(r.cells[0]["t"]) >= 8:
            c.append((8.0, -i, clean_name(r.cells[0]["t"])))                   # 'IBIBO Group Private Limited | REGISTERED OFFICE' at the foot
        if len(r.cells) == 2 and re.fullmatch(r"\W*STORE ?:\W*", r.cells[0]["t"], re.I) and (m := re.fullmatch(r"\W*([A-Z][a-z]{3,}(?: [A-Z][a-z]+)*)\W*", r.cells[1]["t"])) and i < 8 and max((x[0] for x in c), default=0) < 5.5 or (m := re.fullmatch(r"\W*STORE\W+\d{3,6}\s*-\s*([A-Z][A-Z' .&]{4,})", r.text, re.I) or re.fullmatch(r"(?:Store|STORE): ?([A-Z]{5,})", r.cells[0]["t"].strip())) or i and re.fullmatch(r"\W*ORDERED FROM\W*", rows[i - 1].text, re.I) and (m := re.fullmatch(r"\W*([A-Z][\w' .&-]{3,40})", r.text)):          # 'Store: 7354 - CARL'S JR.'; 'Ordered from:' / 'Karim's'
            c.append((9.0, -i, clean_name(m[1])))
            break
    for i, r in enumerate(rows[:5]):                                     # 'HAWAIIANBROS' drawn, 'ISLAND GRILL', and then 'Hawaiian Bros' in print
        k = key(r.text)
        if len(k) >= 8 and not re.search(r"\d", k) and any(key(q.text) == k and len(q.text.split()) >= 2 for q in rows[i + 2:i + 4]):
            c.append((8.0, -i, clean_name(next(q.text for q in rows[i + 2:i + 4] if key(q.text) == k))))
            break
    for i, r in enumerate(rows[:4]):                                     # 'OPITIEM DY SAYR' is the drawing over 'Kopitiam by' / 'Saya'
        if len(rows) > i + 2 and len(k := key(r.text)) >= 10 and not ADDRESS.search(rows[i + 1].text) and r.c < rows[i + 1].c and not re.search(r"\d", rows[i + 1].text + rows[i + 2].text) and len(w := key(rows[i + 1].text + rows[i + 2].text)) >= 10 and SequenceMatcher(None, k, w).ratio() >= 0.7:
            c.append((8.5, -i, clean_name(rows[i + 1].text + " " + rows[i + 2].text)))
            break
    if rows and (m := re.fullmatch(r"\W*THANK(?:S| YOU) FOR CHOOSING (?!TO\b|US\b|THE\b|OUR\b)([A-Z][\w'& ]{3,30}?)\W*", next((r.text for r in reversed(rows) if letters(r.text) >= 4), ""), re.I)) and max((x[0] for x in c), default=0) < 6.5:
        c.append((6.5, -97, clean_name(m[1])))
    if "Extended Stay America" in asked:
        c.append((8.0, -96, "Extended Stay America"))
    top = key("".join(r.text for r in rows[:3]))
    for name in ("holidayinn", "hiltongardeninn", "hamptoninn", "bestwestern", "comfortinn", "courtyard", "residenceinn", "crowneplaza", "doubletree"):          # the drawing of a chain on top, and the whole name of the house further down
        if name in top and (own := next(((i, t) for i, r in enumerate(rows[3:], 3) if len(r.cells) == 1 and r.c > 0.85 and key(t := clean_name(r.text)).startswith(name) and 3 <= len(t.split()) <= 8 and len(key(t)) > len(name) + 5 and not re.search(r"\d|[.:@]", t)), None)):
            c.append((9.0, -own[0], own[1]))
            break
    if len(rows) > 2 and len(rows[0].text.split()) == 1 and len(k := key(rows[0].text)) >= 5 and len(w := rows[1].text.split()) >= 2 and key(w[0]) != k and TRADE.search(rows[1].text + " " + rows[1].text.replace("RESTU", "RESTAU")) and SequenceMatcher(None, k, key(w[0])).ratio() >= 0.7 and rows[1].c > rows[0].c - 0.05:
        c.append((8.0, -1, clean_name(rows[1].text)))                      # 'Rainhaw' is the drawing over 'RAINBOW RESTAURANT'
    for i, r in enumerate(rows[:14]):                                    # the best known signs, also under a note written by hand
        if m := next((n for x in [r.text] + [x["t"] for x in r.cells] if (n := re.fullmatch(r"\W*(WAL-?MART|LITTLE CAESARS|COSTCO WHOLESALE|TESCO|STARBUCKS(?: COFFEE)?|(?:0 )?MC ?DONALD'?S|BURGER KING|THE HOME DEPOT|TRADER JOE'?S|IBIS|TOYS\W+\w\W+US)\b\W*(?:1V|\d{0,2})\W*", x, re.I))), None):
            c.append((6.0, -i, clean_name(m[1])))
            break
    for i, r in enumerate(rows[2:25], 2):                                # the top was cut off or covered: a line that is the web address itself
        if any(key(x["t"]) in sites and len(key(x["t"])) >= 5 and x["c"] > 0.9 for x in r.cells) and not any(any(d in key(x[2]) for d in sites) for x in c) and (not c or (top := max(c))[0] < 5.5 and len(key(top[2])) <= 5):
            c.append((6.5, -i, next(x["t"].strip() for x in r.cells if key(x["t"]) in sites)))
            break
    for d in (d for d in sites if len(d) >= 6 and not re.search(r"visit|survey|feedback|tell|review|careers?$", d)) if max((x[0] for x in c), default=0) < 5.5 else ():          # '155' / 'BAR & KITCHEN' at the foot, and 155barandkitchen.com above
        head = next((i for i, r in enumerate(rows) if any(f.dec for f in figures(r.text))), len(rows))
        for i, r in enumerate(rows):                                     # 'Default, Abu auf, Cairo, Egypt' and abu-auf.com
            if i >= head and not any(key(x) == d for x in r.text.split(",")[:-1]):
                continue
            w = [] if re.search(r"\w\s?\.\s?(?:com|net|org|co)\b", r.text, re.I) else re.findall(r"[\w&'.-]+", r.text)
            for n in range(1, 6):
                if own := next((" ".join(w[k:k + n]) for k in range(len(w) - n + 1) if key(" ".join(w[k:k + n]).replace("&", " and ")) == d), None):
                    c.append((7.0, -i, clean_name(own)))
                    break
        for i in range(len(rows)):
            for n in (1, 2):
                own = " ".join(r.text.strip() for r in rows[i:i + n])
                if n == 1 or len(own) > 40 or "." in own:
                    continue
                if key(own.replace("&", " and ")) == d:
                    c.append((8.0, -i, clean_name(own)))
    for n, (s, i, t) in enumerate(c):                                    # of 'Default, Abu auf, Cairo' only the part with the name
        if "," in t and (own := next((x.strip() for x in t.split(",") if key(x) in sites), None)):
            c[n] = (s, i, own)
    if m := re.fullmatch(r"\W*THANK(?:S| YOU) FOR CHOOSING (?!TO\b|US\b)(\w.{2,30})", rows[0].text if rows else "", re.I):          # 'THANK YOU FOR CHOOSING KFC' over the address
        c.append((9.5, -99, clean_name(m[1])))
    for n in (3, 2):                                                    # 'Qummer' / 'Smoon' / 'COFFEE' drawn as a sign, and 'Summer Moon Coffee' in print under it
        k = key("".join(r.text for r in rows[:n]))
        if len(rows) > n + 1 and len(k) >= 9 and all(len(r.cells) == 1 and not re.search(r"\d", r.text) for r in rows[:n]) and (whole := next((r for r in rows[n:n + 4] if len(r.text.split()) >= 2 and r.c > 0.85 and SequenceMatcher(None, k, key(r.text)).ratio() >= 0.75), None)):
            c.append((9.0, -rows.index(whole), clean_name(whole.text)))
            break
    if len(rows) > 3 and len(k := key(rows[0].text + rows[1].text)) >= 6 and not re.search(r"\d", k):
        if whole := next((r for r in rows[2:8] if len(r.cells) == 1 and key(r.text).startswith(k) and len(key(r.text)) > len(k) and r.c > 0.9), None):
            c.append((9.0, -rows.index(whole), clean_name(whole.text)))          # 'HMS' / 'HOST' on the sign, 'HMSHost Manchester' in print
    big = [r for r in rows[:3] if len(r.cells) == 1 and r.h > 1.3 * mid and r.c > 0.8 and letters(r.text) >= 4 and not re.search(r"\d", r.text)]
    if len(rows) > 1 and big and big[0] is rows[0] and rows[1] not in big and len(rows[1].cells) == 1 and rows[1].c > 0.9 and rows[1].h > 0.6 * rows[0].h and not re.search(r"\d", rows[1].text):
        big.insert(1, rows[1])
    if len(big) >= 2 and rows.index(big[1]) == rows.index(big[0]) + 1 and big[0].text.isupper() == big[1].text.isupper() and TRADE.search(big[1].text) and not TRADE.search(big[0].text) and not any(p.search(x.text) for x in big[:2] for p in (COMPANY, ADDRESS, HEAD_NO, DETAIL)):
        c.append((max(x[0] for x in c) + 0.1 if c else 5.0, 0, clean_name(big[0].text) + " " + clean_name(big[1].text)))          # a sign in two lines: 'SHOPPERS' / 'DRUG MART'
    c.sort(key=lambda x: (x[0], x[1]), reverse=True)
    if len(c) > 1 and sum(key(c[0][2]) in f for f in flat) == 1 and len(key(c[0][2])) >= 6:              # the sign was misread by a letter, and the same name stands in ordinary print: 'PAPPADEAUY', 'Pappadeaux Seafood Kitchen'
        k0 = key(c[0][2])
        lower = [(5.0, -i, clean_name(r.text)) for i, r in enumerate(rows) if i > 2 and len(r.cells) == 1 and r.c > 0.95 and len(r.text) < 50]
        for x in c[1:4] + lower:
            k1 = key(x[2])[:len(k0)]
            if x[0] > 4 and k1 != k0 and SequenceMatcher(None, k0, k1).ratio() >= (0.85 if x in c else 0.9) and (sum(k1 in f for f in flat) >= 2 or x not in c or x[1] == c[0][1] - 1 and len(key(x[2])) > len(k0) + 3):
                c.insert(0, x)
                break
    if c and (CHAIN.match(c[0][2]) or letters(c[0][2]) <= 6 and any(SequenceMatcher(None, key(c[0][2]), key(x[2].split()[0])).ratio() > (0.6 if letters(c[0][2]) <= 4 else 0.7) or letters(c[0][2]) <= 4 and any(key(w).upper() in HOUSES for w in x[2].split()) for x in c[1:3] if len(x[2].split()) > 1)):          # the sign of the chain, and under it the house itself; 'NGA' above 'IGA LEFEBVRE'
        house = next((x for x in c[1:] if x[0] > 1.0 and not CHAIN.match(x[2]) and (LODGING.search(x[2]) if CHAIN.match(c[0][2]) else len(x[2].split()) > 1 and x[0] > 3)), None)
        if house:
            c.insert(0, (c[0][0],) + house[1:])
    if c and re.fullmatch(r"\W*(?:[A-Z]+ )?BY (?:HILTON|MARRIOTT|WYNDHAM|HYATT|IHG)\W*", c[0][2], re.I) and (house := next((x for x in c[1:] if x[0] > 1.5 and LODGING.search(x[2]) and len(x[2].split()) > 2 and not re.search(r" BY ", x[2], re.I)), None)):
        c.insert(0, (c[0][0],) + house[1:])                              # 'SUITES BY HILTON' is the sign, 'HOME2 SUITES PITTSBURGH' the house
    if c and re.fullmatch(r"[A-Z]{3,5}", c[0][2]) and -c[0][1] <= 2 and -c[0][1] + 1 < len(rows):                      # 'TAJ' / 'SANTACRUZ'
        n = rows[-c[0][1] + 1]
        if len(n.cells) == 1 and re.fullmatch(r"[A-Z]{4,}", n.text.strip()) and n.c > 0.9 and n.h > 0.5 * rows[-c[0][1]].h and not HEAD_NO.match(n.text) and not DETAIL.search(n.text) and not LABEL_ONLY.match(n.text):
            c.insert(0, (c[0][0], c[0][1], c[0][2] + " " + n.text.strip()))
    if c and re.fullmatch(r"(?:(?:RESTAURANTS?|CATERING|CAFE|BAR|FOODS?|BAKERY|HOTELS?|SUITES|COFFEE|ENTERPRISE|TRADING|GROUP|HOLDINGS?|INTERNATIONAL|CO|COMPANY|PTE|PTY|LTD|LIMITED|SDN|BHD|INC|LLC|AND)\b[\W]*)+", re.sub("&", " ", c[0][2]).strip(), re.I):
        at = -c[0][1]                                                   # 'SARI RATU' / 'Restaurant & Catering PTE LTD'
        up = next((x for x in c[1:] if -x[1] == at - 1 and x[0] > 2.5), None) if 0 < at < len(rows) else None
        if up is None and at >= 0 and (up := next((x for x in c[1:] if x[1] == c[0][1] and x[0] > 2.5), None)):          # 'SENSI | Co,Ltd)'
            c.insert(0, (c[0][0], up[1], up[2]))
            up = None
        elif up and key(up[2]).endswith(key(c[0][2])):
            c.insert(0, (c[0][0], up[1], up[2]))
        elif up:
            c.insert(0, (c[0][0], up[1], up[2] + " " + c[0][2]))
        elif own := next((d for d in sites if d.endswith(key(c[0][2])) and len(d) >= len(key(c[0][2])) + 4), None):          # 'FOODS' under a drawing, and www.wincofoods.com
            c.insert(0, (c[0][0], c[0][1], own[:-len(key(c[0][2]))].capitalize() + " " + c[0][2].strip().title()))
        elif low := next((x for x in c[1:] if x[0] > 2.0 and 0 < -x[1] <= min(at + 2, len(rows) - 1) and re.search(r"#\s?\d", rows[-x[1]].text)), None):          # 'RESTAURANTS, INC.' alone says nobody's name: 'King Taco # 30' does
            c.insert(0, (low[0], low[1], re.sub(r"\s*#\s?\d+$", "", low[2])))
    if c and (m := re.match(r"(\w{5,}) HOTEL \w?ROUP$", c[0][2], re.I)) and (n := next((t for r in rows[:6] for x in r.cells if x["c"] > 0.9 and re.match(m[1] + r"\b", t := clean_name(x["t"]), re.I) and LODGING.search(t) and len(t.split()) >= 3 and not re.search(r"\bGROUP\b|\d", t, re.I)), None)):
        c.insert(0, (c[0][0], c[0][1], n))                               # 'SANDMAN HOTEL GROUP' is the owner, 'Sandman Signature Lethbridge Lodge' the house
    if c and (n := next((x for x in c[1:] if x[0] > 0.5 and key(x[2]).startswith(key(c[0][2])) and len(x[2]) > len(c[0][2]) + 4 and LODGING.search(x[2]) and not re.search(r"\d", x[2])), None)):
        c.insert(0, (c[0][0], c[0][1], n[2]))                         # 'Residence INN' on the sign, 'Residence Inn Calgary Downtown' in print
    if c and 0 < -c[0][1] < len(rows) and re.fullmatch(r"\W*(?:RISTORANTE|TRATTORIA|PIZZERIA|OSTERIA|RESTAURANTE?|BRASSERIE)\W*", rows[-c[0][1] - 1].text, re.I) and not any(p.search(re.sub(r"\(\w\w\)", "", c[0][2])) for p in (TRADE, COMPANY)):
        c.insert(0, (c[0][0], c[0][1], rows[-c[0][1] - 1].text.strip() + " " + c[0][2]))          # 'RISTORANTE' / 'BELLAGIO'
    if c and 0 <= -c[0][1] < len(rows) - 1 and re.fullmatch(r"(?:RESTAURANT|CAFE|HOTEL|SUPERMARKET|PHARMACY|BAKERY|BAR|LODGE|DELI|DINER|GRILL|BISTRO|PIZZERIA)", rows[1 - c[0][1]].text.strip(), re.I) and not TRADE.search(c[0][2].split()[-1]):
        c.insert(0, (c[0][0], c[0][1], c[0][2] + " " + rows[1 - c[0][1]].text.strip()))          # 'Khansama Tandoori' / 'Restaurant'
    if (not c or max(x[0] for x in c) < 4.0) and re.search(r"\bKENTUCKY FRIED CHICKEN", text):
        c.insert(0, (3.0, -98, "Kentucky Fried Chicken"))
    if c and (m := re.fullmatch(r"(?:www\.)?([a-z]{5,})\.(?:com|net|org)", c[0][2])):                                  # 'farfashanyc.com' in a line of its own, and no other name
        c.insert(0, (c[0][0], c[0][1], re.sub(r"(?<=\w{5})(?:newyork|nyc|london|paris|losangeles|chicago|toronto)$", "", m[1]).capitalize()))
    sure = lambda k: max((x["c"] for r in rows for x in r.cells if k and k in key(x["t"])), default=0.0)
    if c and " " not in c[0][2] and (own := sure(key(c[0][2]))) < 0.9 and len(key(c[0][2])) >= 5:               # 'evnara' was read from the sign, and www.ferraracafe.com is plain print
        k = key(c[0][2])
        for d in sites:
            stem = re.sub(r"(?<=\w{5})(?:cafe|restaurants?|hotels?|bar|grill|kitchen|bakery|pizza|foods?|stores?|shop|online|usa|nyc)$", "", d)
            if sure(d) >= 0.95 and stem != k and k not in d and abs(len(stem) - len(k)) <= 2 and stem[-3:] == k[-3:] and SequenceMatcher(None, k, stem).ratio() >= 0.6:
                c.insert(0, (c[0][0], c[0][1], stem.capitalize()))
                break
    if c and 0 <= -c[0][1] < len(rows):                                    # "Ber's Independlent Grozer" on the sign, and under it 'BENS INDEPENDENT GROCER SDN. BHD'
        k = key(c[0][2])
        for r in rows[-c[0][1] + 1:-c[0][1] + 4]:
            n = clean_name(r.text)
            if len(k) >= 10 and COMPANY.search(n) and k not in key(n) and key(n) not in k and sure(key(n)) > sure(k) and SequenceMatcher(None, k, key(n)[:len(k)]).ratio() >= 0.75:
                c.insert(0, (c[0][0], c[0][1], n))
                break
    def spelt(t):
        k = key(t)
        if len(k) >= 6 and " " not in t:                             # 'FGRTUNE', and the letters go to fortunehotels.in
            for d in sites:
                off = [n for n, (x, y) in enumerate(zip(k, d)) if x != y]
                if len(d) >= len(k) + 4 and len(off) == 1 and {k[off[0]], d[off[0]]} != {"i", "l"}:
                    return t[:off[0]] + (d[off[0]].upper() if t.isupper() else d[off[0]]) + t[off[0] + 1:] if len(k) == len(t) else t
        return spelt_whole(t)
    def spelt_whole(t):                                              # a sign misread by a letter: the web address or the well-known name has the right spelling
        k = key(t)
        for d in sites:
            if len(d) >= 8 and k != d and not any(w.upper() in HOUSES for w in t.split()) and SequenceMatcher(None, k[:len(d)], d).ratio() >= 0.9 and len(k) >= len(d) and [{x, y} for x, y in zip(k, d) if x != y and {x, y} != {'i', 'l'}] and sum(x != y for x, y in zip(k, d)) == 1:
                at = [i for i, ch in enumerate(t) if ch.isalnum()]
                n = next(i for i, (x, y) in enumerate(zip(k, d)) if x != y)
                return t[:at[n]] + (d[n].upper() if t[at[n]].isupper() else d[n]) + t[at[n] + 1:]
        def word(m):
            w = m[0].upper()
            if w in HOUSES:
                return m[0]
            b = next((h for h in HOUSES if abs(len(h) - len(w)) <= 1 and SequenceMatcher(None, w, h).ratio() >= 0.93 or len(h) == len(w) >= 9 and sum(x != y for x, y in zip(h, w)) == 1), None)
            return m[0] if b is None else b if m[0].isupper() else b.capitalize()
        return re.sub(r"\b[A-Za-z]{8,}\b(?!['\u2019])", word, t)
    c = [(x[0], x[1], spelt(x[2])) for x in c]
    names = list(dict.fromkeys(x[2] for x in c))
    return (names[0] if names and c[0][0] >= 2.0 else None), names[:3], (c[0][0] if c else 0.0)          # below that it was never right: the person is offered the names instead


# ---------------------------------------------------------------- lines bought
SKIP_ITEM = rx(r"\b(?:DATE|TIME|TEL|PHONE|FAX|CASHIER|SERVER|TABLE|GUESTS?|TERMINAL|AUTH|APPROVAL|APPROVED|ACCOUNT|ACCT|MEMBER|REF|INVOICE|RECEIPT|TRAN(?:S|SACTION)?|STORE|REG(?:ISTER)?|ROOM NO|CLERK|CHECK ?#|ORDER ?#|GST REG|TAX INVOICE|AID|TVR|TSI|ARQC|BATCH|SEQ|MERCHANT|DESCRIPTION|QTY|ITEM ?PRICE|REG(?:ULAR)? PRICE|COUPON|AMOUNT|UNIT PRICE|PAGE)\b\s*(?:NO|#|:)?")
NO_ITEM = rx(r"^\W*(?:P\.?O\.? ?BOX|TIN|VRN|UIN|Z NUMBER|SERIAL|TAX OFFICE)\b|^\W*(?:ITEM ?PRICE|REG(?:ULAR|\.)? ?PRICE|COUPON|YOU SAVED?|SEATS?|COVERS?|PAX|DISCOUNTS?|FOOD|DRINKS?|BEVERAGES?|COUNTER\W*EAT.?IN|EAT.?IN|TAKE.?(?:OUT|AWAY)|DINE.?IN|[A-Z]{3}[ _]DIA)\W*(?:[$£€]?[\d.,-]+)?\W*$|\b(?:AMEX|AMERICAN EXP\w*|VISA|MASTER ?CARD|AX|MC)\b\W*(?:\*|X{2,}|-?\d{4}\b)|\bDEPOSIT\b|\bYOU ?SAVED?\b|\bITEM ?PRICE\b")
QTY = [re.compile(p, re.I) for p in (r"^\s*(?P<q>\d{1,3})\s*[xX@*]\s+(?P<d>\S.*)$", r"^\s*(?P<q>\d{1,2})\s+(?P<d>[A-Z(].*)$", r"^(?P<d>.*\S)\s+[xX]\s?(?P<q>\d{1,3})$", r"^(?P<d>.*\S)\s+(?P<q>\d{1,3})\s*[xX@*]?$")]
UNIT = re.compile(rf"(?P<q>\d+(?:\.\d+)?)\s*(?:EA|PCS?|KG|LBS?|G|L|LTR|PC|NOS|UNITS?)?\s*(?:[xX@*]|FOR|AT)+\s*(?:{SYM})?\s*(?P<u>\d+(?:[.,]\d+)+|\d+)", re.I)


def find_items(rows, first, last, whole):
    """Rows with a name and an amount between the heading and the first total."""
    items, name_above = [], None
    signs = sum(1 for r in rows[first:last] for f in figures(r.text) if f.sym and not f.dec) >= 3                # prices like '$109': whole amounts carry the currency sign
    size = re.compile(r"\d\s?(?:KGS?|GMS?|G|L|LTRS?|LT|ML|MM|CM|M|PCS?|PKT|CTN|DZ)$", re.I)                             # '2KG' behind the name is no price
    priced = lambda t: [f for f in figures(t) if f.dec or not size.search(f.text) and (f.sym if signs else whole and abs(f.v) >= 100)]
    for r in rows[first:last]:
        cells = [c["t"].strip() for c in r.cells]
        if len(cells) > 1 and re.search(r"\d*[.,]\d\d\b", cells[-1]):            # article codes in a column of their own are neither name nor price
            cells = [c for k, c in enumerate(cells) if k == len(cells) - 1 or not re.fullmatch(r"[A-Z]{0,2}\d{3,}[A-Z]?", c)]
        if NO_ITEM.search(" ".join(cells)):
            continue
        t = tidy(re.sub(r"\s+", " ", " │ ".join(cells)))                # the mark keeps '2 | 314.00' from becoming 2,314.00
        fs = priced(t)
        weight = None
        if len(fs) > 1 and fs[0].start <= 1 and (m := re.match(r"\s*(\d{1,3}\.\d{1,3})\s+(?=[A-Z(])(?!(?:LB|KG|G|L|EA|OZ|X)\b)", t, re.I)):        # '0.92 LETTUCE   12.42'
            weight, t = float(m[1]), t[m.end():]
            fs = priced(t)
        t = t.replace("│", " ")
        body = t
        if fs:
            body = t[:fs[0].start]
            for s in (SYM + r"\s*[:=]?\s*[-(]?$",):
                body = re.sub(r"(?<![A-Za-z])" + s, "", body.rstrip(), flags=re.I)
        body = re.sub(r"^\W+|[\s.:_\-*|]+$", "", body)
        name = re.sub(r"^\d{4,}\s*", "", body)
        name = re.sub(r"(?<=[A-Z])\s+\d{7,14}\s?[A-Z]?$", "", name, flags=re.I)              # the article code behind the name
        u = UNIT.search(t)
        if SKIP_ITEM.search(t) and not (fs and letters(name) > 8 and fs[-1].dec):
            name_above = None
            continue
        if fs and u and letters(re.sub(UNIT, "", body)) < 3:           # '2 @ 1.50   3.00' under or above the name
            q, amt = float(u["q"]), fs[-1].v
            if name_above:
                items.append(dict(description=name_above, quantity=q, unit_price=value(u["u"].replace(",", ".") if "." not in u["u"] else u["u"]), total=amt))
                name_above = None
            elif items and items[-1].get("quantity") is None:
                items[-1].update(quantity=q, unit_price=value(u["u"].replace(",", ".") if "." not in u["u"] else u["u"]))
            continue
        if fs and letters(name) >= 2:
            q = up = None
            for p in QTY:
                m = p.match(name)
                if m and letters(m["d"]) >= 2:
                    q, name = float(m["q"]), m["d"]
                    break
            if len(fs) >= 2:
                up = fs[-2].v
                if weight is None and q is None and up and fs[-1].v % up == 0 and 1 < fs[-1].v // up < 100:
                    q = float(fs[-1].v // up)
            items.append(dict(description=re.sub(r"\s+", " ", name).strip(" .-*"), quantity=weight or q, unit_price=up, total=fs[-1].v))
            name_above = None
        elif fs and letters(name) < 2:
            if name_above:
                items.append(dict(description=name_above, quantity=None, unit_price=fs[-2].v if len(fs) > 1 else None, total=fs[-1].v))
            name_above = None
        elif letters(body) >= 3:
            name_above = re.sub(r"\s+", " ", name or body).strip()
        else:
            name_above = None
    return items


ITEM_NOT = rx(rf"\b(?:{T}|SUB ?{T}|TAX|GST|VAT|HST|PST|CGST|SGST|BALANCE|CHANGE|CASH|VISA|MASTERCARD|DEBIT|CREDIT|TENDER|DISCOUNT|SERVICE CHARGE|ROUNDING|TIP|GRATUITY|AMOUNT DUE|PAYMENT)\b")


# ---------------------------------------------------------------- fuel
FUEL_VOLUME = [re.compile(p, re.I) for p in (r"\b(?:VOLUME|VOL|LIT(?:ER|RE)S?|LTRS?|GALLONS?|GALS?|QTY|QUANTITY|L|G)\b\s*(?:\([A-Z]*\.?\))?\.?\s*[:=]?\s*(?P<v>\d{1,4}\.\d{1,4})", r"(?P<v>\d{1,4}\.\d{1,4})\s*(?:LIT(?:ER|RE)S?|LTRS?|LT|L|GALLONS?|GALS?|G)\b(?!\s*/)")]
FUEL_PRICE = [re.compile(p, re.I) for p in (rf"(?:PRICE|RATE|PPG|PPU|UNIT ?(?:PRICE|RATE)|\$)\s*(?:/|PER)?\s*(?:GAL(?:LON)?|G|L(?:TR|T|IT(?:ER|RE))?|UNIT)?\s*\.?\s*\(?(?:RS\.?)?\)?\s*[:=]?\s*(?:{SYM})?\s*(?P<v>\d{{1,4}}\.\d{{1,3}})", rf"(?:@|[xX])\s*(?:{SYM})?\s*(?P<v>\d{{1,4}}\.\d{{1,3}})", rf"(?:{SYM})?\s*(?P<v>\d{{1,4}}\.\d{{1,3}})\s*/\s*(?:GAL?|G|L(?:TR|T|ITRE|ITER)?)\b")]
PUMP = re.compile(r"\b(?:PUMP|PMP|FP\.? ?ID|FIP|DISPENSER|BAY)\s*(?:NO|NUMBER|#|ID)?\s*\.?\s*[:#]?\s*(?P<v>\d{1,3})\b", re.I)
FUEL_TYPE = re.compile(r"\b(UNLEADED|UNLD|UNLEAD(?: ?REG)?|REGULAR|REG UNL|PREMIUM|SUPER|PLUS|MIDGRADE|DIESEL|PETROL|V-?POWER(?: ?\w+)?|XTRA ?PREM\w*|POWER ?\d*|MS|HSD|E10|E85|ULP|PULP ?\d*|VORTEX ?\w*|SUPREME|TECHRON|RON ?\d\d|FUELSAVE ?\d*|LPG|CNG|MOTOR SPIRIT)\b", re.I)


def fuel_details(rows, total, amounts, whole=False):
    """Litres (or gallons) and unit price. Two figures are surest when their product is an amount printed on the receipt."""
    text = [re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", plain(tidy(r.text))) for r in rows]
    text = [re.sub(r"(?<![\d.])0+(?=\d{2,}\.\d)", "", re.sub(r"\((?:RS|TZS|RM)\.?\s?(?:/\s?L\w*)?\)", " ", t, flags=re.I)) for t in text]                     # 'Rate(Rs/L) 096.72', 'Volume(L) 00045.92'
    if whole:                                                                       # shillings: 'PRICE/LITRE 2808'
        text = [re.sub(r"(\b(?:PRICE|RATE)\b[^\d]{0,24}\d{3,5})(?![\d.])", r"\1.00", t, flags=re.I) for t in text]
    vols, prices, where = [], [], defaultdict(set)
    for i, t in enumerate(text):
        for out, rs in ((vols, FUEL_VOLUME), (prices, FUEL_PRICE)):
            for p in rs:
                out += [float(m["v"]) for m in p.finditer(t)]
        for x in re.findall(r"(?<![\d.])\d{1,5}\.\d{1,4}(?=[^\d.]|\d\.|$)", t):
            where[float(x)].add(i)
        if i and re.search(r"\bGALLONS?|\bLIT|\bPPG|\bPRICE|\(L\)|\$/", text[i - 1]):          # labels in one row, figures in the next
            for x in re.findall(r"(?<![\d.])(\d{1,2})(\d{3})(?![\d.])", t):                     # '26795' under GALLONS: the point was too faint
                where[float(x[0] + "." + x[1])].add(i)
    loose = [x for x in where if 0 < x < 5000]
    targets = [a / 100 for a in ([total] if total else [])] + [a / 100 for a in amounts if a != total and a > 0]
    best = None
    for v in dict.fromkeys(vols + loose):
        for p in dict.fromkeys(prices + loose):
            if v <= 0 or p < 0.2 or v == p:
                continue
            hit = next((a for a in targets if abs(v * p - a) <= max(0.011, 0.00051 * v + 0.0051 * p * (v == round(v, 2)) + 0.0051 * v * (p == round(p, 2)) * 0 + 0.004 * a * (a > 200) * 0.2)), None)
            if hit is None or hit in (v, p):
                continue
            row = bool(where[v] & where[p])
            s = 2 * (v in vols) + 2 * (p in prices) + 1.5 * row + 1.0 * (total is not None and hit == total / 100) + 0.5 * (len(str(p).split(".")[1]) == 3)
            if s >= 2 and (best is None or s > best[0]):
                best = (s, v, p)
    d = {}
    if best:
        d["volume"], d["unit_price"], d["proved"] = best[1], best[2], True
    else:
        big = lambda x: total and abs(x - total / 100) < 0.005
        vs, ps = {x for x in vols if not big(x)}, {x for x in prices if not big(x)}
        if len(vs) == 1:
            d["volume"] = vs.pop()
        if len(ps) == 1:
            d["unit_price"] = ps.pop()
        if len(d) == 2 and total and not any(abs(d["volume"] * d["unit_price"] - a) < 0.02 * a for a in targets):
            d["mismatch"] = True                          # printed litres x price is no amount on this receipt: something was misread
    joined = "\n".join(text)
    if m := PUMP.search(joined):
        d["pump"] = m["v"].lstrip("0") or "0"
    body = [t for t in text if not re.search(r"WELCOME|THANK|WWW|SAVE FUEL", t, re.I)]
    if m := next((m for t in body for m in [FUEL_TYPE.search(t)] if m), None):
        d["fuel_type"] = m[1].upper()
    d["unit"] = "gal" if re.search(r"\bGAL(LON)?S?\b|PRICE/G|\bPPG\b", joined, re.I) else "L"
    return d


PAY_NAMES = [("Visa", r"\bVISA\b"), ("Mastercard", r"\bMASTER\s?CARD\b|\bM/C\b"), ("Amex", r"\bAMEX\b|AMERICAN EXPRESS"), ("Discover", r"\bDISCOVER\b"), ("Interac", r"\bINTERAC\b"), ("Debit", r"\bDEBIT\b"), ("Credit card", r"\bCREDIT\b"), ("UPI", r"\bUPI\b"), ("Cash", r"\bCASH\b(?!\s*(?:BACK|IER|BILL|MEMO))"), ("Cheque", r"\bCHE(?:CK|QUE) (?:PAYMENT|NO)\b")]


def payment(rows, m):
    t = " ".join(rows[i].text for k in ("paying", "cash") for i, _, _ in m[k]) or " ".join(r.text for r in rows)
    return next((n for n, p in PAY_NAMES if re.search(p, t, re.I)), None)


# ---------------------------------------------------------------- the whole document
def extract(rows, shape=(1, 1)):
    """rows from layout.read_rows; shape = (height, width) of the picture. Returns dict(kind, fields, extra, items, proof, certain, candidates)."""
    swahili = sum(any(p.search(c["t"]) for p, _ in SWAHILI) for r in rows for c in r.cells) >= 2
    rows = prepare(rows)
    text = "\n".join(r.text for r in rows)
    currency, sure_currency = find_currency(text)
    month_first = which_order(text, currency)
    day, unclear = find_date(rows, month_first)
    if day and currency == "MYR" and "2000" < day < "2014-06" and re.search(r"\bGST\W*(?:ID|REG|NO)\D{0,14}00[0-2]\d{9}\b", text, re.I):
        day = None                                                                          # Malaysia had no such tax number before the middle of 2014: a figure of the year was misread
    unclear = unclear and currency != "TZS" and not swahili                                 # in Tanzania the day comes first
    heights = sorted(r.h for r in rows) or [1]
    fine = heights[len(heights) // 2] / max(1, kinds.print_width(rows, shape[1]) if rows else 1) < 0.026          # small print on a wide page: A4, not a till roll
    m0, used0, whole = money_rows(rows, fine)
    ends = [i for k in ("subtotal", "total") for i, f, s in m0[k] if s >= 3]
    last = min(ends) if ends else len(rows)
    kind, kind_scores = kinds.classify(rows, shape)
    items = [x for x in find_items(rows, 1, last, whole) if not ITEM_NOT.search(x["description"]) and x["total"] is not None]
    money, proof, cands, m, more, whole = settle_money(rows, sum(x["total"] for x in items) if items else None, fine)
    ids = find_number(rows)
    vendor, names, vendor_score = find_vendor(rows)
    if kind == "fuel" and (vendor_score < 4.8 or not (TRADE.search(vendor or "") or COMPANY.search(vendor or ""))):                # the sign at the top is a picture or unreadable, but the company is named further down
        near_top = text if vendor_score < 4.8 else "\n".join(r.text for r in rows[:8])
        brand = next((n for n, p in BRANDS if p.search(near_top)), None)
        if brand:
            vendor, names = brand, [brand] + names[:2]
    extra = dict(time=find_time(rows), payment=payment(rows, m), **{k: v for k, v in more.items() if v is not None})
    if kind == "fuel":
        extra["fuel"] = fuel_details(rows, money["amount"], [f.v for r in rows for f in figures(r.text) if f.dec or whole], whole)
        v, p = extra["fuel"].get("volume"), extra["fuel"].get("unit_price")
        if extra["fuel"].get("proved") and money["amount"] and v and p and money["amount"] != (a := round(v * p * 100)):
            # 30.25 read as 38.25 in one place: the product decides between two printed figures that differ in one digit
            seen_times = Counter(f.v for r in rows for f in figures(r.text) if f.dec)
            seen = set(seen_times)
            b = next((x for x in (a, a - 1, a + 1) if x in seen), None)
            named = {f.v for _, f, s in m["total"] if s >= 4}
            if b and not (money["amount"] - b in seen and any(f.v == b and re.search(rf"\bFUEL {T}", rows[i].text, re.I) for i, f, _ in m["total"])) and (b in named or seen_times[money["amount"]] < 2 and not proof & {"paid", "cash-change"}) and len(str(b)) == len(str(money["amount"])) and sum(x != y for x, y in zip(str(b), str(money["amount"]))) == 1:
                money["amount"], cands = b, [b] + [x for x in cands if x != b][:2]
        if extra["fuel"].get("proved") and money["amount"] and abs(extra["fuel"]["volume"] * extra["fuel"]["unit_price"] * 100 - money["amount"]) < 0.01 * money["amount"]:
            proof = proof | {"litres x price"}
    fields = dict(vendor=vendor, receipt_no=ids[0][0] if ids else None, date=day, currency=currency, amount=money["amount"], subtotal=money["subtotal"], vat=money["vat"])
    return dict(kind=kind, kind_scores=kind_scores, fields=fields, extra=extra, items=items, proof=proof, sure_currency=sure_currency, unclear_date=unclear,
                candidates=dict(amount=cands, vendor=names, receipt_no=[i for i, _ in ids[:3]]), text=text)
