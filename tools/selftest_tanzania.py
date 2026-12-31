"""Printed receipts as they look in Tanzania: Swahili labels, whole shillings, EFD receipts, litres. The receipts are made up;
this proves the rules for text that was read correctly, not the reading accuracy.
Usage: .venv\\Scripts\\python.exe tools\\selftest_tanzania.py"""
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import layout, ocr

bad = 0


def ask(q, got, want):
    global bad
    bad += got != want
    print(f"  {'YES' if got == want else 'NO '}  {q}" + ("" if got == want else f"   got {got!r}, expected {want!r}"))


def paper(*lines, pitch=30.0):
    """Rows of a till roll; '|' separates what is printed at the left and at the right."""
    rows = []
    for i, line in enumerate(lines):
        cells, x = [], 20.0
        for t in (s.strip() for s in line.split("|")):
            w = 11.0 * len(t)
            cells.append(dict(t=t, l=np.array([x, pitch * i]), r=np.array([x + w, pitch * i]), h=20.0, c=0.98))
            x = max(x + w + 60, 420.0)
        rows.append(layout.Row(cells))
    d = ocr.understand(rows, (30 * len(lines) + 40, 640))
    return dict(d["fields"], kind=d["category"], hint=(d["suggestions"].get("amount") or [None])[0], flags=d["flags"], **{f"x_{k}": v for k, v in d["extra"].items()})


def check(title, got, **want):
    for k, v in want.items():
        ask(f"{title}: {k}", got.get(k), v)


for text, want in {"JUMLA | 24,500/=": 2450000, "JUMLA: TSH. 24,500/=": 2450000, "TOTAL Tsh.24,500": 2450000, "JUMLA KUU | 1,250,000": 125000000, "Jumla ya kulipa Tshs 24,500/-": 2450000, "JUMLA 24.500/=": 2450000,
                   "TOTAL TZS 118,000.00": 11800000, "KIASI KINACHOLIPWA | Sh.7,000": 700000}.items():
    ask(f"amount in '{text}'", paper("DUKA LA MFANO", "TAREHE: 14/11/2026", text)["amount"], want)

check("Swahili shop", paper("DUKA LA MFANO", "S.L.P. 12 DODOMA", "TIN: 100-200-300", "RISITI NA: 00562", "TAREHE: 03/12/2026", "SUKARI 2KG | 6,000", "MCHELE 5KG | 14,000", "MAFUTA YA KUPIKIA | 4,500", "JUMLA | 24,500/=", "TASLIMU | 30,000", "CHENJI | 5,500", "ASANTE KARIBU TENA"),
      kind="shop", vendor="DUKA LA MFANO", receipt_no="00562", date="2026-12-03", amount=2450000, currency="TZS", description="SUKARI 2KG, MCHELE 5KG, MAFUTA YA KUPIKIA", x_change=550000, x_cash=3000000, x_payment="Cash", flags=[])
check("wholesale shop", paper("KIELELEZO DUKA LA JUMLA NA REJAREJA", "ANKARA NA. 4471", "Tarehe 21-10-2026  Saa 09:15", "SABUNI | 10 x 1,200 | 12,000", "UNGA 25KG | 2 x 38,000 | 76,000", "JUMLA NDOGO | 88,000", "PUNGUZO | 3,000", "JUMLA KUU | 85,000"),
      vendor="KIELELEZO DUKA LA JUMLA NA REJAREJA", receipt_no="4471", date="2026-10-21", amount=8500000, x_time="09:15", x_discount=300000)
check("EFD receipt", paper("*** START OF LEGAL RECEIPT ***", "KIELELEZO MINI SUPERMARKET", "P.O BOX 99 MWANZA", "TIN: 100-200-300", "VRN: 40-012345-A", "UIN: 09TZ000000", "TAX OFFICE: TAX OFFICE MWANZA", "RECEIPT NUMBER: 7731", "Z NUMBER: 77/20261114", "RECEIPT DATE: 14-11-2026 | TIME: 13:20:44",
      "BREAD | 1,500.00", "MILK | 2,000.00", "TOTAL EXCL TAX: | 2,966.10", "TAX A-18.00% | 533.90", "TOTAL TAX: | 533.90", "TOTAL INCL TAX: | 3,500.00", "CASH | 5,000.00", "CHANGE | 1,500.00", "RECEIPT VERIFICATION CODE", "9D2C7A7731", "*** END OF LEGAL RECEIPT ***"),
      kind="shop", vendor="KIELELEZO MINI SUPERMARKET", receipt_no="7731", date="2026-11-14", amount=350000, subtotal=296610, vat=53390, currency="TZS", x_time="13:20")
fuel = paper("MFANO FILLING STATION", "KITUO CHA MAFUTA", "RISITI NO. 88120", "PAMPU 2 | DIZELI", "LITA | 42.735", "BEI KWA LITA | 2,808", "JUMLA TSHS | 120,000", "TAREHE 2026-11-02 18:04")
check("fuel in shillings", fuel, kind="fuel", vendor="MFANO FILLING STATION", receipt_no="88120", date="2026-11-02", amount=12000000, currency="TZS")
f = fuel.get("x_fuel") or {}
ask("fuel in shillings: litres, price and pump", (f.get("volume"), f.get("unit_price"), f.get("proved"), f.get("pump"), f.get("fuel_type")), (42.735, 2808.0, True, "2", "DIESEL"))
check("Swahili restaurant", paper("KARIBU MGAHAWA WA KIELELEZO", "SIMU: 0700 000 000", "MEZA: 6", "Tarehe: 05/12/2026", "WALI KUKU | 2 | 16,000", "CHAI | 2 | 2,000", "JUMLA | 18,000", "IMELIPWA | 20,000", "CHENJI | 2,000"),
      kind="hospitality", vendor="MGAHAWA WA KIELELEZO", date="2026-12-05", amount=1800000, x_change=200000)
