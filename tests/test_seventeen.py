"""17TRACK client against mocked HTTP. Response shapes follow the API v2.4 documentation examples."""
import copy

import pytest
import requests

from parceltrack import models as m
from parceltrack.providers.base import Request
from parceltrack.providers.seventeen import BASE, CHECK_AGAIN, SeventeenTrack, parse_track_info

KEY = "test-key-123"


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body

    def json(self):
        if isinstance(self._body, Exception):
            raise self._body
        return self._body


class FakeHTTP:
    """Records calls; answers from a queue of (status, body) or exceptions."""

    def __init__(self, *answers):
        self.answers, self.calls = list(answers), []

    def __call__(self, url, json=None, timeout=None, headers=None):
        self.calls.append(dict(url=url, json=json, timeout=timeout, headers=headers))
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return Resp(*a)


def client(http):
    return SeventeenTrack(KEY, post=http, sleep=lambda s: None)


# The /gettrackinfo "accepted" element from the docs, trimmed but with the same field names.
DOC_ITEM = {
    "number": "RR123465789CN", "carrier": 100003, "param": None, "tag": "myID",
    "track_info": {
        "shipping_info": {"shipper_address": {"country": "CN", "city": "SHENZHEN"},
                          "recipient_address": {"country": "IN", "city": "KOCHI"}},
        "latest_status": {"status": "InTransit", "sub_status": "InTransit_Arrival", "sub_status_descr": None},
        "latest_event": {"time_utc": "2026-12-10T05:00:00Z", "description": "Arrived"},
        "time_metrics": {"days_after_order": 7, "days_of_transit": 7, "days_of_transit_done": 7,
                         "days_after_last_update": 1,
                         "estimated_delivery_date": {"source": "Official", "from": "2026-12-16T08:00:54-05:00",
                                                     "to": "2026-12-17T13:00:45-05:00"}},
        "milestone": [],
        "misc_info": {"service_type": "FedEx International Priority"},
        "tracking": {"providers_hash": 1, "providers": [
            {"provider": {"key": 100003, "name": "Fedex", "alias": "Fedex", "country": "US"},
             "service_type": "FedEx International Priority", "latest_sync_status": "Success",
             "provider_tips": None, "events_hash": 2, "events": [
                {"time_iso": "2026-12-10T10:30:00+05:30", "time_utc": "2026-12-10T05:00:00Z",
                 "time_raw": {"date": "2026-12-10", "time": "10:30:00", "timezone": "+05:30"},
                 "description": "Arrived at destination country", "location": "MUMBAI, IN",
                 "stage": "Arrival", "sub_status": "InTransit_Arrival",
                 "address": {"country": "IN", "state": None, "city": "MUMBAI"}},
                {"time_iso": "2026-12-08T00:00:00-05:00", "time_utc": "2026-12-08T05:00:00Z",
                 "time_raw": {"date": "2026-12-08", "time": None, "timezone": None},
                 "description": "Shipment information sent to FedEx", "location": None,
                 "stage": "InfoReceived", "sub_status": "InfoReceived",
                 "address": {"country": "CN", "state": "GD", "city": "SHENZHEN"}},
            ]},
            {"provider": {"key": 1151, "name": "Australia Post"}, "events": [
                {"time_utc": "2026-12-09T07:33:00Z", "description": "Departed", "location": None,
                 "stage": "Departure", "sub_status": "InTransit_Departure", "address": {}}]},
        ]},
    },
}


def ok_body(accepted=(), rejected=()):
    return {"code": 0, "data": {"accepted": list(accepted), "rejected": list(rejected)}}


def rejected(number, code, msg="x"):
    return {"number": number, "carrier": 0, "error": {"code": code, "message": msg}}


def test_success_parses_documented_shape():
    http = FakeHTTP((200, ok_body([DOC_ITEM])))
    res = client(http).track([Request("RR123465789CN", 100003, "FedEx")])
    t = res["RR123465789CN"]
    assert t.state == m.OK and t.status == m.IN_TRANSIT and t.sub_status == "InTransit_Arrival"
    assert t.carrier_name == "Fedex"
    assert [e.description for e in t.events] == ["Arrived at destination country", "Departed",
                                                 "Shipment information sent to FedEx"]   # merged, newest first
    assert t.events[0].location == "MUMBAI, IN" and t.events[2].location == "SHENZHEN, GD, CN"
    assert t.events[2].status == m.INFO_RECEIVED
    assert (t.origin_country, t.destination_country) == ("CN", "IN")
    assert t.eta_source == "carrier" and t.eta_from.isoformat() == "2026-12-16T13:00:54+00:00"
    call = http.calls[0]
    assert call["url"] == f"{BASE}/gettrackinfo" and BASE.endswith("/track/v2.4")
    assert call["headers"] == {"17token": KEY, "Content-Type": "application/json"}
    assert call["json"] == [{"number": "RR123465789CN", "carrier": 100003}]


