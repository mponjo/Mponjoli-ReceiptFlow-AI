"""PDF and DOCX reports. Both are drawn from ONE dataset, then reopened and compared with it before being kept."""
import hashlib, io, json, re
from collections import OrderedDict
from datetime import datetime
from xml.sax.saxutils import escape

from PIL import Image
from . import db, transfer

T = {
    "en": dict(title="EXPENDITURE REPORT", org="Organisation", project="Project", dept="Department", period="Period", prepared="Prepared by",
               reviewed="Reviewed by", approved="Approved by", date="Report date", no="No.", d="Date", vendor="Vendor", rno="Receipt No.",
               desc="Description", amt="Amount (TZS)", total="GRAND TOTAL", bycat="Summary by category", cat="Category", count="Receipts",
               none="Uncategorised", attach="RECEIPT", page="Page", of="of", sign="Signature", ref="Report check code", source="File",
               title_tx="FUNDS TRANSFER REPORT", payer="Sender", span="Transactions between", count_tx="Number of transactions", when="Date and time",
               payee="Recipient", payee_mixed="Vendor / Recipient", purpose="Purpose of transaction", refno="Payment reference", status="Status",
               bystatus="Summary by transaction status", bypayee="Summary by recipient", bypurpose="Summary by purpose", n_tx="Count", unknown="Not stated",
               warn="NOTE: {n} of {all} transactions, worth TZS {amt}, carry a slip that says \"{st}\". Those slips do not prove that the payment was completed. Confirm them on the bank statement."),
    "sw": dict(title="RIPOTI YA MATUMIZI", org="Taasisi", project="Mradi", dept="Idara", period="Kipindi", prepared="Imeandaliwa na",
               reviewed="Imekaguliwa na", approved="Imeidhinishwa na", date="Tarehe ya ripoti", no="Na.", d="Tarehe", vendor="Muuzaji", rno="Namba ya risiti",
               desc="Maelezo", amt="Kiasi (TZS)", total="JUMLA KUU", bycat="Muhtasari kwa aina", cat="Aina", count="Risiti",
               none="Bila aina", attach="RISITI", page="Ukurasa", of="kati ya", sign="Sahihi", ref="Namba ya uhakiki", source="Faili",
               title_tx="RIPOTI YA UHAMISHO WA FEDHA", payer="Mtumaji", span="Miamala kati ya", count_tx="Idadi ya miamala", when="Tarehe na saa",
               payee="Mpokeaji", payee_mixed="Muuzaji / Mpokeaji", purpose="Lengo la muamala", refno="Namba ya kumbukumbu", status="Hali ya muamala",
               bystatus="Muhtasari kwa hali ya muamala", bypayee="Muhtasari kwa mpokeaji", bypurpose="Muhtasari kwa lengo la muamala", n_tx="Idadi", unknown="Haijatajwa",
               warn="ZINGATIA: Miamala {n} kati ya {all}, yenye jumla ya TZS {amt}, ina risiti zinazosema \"{st}\". Risiti hizo hazithibitishi kwamba malipo yalikamilika. Yathibitishe kwenye taarifa ya benki (bank statement)."),
}
NAVY, LINE, SOFT = "1D3A5F", "C9D2DC", "EEF2F6"


def money(c):
    return f"{'-' if c < 0 else ''}{abs(c) // 100:,}.{abs(c) % 100:02d}"          # -313 is -3.13, not -4.87


def dmy(iso):
    return datetime.strptime(iso, "%Y-%m-%d").strftime("%d/%m/%Y")


def grouped(records, key, blank):
    """[(name, count, amount)] in order of first appearance; names differing only in case or spacing are one group."""
    g = OrderedDict()
    for r in records:
        name = re.sub(r"\s+", " ", key(r) or "").strip() or blank
        x = g.setdefault(name.casefold(), [name, 0, 0])
        x[1] += 1
        x[2] += r["amount"]
    assert sum(x[2] for x in g.values()) == sum(r["amount"] for r in records)
    return [(n, str(c), money(v)) for n, c, v in g.values()]


