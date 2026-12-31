"""Tests bank/mobile-money slips on made-up slips from an invented bank, in a temporary folder. Answers YES or NO.
Usage: .venv\\Scripts\\python.exe tools\\selftest_transfer.py [seed]      Your real data is not touched."""
import os, random, sys, tempfile, time
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TMP = Path(tempfile.mkdtemp(prefix="receiptflow_test_"))
os.environ["RECEIPTFLOW_DATA"] = str(TMP / "data")
sys.path.insert(0, str(ROOT))
import cv2
from PIL import Image, ImageDraw, ImageFont
from app import db, ocr, report, server, transfer

SEED = int(sys.argv[1]) if len(sys.argv) > 1 else 1
rnd = random.Random(SEED)
results = []


def ask(q, ok, note=""):
    results.append(bool(ok))
    print(f"  {'YES' if ok else 'NO '}  {q}{'  [' + str(note) + ']' if note != '' else ''}")


def font(size, bold=True):
    for n in (("arialbd.ttf", "arial.ttf")[not bold], ("DejaVuSans-Bold.ttf", "DejaVuSans.ttf")[not bold]):
        for p in ("C:/Windows/Fonts/" + n, "/usr/share/fonts/truetype/dejavu/" + n):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                pass
    raise SystemExit("No font found")


