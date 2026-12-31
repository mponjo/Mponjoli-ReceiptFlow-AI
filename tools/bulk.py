"""Puts a large number of documents through the real program and keeps a PDF of each one.

    python tools/bulk.py --out RUN_FOLDER FOLDER [FOLDER ...]        start a run, or go on with one that was interrupted
    python tools/bulk.py --out RUN_FOLDER --look                     show how far it is

Every folder becomes one project. The program runs with data of its own inside RUN_FOLDER, so the user's receipts are never
touched. What is finished stays finished: started again, it uploads only what is missing and saves only the PDFs that are not
there yet. Nothing is overwritten. run.json tells the version, the documents, the times and what failed.
"""
import argparse, csv, hashlib, json, os, socket, subprocess, sys, time, urllib.error, urllib.request, uuid
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KINDS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff", ".pdf"}
END = {"review", "approved", "rejected", "blank", "part", "error"}
SERVER = "import os, sys; sys.path.insert(0, sys.argv[1]); open(sys.argv[3], 'w').write(str(os.getpid()))\nfrom app import ocr, server\nfrom waitress import serve\nassert ocr.find_tesseract()\nserver.start()\nserve(server.app, host='127.0.0.1', port=int(sys.argv[2]), threads=6)"


def version():
    h = hashlib.sha256()
    for f in sorted((ROOT / "app").glob("*.py")) + [ROOT / "app" / "kinds.json"]:
        h.update(f.read_bytes().replace(b"\r\n", b"\n"))
    git = subprocess.run(["git", "describe", "--always", "--dirty"], cwd=ROOT, capture_output=True, text=True).stdout.strip()
    return dict(git=git, app=h.hexdigest()[:16])


class Program:
    """The real server with its own data folder."""
    def __init__(self, data):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        self.port = s.getsockname()[1]
        s.close()
        data.mkdir(parents=True, exist_ok=True)
        self.log = open(data / "server.log", "a", encoding="utf-8")
        self.pid = data / "server.pid"                                                 # the program itself; a venv starts it through a small helper
        flags = 0x4000 if os.name == "nt" else 0                                      # below normal: the computer stays usable
        self.p = subprocess.Popen([sys.executable, "-c", SERVER, str(ROOT), str(self.port), str(self.pid)], env=os.environ | {"RECEIPTFLOW_DATA": str(data)}, stdout=self.log, stderr=self.log, creationflags=flags)
        for _ in range(240):
            try:
                if self.get("/api/health")["app"] == "receiptflow":
                    return
            except OSError:
                time.sleep(0.5)
            if self.p.poll() is not None:
                break
        raise SystemExit("the program did not start; see " + self.log.name)

    def ask(self, path, data=None, head=None):
        r = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=head or {})
        with urllib.request.urlopen(r, timeout=180) as a:
            return a.read()

    def get(self, path):
        return json.loads(self.ask(path))

    def post(self, path, d):
        return json.loads(self.ask(path, json.dumps(d).encode(), {"Content-Type": "application/json"}))

    def upload(self, pid, files):
        b, body = uuid.uuid4().hex, b""
        for f in files:
            body += f'--{b}\r\nContent-Disposition: form-data; name="files"; filename="{f.name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode() + f.read_bytes() + b"\r\n"
        return json.loads(self.ask(f"/api/projects/{pid}/upload", body + f"--{b}--\r\n".encode(), {"Content-Type": f"multipart/form-data; boundary={b}"}))

    def load(self):
        """(seconds of processor, MB of memory) of the program."""
        if os.name != "nt":
            return None, None
        t = subprocess.run(["powershell", "-NoProfile", "-Command", f"$p=Get-Process -Id {self.pid.read_text()}; '{{0:F0}} {{1:F0}}' -f $p.CPU,($p.WorkingSet64/1MB)"], capture_output=True, text=True).stdout.replace(",", ".").split()
        return (float(t[0]), float(t[1])) if len(t) == 2 else (None, None)

    def stop(self):
        self.p.terminate()
        self.p.wait(20)
        self.log.close()


def pdf_problem(path, r):
    """None when the PDF opens, has pages, names its document and shows what the program holds."""
    import pypdfium2 as pdfium
    try:
        d = pdfium.PdfDocument(str(path))
        text = " ".join(d[i].get_textpage().get_text_range() for i in range(len(d)))
        n = len(d)
        d.close()
    except Exception as e:
        return f"does not open: {e}"
    flat = "".join(text.split())
    want = {"file name": r["source_name"][:40], "amount": f"{r['amount'] / 100:,.2f}" if r["amount"] else None, "number": r["receipt_no"]}
    lost = [k for k, v in want.items() if v and "".join(v.split()) not in flat]
    return "no pages" if not n else "missing in the PDF: " + ", ".join(lost) if lost else None


def save(path, d):
    t = path.with_suffix(".tmp")
    t.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(t, path)                                                               # never half a file, even when the power fails


