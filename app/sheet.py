"""Data sheet of one document as PDF: everything that was read, how sure it is, the goods, and the picture itself.

The same sheet serves all six kinds of paper. It shows the values stored in the database and nothing else. A field that is empty is
shown as empty, with the reason. The finished PDF is opened again and compared with the data before it is handed out."""
import io
import json
import re
from datetime import datetime

from . import db, report

T = {
    "sw": dict(title="KARATASI YA TAARIFA ZA HATI", types=dict(shop="Duka / supermarket", hospitality="Mgahawa / hoteli", fuel="Kituo cha mafuta", transfer="Malipo ya simu / benki", handwritten="Risiti ya mkono", invoice="Ankara / risiti ya A4"), other="Risiti ya manunuzi",
               type="Aina ya hati", file="Faili", pages="Kurasa", state="Hali", read_at="Ilipakiwa", field="Taarifa", value="Ilivyosomwa", sure="Uhakika", item="Bidhaa / huduma", qty="Idadi", price="Bei", total="Kiasi", items="BIDHAA NA HUDUMA", notes="MAMBO YA KUKAGUA", pic="PICHA YA HATI", page="Ukurasa", of="kati ya", cont="Ukurasa",
               ok="Imesomwa vizuri", mid="Imesomwa, ikague", low="Haina uhakika, ikague", human="Imehakikiwa na mtu", missing="Haijasomeka kwa uhakika", seen="ilionekana", absent="Haijaonekana kwenye hati",
               not_approved="HAIJAIDHINISHWA. Taarifa zimesomwa na kompyuta. Mtu lazima azilinganishe na picha kabla ya kuzitumia.", approved="Imeidhinishwa na {who}, {at}",
               f=dict(vendor="Muuzaji / mpokeaji", receipt_no="Namba ya risiti / muamala", date="Tarehe", time="Saa", currency="Sarafu", amount="JUMLA", subtotal="Jumla kabla ya kodi", vat="Kodi (VAT)", payment="Njia ya malipo", description="Maelezo", payer="Mtumaji", account="Namba ya simu / akaunti", txn_type="Aina ya muamala", txn_status="Hali ya muamala",
                      fuel_type="Aina ya mafuta", volume="Kiasi cha mafuta (lita / galoni)", unit_price="Bei ya kila moja", pump="Pampu", provider="Mtandao / benki", reference="Namba ya kumbukumbu", fee="Ada", levy="Tozo / kodi", total_deducted="Jumla iliyokatwa", balance_before="Salio kabla", balance_after="Salio baada")),
    "en": dict(title="DOCUMENT DATA SHEET", types=dict(shop="Shop / supermarket", hospitality="Restaurant / hotel", fuel="Fuel station", transfer="Mobile money / bank payment", handwritten="Handwritten receipt", invoice="A4 invoice / receipt"), other="Purchase receipt",
               type="Document type", file="File", pages="Pages", state="Status", read_at="Uploaded", field="Field", value="As read", sure="Certainty", item="Goods / service", qty="Qty", price="Price", total="Amount", items="GOODS AND SERVICES", notes="POINTS TO CHECK", pic="PICTURE OF THE DOCUMENT", page="Page", of="of", cont="Page",
               ok="Read well", mid="Read, please check", low="Uncertain, check it", human="Checked by a person", missing="Could not be read with certainty", seen="seen", absent="Not seen on the document",
               not_approved="NOT APPROVED. These values were read by a computer. A person must compare them with the picture before they are used.", approved="Approved by {who}, {at}",
               f=dict(vendor="Vendor / recipient", receipt_no="Receipt / transaction number", date="Date", time="Time", currency="Currency", amount="TOTAL", subtotal="Total before tax", vat="Tax (VAT)", payment="Payment method", description="Description", payer="Sender", account="Phone / account number", txn_type="Transaction type", txn_status="Transaction status",
                      fuel_type="Fuel", volume="Volume (litres / gallons)", unit_price="Price per unit", pump="Pump", provider="Network / bank", reference="Reference number", fee="Fee", levy="Levy / tax", total_deducted="Total deducted", balance_before="Balance before", balance_after="Balance after")),
}
FLAGS = {
    "sw": dict(amount_without_label="Kiasi kilisomwa bila neno 'jumla' karibu yake.", day_or_month_first="Haijulikani kama tarehe imeanza na siku au mwezi.", currency_not_printed="Sarafu haijaandikwa kwenye hati.", handwriting="Hati ina mwandiko wa mkono: kila taarifa lazima ihakikiwe na mtu.", sum_proved="Jumla inalingana na hesabu ya mistari ya hati.",
               money_received="Hii ni pesa iliyopokelewa, si matumizi.", read_twice_date="Tarehe ilisomwa tofauti mara ya pili.", read_twice_receipt_no="Namba ilisomwa tofauti mara ya pili.", read_twice_amount="Jumla ilisomwa tofauti mara ya pili.", read_twice_subtotal="Jumla kabla ya kodi ilisomwa tofauti mara ya pili.", read_twice_vat="Kodi ilisomwa tofauti mara ya pili.", ambiguous_number="Kuna namba zaidi ya moja.", foreign_currency="Hati ina sarafu ya kigeni."),
    "en": dict(amount_without_label="The amount was read without a word such as 'total' beside it.", day_or_month_first="It is not certain whether the date starts with the day or the month.", currency_not_printed="The currency is not printed on the document.", handwriting="The document is written by hand: a person must check every field.", sum_proved="The total agrees with the sum of the lines.",
               money_received="This is money received, not spending.", read_twice_date="A second reading of the date differed.", read_twice_receipt_no="A second reading of the number differed.", read_twice_amount="A second reading of the total differed.", read_twice_subtotal="A second reading of the total before tax differed.", read_twice_vat="A second reading of the tax differed.", ambiguous_number="There is more than one number.", foreign_currency="The document shows a foreign currency."),
}
MONEY = ("amount", "subtotal", "vat", "fee", "levy", "total_deducted", "balance_before", "balance_after")
ALWAYS = ("vendor", "receipt_no", "date", "amount", "currency")
ORDER = dict(transfer=("vendor", "account", "payer", "receipt_no", "reference", "date", "time", "amount", "fee", "levy", "total_deducted", "balance_before", "balance_after", "currency", "txn_type", "txn_status", "provider", "description"),
             fuel=("vendor", "receipt_no", "date", "time", "fuel_type", "volume", "unit_price", "pump", "subtotal", "vat", "amount", "currency", "payment"))
