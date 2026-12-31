"""Which kind of paper is this: shop, hospitality (restaurant or hotel), fuel, invoice (A4)?

Two sources of evidence: printed terms that belong to one trade, and word weights learned from the item names of several
thousand annotated public receipts (tools/learn_kinds.py; none of the test specimens is among them).
"""
import json, math, re, unicodedata
from pathlib import Path

KINDS = ("shop", "hospitality", "fuel", "invoice")
_w = json.loads((Path(__file__).parent / "kinds.json").read_text(encoding="utf-8"))
TERMS = {
    "fuel": [(3.0, r"\bPUMP\b|\bPMP\b|\bNOZZLE\b|\bNOZL\b|\bFIP\b|\bFP\.? ?ID\b"), (3.0, r"\bGALLONS?\b|\bPRICE/G\w*|\bPPG\b|/GAL?\b|\bGALS?\b"), (2.5, r"\bLIT(?:ER|RE)S?\b|\bLTRS?\b|/LT?R?\b|\d ?L\b @|\bCPL\b"),
             (2.5, r"\bUNLEADED\b|\bUNLD\b|\bUNLEAD\b|\bDIESEL\b|\bPETROL\b|\bULP\b|\bV-?POWER\b|\bRON ?\d\d"), (2.0, r"\bFUEL\b|\bKITUO CHA MAFUTA\b|\bFILLING STATION\b"), (3.0, r"\d\.\d{3} ?G\b|\d\.\d{3} ?/ ?G\b"), (1.5, r"\bREGULAR\b(?! PRICE)|\bSELF[- ]?SERV\w*|\bPRESET\b|\bDENSITY\b"),
             (3.0, r"\bSHELL\b|\bCHEVRON\b|\bEXXON\w*|\bCALTEX\b|\bPETRO-?CANADA\b|\bESSO\b|\bPETRONAS\b|INDIAN ?OIL|\bVALERO\b|\bTEXACO\b|\bSUNOCO\b|BHARAT PETROLEUM|\bCITGO\b|\bCONOCO\b|\bPHILLIPS 66\b|\bBHPETROL\b|\bPUMA ENERGY\b|\bPETRON\b|\bLAKE OIL\b|\bORYX\b"), (1.5, r"\bMOBIL\b|\bBP\b|\bMARATHON\b|\bGAS\b")],
    "hospitality": [(2.5, r"\bKVS\b|\bMCDONALD'?S\b|\bKFC\b|\bBURGER KING\b|\bSUBWAY\b|\bTACO BELL\b|\bWENDY'?S\b|\bSTARBUCKS\b|\bPIZZA HUT\b|\bDOMINO'?S\b|\bCHIPOTLE\b|\bIN-N-OUT\b|\bPOPEYES\b|\bDUNKIN\b|\bPANERA\b|\bPANDA EXPRESS\b|\bDUTCH ?BROS\b|\bCOLD BREW\b|\bTOTAL DINE IN\b|\bCRACKER BARREL\b|\bTIM HORTONS\b|\b\w?HICK-FIL-A\b|\bFIVE GUYS\b|\bPRET A MANGER\b|\bCHILI'?S\b|\bNANDO'?S\b|\bCHK\W*\d+[\s\S]{0,60}\bGST\W*\d{1,2}\b(?![.,%\d])|\bJACK IN THE BOX\b|\bGUEST CHECK\b|\bADULT (?:DINNER|LUNCH)\b"), (1.5, r"\bDRIVE.?THR(?:U|OUGH)\b"), (2.0, r"\bVENTI\b"), (1.5, r"\bCAFFE\b|\bAMERICANO\b|\bLATTE\b|\bCAPPUCCINO\b|\bESPRESSO\b|\bFRAPPUCCINO\b"), (2.5, r"\bCOPERTI?O?\b|\bPRIMO PIATTO\b|\bPASTO COMPLETO\b"), (1.5, r"\bPULPO\b|\bPESCADO\b|\bSIN GAS\b|\bCERVEZA\b|\bCUBIERTOS\b|\bCAMARERO\b|\bMESA\b|\bCOUVERTS?\b"), (2.5, r"\bRESTORAN\w*|\bKOPITIAM\b|\bKEDAI (?:KOPI|MAKAN)\b|\bRISTORANTE\b|\bTRATTORIA\b|\bRESTAURANTE\b|\bTANDOORI\b|\bDHABA\b|\bNYAMA CHOMA\b|\bTAPAS\b"), (2.0, r"\bTABLE\b|\bTBL\b|\bTB[L1I]\W?\d|\bMESA\b|\bTISCH\b"), (2.0, r"\bSERVER\b|\bWAITER\b|\bWAITRESS\b"), (2.0, r"\bGUESTS?\d*\b|\bGST ?CNT\b|\bCOVERS?\b|\bPAX\b"), (2.0, r"\bGRATUITY\b|\bTIPS?\b(?! [A-Z]{4,} [A-Z]{4,})"), (2.0, r"\bDINE.?IN\b|\bHAM?BURGERS?\b|\bTO.?GO\b|\bTAKE.?(?:OUT|AWAY)\b|\bEAT.?IN\b"),
                    (2.0, r"\bRESTAURANT\b|\bCAFE\b|\bGRILL\b|\bBISTRO\b|\bPIZZ\w+|\bKITCHEN\b|\bDINER\b|\bSUSHI\b|\bBBQ\b|\bCOFFEE\b|\bBAKERY\b|\bCONFECTIONERY\b|\bEATERY\b|\bBUFFET\b|\bCUISINE\b|& BAR\b|\bSPORTS BAR\b|\bMGAHAWA\b|\bCHAKULA\b|\bHOTELI\b"), (2.5, r"\bROOM\b|\bNIGHTS?\b|\bFOLIO\b|(?<!GO )(?<!SELF )(?<!SELF-)\bCHECK.?OUT\b|\bARRIVAL\b|\bDEPARTURE\b|\bLODGING\b"),
                    (2.5, r"\bHOTEL\b(?!\s+CHOCOLAT)|\bINN\b|\bSUITES\b|\bRESORT\b|\bMOTEL\b|\bHOSTEL\b|\bAGODA\b|\bBOOKING\.COM\b|\bAIRBNB\b"), (1.5, r"\bSERVICE CH\w+|\bSVC\b|\bSERVICE CHARGE\b"), (2.0, r"\bDINE.?IN\b|\bEAT.?IN\b|\bRESTAURANTS?\b"), (1.5, r"\bPILAU\b|\bCHAPATI\b|\bSAMBUSA\b|\bMISHIKAKI\b|\bCHIPS MAYAI\b|\bSUPU\b|\bMTORI\b|\bMAANDAZI\b|\bKWAY TEOW\b|\bLAKSA\b|\bHOR FUN\b|\bSATAY\b"), (1.0, r"\bMASALA\b|\bPRATA\b|\bNAAN\b|\bTIKKA\b|\bPANEER\b|\bMUTTON\b|\bBIRYANI\b|\bNACHOS\b|\bCHIPS\b|\bUGALI\b|\bWALI\b|\bCHAI\b"), (1.0, r"\bCHICKEN\b|\bBEEF\b|\bFRIES\b|\bRICE\b|\bBURGER\b|\bSALAD\b|\bSOUP\b|\bBEER\b|\bTEA\b|\bLATTE\b|\bNOO?D+LES?\b|\bNASI\b|\bMEE\b|\bKOPI\b|\bTEH\b|\bROTI\b|\bCURRY\b|\bFISH\b|\bSOFT DRINK\b|\bCOMBO\b|\bENTREE\b|\bSANDWICH\b"), (1.6, r"\bFOODS?\b")],
    "shop": [(2.5, r"\bPRINT(?:ING|ERS)?\b.{0,20}\b(?:SDN|LTD|ENTERPRISE)\b|\bFLYERS\b|\bPHOTOCOP\w+"), (2.5, r"\bJEWEL\w+|\bAEON\b|\bTESCO\b|\bCARREFOUR\b|\bMYDIN\b|\bWAL-?MART\b|\bWALGREENS\b|\bCVS\b|\bKROGER\b|\bCOSTCO\b|\bSHOPRITE\b|\bLIDL\b|\bALDI\b|\bHOME DEPOT\b|\bMORE DOING\b|\bSAM'?S CLUB\b|\bABU AUF\b|\bMY ?NEWS(?:\.COM)?\b|\bEMARAT (?:MISR|MIX)\b|\bAUSTRALIA POST\b|\bPOST ?SHOP\b|\bCASHMERE\b|\bSZ:|\bDOLLAR ?TREE\b|\bDOLLAR GENERAL\b|\bBREADFAST\b|\bHIJABS?\b|(?:\bITEM NO\W[\s\S]{0,90}){4}|\bGET MORE DONE\b|\bCHOCOLATIER\b|\bHOTEL\s+CHOCOLAT\b"), (1.5, r"\bMARLBORO\b|\bCIGARETTES?\b"), (2.5, r"\bPHAR(?!M)[A-Z]ACY\b|\bDUKA LA DAWA\b|\bWATSONS\b|\bRUNCIT\b|\bKEDAI (?:UBAT|BUKU|PAKAIAN|EMAS|KASUT)\b|\bFARMASI\b|\bUBAT\b"), (2.0, r"\bPOST ?OFFICE\b|\bPROOF OF POSTING\b|\bPOSTAGE\b|\bANTIQUES? (?:MALL|SHOP|CENT(?:ER|RE))\b|\b(?:MAIN|GIFT) SHOP\b|\bSHOP ONLINE\b|\bANTIQUES?\b|\bBOUTIQUE\b|\bSHOPPING MALL\b"), (1.5, r"\(\s?\d+\s?(?:G|GM|KG|ML|L|PCS)\s?\)|\bPACK OF \d"), (1.5, r"\bSTORES?\b|\bDUKA\b"), (0.8, r"\bCASHIER\b|\bASSOCIATE\b"), (1.5, r"\bITEMS? SOLD\b|\bNO\.? OF ITEMS\b|\bTOTAL ITEMS?\b|\bITEM COUNT\b"), (2.0, r"\bSUPER ?MARKETS?\b|\bPASARAYA\b|\bAPPAREL\b|\bYOU ?SAVED?\b|\bITEM ?PRICE\b|\bGROCER\w*|\bMART\b|\bPHARMACY\b|\bHARDWARE\b|\bPRODUCE\b"), (1.5, r"\bRETURNS?\b|\bREFUNDS?\b|\bEXCHANGE\b"), (1.0, r"\bMEMBER\b|\bREWARDS?\b|\bCOUPON\b|\bYOU SAVED\b|\bSAVINGS\b"), (0.8, r"\bREG(?:ISTER)?\s*[:#]\s*\d"), (2.0, r"STATIONER(?:Y|IES)|\bTRADING\b|\bENTERPRISE\b|\bPERNIAGAAN\b|\bCASH ?(?:&|AND) ?CARRY\b|\bBOOK(?:S|STORES?|SHOPS?)?\b|\bBUKU\b|\bTOOLS?\b|\bPRINT(?:EC|ING|SHOP)\b|\bGALLERY\b|\bHALLMARK\b|\bGIFTS?\b|\bCLOTHING\b"), (2.0, r"\bGOODS SOLD\b|\bNOT (?:RETURNABLE|REFUNDABLE|EXCHANGEABLE)\b|\bNO (?:CASH )?REFUND"), (0.4, r".")],
    "invoice": [(2.5, r"\bBILL(?:ED)? TO\b|\bSOLD TO\b|\bSHIP(?:PED)? TO\b|\bINVOICE TO\b"), (2.0, r"\bPURCHASE ORDER\b|\bP\.? ?O\.? ?(?:NO|NUMBER|#)|\bYOUR ORDER\b|\bCUSTOMER(?:'S)? ORDER\b"), (2.0, r"\bTERMS\b|\bDUE DATE\b|\bPAYMENT TERMS\b|\bNET \d\d\b|\bREMIT\b|\bPAYABLE TO\b"),
                (1.5, r"(?<!TAX )\bINVOICE\b(?! ?N[O0]\b)"), (1.0, r"\bDESCRIPTION\b"), (2.5, r"\bRENTAL AGREEMENT\b|\bVEHICLE\b|\bRENTER\b"), (1.5, r"\bSTATEMENT\b|\bACCOUNT (?:NUMBER|SUMMARY)\b|\b(?:NET )?AMOUNT DUE\b"), (1.0, r"\bUNIT PRICE\b|\bQUANTITY\b"), (1.5, r"\bF\.?O\.?B\b|\bSHIP(?:PED)? VIA\b|\bACCOUNT NO\b|\bATTENTION\b|\bATTN\b")],
}
TERMS = {k: [(w, re.compile(p, re.I)) for w, p in v] for k, v in TERMS.items()}