def run(out, folders, limit, stop_after):
    state_file, pdfs = out / "run.json", out / "pdf"
    pdfs.mkdir(parents=True, exist_ok=True)
    files = {f.name: sorted(x for x in f.iterdir() if x.suffix.lower() in KINDS)[:limit] for f in folders}
    sha = {str(x): hashlib.sha256(x.read_bytes()).hexdigest() for v in files.values() for x in v}
    dataset = hashlib.sha256("".join(sorted(sha.values())).encode()).hexdigest()[:16]
    S = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else dict(run_id=out.name, started=datetime.now().isoformat(timespec="seconds"), sessions=[], documents={})
    if S.get("dataset", dataset) != dataset:
        print("note: the documents differ from the ones this run began with")
    now = version()
    if S["sessions"] and S["sessions"][-1]["version"]["app"] != now["app"]:
        print("note: the program has changed since this run began; run.json lists both versions")
    S.update(dataset=dataset, expected=len(sha))
    S["sessions"].append(dict(began=datetime.now().isoformat(timespec="seconds"), version=now))
    save(state_file, S)
    P = Program(out / "data")
    t0, done, last, meter = time.time(), S["documents"], 0, out / "load.csv"
    try:
        have = {p["name"]: p["id"] for p in P.get("/api/projects")}
        pid = {n: have.get(n) or P.post("/api/projects", dict(name=n))["id"] for n in files}
        for n, v in files.items():
            known = {r["sha256"].split(":")[0] for r in P.get(f"/api/projects/{pid[n]}")["receipts"]}
            todo = [f for f in v if sha[str(f)] not in known]
            for i in range(0, len(todo), 10):
                for bad in P.upload(pid[n], todo[i:i + 10])["failed"]:
                    done[f"{n}/{bad['name']}"] = dict(status="refused", problem=bad["error"])
            print(f"{n}: {len(v)} documents, {len(todo)} uploaded now", flush=True)
        while True:
            left = 0
            for n in files:
                by_file = {}
                for r in P.get(f"/api/projects/{pid[n]}")["receipts"]:
                    by_file.setdefault(r["source_name"], []).append(r)
                for name, rs in by_file.items():
                    key = f"{n}/{name}"
                    if any(r["status"] not in END for r in rs):
                        left += 1
                        continue
                    if key in done:
                        continue
                    d = dict(status="done", kind=rs[0].get("doc_type"), receipts=[], finished=datetime.now().isoformat(timespec="seconds"))
                    for r in rs:
                        e = dict(id=r["id"], page=r["page"], status=r["status"], fields={k: r.get(k) for k in ("vendor", "receipt_no", "date", "amount", "currency", "payer", "account", "txn_type", "txn_status")}, confidence=r["confidence"], flags=r["flags"])
                        if r["status"] == "review":
                            f = pdfs / f"{Path(name).stem}{'' if r['page'] == 1 else '_p' + str(r['page'])}_{r['id']}.pdf"
                            t1 = time.time()
                            try:
                                if not f.exists():
                                    f.write_bytes(P.ask(f"/api/receipts/{r['id']}/sheet"))
                                e.update(pdf=f.name, pdf_problem=pdf_problem(f, r), pdf_seconds=round(time.time() - t1, 2))
                            except (OSError, urllib.error.HTTPError) as x:
                                e.update(pdf=None, pdf_problem=str(x))
                        d["receipts"].append(e)
                    if any(r["status"] == "error" for r in rs):
                        d["status"] = "failed"
                    done[key] = d
            cpu, mb = P.load()
            with open(meter, "a", newline="", encoding="utf-8") as h:
                csv.writer(h).writerow([datetime.now().isoformat(timespec="seconds"), len(done), cpu, mb])
            save(state_file, S)
            if len(done) // 25 > last:
                last = len(done) // 25
                print(f"{len(done)}/{len(sha)} finished, {time.time() - t0:.0f} s, {mb} MB", flush=True)
            if not left or (stop_after and time.time() - t0 > stop_after):
                break
            time.sleep(8)
        S["sessions"][-1].update(ended=datetime.now().isoformat(timespec="seconds"), complete=not left)
        save(state_file, S)
    finally:
        P.stop()
    look(out)


def look(out):
    S = json.loads((out / "run.json").read_text(encoding="utf-8"))
    D = S["documents"].values()
    R = [r for d in D for r in d.get("receipts", [])]
    made, wrong = [r for r in R if r.get("pdf")], [r for r in R if r.get("pdf_problem")]
    count = lambda s: sum(d["status"] == s for d in D)
    print(f"run {S['run_id']}: {len(D)} of {S['expected']} documents | done {count('done')} failed {count('failed')} refused {count('refused')} | PDFs {len(made)}, with a problem {len(wrong)} | sessions {len(S['sessions'])}")
    for r in wrong[:10]:
        print("  ", r["id"], r.get("pdf"), r["pdf_problem"])


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("folders", nargs="*", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--limit", type=int, default=None, help="only the first N documents of each folder")
    ap.add_argument("--stop-after", type=int, default=0, help="stop after so many seconds; the run can be continued")
    ap.add_argument("--look", action="store_true")
    a = ap.parse_args()
    look(a.out) if a.look else run(a.out, a.folders, a.limit, a.stop_after)
