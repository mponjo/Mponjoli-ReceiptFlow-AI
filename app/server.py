"""Local web server and the background reading queue. Listens on this computer only."""
import hashlib, io, json, logging, re, threading, uuid, zipfile
from datetime import datetime
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_file
from PIL import Image
from . import db, ocr, report, sheet, transfer

Image.MAX_IMAGE_PIXELS = 120_000_000
EXT = {".jpg", ".jpeg", ".png", ".webp", ".tif", ".tiff", ".bmp", ".pdf"}
MAX_PAGES = 200
app = Flask(__name__, static_folder=str(db.ROOT / "static"), static_url_path="/static")
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
log = logging.getLogger("receiptflow")
wake = threading.Event()
EDITABLE = ("kind", "vendor", "receipt_no", "date", "currency", "amount", "subtotal", "vat", "description", "category",
            "payer", "account", "txn_type", "txn_time", "txn_status")
TEXT = ("vendor", "receipt_no", "date", "description", "payer", "account", "txn_type", "txn_time", "txn_status")


@app.before_request
def only_local():
    host = (request.host or "").split(":")[0]
    if host not in ("127.0.0.1", "localhost"):
        abort(403)
    origin = request.headers.get("Origin")
    if request.method != "GET" and origin and origin != f"http://{request.host}":
        abort(403)


@app.errorhandler(Exception)
def oops(e):
    code = getattr(e, "code", 500)
    if code == 500:
        log.exception("request failed")
    return jsonify(error=getattr(e, "description", None) or str(e)), code


def bad(msg, code=400, **k):
    return jsonify(error=msg, **k), code


def body():
    return request.get_json(silent=True) or {}


def user():
    return str(body().get("user") or request.form.get("user") or "").strip()[:80]


def project(pid):
    return db.one("SELECT * FROM projects WHERE id=?", pid) or abort(404)


def receipt(rid):
    return db.one("SELECT * FROM receipts WHERE id=?", rid) or abort(404)


def view(r):
    for k in ("confidence", "flags", "suggestions", "items", "extra"):
        r[k] = json.loads(r[k] or "null")
    hard, soft = ocr.checks(r)
    r["hard"], r["soft"] = hard, soft + [f for f in r["flags"] if f not in soft]
    r["open_duplicates"] = db.one("SELECT COUNT(*) n FROM duplicates WHERE decision='open' AND (a=? OR b=?)", r["id"], r["id"])["n"]
    r.pop("original_path", None)
    r.pop("image_path", None)
    return r


# ---------------------------------------------------------------- pages
@app.get("/")
def index():
    return send_file(db.ROOT / "static" / "index.html")


@app.get("/api/health")
def health():
    t = ocr.find_tesseract()
    return jsonify(app="receiptflow", version="3.0", tesseract=bool(t), reader=ocr.layout.available(), language=ocr.lang() if t else None)


@app.get("/api/projects")
def projects():
    return jsonify(db.q("""SELECT p.*, COUNT(r.id) receipts, COALESCE(SUM(r.status='approved'),0) approved,
        COALESCE(SUM(r.status='review'),0) waiting, COALESCE(SUM(CASE WHEN r.status='approved' THEN r.amount END),0) total
        FROM projects p LEFT JOIN receipts r ON r.project_id=p.id GROUP BY p.id ORDER BY p.id DESC"""))


PF = ("name", "organization", "department", "period", "prepared_by", "reviewed_by", "approved_by")


@app.post("/api/projects")
def new_project():
    v = [str(body().get(k) or "").strip()[:160] for k in PF]
    if not v[0]:
        return bad("name_required")
    pid = db.run(f"INSERT INTO projects({','.join(PF)},created_at) VALUES({','.join('?' * (len(PF) + 1))})", *v, db.now())
    db.log(pid, None, user(), "project_created", "", "", v[0])
    return jsonify(id=pid)


@app.put("/api/projects/<int:pid>")
def edit_project(pid):
    p = project(pid)
    for k in PF:
        if k in body():
            new = str(body()[k] or "").strip()[:160]
            if k == "name" and not new:
                return bad("name_required")
            if new != p[k]:
                db.run(f"UPDATE projects SET {k}=? WHERE id=?", new, pid)
                db.log(pid, None, user(), "project_edited", k, p[k], new)
    return jsonify(ok=True)


