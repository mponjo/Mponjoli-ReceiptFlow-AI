"""Measures the reading engine field by field against testing/ground_truth.json and writes a report for every iteration.

    .venv\\Scripts\\python.exe tools\\evaluate.py --note "what was changed"               training + validation
    .venv\\Scripts\\python.exe tools\\evaluate.py --final --note "..."                     the unseen test set as well
    options: --engine FOLDER (another copy of the program)   --workers N   --only rotate_small,photo   --dry (no report)

Failures of the test set are counted but not listed, so that nobody tunes the engine on them.
"""
import argparse, json, os, re, sys, time
from collections import Counter, defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOME = ROOT / "testing"
REPORTS = HOME / "reports"
FIELDS = ("receipt_no", "description", "vendor", "date", "amount", "currency", "txn_time", "payer", "account", "txn_type", "txn_status", "subtotal", "vat")
NAMES = dict(receipt_no="Namba ya risiti / kumbukumbu", description="Maelezo / lengo la muamala", vendor="Muuzaji / mpokeaji", date="Tarehe", amount="Kiasi",
             currency="Sarafu", txn_time="Saa", payer="Aliyetuma", account="Namba ya mpokeaji", txn_type="Aina ya muamala", txn_status="Hali ya muamala", subtotal="Kabla ya VAT", vat="VAT")
WHY = dict(not_recognised="hati haikutambuliwa kuwa risiti ya uhamisho", not_seen="OCR haikuyaona maandishi", not_extracted="OCR iliyaona lakini hayakuwekwa kwenye field",
           disputed="usomaji ulitofautiana, jibu sahihi limo kwenye mapendekezo", misread="herufi zimesomwa vibaya", wrong_field="taarifa ya field nyingine imewekwa hapa", invented="maandishi yasiyohusiana")


def norm(v):
    return re.sub(r"\s+", " ", str(v)).strip().casefold() if isinstance(v, str) else v


def start(engine, tess):
    sys.path.insert(0, engine)
    os.environ["OMP_THREAD_LIMIT"] = "1"
    os.environ.setdefault("TESSERACT_CMD", tess)
    from app import ocr
    ocr.find_tesseract()


def read(path):
    """Exactly what the server does with an uploaded page."""
    from app import ocr, server
    t = time.time()
    try:
        img = server.page_image(Path(path), 1)
        if ocr.is_blank(img):
            return dict(fields={}, suggestions={}, text="", flags=["blank"], seconds=time.time() - t)
        r = ocr.read_sheets([ocr.look(img)]) if hasattr(ocr, "look") else ocr.read(ocr.upright(img))          # copies of v2.1 have no look()
        return dict(fields=r["fields"], suggestions=r["suggestions"], text=r["text"], flags=r["flags"], seconds=time.time() - t)
    except Exception as e:
        return dict(fields={}, suggestions={}, text="", flags=[f"error: {e}"], seconds=time.time() - t)


def reason(k, want, got, truth, out):
    if got in (None, ""):
        if truth["kind"] == "transfer" and out["fields"].get("kind") != "transfer":
            return "not_recognised"
        if any(norm(s) == norm(want) for s in out["suggestions"].get(k) or []):
            return "disputed"
        seen = f"{want / 100:,.2f}" if k in ("amount", "subtotal", "vat") else str(want)
        flat = lambda s: re.sub(r"\W", "", s).casefold()
        return "not_extracted" if flat(seen) in flat(out["text"]) else "not_seen"
    if any(norm(got) == norm(v) for f, v in truth.items() if f != k and v not in (None, "")):
        return "wrong_field"
    return "misread" if SequenceMatcher(None, str(norm(got)), str(norm(want))).ratio() >= 0.5 else "invented"