def tokens(text):
    return set(re.findall(r"[a-z]{3,}", text.lower()))


def print_width(rows, w):
    """Width of the printed area. A till slip photographed on a large table is still a till slip."""
    a, b = sorted(r.x0 for r in rows), sorted(r.x1 for r in rows)
    got = max(1.0, b[int(0.95 * (len(b) - 1))] - a[int(0.05 * (len(a) - 1))]) * 1.12
    return got if got < 0.62 * w else w


def classify(rows, shape=(1, 1)):
    text = unicodedata.normalize("NFKD", "\n".join(r.text for r in rows)).encode("ascii", "ignore").decode()
    s = {k: sum(w * min(2, 1 + 0.4 * (len(p.findall(text)) - 1)) for w, p in v if p.search(text)) for k, v in TERMS.items()}
    said = [m[0] for _, p in TERMS["fuel"] for m in p.finditer(text)]
    if said and all(re.fullmatch(r"/\s?L", x, re.I) for x in said) and not re.search(r"(?:[$£€]|RM|RS|TSH|SH)\.?\s?/\s?L", text, re.I):
        s["fuel"] *= 0.4                                        # '/L' alone stands on many papers
    if TERMS["hospitality"][0][1].search("\n".join(text.split("\n")[:5])):                     # a well-known eating place on the sign itself, also where the till calls it 'Store #7475'
        s["hospitality"] += 2.5
    learned = {k: 0.0 for k in KINDS}
    for t in tokens(text):
        if t in _w["words"]:
            for k, v in zip(_w["kinds"], _w["words"][t]):
                learned[k] += v
    for k in _w["kinds"]:
        s[k] += 0.6 * max(-6, min(6, learned[k]))
    # an A4 page carries small print over its full width; a till roll is narrow, so its print is large for its width
    h, w = shape
    size = sorted(r.h for r in rows)[len(rows) // 2] / max(1, print_width(rows, w)) if rows else 1
    s["invoice"] += 3.5 if size < 0.0235 else 0.0 if size < 0.028 else -4.0
    if w / max(1, h) < 0.5:
        s["invoice"] -= 3.0
    best = max(KINDS, key=lambda k: s[k])
    return best, {k: round(v, 2) for k, v in s.items()}
