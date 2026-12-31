"""Spoils the lines of the receipts read so far (cut, lost, exchanged, changed figures) and looks for anything that makes the program fall over.

    python tools/spoil.py [copies of each] [every how many papers]      nothing but the numbers of failures is printed about the papers
"""
import copy, pickle, random, sys, time, traceback
from collections import Counter
from multiprocessing import Pool
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parent.parent)]
import lab
from app import ocr

D = lab.CACHE / lab.ocr_version()


def spoil(rows, rnd):
    rows = [copy.copy(r) for r in rows]
    how = rnd.randrange(6)
    if how == 0:
        a = rnd.randrange(len(rows) + 1)
        rows = rows[a:a + rnd.randrange(1, 12)]
    elif how == 1:
        rows = [r for r in rows if rnd.random() < 0.6]
    elif how == 2:
        rows = rows[:rnd.randrange(len(rows) + 1)]
    for r in rows:
        r.cells = [dict(c) for c in r.cells]
        if how in (3, 4) and rnd.random() < 0.3:
            r.cells = r.cells[:1] if how == 3 else r.cells[-1:]
        for c in r.cells if how in (3, 5) else ():
            if rnd.random() < 0.25 and c["t"]:
                k = rnd.randrange(len(c["t"]))
                c["t"] = c["t"][:k] + rnd.choice("0123456789.,-$%:/ OIl#()TOTAL") + c["t"][k + rnd.randrange(2):]
        r.text = " ".join(c["t"] for c in r.cells)
    return rows


def one(a):
    path, seed, n = a
    c, rnd, bad = pickle.loads(path.read_bytes()), random.Random(seed), []
    for _ in range(n):
        rows, t = spoil(c["rows"], rnd), time.time()
        try:
            ocr.understand(rows, c["shape"])
        except Exception:
            last = traceback.format_exc().strip().split("\n")
            bad.append((last[-3].strip(), last[-1]))
        if time.time() - t > 4:
            bad.append(("slow", "more than 4 seconds"))
    return bad


if __name__ == "__main__":
    n, step = (int(x) for x in (sys.argv[1:] + ["3", "5"][len(sys.argv) - 1:])[:2])
    jobs = [(p, i, n) for i, p in enumerate(sorted(D.glob("*.pkl"))[::step])]
    t, seen = time.time(), Counter()
    with Pool(5) as pool:
        for bad in pool.imap_unordered(one, jobs, chunksize=8):
            seen.update(bad)
    for k, v in seen.most_common():
        print(v, *k)
    print(f"{len(jobs)} papers, {len(jobs) * n} spoilt copies, {sum(seen.values())} failures, {time.time() - t:.0f} s")
    sys.exit(bool(seen))
