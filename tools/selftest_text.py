"""Fast checks of how recognised text becomes fields. The lines are made up; this proves the rules, not the reading accuracy.
Usage: .venv\\Scripts\\python.exe tools\\selftest_text.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import ocr, transfer

bad = 0


def ask(q, got, want):
    global bad
    bad += got != want
    print(f"  {'YES' if got == want else 'NO '}  {q}" + ("" if got == want else f"   got {got!r}, expected {want!r}"))


def parse(*lines):
    return ocr.parse_pass([(t, 90) for t in lines])


for line, want in {"RECEIPT NUMBER: 48213": "48213", "Risiti Na. 00562": "00562", "NAMBA YA RISITI: 771": "771", "RECElPT NO: A-552": "A-552", "Rcpt# 9912": "9912",
                   "STAKABADHI NA: 0047": "0047", "Cash Sale No. 318": "318", "INVOICE NO: INV-3307": "INV-3307"}.items():
    ask(f"number in '{line}'", parse("DUKA LA MFANO", line)["receipt_no"], want)
ask("number on the line below its label", parse("DUKA LA MFANO", "RECEIPT NO:", "55821")["receipt_no"], "55821")
for line in ("RECEIPT DATE: 03/12/2026", "Receipt 03/12/2026", "TIN: 100-200-300", "RECEIPT VERIFICATION CODE: 9D2C7A", "Z NUMBER: 77/20261201", "START OF LEGAL RECEIPT"):
    ask(f"no receipt number in '{line}'", parse("DUKA LA MFANO", line)["receipt_no"], None)
p = parse("DUKA LA MFANO", "TRANSACTION ID: MP2603XK", "TOTAL 5,000")
ask("a transaction ID is not filled in as receipt number", (p["receipt_no"], p["other_no"]), (None, ["MP2603XK"]))
p = parse("DUKA LA MFANO", "RECEIPT NO: 11", "INVOICE NO: 902")
ask("receipt number wins over invoice number, which is kept", (p["receipt_no"], p["other_no"]), ("11", ["902"]))
p = parse("DUKA LA MFANO", "RECEIPT NO: 1101", "RECEIPT NO: 1107")
ask("two receipt numbers: none is chosen, both are shown", (p["receipt_no"], p["other_no"]), (None, ["1101", "1107"]))
ask("items become the description", parse("DUKA", "CEMENT 50KG 5 85,000.00", "PAPER A4 REAM 10 x 12,500 125,000.00", "TOTAL 210,000.00")["description"], "CEMENT 50KG, PAPER A4 REAM")
ask("written purpose is preferred", parse("DUKA", "Being payment for: Repair of office door", "TOTAL 40,000")["description"], "Repair of office door")
ask("purpose in Swahili", parse("DUKA", "Kwa ajili ya usafiri wa vifaa", "JUMLA 40,000")["description"], "usafiri wa vifaa")
ask("a table heading is not a purpose", parse("DUKA", "DESCRIPTION QTY AMOUNT", "NAILS 2 4,000.00", "TOTAL 4,000.00")["description"], "NAILS")
for t in ("TZS 1,500,000.00", "PAYMENT 5,000.00", "Cash purchase 7,000.00"):
    ask(f"'{t}' is no description", parse("DUKA", t)["description"], None)
ask("status with small misreadings", transfer.known_status("lmewasllishwa Kuchakatwea"), "Imewasilishwa Kuchakatwa")
ask("'not completed' never becomes 'completed'", transfer.known_status("Haikamilika Kwa Mafanikio"), "Haikamilika Kwa Mafanikio")
ask("'haijakamilika' counts as failed", transfer.state(transfer.known_status("Haijakamilika Kwa Mafanikio")), "failed")
sys.exit(1 if bad else print("  All YES"))