@app.get("/api/projects/<int:pid>")
def project_detail(pid):
    p = project(pid)
    rs = [view(r) for r in db.q("SELECT * FROM receipts WHERE project_id=? ORDER BY id", pid)]
    for r in rs:
        r.pop("ocr_text", None)
    dups = db.q("""SELECT d.*, x.project_id pa, y.project_id pb FROM duplicates d JOIN receipts x ON x.id=d.a JOIN receipts y ON y.id=d.b
        WHERE x.project_id=? OR y.project_id=? ORDER BY d.decision='open' DESC, d.id""", pid, pid)
    for d in dups:
        d["reasons"] = json.loads(d["reasons"])
        for side in "ab":
            d["r" + side] = db.one("""SELECT r.id,r.vendor,r.receipt_no,r.date,r.amount,r.status,r.source_name,r.page,p.name project
                FROM receipts r JOIN projects p ON p.id=r.project_id WHERE r.id=?""", d[side])
    return jsonify(project=p, receipts=rs, duplicates=dups, reports=db.q("SELECT * FROM reports WHERE project_id=? ORDER BY id DESC", pid),
                   total=sum(r["amount"] for r in rs if r["status"] == "approved"))


@app.get("/api/projects/<int:pid>/audit")
def audit(pid):
    return jsonify(db.q("SELECT * FROM audit WHERE project_id=? ORDER BY id DESC LIMIT 1000", pid))


# ---------------------------------------------------------------- upload + queue
@app.post("/api/projects/<int:pid>/upload")
def upload(pid):
    project(pid)
    done, failed = [], []
    for f in request.files.getlist("files"):
        name = Path((f.filename or "").replace("\\", "/")).name[:160]
        ext = Path(name).suffix.lower()
        if ext not in EXT:
            failed.append(dict(name=name, error="unsupported"))
            continue
        data = f.read()
        sha = hashlib.sha256(data).hexdigest()
        folder = db.FILES / str(pid)
        folder.mkdir(parents=True, exist_ok=True)
        original = folder / f"{uuid.uuid4().hex}{ext}"
        original.write_bytes(data)
        try:
            pages = page_count(original)
        except Exception:
            original.unlink()
            failed.append(dict(name=name, error="unreadable"))
            continue
        if pages > MAX_PAGES:
            original.unlink()
            failed.append(dict(name=name, error="too_many_pages"))
            continue
        for n in range(1, pages + 1):
            rid = db.run("INSERT INTO receipts(project_id,source_name,page,original_path,sha256,created_at) VALUES(?,?,?,?,?,?)",
                         pid, name, n, original.relative_to(db.DATA).as_posix(), f"{sha}:{n}", db.now())
            db.log(pid, rid, user(), "uploaded", "", "", f"{name} #{n}")
            done.append(rid)
    wake.set()
    return jsonify(added=len(done), failed=failed)


def page_count(path):
    if path.suffix == ".pdf":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(str(path))
        n = len(pdf)
        pdf.close()
        return n
    with Image.open(path) as im:
        im.load()
        return getattr(im, "n_frames", 1) if path.suffix in (".tif", ".tiff") else 1


def page_image(path, n):
    if path.suffix == ".pdf":
        import pypdfium2 as pdfium
        pdf = pdfium.PdfDocument(str(path))
        try:
            pg = pdf[n - 1]
            scale = min(220 / 72, 2600 / max(pg.get_size()))
            return pg.render(scale=scale).to_pil().convert("RGB")
        finally:
            pdf.close()
    with Image.open(path) as im:
        if n > 1:
            im.seek(n - 1)
        return ocr.normalise(im)


TANZANIA = re.compile(r"\bTRA\b|\bTIN\b.*\bVRN\b|\bVRN\b|\bUIN\b|\bZ ?NUM|TANZANIA|DAR ES SALAAM|ARUSHA|MWANZA|DODOMA|KAHAMA|SHINYANGA|MBEYA|MOROGORO|\+?255[ -]?[67]\d\d|\bJUMLA\b|\bRISITI\b|\bSTAKABADHI\b|\bKIASI\b", re.I | re.S)


def save_picture(r, img):
    out = db.FILES / str(r["project_id"]) / f"page_{r['id']}.jpg"
    img.save(out, "JPEG", quality=90)
    return out.relative_to(db.DATA).as_posix()