def dataset(project_id, lang="en"):
    p = db.one("SELECT * FROM projects WHERE id=?", project_id)
    t = T[lang]
    recs = db.q("SELECT * FROM receipts WHERE project_id=? AND status='approved' ORDER BY date,txn_time,id", project_id)
    tx = [r for r in recs if r["kind"] == "transfer"]
    only_tx = bool(tx) and len(tx) == len(recs)
    total = sum(r["amount"] for r in recs)
    if tx:      # (heading, width in cm, right aligned)
        cols = [(t["no"], 0.9, False), (t["when"], 2.1, False), (t["payee"] if only_tx else t["payee_mixed"], 3.3, False), (t["purpose"], 3.7, False),
                (t["refno"], 3.1, False), (t["status"], 2.4, False), (t["amt"], 2.5, True)]
    else:
        cols = [(t["no"], 1.1, False), (t["d"], 2.2, False), (t["vendor"], 3.7, False), (t["rno"], 2.6, False), (t["desc"], 4.3, False), (t["amt"], 3.1, True)]
    rows = []
    for i, r in enumerate(recs, 1):
        day = dmy(r["date"])
        if tx:  # a second line inside a cell is printed smaller
            cells = [str(i), "\n".join(filter(None, (day, r["txn_time"]))), "\n".join(filter(None, (r["vendor"], r["account"]))),
                     "\n".join(filter(None, (r["description"] or "-", r["txn_type"]))), r["receipt_no"] or "-", r["txn_status"] or "-", money(r["amount"])]
        else:
            cells = [str(i), day, r["vendor"], r["receipt_no"] or "-", r["description"] or "-", money(r["amount"])]
        cap = [f"{day}{' ' + r['txn_time'] if r['txn_time'] else ''}  |  {r['vendor'][:60]}  |  TZS {money(r['amount'])}"]
        if r["kind"] == "transfer":
            cap = [f"{day}{' ' + r['txn_time'] if r['txn_time'] else ''}  |  TZS {money(r['amount'])}",
                   f"{t['payer']}: {r['payer'] or '-'}  |  {t['payee']}: {' '.join(filter(None, (r['vendor'], r['account'])))}"]
            cap.append(f"{t['purpose']}: {r['description'] or '-'}  |  {t['refno']}: {r['receipt_no'] or '-'}")
            cap.append(f"{t['status']}: {r['txn_status'] or '-'}")
        rows.append(dict(n=str(i), id=r["id"], cells=cells, caption=cap, image=r["image_path"], source=r["source_name"], page=r["page"]))
    groups = []
    if tx:
        groups.append((t["bystatus"], t["status"], grouped(recs, lambda r: r["txn_status"], t["unknown"])))
        groups.append((t["bypayee"], t["payee"] if only_tx else t["payee_mixed"], grouped(recs, lambda r: " ".join(filter(None, (r["vendor"], r["account"]))), t["unknown"])))
        groups.append((t["bypurpose"], t["purpose"], grouped(recs, lambda r: r["description"], t["unknown"])))
    if not tx or any(r["category"] for r in recs):
        groups.append((t["bycat"], t["cat"], grouped(recs, lambda r: r["category"], t["none"])))
    notes = []
    pend = [r for r in tx if transfer.state(r["txn_status"]) != "done"]
    if pend:
        said = ", ".join(dict.fromkeys(r["txn_status"] or t["unknown"] for r in pend))
        notes.append(t["warn"].format(n=len(pend), all=len(recs), amt=money(sum(r["amount"] for r in pend)), st=said))
    head = [(t["project"], p["name"]), (t["org"], p["organization"]), (t["dept"], p["department"]), (t["period"], p["period"])]
    if tx:
        days = [r["date"] for r in recs]
        head += [(t["payer"], ", ".join(dict.fromkeys(r["payer"] for r in tx if r["payer"]))), (t["span"], f"{dmy(min(days))} - {dmy(max(days))}"),
                 (t["count_tx"], str(len(recs)))]
    head.append((t["date"], datetime.now().strftime("%d/%m/%Y")))
    d = dict(t=t, title=t["title_tx"] if only_tx else t["title"], project=p["name"], head=[h for h in head if h[1]], cols=cols, rows=rows, groups=groups, notes=notes,
             total=money(total), total_cents=total, margin=1.5 if tx else 2, size=8.5 if tx else 9.5,
             sign=[(t["prepared"], p["prepared_by"]), (t["reviewed"], p["reviewed_by"]), (t["approved"], p["approved_by"])])
    core = json.dumps([[{k: v for k, v in r.items() if k != "caption"} for r in d["rows"]], d["total"], d["groups"]], sort_keys=True, ensure_ascii=False)
    d["code"] = hashlib.sha256(core.encode()).hexdigest()[:10].upper()
    return d


