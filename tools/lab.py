"""Testing laboratory for the six document categories (RISITI/).

    python tools/lab.py read  [-c 3] [--part 0/3]        read the pictures once and remember the text (slow part)
    python tools/lab.py score [-c 3] [-s dev] [-v]       extract the fields and compare with the ground truth (fast part)
    python tools/lab.py gate a.json b.json --note "..."  compare results of score --json with the last approved ones; refuses if anything got worse

Splits: dev = looked at while improving; val = studied one by one since version 3.2, so it no longer counts as independent; test = held out.
The extraction code gets the picture only. It never sees the file name, the specimen number or the ground truth.
"""
import argparse, hashlib, json, pickle, re, sys, time
from collections import Counter, defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
R = ROOT / "RISITI"
CATS = {1: ("01_SHOPS_AND_SUPERMARKETS", "shop"), 2: ("02_RESTAURANTS_AND_HOTELS", "hospitality"), 3: ("03_FUEL_STATIONS", "fuel"),
        4: ("04_MOBILE_AND_BANK_PAYMENTS_SWAHILI", "transfer"), 5: ("05_HANDWRITTEN_RECEIPTS_SWAHILI", "handwritten"), 6: ("06_A4_INVOICES_AND_RECEIPTS", "invoice")}
PHASE2 = {1: "CATEGORY_01_SHOPS", 2: "CATEGORY_02_RESTAURANTS", 3: "CATEGORY_03_FUEL", 4: "CATEGORY_04_MOBILE_BANK_SWAHILI", 5: "CATEGORY_05_HANDWRITTEN_SWAHILI", 6: "CATEGORY_06_A4_INVOICES"}
CRITICAL = ("vendor", "date", "amount", "receipt_no")
CACHE = R / "DATASET_INVENTORY" / "_cache"


def truths(cat, split=None):
    if split and split.startswith("pool"):               # training receipts outside the 600 specimens; pool:0/3 = every third of them
        k, m = map(int, (split.split(":")[1] if ":" in split else "0/1").split("/"))
        P = json.loads((R / "DATASET_INVENTORY" / "_pool.json").read_text(encoding="utf-8"))
        yield from [t for t in P if t["category_no"] == cat][k::m]
        return
    if split and split.startswith("p2"):                 # phase 2: p2:dev, p2:val, p2:test; p2:dev@500 = up to the level of 500 documents
        want, _, level = split[3:].partition("@")
        for p in sorted((R / "PHASE_2_12000" / "GROUND_TRUTH" / f"CATEGORY_0{cat}").glob("*.json")):
            t = json.loads(p.read_text(encoding="utf-8"))
            if t["split"] in want.split(",") and t["level"] <= int(level or 10 ** 6):
                yield t
        return
    for p in sorted((R / "DATASET_GROUND_TRUTH" / f"CATEGORY_0{cat}").glob("*.json")):
        t = json.loads(p.read_text(encoding="utf-8"))
        if split in (None, "all") or t["split"] in split.split(","):
            yield t


def picture(t):
    if t["split"] == "pool":
        return R / "DATASET_INVENTORY" / t["file"]
    if t["specimen_id"].startswith("P2_"):
        return R / "PHASE_2_12000" / "SPECIMENS" / PHASE2[t["category_no"]] / t["file"]
    return R / "SPECIMEN" / CATS[t["category_no"]][0] / t["file"]


def ocr_version():
    """Raise this when app/layout.py reads pages differently. 4: very long pictures are read in parts and pages lying on their side at
    full size (all other pages give the same result as before and were taken over by tools/lab.py carry)."""
    return "reading_4"


def cached_rows(path, page=1):
    """The text pieces of one page, read once per version of app/layout.py."""
    from app import layout, server
    sha = hashlib.sha256(path.read_bytes()).hexdigest()[:20]
    f = CACHE / ocr_version() / (f"{sha}.pkl" if page == 1 else f"{sha}_p{page}.pkl")
    if f.exists():
        return pickle.loads(f.read_bytes())
    t0 = time.time()
    img = server.page_image(path, page)
    rows, turns, shape = layout.read_page(img)
    out = dict(rows=rows, turns=turns, shape=shape)
    out["seconds"] = time.time() - t0
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(pickle.dumps(out))
    return out