def main():
    a = argparse.ArgumentParser()
    a.add_argument("--engine", default=str(ROOT))
    a.add_argument("--note", default="")
    a.add_argument("--final", action="store_true")
    a.add_argument("--only", default="")
    a.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 4) // 6))          # each reader uses several processor cores and about 0.5 GB
    a.add_argument("--dry", action="store_true")
    a = a.parse_args()
    truth = json.loads((HOME / "ground_truth.json").read_text(encoding="utf-8"))["receipts"]
    docs = json.loads((HOME / "documents" / "index.json").read_text(encoding="utf-8"))
    docs = [d for d in docs if (a.final or d["split"] != "test") and (not a.only or d["variant"] in a.only.split(","))]
    t0 = time.time()
    with ProcessPoolExecutor(a.workers, initializer=start, initargs=(a.engine, str(ROOT / "tesseract" / "tesseract.exe"))) as ex:
        outs = list(ex.map(read, [str(HOME / "documents" / d["file"]) for d in docs]))
    wall = time.time() - t0
    stat = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))        # split -> field -> right, missing, wrong
    kinds = defaultdict(lambda: [0, 0, 0])                             # variant -> right, missing, wrong (never the test set)
    like, whys, fails, whole = defaultdict(list), defaultdict(Counter), [], defaultdict(lambda: [0, 0])
    for d, o in zip(docs, outs):
        t = truth[d["source"]]["fields"]
        clean = True
        for k in FIELDS:
            want, got = t.get(k), o["fields"].get(k)
            if want in (None, ""):
                if got in (None, ""):
                    continue                                          # nothing to read and nothing read
                i = 2                                                 # a value where the receipt has none
            else:
                i = 0 if norm(got) == norm(want) else 1 if got in (None, "") else 2
            stat[d["split"]][k][i] += 1
            if k == "description":
                like[d["split"]].append(SequenceMatcher(None, norm(got or ""), norm(want or "")).ratio())
            if d["split"] != "test":
                kinds[d["variant"]][i] += 1
            if i:
                clean = False
                w = reason(k, want, got, t, o)
                whys[d["split"]][(k, w)] += 1
                if d["split"] != "test":
                    fails.append(dict(file=d["file"], field=k, want=want, got=got, why=w, suggestions=(o["suggestions"] or {}).get(k)))
        whole[d["split"]][0] += clean
        whole[d["split"]][1] += 1
    sec = sorted(o["seconds"] for o in outs)
    result = dict(when=datetime.now().strftime("%Y-%m-%d %H:%M"), note=a.note, engine=Path(a.engine).name, documents=len(docs), seconds_median=round(sec[len(sec) // 2], 2),
                  seconds_max=round(sec[-1], 2), wall=round(wall), splits={s: {k: v for k, v in f.items()} for s, f in stat.items()}, complete={s: v for s, v in whole.items()},
                  description_similarity={s: round(100 * sum(v) / len(v), 1) for s, v in like.items()},
                  reasons={s: {f"{k}:{w}": n for (k, w), n in c.most_common()} for s, c in whys.items()}, variants=kinds, failures=fails)
    for s in stat:
        print(f"\n{s}: {whole[s][1]} documents, {whole[s][0]} completely right")
        print(f"  {'field':13}{'exact':>8}{'missing':>9}{'wrong':>7}")
        for k in FIELDS:
            if sum(stat[s][k]):
                r, m, w = stat[s][k]
                n = r + m + w
                print(f"  {k:13}{100 * r / n:7.1f}%{100 * m / n:8.1f}%{100 * w / n:6.1f}%")
    print("\nby kind of picture:", {v: f"{100 * x[0] / sum(x):.0f}% ok, {x[2]} wrong" for v, x in kinds.items()})
    print("seconds per document: median", result["seconds_median"], "max", result["seconds_max"], "| wall", result["wall"], "s")
    if not a.dry:
        print("report:", write(result, a.final))


def write(r, final):
    REPORTS.mkdir(parents=True, exist_ok=True)
    n = 1 + max([int(p.stem.split("_")[1]) for p in REPORTS.glob("iteration_*.json")], default=-1)
    r["iteration"] = n
    (REPORTS / f"iteration_{n:02d}.json").write_text(json.dumps(r, ensure_ascii=False, indent=1), encoding="utf-8")
    title = dict(training="Mafunzo (training)", validation="Validation", test="Test ambayo haijatumika kurekebisha")
    L = [f"# Iteration {n}", "", f"{r['when']}. {r['note']}", "", f"Hati {r['documents']}. Muda kwa hati: {r['seconds_median']} s (kati), {r['seconds_max']} s (kubwa zaidi).", ""]
    for s, f in r["splits"].items():
        L += [f"## {title[s]}", "", f"Hati zilizo sahihi kabisa: {r['complete'][s][0]} kati ya {r['complete'][s][1]}. Ufanano wa maelezo: {r['description_similarity'][s]}%.", "",
              "| Field | Sahihi kabisa | Imekosekana | Uongo |", "|---|---:|---:|---:|"]
        for k in FIELDS:
            if k in f and sum(f[k]):
                t = sum(f[k])
                L.append(f"| {NAMES[k]} | {100 * f[k][0] / t:.1f}% | {100 * f[k][1] / t:.1f}% | {100 * f[k][2] / t:.1f}% |")
        if r["reasons"].get(s):
            L += ["", "Sababu za makosa:", ""] + [f"- {NAMES[x.split(':')[0]]}: {WHY[x.split(':')[1]]} ({c})" for x, c in list(r["reasons"][s].items())[:12]]
        L.append("")
    L += ["## Kwa aina ya picha (bila test)", "", "| Aina | Sahihi | Imekosekana | Uongo |", "|---|---:|---:|---:|"]
    L += [f"| {v} | {100 * x[0] / sum(x):.1f}% | {100 * x[1] / sum(x):.1f}% | {100 * x[2] / sum(x):.1f}% |" for v, x in r["variants"].items()]
    p = REPORTS / f"iteration_{n:02d}.md"
    p.write_text("\n".join(L) + "\n", encoding="utf-8")
    progress()
    return p


def progress():
    """One table over all iterations."""
    rs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(REPORTS.glob("iteration_*.json"))]
    truth = list(json.loads((HOME / "ground_truth.json").read_text(encoding="utf-8"))["receipts"].values())
    checked, seen = sum(t["human_verified"] for t in truth), sum(t["seen_in_development"] for t in truth)
    main_fields = ("receipt_no", "description", "vendor", "date", "amount")
    L = ["# Maendeleo ya OCR", "", "Kila asilimia ni usahihi kamili wa field (exact match). \"Uongo\" ni asilimia ya field zote zilizojazwa vibaya.", "",
         "## Mipaka ya vipimo hivi", "",
         f"- Risiti halisi ni {len(truth)}. Hati nyingine zote ni picha hizo hizo zilizozungushwa, kupunguzwa, kufifishwa, kupigwa kwa kamera au kuwekwa kwenye PDF.",
         f"- Majibu sahihi yaliyohakikiwa na mtu: {checked} kati ya {len(truth)}." + ("" if checked == len(truth) else " Mengine yamesomwa na AI kwenye picha. Ukishayalinganisha na picha: `tools\\corpus.py confirm \"Jina lako\"`."),
         f"- Risiti {seen} zilishaonekana wakati mfumo unatengenezwa. Kwa seti ya test, picha zilizobadilishwa pekee ndizo hazikuonekana.",
         "- Matokeo haya hayathibitishi usahihi kwa benki nyingine au risiti za duka. Ongeza risiti hizo kwenye mfumo, zihakiki, kisha endesha `tools\\corpus.py add-approved`.", ""]
    for s in ("training", "validation", "test"):
        rows = [r for r in rs if s in r["splits"]]
        if not rows:
            continue
        L += [f"## {s}", "", "| Iteration | " + " | ".join(NAMES[k] for k in main_fields) + " | Zilizokosekana | Uongo | Sekunde/hati | Mabadiliko |", "|---|" + "---:|" * 8 + "---|"]
        for r in rows:
            f = r["splits"][s]
            c = [sum(x[i] for x in f.values()) for i in range(3)]
            L.append(f"| {r['iteration']} | " + " | ".join(f"{100 * f[k][0] / sum(f[k]):.1f}%" for k in main_fields) +
                     f" | {100 * c[1] / sum(c):.1f}% | {100 * c[2] / sum(c):.1f}% | {r['seconds_median']} | {r['note']} |")
        L.append("")
    (REPORTS / "MAENDELEO.md").write_text("\n".join(L), encoding="utf-8")


if __name__ == "__main__":
    main()
