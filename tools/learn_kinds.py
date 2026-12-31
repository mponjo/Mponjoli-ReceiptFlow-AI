"""Learns which words belong to which trade from the public ReceiptBench annotations (seller and item names only).
Specimens used for testing are left out, so the test stays unseen.   python tools/learn_kinds.py"""
import collections, json, math, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INV = ROOT / "RISITI" / "DATASET_INVENTORY"
D = json.loads((INV / "_sources/receiptbench/all.json").read_text(encoding="utf-8"))
used = {n for v in json.loads((INV / "receiptbench_candidates.json").read_text()).values() for n in v}
MONTH = re.compile(r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)")
KIND = {"PurchaseTicket": "shop", "DiningTicket": "hospitality", "DiningPurchaseTicket": "hospitality", "HotelBill": "hospitality", "FuelFee": "fuel"}
FUEL = re.compile(r"\b(unleaded|unld|unlead|diesel|petrol|gasoline|ulp|fuel sale|fuel total)\b", re.I)
kinds = ("shop", "hospitality")          # too few fuel receipts are left over to learn from; fuel is told by its printed terms
count, docs = {k: collections.Counter() for k in kinds}, collections.Counter()
for n, d in D.items():
    k = KIND.get(re.sub(r"^\d+_|_\d+$", "", n))
    if k not in kinds or n in used:
        continue
    text = " ".join(d["seller_name"]) + " " + " ".join(i.get("content") or "" for i in d["detail"])
    if FUEL.search(text):
        continue
    docs[k] += 1
    count[k].update(set(re.findall(r"[a-z]{3,}", text.lower())))
words = {}
for t in set().union(*count.values()):
    if sum(c[t] for c in count.values()) < 4 or MONTH.match(t):
        continue
    p = [math.log((count[k][t] + 0.5) / (docs[k] + 1)) for k in kinds]
    m = sum(p) / 2
    v = [round(max(-2.0, min(2.0, 0.5 * (x - m))), 2) for x in p]
    if max(v) >= 0.5:
        words[t] = v
(ROOT / "app" / "kinds.json").write_text(json.dumps(dict(kinds=kinds, learned_from=dict(docs), words=dict(sorted(words.items()))), ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
print(dict(docs), len(words), "words")
for i, k in enumerate(kinds):
    print(k, [t for t in sorted(words, key=lambda t: -words[t][i])[:25]])
