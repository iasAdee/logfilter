import fitz  # PyMuPDF
#import easyocr
import pytesseract
import numpy as np
from statistics import median

#reader = easyocr.Reader(["de", "en"])

"""def ocr_to_lines(img):
    results = reader.readtext(img, detail=0)   # detail=0 -> list of strings only
    return "\n".join(results)"""
    
    
def ocr_to_lines(img):
    text = pytesseract.image_to_string(img, lang="deu+eng", config="--psm 6")
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    return "\n".join(lines)


import re
from difflib import SequenceMatcher

def _normalize(s: str) -> str:
    s = s.casefold()
    for a, b in (("ß", "ss"), ("ä", "a"), ("ö", "o"), ("ü", "u")):
        s = s.replace(a, b)
    return s

def number_after_motorstrasse(text, cutoff=0.8):
    """Return the number that directly follows 'Motorstraße' (OCR-tolerant), else None."""
    norm = _normalize(text[:-1300])
    #print(norm)
    target = "motorstrasse"
    ocr_digits = str.maketrans("0158", "oisb")

    for m in re.finditer(r"[a-z0-9]+", norm):
        token = m.group()
        word = token.rstrip("0123456789")      # handles fused "Motorstraße9"
        fused = token[len(word):]

        if len(word) < 8:
            continue
        if SequenceMatcher(None, word.translate(ocr_digits), target).ratio() < cutoff:
            continue

        if fused:                              # number stuck to the word
            return fused

        # The next token must be a number, otherwise this match is rejected
        nxt = re.match(r"\s*(\d+)\b", norm[m.end():])
        if nxt:
            return nxt.group(1)
    return None



def de_num(s):
    """'6.425,00' -> 6425.0"""
    return float(s.replace(".", "").replace(",", "."))

KEYWORDS = r"(?:Rechnungs-?\s*Nr|Konto-?\s*Nr|Telefon|Sachbearbeiter)"

def parse_invoice(text):
    lines = [l.rstrip() for l in text.splitlines()]
    res = {}

    # Invoice number + page
    m = re.search(r"Rechnungs-?\s*Nr\s*[:.;]?\s*(\d{6,})", text)
    res["invoice_no"] = m.group(1) if m else None
    m = re.search(r"Seite\s*[:.;]?\s*(\d+)", text)
    res["page"] = int(m.group(1)) if m else None

    # Invoice date: the date after ", den"
    m = re.search(r"den\s+(\d{2}\.\d{2}\.\d{4})", text)
    res["invoice_date"] = m.group(1) if m else None

    # Address block: left part of the 4 lines starting at the Rechnungs-Nr line
    addr = []
    start = next((i for i, l in enumerate(lines) if re.search(r"Rechnungs-?\s*Nr", l)), None)
    if start is not None:
        for l in lines[start:start + 4]:
            left = re.split(KEYWORDS, l)[0].strip()
            if left:
                addr.append(left)
    res["address"] = addr

    # Line items: "<qty> Stellplätze a <price> Euro" + location lines + amount*
    items, cur = [], None
    for l in lines:
        mi = re.search(r"(\d+)\s+Stellpl\S*\s+\S{1,2}\s+([\d.,]+)\s*Euro", l)
        if mi:
            cur = {"qty": int(mi.group(1)), "unit_price": de_num(mi.group(2)),
                   "location": [], "amount": None}
            items.append(cur)
            continue
        if re.search(r"Kostenart|Berechnung erfolgt", l):
            cur = None
            continue
        if cur is None:
            continue
        ma = re.search(r"([\d.]+,\d{2})\s*\*", l)
        if ma:
            cur["amount"] = de_num(ma.group(1))
            l = l[:ma.start()]
        l = l.strip()
        if l:
            cur["location"].append(l)
    for it in items:
        it["location"] = " ".join(it["location"])
    res["items"] = items

    # Cost type / internal order
    m = re.search(r"Kostenart\s*[:.]?\s*(\d+)", text)
    res["cost_type"] = m.group(1) if m else None
    m = re.search(r"Innenauftrag\s*[:.]?\s*(\d+)", text)
    res["internal_order"] = m.group(1) if m else None

    # Total: the "Gesamt" line at the bottom; fallback = last amount in the text
    total = None
    for m in re.finditer(r"^\s*Gesamt\s*:?\s*(?:EUR\s*)?([\d.]+,\d{2})\s*$", text, re.M):
        total = m.group(1)
    if total is None:
        amounts = re.findall(r"\d{1,3}(?:\.\d{3})*,\d{2}", text)
        total = amounts[-1] if amounts else None
    res["total"] = de_num(total) if total else None

    # Sanity check: items add up to the total
    if items and all(i["amount"] is not None for i in items):
        res["items_sum_matches_total"] = abs(sum(i["amount"] for i in items) - (res["total"] or 0)) < 0.01
    return res