check("hotel that charges in dollars", paper("KIELELEZO SAFARI HOTEL", "ARUSHA", "FOLIO NO 5521", "DATE 09-12-2026", "ROOM 12 | 2 NIGHTS | $240.00", "TOTAL | $240.00", "VISA | $240.00"), amount=24000, currency="USD")
check("totals by rate of tax and what is to be paid", paper("KIELELEZO BAKERY LTD (123456 X)", "DATE 05/12/2026", "BREAD | 42.37", "TOTAL 0% SUPPLIES: | 42.37", "BUNS RETURNED | -3.60", "TOTAL 6% SUPPLIES (INCL GST): | -3.82", "TOTAL PAYABLE: | 38.55"),
      amount=3855, vendor="KIELELEZO BAKERY LTD")
check("part paid by gift card", paper("KIELELEZO STORE", "TOTAL | $20.41", "EGIFT | $10.00", "TOTAL | $10.41", "EGIFT | $10.00", "TOTAL | $0.41", "CASH | $0.41", "TOTAL BEFORE SAVINGS | $44.45", "YOUR TOTAL SAVINGS | $24.04", "TOTAL | $20.41", "CHANGE | $0.00"), amount=2041)
check("hotel account with a running balance", paper("KIELELEZO HOTEL", "FOLIO # 66257", "DATE | DEPARTMENT | CHARGE | CREDIT | BALANCE", "4/22/2024 | ROOM | $174.00 | $174.00", "4/22/2024 | GST | $8.70 | $182.70", "4/23/2024 | ROOM | $174.00 | $356.70", "4/23/2024 | GST | $8.70 | $365.40", "4/24/2024 | VS | $365.40 | $0.00", "BALANCE | $0.00"),
      amount=36540, receipt_no="66257")
