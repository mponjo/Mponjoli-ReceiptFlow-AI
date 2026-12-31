"""Scores the SYNTHETIC payment messages of category 4. The result is reported apart and never mixed with authentic specimens."""
import json, sys
from collections import Counter, defaultdict
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab
D = lab.R / "SYNTHETIC" / "04_MOBILE_AND_BANK_PAYMENTS_SWAHILI"


def main(k=0, m=1, verbose=True):
    from app import mobile
    st, none, invented = defaultdict(lambda: [0, 0, 0]), [], []
    for t in json.loads((D / "truth.json").read_text(encoding="utf-8"))[k::m]:
        c = lab.cached_rows(D / t["file"])
        r = mobile.extract(c["rows"])
        if not r:
            none.append(t["specimen_id"])
            r = dict(fields={}, extra={}, text="")
        got = {**r["fields"], **r["extra"]}
        for f, w in {**t["fields"], **t["extra"]}.items():
            g = got.get(f)
            if w is None:
                if g is not None and f in ("amount", "receipt_no", "vendor"):
                    invented.append((t["specimen_id"], f, g))
                continue
            ok = lab.same("vendor" if f == "payer" else f, g, w)
            if ok is not None and f not in ("vendor", "payer", "receipt_no", "amount", "date"):
                ok = str(g).upper() == str(w).upper()
            st[f][0 if ok else 1 if ok is None else 2] += 1
            if verbose and not ok:
                print(t["specimen_id"][-3:], t["shape"], f, repr(g), "right:", repr(w))
    print("not recognised:", none, "| filled although not printed:", invented)
    print({f: f"{100 * v[0] / sum(v):.0f}% ({v[1]}m/{v[2]}w)" for f, v in st.items()})


if __name__ == "__main__":
    a = sys.argv[1:] or ["0/1"]
    main(*map(int, a[0].split("/")))