def save_reading(r, res, **more):
    f = {k: ("" if v is None and k in TEXT else v) for k, v in res["fields"].items()}
    f["currency"] = f.get("currency") or ("TZS" if TANZANIA.search(res["text"]) else "")          # nothing printed: only Tanzanian papers are taken as shillings
    f["kind"] = f.get("kind") or "receipt"
    db.update(r["id"], **f, confidence=res["confidence"], flags=res["flags"], suggestions=res["suggestions"], ocr_text=res["text"], status="review",
              doc_type=res["category"], items=res["items"], extra={k: v for k, v in res["extra"].items() if v not in (None, "", {})}, **more)
    db.log(r["project_id"], r["id"], "OCR", "read", "", "", json.dumps({k: v for k, v in f.items() if v not in ("", None)}, ensure_ascii=False))
    find_duplicates(r["id"])


def process(r):
    db.update(r["id"], status="processing")
    img = page_image(db.DATA / r["original_path"], r["page"])
    if ocr.is_blank(img):
        db.update(r["id"], status="blank", image_path=save_picture(r, img))
        db.log(r["project_id"], r["id"], "OCR", "blank_page")
        return
    sheet = ocr.look(img)                                   # the page turned upright, with its lines of print
    rel = save_picture(r, sheet.img)
    if r["page"] > 1 and (first := head_of(r)) and ocr.goes_on(first["ocr_text"], sheet.text):
        join(r, first, sheet, rel)
        return
    save_reading(r, ocr.read_sheets([sheet]), image_path=rel, phash=ocr.phash(sheet.img))


def head_of(r):
    """The receipt that began on an earlier page of the same file and has not been touched by a person yet."""
    return db.one("SELECT * FROM receipts WHERE original_path=? AND page<? AND status='review' AND part_of IS NULL ORDER BY page DESC LIMIT 1", r["original_path"], r["page"])


def join(r, first, sheet, rel):
    """A further page of the same invoice: all its pages are read together and give one receipt.

    The page counts as finished only after that: until then nobody may take the first page's figures, or its PDF, for the whole invoice."""
    db.update(r["id"], image_path=rel, part_of=first["id"], ocr_text=sheet.text, phash=ocr.phash(sheet.img))
    db.log(r["project_id"], r["id"], "OCR", "further_page", "", "", f"#{first['id']}")
    pages = [x["page"] for x in db.q("SELECT page FROM receipts WHERE id=? OR part_of=? ORDER BY page", first["id"], first["id"])]
    if not db.one("SELECT COUNT(*) n FROM audit WHERE receipt_id=? AND action='edited'", first["id"])["n"]:       # what a person has worked on is not overwritten
        sheets = [sheet if n == r["page"] else ocr.look(page_image(db.DATA / r["original_path"], n)) for n in pages[:ocr.MOST_PAGES]]
        save_reading(first, ocr.read_sheets(sheets), pages=len(pages))
    db.update(r["id"], status="part")


def worker():
    while True:
        r = db.one("SELECT * FROM receipts WHERE status='queued' ORDER BY id LIMIT 1")
        if not r:
            wake.wait(5)
            wake.clear()
            continue
        try:
            process(r)
        except Exception as e:
            log.exception("receipt %s failed", r["id"])
            db.update(r["id"], status="error", flags=["read_failed"])
            db.log(r["project_id"], r["id"], "OCR", "read_failed", "", "", str(e)[:300])


def distinct_transfers(r, o):
    """Two complete payment references that clearly differ are two payments, however similar the pictures are."""
    a, b = transfer.ref_key(r["receipt_no"]), transfer.ref_key(o["receipt_no"])
    if r["kind"] != "transfer" or o["kind"] != "transfer" or len(a) < 8 or len(b) < 8:
        return False
    return len(a) != len(b) or sum(x != y for x, y in zip(a, b)) > 2   # 1-2 characters apart may be a misreading


