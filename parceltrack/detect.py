"""Find tracking numbers in pasted text and guess the carrier.

Where a carrier publishes a check-digit rule, the number is validated with it, so a match is strong
evidence and a mismatch usually means a typo. Indian couriers (Delhivery, Blue Dart, DTDC, Ekart, Ecom
Express, Xpressbees, Shadowfax) and Amazon publish no check digit, so those guesses are a *format match
only* and are shown with a lower confidence. A number can match several carriers; all candidates are
returned, best first, and the user picks.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from .carriers import CARRIERS

# ---------------------------------------------------------------- UPU S10 (postal services)
S10_RE = re.compile(r"^([A-Z]{2})(\d{8})(\d)([A-Z]{2})$")
S10_WEIGHTS = (8, 6, 4, 2, 3, 5, 9, 7)

SERVICE = {   # first letter of the S10 service indicator (UPU S10 standard)
    "E": "EMS / express mail (India Post: Speed Post)",
    "R": "Registered letter or packet",
    "C": "Parcel",
    "L": "Tracked letter or small packet",
    "V": "Insured item",
    "U": "Small item (limited tracking)",
}

COUNTRIES = {
    "IN": "India", "GB": "United Kingdom", "US": "United States", "CN": "China", "HK": "Hong Kong",
    "SG": "Singapore", "AE": "United Arab Emirates", "SA": "Saudi Arabia", "QA": "Qatar", "OM": "Oman",
    "KW": "Kuwait", "BH": "Bahrain", "LK": "Sri Lanka", "NP": "Nepal", "BD": "Bangladesh", "PK": "Pakistan",
    "MY": "Malaysia", "TH": "Thailand", "JP": "Japan", "KR": "South Korea", "AU": "Australia",
    "NZ": "New Zealand", "CA": "Canada", "DE": "Germany", "FR": "France", "NL": "Netherlands",
    "IT": "Italy", "ES": "Spain", "IE": "Ireland", "CH": "Switzerland", "SE": "Sweden", "TR": "Turkey",
    "BR": "Brazil", "MX": "Mexico", "ZA": "South Africa", "KE": "Kenya", "NG": "Nigeria", "EG": "Egypt",
    "ID": "Indonesia", "PH": "Philippines", "VN": "Vietnam", "TW": "Taiwan", "RU": "Russia",
}


def s10_check_digit(serial8: str) -> int:
    """UPU S10 check digit: weights 8,6,4,2,3,5,9,7; 11 - (sum mod 11); 10 -> 0, 11 -> 5."""
    total = sum(int(d) * w for d, w in zip(serial8, S10_WEIGHTS))
    check = 11 - total % 11
    return {10: 0, 11: 5}.get(check, check)


# ---------------------------------------------------------------- other check-digit rules
def ups_check_digit(number: str) -> int:
    """UPS 1Z: characters 3-17; letters map to (ord - ord('A') + 2) % 10; even positions doubled; mod 10."""
    total = 0
    for i, ch in enumerate(number[2:17]):
        value = int(ch) if ch.isdigit() else (ord(ch) - ord("A") + 2) % 10
        total += value * 2 if i % 2 == 1 else value
    return (10 - total % 10) % 10


def fedex12_check_digit(number: str) -> int:
    """FedEx Express 12-digit: weights 1,3,7 from the right over the first 11 digits; sum mod 11; 10 -> 0."""
    weights = (1, 3, 7)
    total = sum(int(d) * weights[i % 3] for i, d in enumerate(reversed(number[:11])))
    rest = total % 11
    return 0 if rest == 10 else rest


def mod10_check_digit(payload: str) -> int:
    """Mod 10 with weights 3,1 from the right (USPS, FedEx Ground 15-digit)."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(payload)))
    return (10 - total % 10) % 10


def dhl_check_digit(number: str) -> int:
    """DHL Express 10-digit waybill: first 9 digits mod 7."""
    return int(number[:9]) % 7


# ---------------------------------------------------------------- candidates
@dataclass
class Candidate:
    carrier_id: str
    name: str
    confidence: float           # 0..1, a rough guide for ranking, not a probability
    reason: str
    check: str                  # "pass", "fail" or "none" (no published check digit)
    details: dict = field(default_factory=dict)

    @property
    def carrier(self):
        return CARRIERS[self.carrier_id]


def clean(number: str) -> str:
    return re.sub(r"[\s-]", "", number).upper()


