"""Reads the specimens with the engine as it was before this work (RISITI/BACKUPS/engine_v2.1) and stores what it said.
    python tools/baseline.py 3 0/3"""
import json, os, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
OLD = ROOT / "RISITI" / "BACKUPS" / "engine_v2.1"
os.environ.setdefault("TESSERACT_CMD", str(ROOT / "tesseract" / "tesseract.exe"))
os.environ.setdefault("RECEIPTFLOW_DATA", str(ROOT / "RISITI" / "DATASET_INVENTORY" / "_old_data"))
sys.path.insert(0, str(OLD))
from app import ocr, server  # noqa: E402
assert str(OLD) in ocr.__file__
ocr.find_tesseract()
cat, (k, m) = int(sys.argv[1]), map(int, sys.argv[2].split("/"))
out = ROOT / "RISITI" / "BEFORE_AND_AFTER" / "before_v2.1" / f"CATEGORY_0{cat}"
out.mkdir(parents=True, exist_ok=True)
spec = next((ROOT / "RISITI" / "SPECIMEN").glob(f"0{cat}_*"))
todo = sorted(p for p in spec.iterdir() if p.is_file())[k::m]
end = time.time() + float(sys.argv[3]) if len(sys.argv) > 3 else 9e99
for p in todo:
    f = out / f"{p.stem}.json"
    if f.exists() or time.time() > end:
        continue
    t = time.time()
    try:
        r = ocr.read(ocr.upright(server.page_image(p, 1)))
        r = dict(fields=r["fields"], suggestions=r["suggestions"], flags=r["flags"])
    except Exception as e:
        r = dict(error=str(e)[:200], fields={})
    f.write_text(json.dumps(dict(r, seconds=round(time.time() - t, 1)), ensure_ascii=False, indent=1), encoding="utf-8")
print("done", sys.argv[1:3], len(todo))