check("a sentence with money in it is no payment", paper("KIELELEZO HOTEL", "Date 13/10/2026", "ROOM | 229.00", "TOTAL | 229.00", "refused, I would have been eligible for $1.00 (Mon-Fri) and $2.00 (Sat.) credit to my account"), amount=22900)
check("the shop signs under the goodbye", paper("Tre", "rill", "TABLE 34", "RECEIPT No. | 0000118487", "DATE 07/07/2026 20:06", "LAMB SHANK | 288.00", "PASTA | 168.00", "SUBTOTAL | 456.00", "SERVICE CHARGE | 45.60", "TOTAL | 501.60", "PLEASE SIGN", "Thank You!", "The Mfano Grill"), vendor="The Mfano Grill", receipt_no="0000118487", amount=50160)
p = paper("KIELELEZO STORE", "Seattle, WA 98133", "PUCK LIGHTS | 14.99", "SUBTOTAL | 14.99", "TAX | 1.80", "TOTAL | 1619", "CASH | 20.00", "CHANGE | 3.21")
check("one digit misread, proved by two sums", p, amount=1679)
ask("one digit misread, proved by two sums: a person is asked to look", "read_twice_amount" in p["flags"], True)
check("one digit that nothing proves stays as it was read", paper("KIELELEZO STORE", "LAMP | 14.99", "TOTAL | 16.19", "CASH | 20.00"), amount=1619)
check("credit note", paper("KIELELEZO BAKERY LTD", "TAX INVOICE / ADJUSTMENT NOTE", "Date: 03/08/2017", "BUNS | -4.80", "Total 6% supplies (excl. GST): | -4.80", "GST: | -0.29", "Total 6% supplies (Inc. GST): | -5.09", "Total Payable: | -5.09"), amount=-509)
check("date that lost a stroke", paper("DUKA LA MFANO", "Risiti Na: 5521", "Date: 0803/2018", "JUMLA | 5,000"), date="2018-03-08")
check("a number like a date is no date", paper("DUKA LA MFANO", "Risiti Na: 0803/2018", "JUMLA | 5,000"), date=None)
check("the seller in the word of thanks", paper("Order number: #17-4510", "Thank you for ordering from Mfanofast.", "Bread | 20.00", "Subtotal: | 20.00", "Delivery: | 10.00", "Total: | 30.00"), vendor="Mfanofast", amount=3000)
check("who served is not who sells", paper("407-000-0000", "Check # :74731", "Table | 204", "Jonathan C", "3 Oct 2014 04:35:35 PM", "Chili | 4.99", "TOTAL | 4.99"), vendor=None)
check("tax inside the total", paper("KIELELEZO CONFECTIONERY S/B", "Tax INVOICE", "CAKE | 58.00", "PIE | 12.00", "Due | 70.00", "Pay | 100.00", "Change | 30.00", "(Total Included GST @ 6% : | 3.96)"), amount=7000)
check("hotel account: the date of the bill, not of its last line", paper("KIELELEZO SUITES", "01-07-21", "Folio No. | 112340", "Date | Description | Charges | Credits", "11-18-20 | Room | 95.00", "11-19-20 | Room | 95.00", "12-12-20 | Room | 95.00", "12-13-20 | Room | 95.00", "Total | 380.00"), date="2021-01-07")
check("the number of the slip tells day from month", paper("KIELELEZO GRILL", "Slip No. | 1251112-0020", "Date | 12/11/2025 13:08:36", "BURGER | 152.00", "TOTAL | 152.00"), date="2025-11-12")
check("date with the year at the end", paper("KIELELEZO SHOP", "DATE : SAT FEB 11 13:16:47 2017", "TOTAL | 150.05"), date="2017-02-11")
check("a name in two lines that the web address confirms", paper("Name: | 151 Beach Boulevard", "PO BOX 608 | MFANO", "CANTON | SUITES", "www.mfanosuites.com", "ROOM | 69.00", "TOTAL | 69.00"), vendor="MFANO SUITES")
check("total and tip paid by card", paper("KIELELEZO CAFE", "Sub Total | $24.99", "Tax | $2.50", "Total | $27.49", "AMEX | $30.24", "Total Tips | $2.75"), amount=3024)
check("specks before the figures", paper("KIELELEZO FISH KITCHEN", "BREAD | .2.00", "FISH | .21.50", "TOTAL | .23.50"), amount=2350)
check("hotel account that begins with a deposit", paper("KIELELEZO INN", "Date | Code | Description | Amount | Balance", "11/14/2019 | 911 | AMEX (1049) | ($150.00) | ($150.00)", "11/14/2019 | 100 | ROOM | $60.00 | ($90.00)", "11/14/2019 | 624 | SAFE | $1.50 | ($88.50)", "11/15/2019 | 624 | SAFE | ($1.50) | ($90.00)", "11/15/2019 | 100 | ROOM | $60.00 | ($30.00)", "11/15/2019 | 150 | TAX | $30.00 | $0.00"), amount=15000)
check("an amount nobody can explain proves nothing", paper("KIELELEZO SHOP", "BEEF | 45.00", "HAM | 55.00", "Subtotal: | 100.00", "Discount: | -50.00", "Dxlwry | 10.00", "Total: | 60.00"), amount=6000)
check("French receipt", paper("CHEZ KIELELEZO", "JEU 18 DECEMBRE 2014", "POUTINE | $16.50", "SOUS-TOTAL | $16.50", "T.P.S. | $0.83", "T.V.Q. | $1.65", "TOTAL | $18.98"), amount=1898, subtotal=1650, date="2014-12-18", vendor="CHEZ KIELELEZO")
check("the day of the week tells day from month", paper("KIELELEZO BAR", "TOTAL | 49.25", "Tuesday 06-09-2016 22:35:32", "Tel (512) 000-0000"), date="2016-09-06")
check("charges, credits and balance in columns", paper("KIELELEZO LODGE", "Date | Description | Charges | Credits | Balance", "10-09-12 | Deposit | 0.00 | 140.19 | -140.19", "10-09-12 | Room | 125.00 | 0.00 | -15.19", "10-09-12 | Levy | 3.75 | 0.00 | -11.44", "10-09-12 | Levy | 5.00 | 0.00 | -6.44", "10-09-12 | GST | 6.44 | 0.00 | 0.00", "Balance Due | 0.00"), amount=14019)
check("charges and adjustments, the sum alone below them", paper("KIELELEZO HOTEL", "DATE | REFERENCES | CHARGES | CREDITS | BALANCES DUE", "08/14 | BAR | 15.78", "08/14 | ROOM | 176.00", "08/14 | TAX | 22.00", "08/15 | GRILL | 23.43", "08/16 | TXADJ | ADJ | 34.32 | AD", "202.89"), amount=20289)
check("the heading of the list is no total", paper("KIELELEZO CAKES S/B", "Code | Desc | Qty | RM | D% | Amt", "221128 | CAKE | 1 | 5.50 | 0 | 5.50", "221127 | PIE | 4 | 5.50 | 0 | 22.00", "Dlue | 27.50", "Pay | 30.50", "Change | 3.00"), amount=2750)
check("the same day written twice, once with the month's name", paper("KIELELEZO CAFE", "Jul05'17 05:53PM", "TACO | 12.00", "Total | 12.00", "Date: 7-5-17"), date="2017-07-05")
check("charges, and the line that settles them", paper("KIELELEZO INN", "date | reference | description | amount", "3/20/2018 | 1475882 | GUEST ROOM | $124.00", "3/20/2018 | 1475882 | STATE TAX | $7.44", "3/21/2018 | 1476100 | GUEST ROOM | $124.00", "3/21/2018 | 1476100 | STATE TAX | $7.44", "WILL BE SETTLED TO AX | $262.88"), amount=26288)
check("the house, not the sign of its chain", paper("Marriott", "Courtyard Kielelezo City", "1212 Pacific Avenue", "Room Charge | 119.00", "Total | 119.00"), vendor="Courtyard Kielelezo City")
check("two amounts in one line", paper("KIELELEZO HOUSE", "HILDON | 88.15", "SERVICE CHARGE | 12.60", "NET SALES 100.75 GRAND TOTAL 113.35"), amount=11335, subtotal=10075)
check("sum of the goods, taxes, then the net amount", paper("KIELELEZO RESTAURANT", "MASALA CHEESE | 100.00", "DAHI PAPADI | 85.00", "TANDOORI | 180.00", "3 Total | 365.00", "Ser.Tax 5.6% | 20.44", "VAT(2%) | 7.30", "Round off | 0.26", "Net Amount | 393.00"), amount=39300, subtotal=36500)
check("a number that mixes letters and digits", paper("KIELELEZO GRILL", "2/9/2023 5:50:38 PM", "Order Id: AAA5ULCAAECH", "Total | 19.67"), receipt_no="AAA5ULCAAECH")
check("the clerk's line holds the number", paper("KIELELEZO SHOP", "12/03/2018", "SOAP | 4.00", "TOTAL | 4.00", "CLERK 01 No.00154"), receipt_no="00154")
check("a number without a name is not taken from the address", paper("KIELELEZO SHOP", "0035 Uhuru Street", "SOAP | 4.00", "TOTAL | 4.00"), receipt_no=None)
check("rupiah: the dot parts the thousands", paper("KIELELEZO TRAVEL", "Date : 03 Oct 2024", "NPWP | 0316163203031000", "Item | Qty | Price Rp | Total Rp", "Ticket | 2 | 1.177.500 | 2.355.000", "SERVICE FEE | 35.000", "PAYMENT AMOUNT | 2.390.000"), amount=239000000, currency="IDR")
check("coupons after the total, the card pays the rest", paper("KIELELEZO GROCERY", "BREAD | 16.52", "Subtotal | 16.52", "Total | 16.52", "COUPON | 2.50", "COUPON | 2.50", "MASTERCARD | 11.52"), amount=1152)
check("a total above the money given was misread", paper("KIELELEZO CAR WASH", "POWER WASH | 16.00", "SUB TOTAL | 16.00", "TOTAL | $16.08", "AMOUNT TENDERED | 16.00", "CHANGE | 0.00"), amount=1600)
check("German receipt", paper("GASTHAUS KIELELEZO", "Tisch 5 | 16.07.2012", "Schnitzel | 7,90", "Weissbier | 7,50", "Total | 15,40", "Umsatz 19% netto | 12,94", "MwSt 19% | 2,46", "Bar | 15,40"), amount=1540, subtotal=1294, vat=246, date="2012-07-16")
check("the name above 'Restaurant & Catering PTE LTD'", paper("SARI KIELELEZO", "Restaurant & Catering PTE LTD", "20 Pahang Street", "Total | 20.50"), vendor="SARI KIELELEZO Restaurant & Catering PTE LTD")
check("goods and service charge, the total rounded", paper("KIELELEZO KITCHEN", "Fish | $98.00", "Salad | $88.00", "Soup | $158.00", "Crab | $390.00", "Subtotal | $734.00", "Service Charge(10%) | $73.40", "Amount | $807.00"), amount=80700)
check("French date", paper("CHEZ KIELELEZO", "mardi 27 mal 2025", "BIERE | 10.00", "TOTAL | 10.00"), date="2025-05-27")
check("Chinese month", paper("KIELELEZO GRILL", "24\u4e8c\u670815 21:23:58", "SUSHI | 10.00", "TOTAL | 10.00"), date="2015-02-24")
check("Chinese month, the twelfth", paper("KIELELEZO GRILL", "24\u5341\u4e8c\u670815 21:23:58", "SUSHI | 10.00", "TOTAL | 10.00"), date="2015-12-24")
check("Chinese month, the fifth", paper("KIELELEZO GRILL", "24\u4e94\u670815 21:23:58", "SUSHI | 10.00", "TOTAL | 10.00"), date="2015-05-24")
check("German supermarket", paper("KIELELEZO MARKT", "Gurken | 0,44", "Bananen | 0,30", "Broccoli | 1,49", "zu zahlen | 2,23"), amount=223)
check("the day of the bill, not a day in the account", paper("KIELELEZO SUITES", "01-06-21", "Arrival | 11-19-20", "Departure | 12-25-20", "11-19-20 | Accommodation | 89.00", "11-19-20 | HST | 11.57", "11-20-20 | Accommodation | 89.00", "11-20-20 | HST | 11.57", "11-20-20 | HST (Tax)", "Total | 201.14"), date="2021-01-06")
check("crooked paper: every figure a line too low", paper("KIELELEZO BY SUB", "CHICKEN | $57.00", "BEEF | $18.00", "Total Amount:", "Includes TAX: | $75.00", "Amount Due: | $6.82", "$75.00"), amount=7500, vat=682)
check("table of taxes: base, per cent, tax", paper("BAR KIELELEZO", "Pop | 74,73", "Base Imp | %IVA | IVA", "74,73 | 10,00 | 7,47", "Total: 82.20"), amount=8220, subtotal=7473, vat=747)
check("the labelled date, not the day of printing", paper("KIELELEZO HOTEL", "2013/04/08 01:14:06", "Sony Corporation | Date | :22/03/13", "Room | 170.10", "Total | 170.10"), date="2013-03-22")
check("codes of goods are no dates", paper("KIELELEZO SDN BHD", "CUSHION", "JA21-51-61 - 5/60", "9064526 | 2 X 11.30 | 22.60", "TOTAL | RM 22.60", "11-01-16 13:02"), date="2016-01-11")
check("the web address has the right spelling", paper("Hotel Kielelozo", "www.hotelkielelezo.com", "Room | 170.10", "Total | 170.10"), vendor="Hotel Kielelezo")
check("a settled hotel bill", paper("KIELELEZO HOTEL", "Room Charge | 135.00", "Room Charge | 135.00", "Room Charge | 405.00", "Visa | (757.80)", "Sub-Total: | 675.00", "Total Tax: | 82.80", "Total Due: | 0.00", "Total Payments: | (757.80)"), amount=75780, subtotal=67500, vat=8280)
check("the number of the till is no day", paper("KIELELEZO BURGER", "KS# 3 | Oct.25'15(Sun)19:09", "MEAL | 6.99", "TOTAL | 6.99"), date="2015-10-25")
check("a total without its point", paper("KIELELEZO TREE", "Naan | 39.90", "SUB TOTAL $39.90", "Svc Charge (10.00 %)$3.99", "GST (7.00 %)$3.07", "Rounding $0.04", "TOTAL$47OO"), amount=4700, subtotal=3990)
check("total sale, discount, net sale", paper("KIELELEZO BOOKSTORE", "BOOK | 68.50", "TOTAL SALE | $68.50", "*DISCOUNT | $3.42-", "NET SALE | $65.08"), amount=6508, subtotal=6850)
check("Danish table of taxes", paper("KIELELEZO GRILL", "Burger | 266,00", "Subtotal DKK | 266,00", "Kontant | 300,00", "Tilbage | 34,00", "%-Moms | Netto | MOMS | Brutto", "25.00% | 212,80 | 53,20 | 266,00"), amount=26600, subtotal=21280, vat=5320)
check("the offer on the back is no seller", paper("BUY ONE GET ONE FREE QUARTER POUNDER", "W/CHEESE OR EGG", "Kielelezo Restaurant #35687", "MEAL | 6.99", "TOTAL | 6.99"), vendor="Kielelezo Restaurant #35687")
check("the agent who received is no amount", paper("KIELELEZO AIRLINES", "Date:250ct14", "Received: Cash | AMOUNT | $200.00USD", "RECEIVED BY AGENT: 31596"), amount=20000, date="2014-10-25")
check("the day the offer ends does not turn the date round", paper("KIELELEZO STORE", "LEXINGTON, KY 40503", "01/05/2015 05:41 PM EXPIRES 04/05/15", "TOP | $5.00", "TOTAL | $5.00"), date="2015-01-05")
check("a comma in the sign", paper("Kielelezo, Cafe", "15700 Uhuru Blvd", "OMELETE | 25.98", "TOTAL DUE | 25.98"), vendor="Kielelezo, Cafe")
check("the number of the car wash", paper("KIELELEZO WASH", "04/06/2015 Mon 12:12 PM", "GREETER: Chuck | CTN:665660", "Wash | 14.00", "TOTAL | 14.00"), receipt_no="665660")
check("coupons handed over are no cash", paper("KIELELEZO FOODS", "TOMATO | 21.15", "2% FOOD TAX | .34", "6.75% NONFOOD TAX | .27", "**** BALANCE DUE | 21.76", "CHANGE | .00", "COUPONS TENDERED 1.36", "You saved $ 1.36 using your MVP Card!"), amount=2176)
check("money sent abroad", paper("KIELELEZO MARKET 1044", "Transfer Amount: 400.00 USD", "Transfer Fees: +9.50 USD", "Transfer Taxes: +0.00 USD", "Total: 409.50 USD", "Transfer Amount: 400.00 USD", "Other Fees: -0.00 USD", "Total to Recipient: 400.00 USD"), amount=40950, subtotal=40000)
check("bread taken back", paper("KIELELEZO BAKERIES SDN BHD", "TAX INVOICE / ADJUSTMENT NOTE", "BREAD | 2.78 | -16.34", "Total 0% supplies: | -16.34", "BUN | 0.72 | 9.36", "Total 6% supplies (excl. GST): | 9.36", "GST. | 0.56", "Total 6% supplies (Inc. GST): | 9.92", "Total 0% supplies: | -16.34", "Total Payable: | -6.42"), amount=-642)
check("who stood at the till is no seller", paper("RECEIPT No. | 0000119665/1", "Cashier | Mingo", "Suckling Pig | 378.00", "TOTAL | 378.00"), vendor=None)
check("the survey tells the house", paper("BUY ONE GET ONE FREE QUARTER POUNDER", "Go to www.mcdvoice.com within 7 days", "MFY SIDE 1 KVS Order 23", "MEAL | 2.99", "TOTAL | 2.99"), vendor="McDonald's", receipt_no="23")
check("a copy printed after the guest left", paper("KIELELEZO HOTEL", "05/09/2024", "Arrival | 04/08/2024", "Departure 04/11/2024", "ROOM | 101.99", "TOTAL | 101.99", "BILOXI, MS 39530"), date="2024-04-11")
check("a gratuity guide is American", paper("KIELELEZO FACTORY", "NATHAN 19:53 04/07/18", "Pasta | 22.00", "TOTAL: | 22.00", "Suggested Gratuity:", "22% | 4.84"), date="2018-04-07")
check("thanks for visiting", paper("Uhuru Market", "Kielelezo,Shop No.17, Ravindra Nagar,", "Slip: 0070002000008761", "TART | 595.00", "Total | 595.00", "THANKS FOR VISITING Kielelezo"), vendor="Kielelezo", receipt_no="0070002000008761")
check("nights taken off the account again", paper("KIELELEZO HOTEL", "Nov 22, 2019 | Phone Charge | $1.00", "Nov 22, 2019 | Phone Tax | $0.06", "Nov 22, 2019 | Room Rent | $59.99", "Nov 22, 2019 | State Room Tax | $3.60", "Nov 22, 2019 | Room Rent - Guest Satisfaction | -$59.99", "Nov 22, 2019 | State Room Tax - Guest Satisfaction | -$3.60", "Nov 24, 2019 | AMEX-1049 | $1.06", "Folio Balance | $0.00"), amount=106)
check("labels below their figures", paper("KIELELEZO OFFICE", "WEBCAM", "74.99", "097855074355 | 74.99", "SUBTOTAL", "Standard Tax 8.85% | 6.63", "$81.62", "TOTAL", pitch=26.0), amount=8162, subtotal=7499, vat=663)
check("a well-known hotel inside its bill", paper("Room Number | 1214", "Arrival Date | 16/02/2022", "Departure Date | 17/02/2022", "Number of Adults and Children | 2/0", "DOUBLETREE BY HILTON KIELELEZO 17/02/2022 | Tax Date", "Total | 4,300.00"), vendor="DOUBLETREE BY HILTON KIELELEZO")
check("the name under the total", paper("149-06 Uhuru Ave", "Order #: 31274 | Dine In", "SOUP | 49.60", "TOTAL: | $49.60", "KIELELEZO TOFU HOUSE"), vendor="KIELELEZO TOFU HOUSE")
check("money glued to its label", paper("KIELELEZO MART S/B", "DRINK | RM1.49", "MALT | RM2.50", "Total Sales (Inclusive GST) RM | 3.99", "Rounding Adjustment RM | .01", "RoundingRM | 4.00", "CASHRM | 10.00", "CHANGERM | 6.00"), amount=400)
check("every label one line too low", paper("KIELELEZO BURGER", "1 Cheeseburger | 2.70", "1 Double | 3.90", "1 Fry | 1.85", "COUNTER-Take Out | 8.45", "TAX 9.50%", "Amount Due | .80", "$9.25", "Tender AMEX", "Change | $9.25", "CHARGE DETAIL | $.00"), amount=925)
check("less than each of the goods is no total", paper("KIELELEZO BURGER", "1 Cheeseburger | 2.70", "1 Double | 3.90", "1 Fry | 1.95", "1 Shake | 4.00", "Amount Due | .80"), amount=None)
check("a comma after Mr", paper("Mr, Kielelezo", "6/F., The World Trade Centre", "280 Uhuru Road", "Causeway Bay", "SOUP | $936.00", "Grand Total | $936.00"), vendor="Mr, Kielelezo")
check("a sentence is no name", paper("To enter without purchase and", "for complete official rules visit", "Kielelezo Market", "400 UHURU AVE", "MILK | 2.00", "TOTAL | 2.00"), vendor="Kielelezo Market")
check("a letter that cannot be read is not guessed", paper("KIELELEZO", "Order No.: (37 [Dine-in]", "SALAD | $98.00", "Total | $98.00"), receipt_no=None)
check("no such tax number in 2014", paper("KIELELEZO ENTERPRISE SDN BHD", "GST ID:000816205824", "Date:13/01/2014", "BAG | 20.00", "Total RM | 20.00"), date=None)
check("bill total, service, VAT, net to pay", paper("KIELELEZO POT", "Prawn | 375.00", "Items | 1 | Bill Total.: | 375.00", "Service Charge @ 5.00 : | 18.75", "VAT @ 12.50 : | 49.22", "R. Off: | 0.03", "Net To Pay : | 443.00"), amount=44300)
check("the total of the wine is not the total", paper("KIELELEZO TAPAS", "Fish | $87.95", "Wine | $42.00", "Food Total | $87.95", "Alcohol Total | $42.00", "Discount Total | $2.00"), amount=None)
check("two points in a figure", paper("KIELELEZO DIY SDN BHD", "CLOCK | 64.00", "HOLDER | 32.90", "TOTAL INCL. GST@6% | RM 96..90", "EDC | RM 96.90"), amount=9690)
check("change that contradicts the total", paper("KIELELEZO ENTERPRISE", "NUTS | 18.00", "TOTAL | 18.10", "CASH | 50.10", "CHANGE | 31.00"), amount=None)
check("money tendered is not the total", paper("Kielelezo Clothing Pty Ltd", "JEAN | $19.95", "TOTAL | $19.95", "Includes GST of $1.81", "CASH | $20.00", "Total Tendered | $20.00", "Total Paid | $19.95", "Change | $0.05"), amount=1995)
check("a table of taxes in three columns", paper("KIELELEZO MART", "BEER | $9.49", "S-Total | Taxes | Total", "9.49 | 0.57 | $10.06", "Tendered | $11.00", "CASH | $10.06", "Change due | $0.94"), amount=1006, subtotal=949, vat=57)
check("a fee, its tax and the amount", paper("KIELELEZO PARKING S/B", "Parking Fee | RM 0.94", "Add GST | RM 0.06", "*AMT | RM 1.00"), amount=100, subtotal=94, vat=6)
check("total without the French tax", paper("KIELELEZO SPORT", "SUPERSTAR | 99.95", "Total [1] | 99.95", "Visa | 99.95", "Montant Net: total hors TVA | 83.29", "(20%) | 16.66"), amount=9995, subtotal=8329)
check("the motto tells the house", paper("How doers", "get more done.", "4949 UHURU ROAD", "3008 00052 79534 | 04/26/23 04:27 PM", "TAPE | 7.68", "TOTAL | $7.68"), vendor="The Home Depot", receipt_no="3008 00052 79534", date="2023-04-26")
check("a town of a state of America", paper("Kielelezo Coffee #58264", "18900 IH-35", "Kyle, TX", "CHK 691064", "02/09/2023 03:04 PM", "Americano | 3.85", "Total | 3.85"), date="2023-02-09")
check("an order number whose label is blurred", paper("Kielelezofast", "Order oumbar: #2821-4937759", "Soap (60g) | 28.00", "Total: | EGP 28.00"), receipt_no="2821-4937759")
check("a sentence written above the paper", paper("Bought world's most expensive trousers", "Kielelezo Clothing Pty Ltd", "100 UHURU RD", "JEAN | $19.95", "TOTAL | $19.95"), vendor="Kielelezo Clothing Pty Ltd")
check("London in Ohio", paper("KIELELEZO SPEEDWAY", "0005360-London,OH", "London , OH 43140-8514", "12/2/2015 2:31:18 PM", "GUM | $2.49", "Total: | $2.49"), date="2015-12-02", currency="USD")
check("the last day of the policy does not turn the date round", paper("KIELELEZO DEPOT", "2670 UHURU BLVD.(724)846-7990", "4148 00056 04913 | 03/07/18 01:29 PM", "HEATER | $434.00", "TOTAL | $434.00", "POLICY EXPIRES ON", "A 90 | 06/05/2018"), date="2018-03-07")
check("date and time printed together", paper("KIELELEZO DIY SDN BHD", "BOARD | 19.00", "TOTAL | RM 19.00", "12-01-1921:13 SH01ZK09 | T4 R000027830"), date="2019-01-12", receipt_no="T4 R000027830")
check("a 7 that is a stroke", paper("KIELELEZO PETROLEUM", "04/2172012 8:24:17 PM", "PUMP#7 | $20.00", "Total | $20.00"), date="2012-04-21")
check("the airport is not the shop", paper("STORE # NY-1104", "LAGUARDIA AIRPORT", "FLUSHING, NY 11371", "KIELELEZO GUYS", "FRY | 3.19", "Total: | $3.19"), vendor="KIELELEZO GUYS")
check("promotions are no total", paper("KIELELEZO MARKET", "TOTAL KIELELEZO PROMOTIONS | 7.97", "GUM | 1.99", "FLOSS | 3.69", "TOTAL | 5.68"), amount=568)
check("three figures in a column", paper("KIELELEZO BURGER", "Meat Patty | 88.20", "Double | 2.65", "90.85", "Counter-Eat In | 6.81", "TAX 7.50% | 97.66", "Amount Due", "$97.66", "CASH TENDER | $97.66"), amount=9766, subtotal=9085, vat=681)
check("a Spanish number", paper("CASA KIELELEZO", "C/SAN BERNARDO 10", "28015 MADRID", "Fac. | 12159 Fecha:05/03/11 08:10:53 PM", "SOPA | 2,85", "TOTAL | 2,85"), receipt_no="12159", vendor="CASA KIELELEZO")
check("a Bill whose letters are blurred", paper("KIELELEZO CAFE", "BiTI No.: 003-026186", "WINGS | RM16.90", "TOTAL | RM16.90"), receipt_no="003-026186")
check("a regular price is no fuel", paper("KIELELEZO FABRICS", "MCCALLS | 1.99", "REGULAR PRICE | 17.95", "MCCALLS | 1.99", "REGULAR PRICE | 17.95", "SUBTOTAL | 3.98", "TOTAL | 3.98"), kind="shop")
check("the number of the bill is no money", paper("Kielelezo on Uhuru", "720 North Uhuru Street", "Date: | Jul15'17 04:07PM", "Card Type: | Visa", "Check: | 1738", "Table: | 81/1", "Subtotal: | 79.17", "TIP", "TOTAL", "SIGNATURE"), amount=None, subtotal=7917)
check("the hour before the date", paper("KIELELEZO STORE", "WATCH | 8,955.00", "TOTAL | 8,955.00", "17 14 December 10, 2013 Tuesday"), date="2013-12-10")
check("the stamp of the telephone", paper("KIELELEZO SOKO", "BREAD | 5.00", "MILK | 7.00", "Total: | 12.00", "Delivery Date", "16 June, 2022", "02/07/2022 17:48", "REDMI NOTE 10"), date="2022-06-16")
check("a label under its tax", paper("KIELELEZO NOODLES", "Ramen | $36.50", "SUBTOTAL | $36.50", "SVC CHG | $3.65", "$2.81", "GST", "TOTAL | $42.95"), amount=4295, vat=281)
check("an offer is no seller", paper("ADD A 6 PIECE TO ANY VALUE MEAL FOR $1", "Go to www.mcdvoict.com within 7 days", "and tell us about your visit.", "McDonald's Restaurant #23384", "1840 HWY 45 N", "1 Coffee | 1.00", "Total | 1.00"), vendor="McDonald's")
check("the number of the house is not its name", paper("KFC", "Restaurant #C160014", "3880 Uhuru Turnpike", "1 Bucket | 9.99", "Total | 9.99"), vendor="KFC", kind="hospitality")
check("the company without a name", paper("aco", "RESTAURANTS, INC.", "King Kielelezo # 30", "1 SOPE | 3.10", "TOTAL | 3.10"), vendor="King Kielelezo")
check("a Spanish bill", paper("LA VACA KIELELEZO", "RESTAURANTE", "21-03-2014 14:05", "PULPO PLANCHA | 35.10", "IMPORTE | 35.10", "IGIC 7% | 2.46", "SLDO PTE | 37.56"), amount=3756, vat=246, kind="hospitality")
check("a Spanish month", paper("Asador Kielelezo S.L.", "27/dic/2016 | CAO", "Cafe | 1,20", "TOTAL | 1,20"), date="2016-12-27")
check("a month misread by a letter", paper("Kielelezo Texas", "Date : 07 Apt 2015 21:36", "Lemonade | 6.50", "TOTAL | 6.50"), date="2015-04-07")
check("four decimals", paper("kielelezo coffee", "Subtotal | 96.4900", "Total tax | 13.5100", "Total | 110.0000", "Credit Card | 110.0000"), amount=11000, vat=1351)
check("number and date in one cell", paper("KIELELEZO BISTRO", "BILL NO | DATE AND TIME | PAX", "FA00005793 25/12/2014 2:13 PM | 2", "BRUNCH | 500.00", "TOTAL | 500.00"), receipt_no="FA00005793")
check("the number stands in the next line", paper("Kielelezo Cafe", "CUSTOMER BILL | 14/06/23", "NUMBER 001027000 | TERM1", "Latte | 7.90", "TOTAL | 7.90"), receipt_no="001027000")
check("a town above its postcode", paper("2 Springfield St.", "Warrington", "WA1 1BB", "www.kielelezos.com", "JUG | 2.00", "Total | 2.00"), vendor="Kielelezos")
check("a printer is no restaurant", paper("PRINT KIELELEZO SDN BHD", "Receipt #: | CS00534200 | Table: | 105", "FLYERS IVORY A5 | 32.65", "Service Charge | 0.00", "Total | 32.65"), kind="shop")
check("energy drinks are no January", paper("KIELELEZO SOKO", "15/03/2024 10:00", "2 ENERGY 12.00", "1 DICED 20.00", "TOTAL | 32.00"), date="2024-03-15")
check("the foot of a hotel account", paper("KIELELEZO DOWNTOWN HOTEL", "11/21 | ROOM | 1819,1 | 229.00", "SETTLED TO: | VISA", "11/22 | ROOM | 1819,1 | 229.00", "NET CHARGES | TAX | CREDITS | FOLIO", "807.00 | 90.27 | 897.27 | .00"), amount=89727, subtotal=80700, vat=9027)
check("a check that begins with ten", paper("Kielelezo Steakhouse", "CHK 10755 | TBL | 206/2", "Salad | 23.00", "Total Due | 23.00"), receipt_no="10755")
check("a tip, a tax and a clock of twelve hours", paper("Kielelezo Bagels", "Host: Meseret | 03/09/2024", "10:56 AM", "Coffee | 4.61", "Subtotal | 4.61", "Tax | 0.39", "Tip | 1.00", "Total | 6.00"), date="2024-03-09")
check("a hotel account that was paid", paper("KIELELEZO LODGE HOTEL", "Check Out Date | Dec 25, 2020", "Dec 24, 2020 | Room Rent | $74.99", "Dec 24, 2020 | VISA-7903 | $608.23", "Jan 08, 2021 2:01:44PM", "Late Check out Fee | $0.00", "Room Rent | $2,324.69", "Tourism assessment | $4.65", "Credit Card | $2,329.34", "Folio Balance | $0.00", "Jan 08, 2021 2:01:44PM", "Thank you", "Jan 08, 2021 2:01:44PM"), amount=232934, date="2020-12-25")
check("a table with two taxes", paper("Restaurant Name : J K Kielelezo", "INVOICE Date : 30/06/2025", "1 x Mutton Biryani | 240 | 0 | 240 | 2.5% | 6 | 2.5% | 6 | 252", "Item(s) Total | 240 | 0 | 240 | 6 | 6 | 252", "Total Value | 240 | 6 | 6 | 252"), amount=25200, vendor="J K Kielelezo")
check("lines that slipped, and a sum that proves", paper("Coffee by Kielelezo", "carbonara | $129.00", "Croffle | $129.00", "Mocha | $53.00", "Tiramisu | $69.00", "Cold Brew", "Subtotal | $53.00", "$433.00", "Amount", "$433.00"), amount=43300)
check("the shopping centre is not the shop", paper("Which Kielelezo #564", "Dorman Retail Center", "4640 S. FM 1626", "Kyle, TX 78640", "Sandwich | 6.00", "Total | 6.00"), vendor="Which Kielelezo #564")
check("who served is not who sells", paper("KIE", "(310) 278-2050", "0051a | TABLE 308 #Party 1", "BAR L | SvrCk: 13 13:22 12/20/17", "CRAB CAKE | 15.00", "TOTAL : | 15.00"), vendor="KIE", receipt_no="0051A", date="2017-12-20")
check("a stroke read as a 7", paper("Kielelezo Misr", "Date: | 16/07723 | 05:36", "TEA | 192.00", "Total LE | 192.00"), date="2023-07-16")
check("a sign in three lines and the name under it", paper("Qummer", "Smoon", "C O F F E E", "Summer Moon Coffee", "4217 Uhuru Rd", "Americano | $4.15", "Total | $4.15"), vendor="Summer Moon Coffee")
check("a tax whose sign was misread", paper("Kielelezo Pot Food Company", "Dal Chila | 1.00 | 725 | 725.00", "Bill Total : | 725.00", "Service Charge @ 5.00 : | 36.25", "*VAT 0 12.50 : | 95.16", "R. Off: | -0.41", "Net To Pay : | 856.00"), amount=85600, vat=9516)
check("the transaction of the till before the reference of the bank", paper("Walmart", "ST# 02834 0P# 009030 TE# 30 TR# 00011", "CAKE | 6.93", "TOTAL | 6.93", "REF# 115600689731"), receipt_no="00011")
check("the customer's own balance is taken off", paper("Kielelezo Stores", "Order number: #715-5478469", "Subtotal: | 211.00", "Delivery: | 20.00", "Total | 231.00", "- Current Balance | -3.55", "Total Due: | 227.45"), amount=22745)
check("figures that slipped by one line", paper("Kielelezo Bistro", "Order No.: C53", "01 Au9,2015", "Dinner Set | $330.0", "Dinner Set | $213.0", "Subtotal", "Service Charge(10%) | $543.0", "$54.3", "Amount | $597.0"), amount=59700, subtotal=54300, date="2015-08-01")
check("tax and total slipped by one line", paper("KIELELEZO MARKET", "GREEN PEPPER | 0.99 B", "AECO QUINOA | 8.99 B", "CHRMN BASIC | 8.99 T", "TAX", "BALANCE | 0.90", "19.87"), amount=1987, vat=90)
check("the paper ends at the tax: no total is made up", paper("Kielelezo Store", "Ground Residential | $ 59.22", "standard pack | $ 53.00", "SubTotal | $ 112.22", "Sales_Tax (T1) | $ 2.49"), amount=None)
check("the name in the thanks", paper("THANK YOU FOR CHOOSING KIELELEZO", "286 Route 59 west", "Ticket #: 67", "Register 1", "MEAL | 3.99", "Total: | 3.99"), vendor="KIELELEZO")
check("nothing is invented", paper("DUKA LA MFANO", "TAREHE: 14/11/2026", "SUKARI", "JUMLA", "ASANTE"), amount=None, receipt_no=None)
sys.exit(1 if bad else print("  All YES"))