def find_duplicates(rid):
    """Compares with every project, so the same receipt cannot quietly be claimed twice."""
    r = receipt(rid)
    norm = lambda s: "".join(ch for ch in (s or "").upper() if ch.isalnum())
    current = {}
    for o in db.q("SELECT * FROM receipts WHERE id<>? AND status NOT IN ('queued','processing','blank','error','part')", rid):
        why = []
        if r["sha256"] == o["sha256"]:
            why.append("same_file")
        elif distinct_transfers(r, o):       # slips from one bank all look alike; the payment reference tells them apart
            continue
        if r["phash"] and o["phash"] and sum(a != b for a, b in zip(r["phash"], o["phash"])) <= 24:
            why.append("same_picture")
        if r["amount"] and r["amount"] == o["amount"]:
            if norm(r["receipt_no"]) and norm(r["receipt_no"]) == norm(o["receipt_no"]):
                why.append("same_number_amount")
            if r["date"] and r["date"] == o["date"] and norm(r["vendor"])[:8] and norm(r["vendor"])[:8] == norm(o["vendor"])[:8]:
                why.append("same_vendor_date_amount")
        elif not (r["amount"] and o["amount"]) and len(norm(r["receipt_no"])) >= 3 and norm(r["receipt_no"]) == norm(o["receipt_no"]) and r["date"] and r["date"] == o["date"]:
            why.append("same_number_date")           # one total is still blank, the rest already matches
        if why:
            current[tuple(sorted((rid, o["id"])))] = why
    for d in db.q("SELECT * FROM duplicates WHERE decision='open' AND (a=? OR b=?)", rid, rid):
        if (d["a"], d["b"]) not in current:
            db.run("DELETE FROM duplicates WHERE id=?", d["id"])   # a corrected field cleared the suspicion
    for (a, b), why in current.items():
        db.run("INSERT INTO duplicates(a,b,reasons) VALUES(?,?,?) ON CONFLICT(a,b) DO UPDATE SET reasons=excluded.reasons", a, b, json.dumps(why))


# ---------------------------------------------------------------- review
@app.get("/api/receipts/<int:rid>")
def one_receipt(rid):
    return jsonify(view(receipt(rid)))


@app.get("/api/receipts/<int:rid>/image")
def image(rid):
    r = receipt(rid)
    if not r["image_path"]:
        abort(404)
    return send_file(db.DATA / r["image_path"], max_age=0)


@app.get("/api/receipts/<int:rid>/sheet")
def data_sheet(rid):
    """Everything read from one document, as PDF."""
    r = receipt(rid)
    if not r["image_path"] or r["status"] in ("queued", "processing", "blank", "part"):
        return bad("not_allowed", 409)
    path = sheet.generate(r, request.args.get("lang", "sw"))
    data = path.read_bytes()
    path.unlink()                                  # made anew each time, so it can never be out of date
    return send_file(io.BytesIO(data), mimetype="application/pdf", download_name=f"hati_{rid}.pdf")


@app.get("/api/receipts/<int:rid>/original")
def original(rid):
    r = receipt(rid)
    return send_file(db.DATA / r["original_path"], as_attachment=True, download_name=r["source_name"])


def clean(field, v):
    if field in ("amount", "subtotal", "vat"):
        if v in (None, ""):
            return None
        below = re.fullmatch(r"\s*(?:-\s*(.+)|\((.+)\))\s*", str(v))          # a refund is printed -3.13 or (3.13)
        c = ocr.cents((below[1] or below[2]) if below else v)
        if c is None:
            raise ValueError(field)
        return -c if below else c
    v = str(v or "").strip()[:300]
    if field == "date" and v:
        v = datetime.strptime(v, "%d/%m/%Y" if "/" in v else "%Y-%m-%d").strftime("%Y-%m-%d")
    if field == "currency":
        v = v.upper()[:3]                              # left blank it stays blank, and the receipt cannot be approved: shillings are never assumed
    if field == "kind" and v not in ("receipt", "transfer"):
        raise ValueError(field)
    if field == "txn_time" and v:
        v = datetime.strptime(v, "%H:%M").strftime("%H:%M")
    return v


def save_fields(r, data, who):
    changed = False
    for k in EDITABLE:
        if k in data:
            try:
                new = clean(k, data[k])
            except ValueError:
                abort(400, description=f"invalid_{k}")
            if new != r[k]:
                db.update(r["id"], **{k: new})
                db.log(r["project_id"], r["id"], who, "edited", k, report.money(r[k]) if k in ("amount", "subtotal", "vat") and r[k] is not None else r[k],
                       report.money(new) if k in ("amount", "subtotal", "vat") and new is not None else new)
                changed = True
    if changed:
        find_duplicates(r["id"])


@app.put("/api/receipts/<int:rid>")
def edit(rid):
    r = receipt(rid)
    if r["status"] == "approved":
        return bad("reopen_first", 409)
    if not user():
        return bad("user_required")
    save_fields(r, body().get("fields") or {}, user())
    return jsonify(view(receipt(rid)))


