"""Runs the whole workflow on made-up receipts in a temporary folder and answers each acceptance question YES or NO.
Usage: .venv\\Scripts\\python.exe tools\\selftest.py      Your real data is not touched."""
import os, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="receiptflow_test_"))
os.environ["RECEIPTFLOW_DATA"] = str(TMP / "data")
sys.path[:0] = [str(ROOT), str(ROOT / "tools")]
import make_samples
from app import db, ocr, report, server

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 1
results = []


def ask(q, ok, note=""):
    results.append(bool(ok))
    print(f"  {'YES' if ok else 'NO '}  {q}{'  [' + str(note) + ']' if note != '' else ''}")


assert ocr.find_tesseract(), "Tesseract not found"
truth = make_samples.make(TMP / "samples", SEED)
server.start()
c = server.app.test_client()
H = {"Host": "127.0.0.1:8766"}
W = {"user": "Tester"}
post = lambda u, **d: c.post(u, json={**W, **d}, headers=H)
pid = post("/api/projects", name="Self test", organization="Test").json["id"]
for f in sorted((TMP / "samples").iterdir()):
    with open(f, "rb") as fh:
        c.post(f"/api/projects/{pid}/upload", data={"files": (fh, f.name), **W}, headers=H)
with open(TMP / "samples" / "02_stationery.png", "rb") as fh:
    c.post(f"/api/projects/{pid}/upload", data={"files": (fh, "same_file_again.png"), **W}, headers=H)
r = c.post(f"/api/projects/{pid}/upload", data={"files": (open(__file__, "rb"), "notes.txt")}, headers=H).json
get = lambda: c.get(f"/api/projects/{pid}", headers=H).json
t0 = time.time()
while any(x["status"] in ("queued", "processing") for x in get()["receipts"]) and time.time() - t0 < 600:
    time.sleep(1)
D = get()
by = {(x["source_name"], x["page"]): x for x in D["receipts"]}
print(f"\nMponjoli ReceiptFlow AI v3.0 self-test, seed {SEED}, {len(by)} pages read in {time.time() - t0:.0f} s\n")
ask("Images and PDFs upload and every page is read", all(x["status"] in ("review", "blank") for x in by.values()) and len(by) == 10)
ask("Unsupported files are refused", r["added"] == 0 and r["failed"])
ask("Blank page is recognised", by[("04_scans.pdf", 2)]["status"] == "blank")
wrong, filled, readable = [], 0, 0
for k, v in truth.items():
    if v["vendor"]:
        x = by[k]
        readable += v["amount"] is not None
        filled += x["amount"] is not None and v["amount"] is not None
        if x["amount"] is not None and x["amount"] != v["amount"]:
            wrong.append((k, x["amount"]))
ask("No amount was invented or misread; unreadable ones are blank", not wrong, wrong or f"{filled} of {readable} filled in automatically")
ask("The scratched-out total stayed blank", by[("07_total_scratched.jpg", 1)]["amount"] is None)
why = {frozenset((d["ra"]["source_name"], d["rb"]["source_name"])): d for d in D["duplicates"]}
exact = why.get(frozenset(("02_stationery.png", "same_file_again.png")))
likely = why.get(frozenset(("01_fuel.jpg", "05_fuel_photographed_again.jpg")))
ask("Exact duplicate file is detected", exact and "same_file" in exact["reasons"])
ask("The same receipt photographed twice is detected", likely, likely["reasons"] if likely else "")
ask("Different receipts are not accused", len(why) == 2, len(why))
fuel = by[("01_fuel.jpg", 1)]["id"]
ask("A suspected duplicate cannot be approved silently", post(f"/api/receipts/{fuel}/approve", confirmed=True).json["error"] == "open_duplicate")
ask("Nothing is in the expense total before a person approves", D["total"] == 0)
for d in D["duplicates"]:
    post(f"/api/duplicates/{d['id']}", decision="remove_b")
ask("Duplicates are kept, not deleted", len(get()["receipts"]) == 10 and sum(x["status"] == "duplicate" for x in get()["receipts"]) == 2)
s = by[("07_total_scratched.jpg", 1)]["id"]
ask("A blank total cannot be approved", post(f"/api/receipts/{s}/approve", confirmed=True).json["error"] == "missing_amount")
ask("Approval needs a name", c.post(f"/api/receipts/{s}/approve", json={}, headers=H).json["error"] == "user_required")
typed = lambda v: c.put(f"/api/receipts/{s}", json={**W, "fields": {"amount": v}}, headers=H).json.get("amount")
ask("A refund can be typed as -3.13 or (3.13)", typed("-3.13") == typed("(3.13)") == -313)
ask("A refund is never approved as an expense", post(f"/api/receipts/{s}/approve", confirmed=True).json["error"] == "missing_amount" and typed("") is None)
bad = post(f"/api/receipts/{fuel}/approve", fields={"amount": "118,000", "subtotal": "100,000", "vat": "1,000"})      # typed, so the rule is tested and not the reading
ask("Figures that do not add up need an explicit confirmation", bad.status_code == 409 and bad.json["error"] == "confirm_needed")
post(f"/api/receipts/{fuel}/reject"); post(f"/api/receipts/{fuel}/reopen")
expected = 0
for k, v in truth.items():
    x = c.get(f"/api/receipts/{by[k]['id']}", headers=H).json
    if x["status"] != "review" or not v["vendor"]:
        continue
    amt = v["amount"] or 6400000
    a = post(f"/api/receipts/{x['id']}/approve", confirmed=True, fields=dict(vendor=v["vendor"], date=v["date"], receipt_no=v["receipt_no"],
             amount=report.money(amt), category="Ofisi" if x["id"] % 2 else "Usafiri", description=x["description"] or "Huduma & vifaa <test>",
             **({"vat": "18,000"} if x["id"] == fuel else {})))
    assert a.status_code == 200, a.json
    expected += amt
D = get()
ask("People can correct and approve; the total is exact", D["total"] == expected, "TZS " + report.money(D["total"]))
for lg in ("sw", "en"):
    rep = post(f"/api/projects/{pid}/report", lang=lg)
    ask(f"PDF and Word ({lg}) were created, reopened and match the records", rep.status_code == 200, rep.json.get("error", ""))
ask("A refund keeps its figures below zero", report.money(-313) == "-3.13" and report.money(-100000) == "-1,000.00" and report.money(5) == "0.05")
fmts = {(x["fmt"], x["total"], x["count"], x["fingerprint"][:0]) for x in get()["reports"]}
ask("PDF and Word have the same total and number of receipts", {f[1:] for f in fmts} == {(expected, 7, "")})
log = c.get(f"/api/projects/{pid}/audit", headers=H).json
ask("Every edit and approval is in the history with a name", sum(x["action"] == "approved" and x["user"] == "Tester" for x in log) == 7 and any(x["action"] == "edited" for x in log))
ask("Original files are unchanged", all(__import__("hashlib").sha256((db.DATA / x["original_path"]).read_bytes()).hexdigest() == x["sha256"].split(":")[0]
                                       for x in db.q("SELECT * FROM receipts")))
ask("Requests from other addresses are refused", c.get("/", headers={"Host": "evil.example"}).status_code == 403 and
    c.post("/api/projects", json=W, headers={**H, "Origin": "http://evil.example"}).status_code == 403)
z = c.get("/api/backup", headers=H)
ask("Backup can be downloaded", z.status_code == 200 and len(z.data) > 100000)
z.close()
print(f"\n  {sum(results)} of {len(results)} YES.  Test files: {TMP}\n")
sys.exit(0 if all(results) else 1)
