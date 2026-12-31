"""Scores the results of the old engine (v2.1), kept in RISITI/BEFORE_AND_AFTER/before_v2.1, with the same rules as the new one."""
import json, sys
from collections import defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab

NUM = ("amount", "subtotal", "vat", "volume", "unit_price")
out = {}
for cat in map(int, (sys.argv[1] if len(sys.argv) > 1 else "1,2,3").split(",")):
    d = lab.R / "BEFORE_AND_AFTER" / "before_v2.1" / f"CATEGORY_0{cat}"
    for split in ("dev", "val", "test", "all"):
        st, n, files = defaultdict(lambda: [0, 0, 0]), 0, 0
        for t in lab.truths(cat, split):
            p = d / f"{t['specimen_id']}.json"
            n += 1
            if not p.exists():
                continue
            files += 1
            r = json.loads(p.read_text(encoding="utf-8"))
            F = r.get("fields", r)
            for f, w in t["fields"].items():
                if w in (None, "", []) or f in t.get("unclear", ()):
                    continue
                ok = lab.same(f, F.get(f), w)
                st[f][0 if ok else 1 if ok is None else 2] += 1
        pct = lambda ks: round(100 * sum(st[k][0] for k in ks) / max(1, sum(sum(st[k]) for k in ks)), 1)
        o = dict(n=n, files=files, critical=pct(lab.CRITICAL), numeric=pct(NUM), wrong_critical=sum(st[k][2] for k in lab.CRITICAL), fields={f: dict(right=v[0], missing=v[1], wrong=v[2]) for f, v in st.items()})
        out[f"{cat}/{split}"] = o
        print(cat, split, f"n={n} files={files} critical {o['critical']}% numeric {o['numeric']}% wrong {o['wrong_critical']}", {f: f"{100 * v[0] / sum(v):.0f}%" for f, v in st.items() if sum(v)})
(lab.R / "TEST_REPORTS" / "baseline_v2.1_scores.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