def test_not_registered_then_registered_is_pending():
    http = FakeHTTP((200, ok_body(rejected=[rejected("EE123456785IN", -18019902)])),
                    (200, ok_body([{"origin": 1, "number": "EE123456785IN", "carrier": 9021}])))
    t = client(http).track([Request("EE123456785IN")])["EE123456785IN"]
    assert t.state == m.PENDING and t.message == CHECK_AGAIN and "check again in a minute" in t.message
    assert [c["url"].rsplit("/", 1)[1] for c in http.calls] == ["gettrackinfo", "register"]
    assert http.calls[1]["json"] == [{"number": "EE123456785IN"}]          # no carrier: 17TRACK auto-detects


@pytest.mark.parametrize("code,state,words", [
    (-18019901, m.PENDING, "check again"),            # already registered
    (-18019903, m.ERROR, "Pick the carrier"),         # carrier not detected
    (-18019908, m.ERROR, "quota has run out"),
    (-18019907, m.ERROR, "daily 17TRACK limit"),
    (-18010012, m.ERROR, "format"),
])
def test_register_rejections(code, state, words):
    http = FakeHTTP((200, ok_body(rejected=[rejected("X1234567", -18019902)])),
                    (200, ok_body(rejected=[rejected("X1234567", code)])))
    t = client(http).track([Request("X1234567")])["X1234567"]
    assert t.state == state and words.lower() in t.message.lower()


def test_no_info_yet_and_empty_track_info_are_pending():
    item = {"number": "B2", "carrier": 100060, "track_info": None}
    http = FakeHTTP((200, ok_body([item], [rejected("A1", -18019909)])))
    res = client(http).track([Request("A1"), Request("B2")])
    assert res["A1"].state == m.PENDING and res["B2"].state == m.PENDING


def test_not_found_invalid_code_is_error():
    item = copy.deepcopy(DOC_ITEM)
    item["track_info"]["latest_status"] = {"status": "NotFound", "sub_status": "NotFound_InvalidCode"}
    item["track_info"]["tracking"]["providers"] = []
    t = parse_track_info(item)
    assert t.state == m.ERROR and "not valid" in t.message
    item["track_info"]["latest_status"]["sub_status"] = "NotFound_Other"
    assert parse_track_info(item).state == m.PENDING


def test_invalid_request_errors_block():
    http = FakeHTTP((200, {"code": 0, "data": {"errors": [{"code": -18010013, "message": "Submitted data is invalid."}]}}))
    res = client(http).track([Request("A1"), Request("B2")])
    assert {t.state for t in res.values()} == {m.ERROR}
    assert "submitted data is not valid" in res["A1"].message


@pytest.mark.parametrize("answer,words", [
    (requests.Timeout(), "did not answer in time"),
    (requests.ConnectionError(), "Could not reach 17TRACK"),
    ((401, {}), "wrong key"),
    ((429, {}), "3 per second"),
    ((503, {}), "temporarily unavailable"),
    ((200, ValueError("not json")), "not JSON"),
])
def test_transport_failures_become_per_number_errors(answer, words):
    t = client(FakeHTTP(answer)).track([Request("A1")])["A1"]
    assert t.state == m.ERROR and words in t.message and KEY not in t.message


def test_http_401_with_error_body_uses_specific_message():
    # Shape observed from the live API when the key is wrong.
    body = {"code": 401, "data": {"errors": [{"code": -18010002, "message": "Access token is invalid."}]}}
    t = client(FakeHTTP((401, body))).track([Request("A1")])["A1"]
    assert t.state == m.ERROR and "key is not valid" in t.message


def test_top_level_error_code():
    t = client(FakeHTTP((200, {"code": -18010002, "data": {}}))).track([Request("A1")])["A1"]
    assert t.state == m.ERROR and "key is not valid" in t.message


def test_batches_of_40_and_rate_limit_sleep():
    sleeps = []
    http = FakeHTTP((200, ok_body()), (200, ok_body()))
    c = SeventeenTrack(KEY, post=http, sleep=sleeps.append)
    res = c.track([Request(f"N{i:07d}") for i in range(45)])
    assert [len(call["json"]) for call in http.calls] == [40, 5]
    assert len(res) == 45 and all(t.state == m.PENDING for t in res.values())   # not mentioned -> pending
    assert sleeps and all(0 < s <= 0.34 for s in sleeps)


def test_quota_and_key_privacy():
    body = {"code": 0, "data": {"quota_total": 200, "quota_used": 2, "quota_remain": 198, "today_used": 2,
                                "max_track_daily": 0, "free_email_quota": 300, "free_email_quotaused": 0}}
    http = FakeHTTP((200, body))
    c = client(http)
    assert c.quota()["quota_remain"] == 198
    assert http.calls[0]["url"].endswith("/getquota") and http.calls[0]["json"] == []
    assert KEY not in repr(c)
    with pytest.raises(ValueError):
        SeventeenTrack("  ")