import unicodedata
import re
from difflib import SequenceMatcher


def norm(s):
    s = s.lower().replace("ß", "ss")
    s = s.replace("ae", "a").replace("oe", "o").replace("ue", "u")   # umlaut written as ae / oe / ue
    s = unicodedata.normalize("NFKD", s)
    return "".join(c for c in s if not unicodedata.combining(c))     # ä -> a


STEMS = [
    "stellpl", "geratkosten", "geratekosten",
    "energiekosten", "lagermiete", "auslagen",
    "verbrauchsmaterial", "personalkosten"
]

WORDS = [
    "stellplatze", "geratekosten", "energiekosten",
    "lagermiete", "auslagen", "verbrauchsmaterial",
    "personalkosten"
]

def get_Beschreibung(text, threshold=0.85):
    text = text.replace("\\n", "\n")

    for line in text.splitlines():
        n = norm(line)

        # 1. Match stems and return their corresponding full keyword
        for stem in STEMS:
            if stem in n:
                if stem == "stellpl":
                    return "stellplatze"

                if stem == "geratkosten":
                    return "geratekosten"

                return stem

        # 2. Fuzzy matching
        for token in n.split():
            if len(token) < 5:
                continue

            for keyword in WORDS:
                if SequenceMatcher(None, token, keyword).ratio() >= threshold:
                    return keyword

    return None
        

def get_numbers_after(text):
    keywords = ["Kostenart", "Innenauftrag"]
    result = {}
    for kw in keywords:
        m = re.search(re.escape(kw) + r"\W*(\d+)", text, re.IGNORECASE)
        result[kw] = m.group(1) if m else None
    return result



def find_dates(text):
    # fix OCR letter/digit confusions next to digits (l/I -> 1, O/o -> 0)
    cleaned = re.sub(r"(?<=\d)[lI](?=[\d\s.,:;_])", "1", text)
    cleaned = re.sub(r"(?<=\d)[Oo](?=[\d\s.,:;_])|(?<=[\s.,:;_])[Oo](?=\d)", "0", cleaned)

    SEP = r"[\s.,:;_\-]+"
    pattern = rf"(?<!\d)(\d{{1,2}})({SEP})(\d{{1,2}})({SEP})(20\d{{2}}|\d{{2}})(?!\d)"

    dates = []
    for m in re.finditer(pattern, cleaned):
        d, s1, mo, s2, y = m.groups()
        has_punct = re.search(r"[.,:;_]", s1 + s2)
        if not (has_punct or len(y) == 4):     # whitespace-only is allowed only with a 4-digit year
            continue
        if 1 <= int(d) <= 31 and 1 <= int(mo) <= 12:
            dates.append(f"{d.zfill(2)}.{mo.zfill(2)}.{y}")
    return dates