@app.post("/api/receipts/<int:rid>/<action>")
def act(rid, action):
    r, who = receipt(rid), user()
    if not who:
        return bad("user_required")
    if action == "approve":
        if r["status"] != "review":
            return bad("not_in_review", 409)
        save_fields(r, body().get("fields") or {}, who)
        r = view(receipt(rid))
        if r["currency"] not in ("", "TZS"):
            return bad("not_tzs", 409)
        if r["hard"]:
            return bad(r["hard"][0], 409, problems=r["hard"])
        if r["open_duplicates"]:
            return bad("open_duplicate", 409)
        if r["soft"] and not body().get("confirmed"):
            return bad("confirm_needed", 409, problems=r["soft"])
        if not r["currency"]:                                          # "currency_not_printed" was confirmed by this person just now
            db.update(rid, currency="TZS")
            db.log(r["project_id"], rid, who, "edited", "currency", "", "TZS")
        db.update(rid, status="approved", approved_by=who, approved_at=db.now())
        db.log(r["project_id"], rid, who, "approved", "", "", f"TZS {report.money(r['amount'])}" + (f" (confirmed: {', '.join(r['soft'])})" if r["soft"] else ""))
    elif action == "reject" and r["status"] in ("review", "error", "blank"):
        db.update(rid, status="rejected")
        db.log(r["project_id"], rid, who, "rejected")
    elif action == "reopen" and r["status"] in ("approved", "rejected", "duplicate", "blank", "error") and r["image_path"]:
        db.update(rid, status="review", approved_by="", approved_at="")
        db.log(r["project_id"], rid, who, "reopened", "", r["status"], "review")
        if r["status"] == "duplicate":
            db.run("UPDATE duplicates SET decision='open' WHERE decision='duplicate' AND (a=? OR b=?)", rid, rid)
    else:
        return bad("not_allowed", 409)
    return jsonify(view(receipt(rid)))


@app.post("/api/duplicates/<int:did>")
def decide(did):
    d, who = db.one("SELECT * FROM duplicates WHERE id=?", did) or abort(404), user()
    if not who:
        return bad("user_required")
    choice = body().get("decision")
    if choice == "different":
        decision = "different"
    elif choice in ("remove_a", "remove_b"):
        decision, rid = "duplicate", d["a" if choice == "remove_a" else "b"]
        r = receipt(rid)
        if r["status"] not in ("review", "approved"):
            return bad("not_allowed", 409)
        db.update(rid, status="duplicate", approved_by="", approved_at="")
        db.log(r["project_id"], rid, who, "marked_duplicate", "", r["status"], f"= #{d['b' if rid == d['a'] else 'a']}")
        # other open suspicions about the removed copy no longer matter
        db.run("DELETE FROM duplicates WHERE decision='open' AND id<>? AND (a=? OR b=?)", did, rid, rid)
    else:
        return bad("not_allowed")
    db.run("UPDATE duplicates SET decision=?,decided_by=?,decided_at=? WHERE id=?", decision, who, db.now(), did)
    if decision == "different":
        for side in "ab":
            db.log(receipt(d[side])["project_id"], d[side], who, "not_duplicate", "", "", f"#{d['a']} / #{d['b']}")
    return jsonify(ok=True)


# ---------------------------------------------------------------- reports + backup
@app.post("/api/projects/<int:pid>/report")
def make_report(pid):
    project(pid)
    if not user():
        return bad("user_required")
    try:
        ids = report.generate(pid, "sw" if body().get("lang") == "sw" else "en", user())
    except ValueError as e:
        return bad(str(e), 409)
    return jsonify(ids=ids)


@app.get("/api/reports/<int:i>")
def get_report(i):
    r = db.one("SELECT * FROM reports WHERE id=?", i) or abort(404)
    p = db.DATA / r["path"]
    if not p.exists():
        abort(404)
    return send_file(p, as_attachment=r["fmt"] == "docx" or "download" in request.args, download_name=p.name)


@app.get("/api/backup")
def full_backup():
    copy = db.backup()
    target = db.BACKUPS / "ReceiptFlow_full_backup.zip"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(copy, "receiptflow.db")
        for folder in (db.FILES, db.REPORTS):
            for p in folder.rglob("*"):
                if p.is_file():
                    z.write(p, p.relative_to(db.DATA).as_posix())
    return send_file(target, as_attachment=True, download_name=f"ReceiptFlow_backup_{datetime.now():%Y%m%d_%H%M}.zip")


def start():
    db.init()
    threading.Thread(target=worker, daemon=True).start()