# ---------------------------------------------------------------- rules of comparison, fixed before the first measurement
alnum = lambda s: re.sub(r"[^A-Z0-9]", "", str(s or "").upper())
fold = lambda s: alnum(s).translate(str.maketrans("OILSB", "01158"))          # item names only: 10OZ and 100Z are the same print


def same_name(a, b):
    """A shop name is right when it is the same apart from spacing, case and marks, or one is the other plus a branch or legal ending."""
    x, y = alnum(a), alnum(b)
    if not x or not y:
        return False
    if x == y or SequenceMatcher(None, x, y).ratio() >= 0.85:
        return True
    s, l = sorted((x, y), key=len)
    return len(s) >= 4 and s in l


def same(field, got, want):
    if got in (None, ""):
        return None
    if field == "vendor":
        return any(same_name(got, w) for w in (want if isinstance(want, list) else [want]))
    if field == "receipt_no":
        g = alnum(got)
        return any(g == alnum(w) or (len(alnum(w)) >= 5 and g.endswith(alnum(w))) or (len(g) >= 5 and alnum(w).endswith(g)) for w in (want if isinstance(want, list) else [want]))
    if field in ("amount", "subtotal", "vat", "date"):      # a hotel bill may print several dates of the stay; each is listed
        return got in (want if isinstance(want, list) else [want])
    if field in ("volume", "unit_price"):
        return abs(float(got) - float(want)) < 0.0051
    return str(got).upper() == str(want).upper()


def match_items(got, want):
    """Pairs of the same line: equal amount and a similar name."""
    left, hit = list(want), 0
    for g in got:
        best = max(((SequenceMatcher(None, fold(g["description"]), fold(w["description"])).ratio(), i) for i, w in enumerate(left) if w["total"] == g["total"]), default=(0, -1))
        if best[0] >= 0.6 or (best[1] >= 0 and (fold(left[best[1]]["description"]) in fold(g["description"]) or fold(g["description"]) in fold(left[best[1]]["description"])) and len(alnum(g["description"])) >= 3):
            hit += 1
            left.pop(best[1])
    return hit, left


def pages_of(path):
    from app import ocr, server
    return range(1, min(server.page_count(path), ocr.MOST_PAGES) + 1) if path.suffix.lower() == ".pdf" else [1]


def run_engine(path):
    """The same steps as app/ocr.py read_pages, with the readings remembered on disk."""
    from app import mobile, ocr, server
    c = [cached_rows(path, n) for n in pages_of(path)]
    first = "\n".join(r.text for r in c[0]["rows"])
    if mobile.evidence(first) >= 2 or len(c[0]["rows"]) < 5:
        ocr.find_tesseract()
        if res := ocr.known_slip(ocr.Image.fromarray(ocr.layout.upright_picture(server.page_image(path, 1), c[0]["turns"])[:, :, ::-1])):
            return res, c[0]
    rows, shape = ocr.join_pages([(x["rows"], x["shape"]) for x in c])
    return ocr.confirm(ocr.understand(rows, shape), rows, Again(path, c)), c[0]


class Again:
    """Second readings, remembered on disk like the first ones."""
    def __init__(self, path, pages):
        self.path, self.pages, self.big, self.f = path, pages, {}, None

    def __call__(self, cell, page, name=False):
        from app import ocr, server
        if self.f is None:
            self.f = CACHE / (ocr_version() + "_again") / (hashlib.sha256(self.path.read_bytes()).hexdigest()[:20] + ".json")
            self.known = json.loads(self.f.read_text(encoding="utf-8")) if self.f.exists() else {}
        key = f"{page}:" + ",".join(str(int(x)) for x in cell["q"].ravel()) + (":name" if name else "")
        if key not in self.known:
            if page not in self.big:
                self.big[page] = ocr.layout.upright_picture(server.page_image(self.path, page), self.pages[page - 1]["turns"])
            self.known[key] = ocr.second_reading(self.big[page], cell["q"], self.big[page].shape[1] / self.pages[page - 1]["shape"][1], name)
            self.f.parent.mkdir(parents=True, exist_ok=True)
            self.f.write_text(json.dumps(self.known, ensure_ascii=False), encoding="utf-8")
        return self.known[key]