def picture(row):
    im = Image.open(db.DATA / row["image"]).convert("RGB")
    im.thumbnail((1500, 1900), Image.LANCZOS)
    b = io.BytesIO()
    im.save(b, "JPEG", quality=82)
    b.seek(0)
    return b, im.size


def fit(size, w, h):
    k = min(w / size[0], h / size[1])
    return size[0] * k, size[1] * k


# ---------------------------------------------------------------- PDF
def make_pdf(d, path):
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas
    from reportlab.platypus import Image as RI, KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    t = d["t"]
    navy, line, soft = (colors.HexColor("#" + c) for c in (NAVY, LINE, SOFT))
    mg, big = d["margin"] * cm, d["size"] > 9
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9.5, leading=12.5)
    bold = ParagraphStyle("bb", parent=base, fontName="Helvetica-Bold")
    right = ParagraphStyle("r", parent=base, alignment=TA_RIGHT)
    rbold = ParagraphStyle("rb", parent=bold, alignment=TA_RIGHT)
    white = ParagraphStyle("w", parent=bold, textColor=colors.white)
    wright = ParagraphStyle("wr", parent=white, alignment=TA_RIGHT)
    cell, cellr, cellw, cellwr = (ParagraphStyle(st.name + "c", parent=st, fontSize=d["size"], leading=d["size"] + 3) for st in (base, right, white, wright))
    note = ParagraphStyle("n", parent=base, backColor=colors.HexColor("#FDF0D8"), textColor=colors.HexColor("#5D3900"), borderPadding=6, leading=13, leftIndent=6, rightIndent=6)
    h1 = ParagraphStyle("h1", parent=bold, fontSize=19, leading=24, textColor=navy)
    h2 = ParagraphStyle("h2", parent=bold, fontSize=12, leading=16, textColor=navy)

    class Numbered(canvas.Canvas):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.pages = []

        def showPage(self):
            self.pages.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            n = len(self.pages)
            for i, s in enumerate(self.pages, 1):
                self.__dict__.update(s)
                self.setFont("Helvetica", 8)
                self.setFillGray(0.4)
                self.drawString(mg, 1.1 * cm, f"{d['project'][:60]}   {t['ref']}: {d['code']}")
                self.drawRightString(A4[0] - mg, 1.1 * cm, f"{t['page']} {i} {t['of']} {n}")
                super().showPage()
            super().save()
    P = lambda s, st=base: Paragraph(escape(str(s)), st)
    W = A4[0] - 2 * mg

    def C(text, st):     # first line normal, the lines below it small and grey
        one, *more = str(text).split("\n")
        return Paragraph(escape(one) + "".join(f'<br/><font size="7.5" color="#586674">{escape(m)}</font>' for m in more), st)
    story = [P(d["title"], h1), Spacer(1, 8)]
    ht = Table([[P(k, bold), P(v)] for k, v in d["head"]], colWidths=[4.2 * cm, W - 4.2 * cm], hAlign="LEFT")
    ht.setStyle(TableStyle([("LEFTPADDING", (0, 0), (0, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
    story += [ht, Spacer(1, 12)]
    data = [[P(h, cellwr if rt else cellw) for h, _, rt in d["cols"]]]
    data += [[C(v, cellr if d["cols"][i][2] else cell) for i, v in enumerate(r["cells"])] for r in d["rows"]]
    last = len(d["cols"]) - 1
    data += [[P(t["total"], bold)] + [""] * (last - 1) + [P(d["total"], ParagraphStyle("tb", parent=rbold, fontSize=d["size"] + (0 if big else 0.3)))]]
    tb = Table(data, colWidths=[w * cm for _, w, _ in d["cols"]], repeatRows=1)
    tb.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), navy), ("LINEBELOW", (0, 1), (-1, -1), 0.5, line), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("SPAN", (0, -1), (last - 1, -1)), ("BACKGROUND", (0, -1), (-1, -1), soft), ("LINEABOVE", (0, -1), (-1, -1), 1, navy),
                            ("LEFTPADDING", (0, 0), (-1, -1), 5 if big else 4), ("RIGHTPADDING", (0, 0), (-1, -1), 5 if big else 4)]))
    story += [tb, Spacer(1, 16)]
    for n in d["notes"]:
        story += [KeepTogether([Spacer(1, 4), P(n, note)]), Spacer(1, 16)]
    for title, name, vals in d["groups"]:
        ct = Table([[P(name, bold), P(t["count"] if big else t["n_tx"], rbold), P(t["amt"], rbold)]] + [[P(a), P(b, right), P(c, right)] for a, b, c in vals],
                   colWidths=[(6 if big else 9) * cm, 2.5 * cm, 4 * cm], hAlign="LEFT")
        if not big:
            ct.setStyle(TableStyle([("TOPPADDING", (0, 0), (-1, -1), 2), ("BOTTOMPADDING", (0, 0), (-1, -1), 2)]))
        ct.setStyle(TableStyle([("LINEBELOW", (0, 0), (-1, -1), 0.5, line), ("BACKGROUND", (0, 0), (-1, 0), soft)]))
        story.append(KeepTogether([P(title, h2), Spacer(1, 3), ct, Spacer(1, 10 if d["notes"] or not big else 16)]))
    st = Table([[P(k, bold), P(v or ""), P(t["sign"] + ": ____________________")] for k, v in d["sign"]], colWidths=[3.8 * cm, 5.2 * cm, W - 9 * cm], rowHeights=[26 if big else 22] * 3)
    st.setStyle(TableStyle([("LEFTPADDING", (0, 0), (0, -1), 0), ("VALIGN", (0, 0), (-1, -1), "BOTTOM")]))
    story.append(KeepTogether([st]))
    for r in d["rows"]:
        b, size = picture(r)
        w, h = fit(size, W, (22 - 0.5 * len(r["caption"])) * cm)
        im = RI(b, w, h)
        im.hAlign = "CENTER"
        story += [PageBreak(), P(f"{t['attach']} {r['n']} / {len(d['rows'])}", h2),
                  *[P(x) for x in r["caption"]], Spacer(1, 8), im]
    SimpleDocTemplate(str(path), pagesize=A4, leftMargin=mg - 6, rightMargin=mg - 6, topMargin=1.8 * cm, bottomMargin=1.8 * cm,
                      title=f"{d['title']} - {d['project']}", author="Mponjoli ReceiptFlow AI").build(story, canvasmaker=Numbered)