USUAL = ("vendor", "receipt_no", "date", "time", "subtotal", "vat", "amount", "currency", "payment")


def money(c):
    return ("-" if c < 0 else "") + report.money(abs(c))


def dataset(r, lang):
    """All that the sheet shows, as text."""
    t = T[lang]
    J = lambda k: json.loads(r[k] or "null") if isinstance(r[k], str) else r[k]
    conf, sugg, flags, extra, items = J("confidence") or {}, J("suggestions") or {}, J("flags") or [], J("extra") or {}, J("items") or []
    v = {**{k: x for k, x in extra.items() if not isinstance(x, dict)}, **{("fuel_type" if k == "type" else k): x for k, x in (extra.get("fuel") or {}).items()}}
    v.update({k: r[k] for k in ("vendor", "receipt_no", "date", "currency", "amount", "subtotal", "vat", "description", "payer", "account", "txn_type", "txn_status")})
    v["time"] = r["txn_time"] or v.get("time")

    def show(k, x):
        return money(x) if k in MONEY else report.dmy(x) if k == "date" else f"{x:g}" if isinstance(x, float) else str(x)
    approved, rows = r["status"] == "approved", []
    kind = r["doc_type"] or ("transfer" if r["kind"] == "transfer" else "")
    for k in ORDER.get(kind, USUAL):
        x = v.get(k)
        if x not in (None, ""):
            sure = t["human"] if approved else {"high": t["ok"], "medium": t["mid"], "low": t["low"]}.get(conf.get(k), t["mid"])
            rows.append((k, t["f"][k], show(k, x), sure))
        elif sugg.get(k):
            rows.append((k, t["f"][k], "-", f"{t['missing']} ({t['seen']}: {', '.join(show(k, s) for s in sugg[k][:3])})"))
        elif k in ALWAYS:
            rows.append((k, t["f"][k], "-", t["absent"]))
    lines = [(str(x.get("description") or "")[:120], f"{x['quantity']:g}" if x.get("quantity") else "", money(x["unit_price"]) if x.get("unit_price") is not None else "", money(x["total"])) for x in items if x.get("total") is not None]
    pics = [r["image_path"]] + [p["image_path"] for p in db.q("SELECT image_path FROM receipts WHERE part_of=? ORDER BY page", r["id"])]
    head = [(t["type"], t["types"].get(kind, t["other"])), (t["file"], r["source_name"] + (f" #{r['page']}" if r["page"] > 1 else "")), (t["pages"], str(len(pics))), (t["read_at"], r["created_at"])]
    return dict(t=t, id=r["id"], head=head, rows=rows, items=lines, notes=[FLAGS[lang][f] for f in dict.fromkeys(flags) if f in FLAGS[lang]], pics=[p for p in pics if p],
                approved=approved, state=t["approved"].format(who=r["approved_by"], at=r["approved_at"]) if approved else t["not_approved"])


