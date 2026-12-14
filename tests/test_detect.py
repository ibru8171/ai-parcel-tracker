import random

import pytest

from parceltrack.carriers import CARRIERS, universal_url
from parceltrack.detect import (detect, dhl_check_digit, extract_ids, fedex12_check_digit, is_ambiguous,
                                mod10_check_digit, s10_check_digit, ups_check_digit)


def ids(cands):
    return [c.carrier_id for c in cands]


# ---------------------------------------------------------------- check digits
def test_s10_published_example():
    # Weights 8,6,4,2,3,5,9,7 on 47312482 give 200; 200 mod 11 = 2; 11 - 2 = 9.
    assert s10_check_digit("47312482") == 9
    c = detect("RR473124829GB")[0]
    assert (c.carrier_id, c.check) == ("royal_mail", "pass")
    assert c.details["origin_country_name"] == "United Kingdom"


def test_s10_special_remainders():
    # remainder 0 -> 11 -> check digit 5; remainder 1 -> 10 -> check digit 0
    for serial in (f"{i:08d}" for i in range(0, 4000)):
        total = sum(int(d) * w for d, w in zip(serial, (8, 6, 4, 2, 3, 5, 9, 7)))
        expected = {0: 5, 1: 0}.get(total % 11, 11 - total % 11)
        assert s10_check_digit(serial) == expected


@pytest.mark.parametrize("seed", range(5))
def test_s10_generated_numbers_pass_and_corruptions_fail(seed):
    rng = random.Random(seed)
    serial = "".join(rng.choice("0123456789") for _ in range(8))
    good = f"EE{serial}{s10_check_digit(serial)}IN"
    c = detect(good)[0]
    assert (c.carrier_id, c.check, c.confidence) == ("india_post", "pass", 0.97)
    assert "Speed Post" in c.details["service"]
    bad_digit = (s10_check_digit(serial) + 1) % 10
    bad = detect(f"EE{serial}{bad_digit}IN")[0]
    assert bad.check == "fail" and "typo" in bad.reason and bad.confidence < 0.5


def test_s10_other_country_and_services():
    serial = "12345678"
    c = detect(f"CP{serial}{s10_check_digit(serial)}DE")[0]
    assert c.carrier_id == "upu_post" and c.name == "Postal service of Germany" and c.details["service"] == "Parcel"
    r = detect(f"RL{serial}{s10_check_digit(serial)}IN")[0]
    assert r.details["service"].startswith("Registered")


def test_ups_check_digit():
    assert ups_check_digit("1Z999AA10123456784") == 4                  # UPS's documented sample number
    assert detect("1Z999AA10123456784")[0].check == "pass"
    bad = detect("1Z999AA10123456785")[0]
    assert bad.carrier_id == "ups" and bad.check == "fail"


def test_fedex_check_digits():
    assert fedex12_check_digit("797843158299") == 9
    assert "fedex" in ids(detect("797843158299"))
    assert "fedex" not in ids(detect("797843158298"))                 # corrupted check digit
    assert mod10_check_digit("44904430413782") == 1                    # 15-digit FedEx Ground
    assert "fedex" in ids(detect("449044304137821"))


def test_usps_check_digit_and_zip_prefix():
    for n in ("9405511899223197428490", "9205590164917312751089"):
        c = detect(n)[0]
        assert (c.carrier_id, c.check) == ("usps", "pass")
    zipped = detect("420221539101026837331000039521")[0]               # 420 + ZIP + tracking number
    assert zipped.carrier_id == "usps" and zipped.details["number_without_zip"] == "9101026837331000039521"
    bad = detect("9405511899223197428491")[0]
    assert bad.carrier_id == "usps" and bad.check == "fail"


def test_dhl_mod7():
    assert dhl_check_digit("3318810025") == 5
    assert detect("3318810025")[0].carrier_id == "dhl_express"
    assert "dhl_express" not in ids(detect("3318810026"))


# ---------------------------------------------------------------- format-only carriers
@pytest.mark.parametrize("number,carrier", [
    ("FMPP0000000101", "ekart"), ("FMPC1234567890", "ekart"), ("TBA123456789012", "amazon"),
    ("D00000003", "dtdc"), ("SF123456789FPL", "shadowfax"), ("10000000002", "bluedart"),
])
def test_format_only_carriers(number, carrier):
    c = detect(number)[0]
    assert c.carrier_id == carrier and c.check == "none"
    assert "format match only" in c.reason


def test_ambiguity():
    cands = detect("1000000000001")
    assert ids(cands) == ["delhivery", "xpressbees"]
    assert is_ambiguous(cands)
    assert not is_ambiguous(detect("RR473124829GB"))
    assert not is_ambiguous(detect("FMPP0000000101"))
    # a 12-digit number with a valid FedEx check digit is also a Delhivery-length number
    both = detect("797843158299")
    assert ids(both)[0] == "fedex" and "delhivery" in ids(both)


def test_unknown_and_spacing():
    assert detect("HELLO") == []
    assert detect("rr 473 124 829 gb")[0].carrier_id == "royal_mail"


# ---------------------------------------------------------------- extraction
SMS = """Dear customer, your order OD123456789012345678 (Rs 1499) is shipped!
AWB: 1000000000001 via Delhivery. OTP 482193. Call 9876543210 or +91 9876543210 for help.
Deliver to PIN 682001 on 15-12-2026. Amazon order 402-1234567-1234567.
Speed Post: EE 000 000 120 IN. Also UPS 1Z 999 AA1 01 2345 6784 and again EE000000120IN."""


def test_extract_from_messy_sms():
    found = [f.number for f in extract_ids(SMS)]
    assert found == ["1000000000001", "EE000000120IN", "1Z999AA10123456784"]


def test_extract_keeps_context_numbers_and_lists():
    assert [f.number for f in extract_ids("AWB 9876543210")] == ["9876543210"]   # phone-like, but labelled AWB
    assert [f.number for f in extract_ids("Call 9876543210")] == []
    listed = extract_ids("1000000000001\n1000000000002\n10000000002\nrr473124829gb")
    assert [f.number for f in listed] == ["1000000000001", "1000000000002", "10000000002", "RR473124829GB"]


def test_extract_usps_in_groups_and_order_numbers_ignored():
    found = extract_ids("USPS tracking 9405 5118 9922 3197 4284 90. Order no 123456789012 placed.")
    assert [f.number for f in found] == ["9405511899223197428490"]


def test_extract_unknown_format_with_tracking_word():
    found = extract_ids("Your tracking number is XYZ12345678")
    assert [f.number for f in found] == ["XYZ12345678"] and found[0].candidates == []


def test_bare_weak_number_in_prose_is_skipped():
    assert extract_ids("We received 1000000000001 complaints this year about the service") == []


# ---------------------------------------------------------------- links
def test_links():
    assert CARRIERS["ups"].tracking_url("1Z999AA10123456784") == "https://www.ups.com/track?tracknum=1Z999AA10123456784"
    assert CARRIERS["delhivery"].tracking_url("1000000000001").endswith("/track-v2/package/1000000000001")
    assert CARRIERS["bluedart"].tracking_url("10000000002") == "https://www.bluedart.com/tracking"   # landing page
    assert universal_url("A B") == "https://t.17track.net/en#nums=A%20B"
    for c in CARRIERS.values():
        assert c.link.startswith("https://")
        assert ("{id}" in c.link) == c.deep_link