# ---------------------------------------------------------------- DOCX
def make_docx(d, path):
    from docx import Document
    from docx.enum.table import WD_TABLE_ALIGNMENT
    from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
    t = d["t"]
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Cm(21), Cm(29.7)
    s.left_margin = s.right_margin = Cm(d["margin"])
    W = 21 - 2 * d["margin"]
    s.top_margin = s.bottom_margin = Cm(1.8)
    doc.core_properties.title, doc.core_properties.author = f"{d['title']} - {d['project']}", "Mponjoli ReceiptFlow AI"
    n = doc.styles["Normal"]
    n.font.name, n.font.size = "Arial", Pt(9.5)
    n.element.rPr.rFonts.set(qn("w:eastAsia"), "Arial")
    n.paragraph_format.space_after = Pt(0)
    for name, sz in (("Heading 1", 19), ("Heading 2", 12)):
        h = doc.styles[name]
        h.font.name, h.font.size, h.font.bold, h.font.color.rgb = "Arial", Pt(sz), True, RGBColor.from_string(NAVY)
        h.element.rPr.rFonts.set(qn("w:asciiTheme"), "") if False else None
        for a in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            h.element.rPr.rFonts.attrib.pop(qn("w:" + a), None)
        h.paragraph_format.space_before, h.paragraph_format.space_after = Pt(0), Pt(6)

    def put(cell, text, bold=False, right=False, color=None, size=None):
        p = cell.paragraphs[0]
        one, *more = str(text).split("\n")
        r = p.add_run(one)
        r.bold = bold
        if size:
            r.font.size = Pt(size)
        for m in more:                      # lines below the first are small and grey, as in the PDF
            p.add_run("\n").font.size = Pt(7.5)
            x = p.add_run(m)
            x.font.size, x.font.color.rgb = Pt(7.5), RGBColor.from_string("586674")
        if color:
            r.font.color.rgb = RGBColor.from_string(color)
        if right:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        p.paragraph_format.space_before = p.paragraph_format.space_after = Pt(3)

    def shade(cell, hexa):
        e = OxmlElement("w:shd")
        for k, v in (("val", "clear"), ("color", "auto"), ("fill", hexa)):
            e.set(qn("w:" + k), v)
        cell._tc.get_or_add_tcPr().append(e)

    def table(widths, lines=True):
        tb = doc.add_table(rows=0, cols=len(widths))
        tb.alignment, tb.autofit = WD_TABLE_ALIGNMENT.LEFT, False
        for c, w in zip(tb.columns, widths):
            c.width = Cm(w)
        if lines:
            b = OxmlElement("w:tblBorders")
            for side in ("top", "bottom", "insideH"):
                e = OxmlElement("w:" + side)
                for k, v in (("val", "single"), ("sz", "4"), ("space", "0"), ("color", LINE)):
                    e.set(qn("w:" + k), v)
                b.append(e)
            lay = tb._tbl.tblPr.find(qn("w:tblLayout"))
            lay.addprevious(b) if lay is not None else tb._tbl.tblPr.append(b)

        def row():
            r = tb.add_row()
            for c, w in zip(r.cells, widths):
                c.width = Cm(w)
            pr = r._tr.get_or_add_trPr()
            pr.append(OxmlElement("w:cantSplit"))
            return r
        return tb, row

    def field(par, code):
        for typ, txt in (("begin", None), (None, code), ("end", None)):
            r = par.add_run()
            r.font.size = Pt(8)
            if typ:
                e = OxmlElement("w:fldChar")
                e.set(qn("w:fldCharType"), typ)
            else:
                e = OxmlElement("w:instrText")
                e.set(qn("xml:space"), "preserve")
                e.text = txt
            r._r.append(e)
    fp = s.footer.paragraphs[0]
    fp.paragraph_format.tab_stops.clear_all()
    fp.paragraph_format.tab_stops.add_tab_stop(Cm(W), WD_TAB_ALIGNMENT.RIGHT)
    fp.style = n
    fp.add_run(f"{d['project'][:60]}   {t['ref']}: {d['code']}\t{t['page']} ").font.size = Pt(8)
    field(fp, "PAGE")
    fp.add_run(f" {t['of']} ").font.size = Pt(8)
    field(fp, "NUMPAGES")

    doc.add_heading(d["title"], 1)
    _, row = table([4.2, W - 4.2], False)
    for k, v in d["head"]:
        c = row().cells
        put(c[0], k, True)
        put(c[1], v)
    doc.add_paragraph()
    tb, row = table([w for _, w, _ in d["cols"]])
    last = len(d["cols"]) - 1
    hr = row()
    hr._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    for i, (h, _, rt) in enumerate(d["cols"]):
        put(hr.cells[i], h, True, rt, "FFFFFF", d["size"])
        shade(hr.cells[i], NAVY)
    for r in d["rows"]:
        c = row().cells
        for i, v in enumerate(r["cells"]):
            put(c[i], v, right=d["cols"][i][2], size=d["size"])
    c = row().cells
    m = c[0].merge(c[last - 1])
    put(m, t["total"], True)
    put(c[last], d["total"], True, True, size=d["size"])
    shade(m, SOFT)
    shade(c[last], SOFT)
    doc.add_paragraph()
    for n in d["notes"]:
        q = doc.add_paragraph()
        q.add_run(n).font.color.rgb = RGBColor.from_string("5D3900")
        e = OxmlElement("w:shd")
        for k, v in (("val", "clear"), ("color", "auto"), ("fill", "FDF0D8")):
            e.set(qn("w:" + k), v)
        q._p.get_or_add_pPr().append(e)
        doc.add_paragraph()
    for title, name, vals in d["groups"]:
        doc.add_heading(title, 2)
        _, row = table([6 if d["size"] > 9 else 9, 2.5, 4])
        c = row().cells
        for i, v in enumerate((name, t["count"] if d["size"] > 9 else t["n_tx"], t["amt"])):
            put(c[i], v, True, i > 0)
            shade(c[i], SOFT)
        for v3 in vals:
            c = row().cells
            for i, v in enumerate(v3):
                put(c[i], v, right=i > 0)
        doc.add_paragraph()
    _, row = table([3.8, 5.2, 8], False)
    for k, v in d["sign"]:
        c = row().cells
        put(c[0], k, True)
        put(c[1], v or "")
        put(c[2], t["sign"] + ": ____________________")
    for r in d["rows"]:
        h = doc.add_heading(f"{t['attach']} {r['n']} / {len(d['rows'])}", 2)
        h.paragraph_format.page_break_before = True
        for x in r["caption"]:
            p = doc.add_paragraph(x)
            p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_after = Pt(8)
        b, size = picture(r)
        w, _h = fit(size, W, 22 - 0.5 * len(r["caption"]))
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p.add_run().add_picture(b, width=Cm(w))
    doc.save(str(path))