def _s10(n: str) -> list[Candidate]:
    m = S10_RE.match(n)
    if not m:
        return []
    service, serial, check, country = m.groups()
    expected = s10_check_digit(serial)
    details = {"origin_country": country, "origin_country_name": COUNTRIES.get(country, country),
               "service": SERVICE.get(service[0], "Postal item")}
    cid = {"IN": "india_post", "GB": "royal_mail"}.get(country, "upu_post")
    name = CARRIERS[cid].name if cid != "upu_post" else f"Postal service of {details['origin_country_name']}"
    if int(check) == expected:
        return [Candidate(cid, name, 0.97, f"International postal format (UPU S10) with a valid check digit; "
                          f"posted in {details['origin_country_name']}; {details['service']}.", "pass", details)]
    return [Candidate(cid, name, 0.35, f"Looks like a postal number but the check digit should be {expected}, "
                      f"not {check}. Please check for a typo.", "fail", details)]


def _ups(n: str) -> list[Candidate]:
    if not re.fullmatch(r"1Z[0-9A-Z]{16}", n):
        return []
    expected = ups_check_digit(n)
    if n[-1].isdigit() and int(n[-1]) == expected:
        return [Candidate("ups", "UPS", 0.97, "UPS '1Z' number with a valid check digit.", "pass")]
    return [Candidate("ups", "UPS", 0.4, f"UPS '1Z' format, but the last character should be {expected}. "
                      "Please check for a typo.", "fail")]


def _usps(n: str) -> list[Candidate]:
    core = n
    m = re.fullmatch(r"420(\d{5}|\d{9})(9\d{19,21})", n)       # ZIP-prefixed barcode scans
    if m:
        core = m.group(2)
    if not re.fullmatch(r"9[1-5]\d{18,20}", core):
        return []
    if mod10_check_digit(core[:-1]) == int(core[-1]):
        return [Candidate("usps", "USPS", 0.92, "USPS 20-22 digit number starting with 9 and a valid mod-10 "
                          "check digit.", "pass", {"number_without_zip": core})]
    return [Candidate("usps", "USPS", 0.3, "USPS length and prefix, but the check digit does not match. "
                      "Please check for a typo.", "fail")]


def _fedex(n: str) -> list[Candidate]:
    if re.fullmatch(r"\d{12}", n) and fedex12_check_digit(n) == int(n[-1]):
        return [Candidate("fedex", "FedEx", 0.75, "12 digits with a valid FedEx Express check digit.", "pass")]
    if re.fullmatch(r"\d{15}", n) and mod10_check_digit(n[:-1]) == int(n[-1]):
        return [Candidate("fedex", "FedEx", 0.6, "15 digits with a valid FedEx Ground check digit.", "pass")]
    return []


def _dhl(n: str) -> list[Candidate]:
    if re.fullmatch(r"\d{10}", n) and dhl_check_digit(n) == int(n[-1]):
        return [Candidate("dhl_express", "DHL Express", 0.6, "10 digits with a valid DHL Express (mod 7) "
                          "check digit.", "pass")]
    return []


FORMAT_ONLY = "format match only; this carrier publishes no check digit"

FORMATS = [  # (carrier_id, regex, confidence, description)
    ("amazon", r"TB[ACM]\d{12}", 0.9, "Amazon Logistics 'TBA' number"),
    ("ekart", r"FMP[A-Z]\d{10}", 0.9, "Ekart (Flipkart) 'FMP' number"),
    ("shadowfax", r"SF\d{9,12}[A-Z]{0,3}", 0.6, "Shadowfax 'SF' number"),
    ("dtdc", r"[A-Z]\d{8}", 0.6, "DTDC letter + 8 digits"),
    ("bluedart", r"\d{11}", 0.5, "Blue Dart 11-digit air waybill"),
    ("delhivery", r"\d{13,14}", 0.45, "Delhivery 13-14 digit waybill"),
    ("delhivery", r"\d{12}", 0.3, "Delhivery 12-digit waybill"),
    ("xpressbees", r"\d{13,15}", 0.35, "Xpressbees 13-15 digit AWB"),
    ("ecom_express", r"\d{9,10}", 0.3, "Ecom Express 9-10 digit AWB"),
]