def slip(v, qr=None, w=612):
    """Same arrangement as a phone banking slip: grey label left, bold value right, values may use two lines."""
    im = Image.new("RGB", (w, 1180), "white")
    d = ImageDraw.Draw(im)
    big, lab, val = font(38), font(17, False), font(17)
    for t, y, f in (("MFANO BANK", 60, font(30)), ("RISITI", 170, val), (f"TZS {v['amount']:,}.00", 300, big)):
        d.text(((w - d.textlength(t, f)) / 2, y), t, "black", f)
    clock = datetime.strptime(v["txn_time"], "%H:%M").strftime("%I:%M %p").replace("AM", "Am").replace("PM", "Pm")
    y = 420
    for label, value in (("Aina ya muamala", v["txn_type"]), ("Kutoka", v["payer"]), ("Kwenda", f"{v['vendor']}|{v['account']}"), ("Maelezo", v["description"]),
                         ("Namba ya kumbukumbu|ya malipo", v["receipt_no"]), ("Tarehe ya muamala", datetime.strptime(v["date"], "%Y-%m-%d").strftime("%d/%m/%Y, ") + clock),
                         ("Hali ya muamala", v["txn_status"])):
        L, V = label.split("|"), value.split("|")
        n = max(len(L), len(V))
        for lines, x, f, c in ((L, 80, lab, "#8a8a8a"), (V, 306, val, "#111111")):
            for i, t in enumerate(lines):
                d.text((x, y + (n - len(lines)) * 11 + i * 23), t, c, f)
        y += n * 23 + 34
    code = cv2.QRCodeEncoder.create().encode((qr or v["receipt_no"]).upper())
    code = cv2.resize(code, None, fx=4, fy=4, interpolation=cv2.INTER_NEAREST)
    im.paste(Image.fromarray(code).convert("RGB"), ((w - code.shape[1]) // 2, 1010))
    return im


def make(i, **over):
    t = datetime(2026, 3, 2, 7, 5) + timedelta(days=i * 2, minutes=rnd.randrange(700))
    ms = int(t.replace(tzinfo=transfer.EAT).timestamp() * 1000) + rnd.randrange(59000)
    v = dict(amount=rnd.randrange(3, 900) * 5000, txn_type=rnd.choice(["Uhamisho Wa Simu|(mfano)", "Hamisha Kwenda Mfano"]), payer="Zawadi Juma Mfano",
             vendor=rnd.choice(["Baraka Mfano", "Neema Peter Mfano"]), account="07" + "".join(rnd.choices("0123456789", k=8)),
             description=rnd.choice(["Ununuzi Wa Saruji", "Usafiri Wa Mchanga|Na Kokoto", "Malipo Ya Fundi"]), receipt_no=f"{ms:011x}" + "".join(rnd.choices("0123456789abcdef", k=5)),
             date=t.strftime("%Y-%m-%d"), txn_time=t.strftime("%H:%M"), txn_status=rnd.choice(["Imewasilishwa|Kuchakatwa", "Imekamilika Kwa|Mafanikio"]))
    return {**v, **over}


assert ocr.find_tesseract(), "Tesseract not found"
folder = TMP / "slips"
folder.mkdir()
truth = {f"slip_{i}.jpg": make(i) for i in range(5)}
truth["failed.jpg"] = make(6, txn_status="Imeshindikana")
for n, v in truth.items():
    slip(v).save(folder / n, quality=88)
a = make(7)
truth["wrong_code.jpg"] = {**a}
slip(a, qr=make(20)["receipt_no"]).save(folder / "wrong_code.jpg", quality=88)
again = slip(truth["slip_0.jpg"])                                            # the same slip sent a second time, smaller
again.resize((453, 873), Image.LANCZOS).save(folder / "zz_slip_0_again.jpg", quality=70)
server.start()
c = server.app.test_client()
H = {"Host": "127.0.0.1:8766"}
W = {"user": "Tester"}
post = lambda u, **d: c.post(u, json={**W, **d}, headers=H)
pid = post("/api/projects", name="Slip test").json["id"]
for f in sorted(folder.iterdir()):
    with open(f, "rb") as fh:
        c.post(f"/api/projects/{pid}/upload", data={"files": (fh, f.name), **W}, headers=H)
get = lambda: c.get(f"/api/projects/{pid}", headers=H).json
t0 = time.time()
while any(x["status"] in ("queued", "processing") for x in get()["receipts"]) and time.time() - t0 < 300:
    time.sleep(0.5)
D = get()
by = {x["source_name"]: x for x in D["receipts"]}
print(f"\nMponjoli ReceiptFlow AI v3.0 transfer-slip test, seed {SEED}, {len(by)} slips read in {time.time() - t0:.0f} s\n")
ask("Slips are recognised as transfers", all(x["kind"] == "transfer" and x["status"] == "review" for x in by.values()))
wrong, blank, total = [], [], 0
for n, v in truth.items():
    for k in ("amount", "vendor", "account", "description", "receipt_no", "date", "txn_time", "payer", "txn_type", "txn_status"):
        if n == "wrong_code.jpg" and k == "receipt_no":
            continue
        want = v[k] * 100 if k == "amount" else str(v[k]).replace("|", " ")
        total += 1
        if by[n][k] in (None, ""):
            blank.append((n, k))
        elif by[n][k] != want:
            wrong.append((n, k, by[n][k], want))
ask("Nothing was misread or invented", not wrong, wrong or f"{total - len(blank)} of {total} fields filled")
ask("At least 95% of the fields fill in by themselves", len(blank) <= 0.05 * total, blank)
ask("A QR code that belongs to another payment is reported", "qr_mismatch" in by["wrong_code.jpg"]["soft"] and not by["wrong_code.jpg"]["receipt_no"])
pairs = {frozenset((d["ra"]["source_name"], d["rb"]["source_name"])) for d in D["duplicates"]}
ask("The same slip sent twice is detected", frozenset(("slip_0.jpg", "zz_slip_0_again.jpg")) in pairs)
others = [p for p in pairs if p != frozenset(("slip_0.jpg", "zz_slip_0_again.jpg")) and "wrong_code.jpg" not in p]
ask("Different payments that look alike are not accused", not others, others)
r = post(f"/api/receipts/{by['failed.jpg']['id']}/approve", confirmed=True)
ask("A failed transaction cannot be approved", r.status_code == 409 and "txn_failed" in r.json.get("problems", []))
for d in D["duplicates"]:
    post(f"/api/duplicates/{d['id']}", decision="remove_b" if "zz_slip_0_again.jpg" == d["rb"]["source_name"] else "different")
pend = [n for n in by if n.startswith("slip_") and transfer.state(by[n]["txn_status"]) == "pending"]
if pend:
    ask("A payment still being processed needs an explicit confirmation", post(f"/api/receipts/{by[pend[0]]['id']}/approve").json.get("error") == "confirm_needed")
expected = 0
for n in (f"slip_{i}.jpg" for i in range(5)):
    v = truth[n]
    r = post(f"/api/receipts/{by[n]['id']}/approve", confirmed=True, fields=dict(amount=f"{v['amount']:,}", description=v["description"].replace("|", " ")))
    assert r.status_code == 200, r.json
    expected += v["amount"] * 100
for lg in ("sw", "en"):
    r = post(f"/api/projects/{pid}/report", lang=lg)
    ask(f"PDF and Word ({lg}) match the records", r.status_code == 200, r.json.get("error", ""))
d = report.dataset(pid, "sw")
ask("The total and every summary agree", d["total_cents"] == expected and all(sum(ocr.cents(x[2]) for x in g[2]) == expected for g in d["groups"]))
ask("The report warns about payments that are not confirmed", bool(d["notes"]) == bool(pend))
print(f"\n  {sum(results)} of {len(results)} YES.  Test files: {TMP}\n")
sys.exit(0 if all(results) else 1)