# ---------------------------------------------------------------- verification
def squash(s):
    return re.sub(r"\s+", "", s)


def verify_docx(d, path):
    from docx import Document
    doc = Document(str(path))
    main = doc.tables[1]
    got = [[c.text for c in r.cells] for r in main.rows][1:]
    want = [r["cells"] for r in d["rows"]]
    assert got[:-1] == want, "DOCX rows differ from the approved records"
    assert got[-1][-1] == d["total"], "DOCX total differs"
    for i, (title, _, vals) in enumerate(d["groups"]):
        assert [tuple(c.text for c in x.cells) for x in doc.tables[2 + i].rows][1:] == vals, f"DOCX summary differs: {title}"
    assert len(doc.inline_shapes) == len(d["rows"]), "DOCX is missing a receipt image"


def verify_pdf(d, path):
    import pypdfium2 as pdfium
    import pypdfium2.raw as raw
    pdf = pdfium.PdfDocument(str(path))
    try:
        n, k = len(pdf), len(d["rows"])
        text = [pdf[i].get_textpage().get_text_range() for i in range(n)]
        front = squash("".join(text[:n - k]))
        for r in d["rows"]:
            for (h, _, _), v in zip(d["cols"], r["cells"]):
                assert squash(v) in front, f"PDF is missing {h} of row {r['n']}"
        for title, _, vals in d["groups"]:
            for v in vals:
                assert squash("".join(v)) in front, f"PDF summary differs: {title}"
        assert squash(d["t"]["total"] + d["total"]) in front, "PDF total differs"
        for i, r in enumerate(d["rows"]):          # the last k pages carry exactly one receipt each
            page = pdf[n - k + i]
            assert squash(f"{d['t']['attach']} {r['n']} / {k}") in squash(text[n - k + i]), "PDF receipt page out of order"
            imgs = [o for o in page.get_objects(filter=[raw.FPDF_PAGEOBJ_IMAGE])]
            assert len(imgs) == 1, "PDF receipt page must hold exactly one image"
    finally:
        pdf.close()