def make(d, path):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image as RI, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    from xml.sax.saxutils import escape
    t, C = d["t"], lambda c: colors.HexColor("#" + c)
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=12.5)
    bold = ParagraphStyle("bb", parent=base, fontName="Helvetica-Bold")
    right = ParagraphStyle("r", parent=base, alignment=TA_RIGHT)
    white = ParagraphStyle("w", parent=bold, textColor=colors.white)
    wright = ParagraphStyle("wr", parent=white, alignment=TA_RIGHT)
    small = ParagraphStyle("s", parent=base, fontSize=8.5, leading=11, textColor=C("44505E"))
    big = ParagraphStyle("g", parent=bold, fontSize=11.5, leading=14)
    h1 = ParagraphStyle("h1", parent=bold, fontSize=18, leading=23, textColor=C(report.NAVY))
    h2 = ParagraphStyle("h2", parent=bold, fontSize=11.5, leading=16, textColor=C(report.NAVY))
    W = A4[0] - 3.4 * cm
    P = lambda s, st=base: Paragraph(escape(plain(s)), st)
    note = ParagraphStyle("n", parent=base, backColor=C("E7F3EA" if d["approved"] else "FDF0D8"), textColor=C("1F5130" if d["approved"] else "5D3900"), borderPadding=6, leftIndent=6, rightIndent=6)
    head = Table([[P(k, bold), P(v)] for k, v in d["head"]], colWidths=[3.6 * cm, W - 3.6 * cm], hAlign="LEFT")
    head.setStyle(TableStyle([("LEFTPADDING", (0, 0), (0, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 1.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 1.5), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    grid = lambda n: TableStyle([("BACKGROUND", (0, 0), (-1, 0), C(report.NAVY)), ("LINEBELOW", (0, 1), (-1, -1), 0.5, C(report.LINE)), ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5)] +
                                [("BACKGROUND", (0, i), (-1, i), C(report.SOFT)) for i in n])
    data = [[P(t["field"], white), P(t["value"], white), P(t["sure"], white)]] + [[P(n, bold), P(v, big if k == "amount" else base), P(s, small)] for k, n, v, s in d["rows"]]
    tb = Table(data, colWidths=[4.9 * cm, 6.6 * cm, W - 11.5 * cm], repeatRows=1)
    tb.setStyle(grid([i for i, x in enumerate(d["rows"], 1) if x[0] == "amount"]))
    story = [P(t["title"], h1), Spacer(1, 6), head, Spacer(1, 10), P(d["state"], note), Spacer(1, 12), tb, Spacer(1, 12)]
    if d["notes"]:
        story += [KeepTogether([P(t["notes"], h2)] + [P("- " + n) for n in d["notes"]]), Spacer(1, 10)]
    if d["items"]:
        it = Table([[P(t["item"], white), P(t["qty"], wright), P(t["price"], wright), P(t["total"], wright)]] + [[P(a), P(b, right), P(c, right), P(x, right)] for a, b, c, x in d["items"]], colWidths=[W - 7.8 * cm, 1.8 * cm, 2.9 * cm, 3.1 * cm], repeatRows=1)
        it.setStyle(grid([]))
        story += [P(t["items"], h2), it]
    for i, p in enumerate(d["pics"], 1):
        b, size = report.picture(dict(image=p))
        w, h = report.fit(size, W, 23.2 * cm)
        story += [PageBreak(), P(t["pic"] + (f" - {t['page']} {i} {t['of']} {len(d['pics'])}" if len(d["pics"]) > 1 else ""), h2), Spacer(1, 4), RI(b, w, h)]

    def foot(c, doc):
        c.setFont("Helvetica", 8)
        c.setFillGray(0.4)
        c.drawString(1.7 * cm, 1.0 * cm, f"Mponjoli ReceiptFlow AI   #{d['id']}")
        c.drawRightString(A4[0] - 1.7 * cm, 1.0 * cm, f"{t['page']} {doc.page}")
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=1.7 * cm - 6, rightMargin=1.7 * cm - 6, topMargin=1.5 * cm, bottomMargin=1.7 * cm, title=f"{t['title']} #{d['id']}", author="Mponjoli ReceiptFlow AI").build(story, onFirstPage=foot, onLaterPages=foot)


def plain(s):
    """Only characters the font of the PDF can show; the rest become '?', never silently another letter."""
    s = re.sub(r"[\x00-\x1f]+", " ", str(s))
    return s.encode("cp1252", "replace").decode("cp1252")


def check(d, path):
    """Opens the finished PDF and looks for every value in it. Raises when one is missing."""
    import pypdfium2 as pdfium
    pdf = pdfium.PdfDocument(str(path))
    try:
        text = report.squash("".join(pg.get_textpage().get_text_range() for pg in pdf))
        pages = len(pdf)
    finally:
        pdf.close()
    lost = [v for _, _, v, _ in d["rows"] if report.squash(plain(v)) not in text] + [x[3] for x in d["items"] if report.squash(plain(x[3])) not in text]
    if lost or pages < 1 + len(d["pics"]):
        raise ValueError(f"PDF check failed: {lost[:3]}")
    return pages


def generate(r, lang):
    d = dataset(r, lang if lang in T else "sw")
    path = db.REPORTS / f"hati_{r['id']}_{datetime.now():%Y%m%d_%H%M%S_%f}.pdf"
    make(d, path)
    check(d, path)
    return path