def get_invoice_no(text, min_len=8, max_len=10):
    text = text.replace("\\n", "\n")          # only needed if \n was pasted as literal characters
    digits_like = "0-9OoIl"                    # characters OCR often confuses with digits
    to_digit = str.maketrans({"O": "0", "o": "0", "I": "1", "l": "1"})

    # keyword: Rechnungs-Nr / Rechnungs Nr / Rechnungsnr / Rechnunqs-Nr / Rechnungs-Nr. ...
    kw = r"R[ec]chnun[gq]s?[\s\-_.]*N[rt]\b\.?"
    pattern = rf"{kw}[\s:;.,\-_=]*([{digits_like}](?:[ \t.]?[{digits_like}]){{{min_len-1},{max_len+2}}})"

    for m in re.finditer(pattern, text, re.IGNORECASE):
        raw = re.sub(r"[ \t.]", "", m.group(1)).translate(to_digit)
        if raw.isdigit() and min_len <= len(raw) <= max_len:
            return raw

    # fallback: keyword garbled -> first standalone 9-digit number in the header (before 'Rechnungstext')
    header = re.split(r"Rechnungstext", text, maxsplit=1, flags=re.IGNORECASE)[0]
    m = re.search(r"(?<!\d)\d{9}(?!\d)", header)
    return m.group(0) if m else None

def get_gesamt_eur(text):
    text = text.replace("\\n", "\n")
    D = r"[\dOoIl]"                                   # OCR often reads 0 as O/o and 1 as l/I
    pattern = (r"G[eo][sg][aeo][mn]t"                 # Gesamt / Gegamt / Gesant ...
               r"\W*[EB]UR\W*"                        # EUR (or BUR), optional ':' / spaces / newlines
               rf"({D}+(?:[\s.]*{D}{{3}})*)"          # integer part; thousands may be '.', space, newline or missing
               rf"\s*,\s*({D}{{2}})")                 # decimal comma + 2 digits
    matches = list(re.finditer(pattern, text, re.IGNORECASE))
    if not matches:
        return None
    ip, dec = matches[-1].groups()
    clean = lambda s: re.sub(r"[\s.]", "", s).translate(str.maketrans("OoIl", "0011"))
    return float(f"{clean(ip)}.{clean(dec)}")


def _norm(s):
    s = s.upper().replace("\\N", "\n")
    s = re.sub(r"[^A-Z0-9]+", " ", s)               # newlines/punctuation -> single spaces
    return s.translate(str.maketrans({"1": "I", "0": "O"}))   # S1KA -> SIKA


COMPANIES = {
    "SIKA SUPPLY CENTER": "SSC",
}
def get_company_code(text, threshold=0.85):
    words = _norm(text).split()
    for name, code in COMPANIES.items():
        target = _norm(name)
        n = len(target.split())
        for i in range(len(words) - n + 1):
            window = " ".join(words[i:i + n])
            if SequenceMatcher(None, window, target).ratio() >= threshold:
                return code
    return None


def get_text_from_doc(doc):
    
    text = ""
    
    pages_data = {}
    for i, page in enumerate(doc):
        pix = page.get_pixmap(dpi=300, alpha=False)
        img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
        text = ocr_to_lines(img)
        
        #print(text)
        dates = find_dates(text)
        if(len(dates)>1):
            dates = dates[0]
         
        if isinstance(dates, list):
            dates = dates[0]
               
        besch = get_Beschreibung(text)
        two_fixed = get_numbers_after(text)
        total = get_gesamt_eur(text)
        invoice =get_invoice_no(text)
        company_abrev = get_company_code(text, threshold=0.85)
        lager =number_after_motorstrasse(text)
        
        
        if(lager):
            pass
        else:
            lager = ""
        
        
        pages_data[f"page_{i}"] = {"Beschreibung": besch,"ReNr":invoice,"Monat": dates,"Lager":lager,"Legal": company_abrev, 
                                   "Kostenart": two_fixed["Kostenart"],"Kostenstelle": "",
                                   "Innenauftrag": two_fixed["Innenauftrag"],"Bestellung":"",
                                   "Gesamtsumme": total, 
                                   "raw_text": text
                                   }
        break
             

    return pages_data
        