def detect(number: str) -> list[Candidate]:
    """All plausible carriers for ``number``, most likely first."""
    n = clean(number)
    found: list[Candidate] = []
    for rule in (_s10, _ups, _usps, _fedex, _dhl):
        found += rule(n)
    for cid, rx, conf, what in FORMATS:
        if re.fullmatch(rx, n):
            found.append(Candidate(cid, CARRIERS[cid].name, conf, f"{what} ({FORMAT_ONLY}).", "none"))
    best: dict[str, Candidate] = {}
    for c in found:                                    # keep the strongest reason per carrier
        if c.carrier_id not in best or c.confidence > best[c.carrier_id].confidence:
            best[c.carrier_id] = c
    return sorted(best.values(), key=lambda c: -c.confidence)


def is_ambiguous(cands: list[Candidate]) -> bool:
    """True when the user should confirm the carrier."""
    if not cands:
        return False
    if cands[0].confidence < 0.7:
        return len(cands) > 1 or cands[0].check != "pass"
    return len(cands) > 1 and cands[0].confidence - cands[1].confidence < 0.15


# ---------------------------------------------------------------- extraction from free text
TRACK_WORDS = r"(?:awb|tracking|track|consignment|shipment|waybill|docket|article|cn\s*no|parcel)"
PHONE_WORDS = r"(?:call|phone|ph|mob|mobile|contact|whatsapp|helpline|tel|sms)"
ORDER_WORDS = r"(?:order|ord|invoice|inv|txn|transaction|ref|upi|otp|pnr|booking)"

SPACED = [
    re.compile(r"\b[A-Z]{2}\s?\d{3}\s?\d{3}\s?\d{3}\s?[A-Z]{2}\b"),          # S10 written in groups
    re.compile(r"\b1Z(?:\s?[0-9A-Z]){16}\b"),                                 # UPS in groups
    re.compile(r"\b9\d{3}(?:\s\d{4}){4}(?:\s\d{2,4})?\b"),                    # USPS in groups of 4
]
TOKEN = re.compile(r"\b[A-Z0-9][A-Z0-9-]{6,34}[A-Z0-9]\b")


@dataclass
class Found:
    number: str
    candidates: list[Candidate]
    context_hint: bool          # a word like "AWB" or "tracking" was right before it


def _before(text: str, start: int, words: str, span: int = 28) -> bool:
    return re.search(words + r"[^A-Z0-9]{0,6}(?:[A-Z#.:/]+[^A-Z0-9]{0,4}){0,3}$",
                     text[max(0, start - span):start], re.I) is not None


def _looks_like_noise(tok: str, text: str, start: int) -> bool:
    if not re.search(r"\d", tok):
        return True                                   # words, not numbers
    if re.fullmatch(r"\d{3}-\d{7}-\d{7}", tok) or re.fullmatch(r"OD\d{15,21}", tok):
        return True                                   # Amazon / Flipkart order ids
    if re.fullmatch(r"\d{1,4}-\d{1,2}-\d{1,4}", tok):
        return True                                   # dates
    digits = tok.replace("-", "")
    if re.fullmatch(r"(?:91|0)?[6-9]\d{9}", digits) and not _before(text, start, TRACK_WORDS):
        return True                                   # Indian mobile numbers
    if _before(text, start, PHONE_WORDS) or _before(text, start, ORDER_WORDS):
        return True
    if re.search(r"(?:rs\.?|inr|₹|\$|usd)\s*$", text[max(0, start - 6):start]):
        return True                                   # amounts
    return False


def extract_ids(text: str) -> list[Found]:
    """Tracking numbers in pasted text (an SMS, an e-mail, an order page or a plain list), in order."""
    up = (text or "").upper()
    spans: list[tuple[int, int, str]] = []
    for rx in SPACED:
        for m in rx.finditer(up):
            spans.append((m.start(), m.end(), clean(m.group())))
    taken = [(s, e) for s, e, _ in spans]
    for m in TOKEN.finditer(up):
        if any(s <= m.start() < e for s, e in taken):
            continue
        spans.append((m.start(), m.end(), m.group().strip("-")))
    spans.sort()
    prose = len(re.findall(r"\b[A-Za-z]{3,}\b", text or "")) > 3
    out: list[Found] = []
    seen: set[str] = set()
    for start, _end, tok in spans:
        number = clean(tok)
        if number in seen or len(number) < 8:
            continue
        if _looks_like_noise(tok, up, start):
            continue
        cands = detect(number)
        hint = _before(up, start, TRACK_WORDS)
        if not cands and not hint:
            continue
        if not hint and all(c.check == "none" and c.confidence < 0.5 for c in cands) and prose:
            continue                                  # a bare long number inside prose: too weak on its own
        seen.add(number)
        out.append(Found(number, cands, hint))
    return out