def generate(project_id, lang, user):
    d = dataset(project_id, lang)
    if not d["rows"]:
        raise ValueError("no_approved")
    folder = db.REPORTS / str(project_id)
    folder.mkdir(parents=True, exist_ok=True)
    stem = re.sub(r"[^\w-]+", "_", d["project"]).strip("_")[:50] or "Report"
    base = f"{stem}_{'Ripoti' if lang == 'sw' else 'Report'}_{datetime.now():%Y%m%d_%H%M%S}"
    jobs = [("pdf", make_pdf, verify_pdf), ("docx", make_docx, verify_docx)]
    made = []
    try:
        for ext, make, verify in jobs:
            path = folder / f"{base}.{ext}"
            made.append(path)
            make(d, path)
            verify(d, path)
    except Exception:
        for p in made:                              # keep both or neither
            p.unlink(missing_ok=True)
        raise
    out = []
    for (ext, _, _), path in zip(jobs, made):
        rid = db.run("INSERT INTO reports(project_id,fmt,path,total,count,fingerprint,created_by,created_at) VALUES(?,?,?,?,?,?,?,?)",
                     project_id, ext, path.relative_to(db.DATA).as_posix(), d["total_cents"], len(d["rows"]), d["code"], user, db.now())
        out.append(rid)
    db.log(project_id, None, user, "report", "PDF + DOCX", "", f"TZS {d['total']} [{d['code']}]")
    return out