def score(cats, split, verbose=False):
    out = {}
    for cat in cats:
        stat, items, kind_ok, rows, n, fabricated, kinds = defaultdict(lambda: [0, 0, 0]), [0, 0, 0], 0, [], 0, [], 0
        for t in truths(cat, split):
            res, c = run_engine(picture(t))
            n += 1
            F, X = res["fields"], res.get("extra", {})
            got = dict(F, volume=(X.get("fuel") or {}).get("volume"), unit_price=(X.get("fuel") or {}).get("unit_price"), time=X.get("time"))
            ok_kind = res["category"] == CATS[cat][1]
            sure = "kind" not in t.get("unclear", ())                       # the public source does not always tell which kind it is
            kind_ok, kinds, ok_kind = kind_ok + (ok_kind and sure), kinds + sure, ok_kind or not sure
            bad = [] if ok_kind else [f"kind={res['category']}"]
            for f, want in t["fields"].items():
                if want in (None, "", []) or f in t.get("unclear", ()):
                    continue
                g = got.get(f)
                r = same(f, g, want)
                stat[f][0 if r else 1 if r is None else 2] += 1
                if not r:
                    bad.append(f"{f}: {g!r} (right: {want!r})")
            text = alnum(res["text"])
            if F.get("amount") is not None and t["fields"].get("amount") is not None and not same("amount", F["amount"], t["fields"]["amount"]):
                a = f"{abs(F['amount']) / 100:.2f}"
                if alnum(a) not in text and alnum(a).removesuffix("00") not in text:
                    fabricated.append(t["specimen_id"])
            if t.get("items") and "items" not in t.get("unclear", ()):
                h, left = match_items(res.get("items", []), t["items"])
                items[0] += h
                items[1] += len(t["items"])
                items[2] += len(res.get("items", []))
            rows.append(dict(id=t["specimen_id"], split=t["split"], bad=bad))
            if verbose and bad:
                print(f"{t['specimen_id']:16} {'; '.join(bad)[:330]}")
        if not n:
            continue
        crit = [sum(stat[f][k] for f in CRITICAL) for k in range(3)]
        num = [sum(stat[f][k] for f in ("amount", "subtotal", "vat", "volume", "unit_price")) for k in range(3)]
        pct = lambda a: round(100 * a[0] / max(1, sum(a)), 1)
        out[cat] = dict(n=n, classification=round(100 * kind_ok / max(1, kinds), 1), critical=pct(crit), critical_wrong=round(100 * crit[2] / max(1, sum(crit)), 1), numeric=pct(num), fields={f: dict(right=v[0], missing=v[1], wrong=v[2], pct=pct(v)) for f, v in stat.items()},
                        items=dict(recall=round(100 * items[0] / max(1, items[1]), 1), precision=round(100 * items[0] / max(1, items[2]), 1), expected=items[1]), fabricated=fabricated, documents=rows)
        o = out[cat]
        print(f"CAT {cat} [{split}] n={n} kind {o['classification']}% | critical {o['critical']}% (wrong {o['critical_wrong']}%) | numeric {o['numeric']}% | items R {o['items']['recall']}% P {o['items']['precision']}% of {items[1]} | fabricated {len(fabricated)}")
        print("    " + "  ".join(f"{f} {v['pct']}% ({v['missing']}m/{v['wrong']}w)" for f, v in o["fields"].items()))
    return out


def compare(old, new):
    """What got worse since the approved result: measured shares, and single documents that were right and are now wrong."""
    worse = []
    for key, n in new.items():
        o = old.get(key)
        if not o:
            continue
        for k in ("classification", "critical", "numeric"):
            if n[k] < o[k] - 0.05:
                worse.append(f"{key}: {k} {o[k]} -> {n[k]}")
        if len(n["fabricated"]) > len(o["fabricated"]):
            worse.append(f"{key}: fabricated {o['fabricated']} -> {n['fabricated']}")
        before = {d["id"]: set(x.split(":")[0].split("=")[0] for x in d["bad"]) for d in o["documents"]}
        lost = {d["id"]: sorted(set(x.split(":")[0].split("=")[0] for x in d["bad"]) - before.get(d["id"], set())) for d in n["documents"]}
        n["newly_wrong"] = {k: v for k, v in lost.items() if v}
    return worse


