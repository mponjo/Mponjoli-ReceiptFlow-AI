"""Shows the rows of text read from development specimens.   python tools/show.py FUEL_008:5-30 ..."""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent)); import lab
for a in sys.argv[1:]:
    sid, _, rng = a.partition(":")
    p = next((lab.R / "DATASET_GROUND_TRUTH").glob(f"*/{sid}.json"))
    t = json.loads(p.read_text(encoding="utf-8"))
    assert t["split"] == "dev", "only development specimens may be studied"
    rows = lab.cached_rows(lab.picture(t))["rows"]
    lo, hi = (map(int, rng.split("-")) if rng else (0, 60))
    print("==", sid)
    for i, r in enumerate(rows[lo:hi], lo):
        print(i, f"{r.h:.0f} {r.c:.2f}", " | ".join(c["t"] for c in r.cells))