def gate(parts, note):
    """Joins the results of several `score --json` runs, compares them with the approved ones and approves them if nothing got worse."""
    new = {}
    for p in parts:
        new |= json.loads(Path(p).read_text(encoding="utf-8"))
    d = R / "REGRESSION_TESTS"
    d.mkdir(exist_ok=True)
    old = json.loads((d / "approved.json").read_text(encoding="utf-8")) if (d / "approved.json").exists() else {}
    worse = compare(old, new)
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    (d / f"run_{stamp}.json").write_text(json.dumps(dict(note=note, worse=worse, results=new), ensure_ascii=False, indent=1), encoding="utf-8")
    for k, n in sorted(new.items()):
        o = old.get(k, {})
        print(f"{k:12} n={n['n']:3} kind {o.get('classification', '-')} -> {n['classification']} | critical {o.get('critical', '-')} -> {n['critical']} | numeric {o.get('numeric', '-')} -> {n['numeric']} | fabricated {len(n['fabricated'])} | newly wrong {n.get('newly_wrong') or 'none'}")
    if worse:
        print("NOT APPROVED:", *worse, sep="\n  ")
        return 1
    (d / "approved.json").write_text(json.dumps(old | new, ensure_ascii=False, indent=1), encoding="utf-8")
    print("APPROVED", note)
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("what")
    ap.add_argument("-c", default="1,2,3,6")
    ap.add_argument("-s", default="dev")
    ap.add_argument("-v", action="store_true")
    ap.add_argument("--part", default="0/1")
    ap.add_argument("--back", action="store_true", help="read: begin at the end of the list")
    ap.add_argument("--note", default="")
    ap.add_argument("--json", default="", help="score: write the result to this file, for gate")
    ap.add_argument("files", nargs="*", help="gate: the files written by score --json")
    a = ap.parse_args()
    cats = [int(x) for x in a.c.split(",")]
    if a.what == "read":
        k, m = map(int, a.part.split("/"))
        if sys.platform == "win32":                   # long runs stay behind the programs a person is using
            import ctypes
            ctypes.windll.kernel32.SetPriorityClass(ctypes.c_void_p(-1), 0x4000)
        turn = sorted((i, c, t["specimen_id"]) for c in cats for i, t in enumerate(truths(c, a.s)))          # the categories take turns
        by = {t["specimen_id"]: t for c in cats for t in truths(c, a.s)}
        todo = [picture(by[s]) for _, _, s in (turn[::-1] if a.back else turn)][k::m]
        todo = [(p, n) for p in todo for n in pages_of(p)]
        t0, n = time.time(), 0
        for p in todo:
            try:
                cached_rows(*p)
                n += 1
            except Exception as e:
                print("could not be read:", p[0].name, p[1], type(e).__name__, e, flush=True)
        print(f"part {a.part}: {n} pictures in {time.time() - t0:.0f} s")
    elif a.what == "carry":                       # results of the version before that the last change of app/layout.py cannot alter
        import shutil
        from PIL import Image, ImageOps
        Image.MAX_IMAGE_PIXELS = None
        old, new, n, again = CACHE / "reading_3", CACHE / ocr_version(), 0, 0
        new.mkdir(parents=True, exist_ok=True)
        (CACHE / (ocr_version() + "_again")).mkdir(exist_ok=True)
        for t in [t for c in CATS for s in ("all", "pool", "p2:dev,val,test") for t in truths(c, s)]:
            p = picture(t)
            sha = hashlib.sha256(p.read_bytes()).hexdigest()[:20]
            w, h = (1, 1) if p.suffix.lower() == ".pdf" else ImageOps.exif_transpose(Image.open(p)).size
            for f in old.glob(sha + "*.pkl"):
                if max(w, h) > 2600 and max(w, h) > 2.6 * min(w, h) or pickle.loads(f.read_bytes())["turns"] in (1, 3):          # read at a larger size now
                    again += 1
                elif not (new / f.name).exists():
                    shutil.copyfile(f, new / f.name)
                    n += 1
                    if (g := CACHE / "reading_3_again" / (sha + ".json")).exists():
                        shutil.copyfile(g, CACHE / (ocr_version() + "_again") / g.name)
        print("to be read again", again)
        print("carried over", n)
    elif a.what == "score":
        out = score(cats, a.s, a.v)
        if a.json:
            Path(a.json).write_text(json.dumps({f"cat{c}_{a.s if a.s.startswith('p2') else a.s.split(':')[0]}": v for c, v in out.items()}, ensure_ascii=False), encoding="utf-8")
    elif a.what == "gate":
        sys.exit(gate(a.files, a.note))
