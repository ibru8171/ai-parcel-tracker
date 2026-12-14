from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from parceltrack import explain, llm
from parceltrack import models as m
from parceltrack.insights import analyse
from parceltrack.normalize import from_seventeen, local, parse_time
from parceltrack.providers.base import Request
from parceltrack.providers.demo import DEMO_PARCELS, DemoProvider, is_demo
from parceltrack.store import Watchlist
from parceltrack.tracker import NO_LIVE, track

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
D = timedelta(days=1)


def parcel(events, status=None, carrier="Delhivery", origin="IN", dest="IN", **kw):
    """events: list of (days_ago, description, status, sub_status), newest first."""
    evs = [m.Event(NOW - d * D, text, "", st, sub) for d, text, st, sub in events]
    return m.Tracking("X1", m.OK, carrier, "test", status or evs[0].status, evs[0].sub_status, evs,
                      origin_country=origin, destination_country=dest, **kw)


# ---------------------------------------------------------------- normalize
@pytest.mark.parametrize("status,sub,expected", [
    ("InfoReceived", "InfoReceived", m.INFO_RECEIVED), ("InTransit", "InTransit_PickedUp", m.IN_TRANSIT),
    ("AvailableForPickup", "AvailableForPickup_Other", m.OUT_FOR_DELIVERY),
    ("OutForDelivery", "OutForDelivery_Other", m.OUT_FOR_DELIVERY), ("Delivered", "Delivered_Other", m.DELIVERED),
    ("DeliveryFailure", "DeliveryFailure_NoBody", m.EXCEPTION), ("Expired", "Expired_Other", m.EXCEPTION),
    ("Exception", "Exception_Returning", m.RETURNED), ("Exception", "Exception_Returned", m.RETURNED),
    ("Exception", "Exception_Lost", m.EXCEPTION), ("NotFound", "NotFound_Other", m.UNKNOWN), (None, None, m.UNKNOWN),
])
def test_status_mapping(status, sub, expected):
    assert from_seventeen(status, sub) == expected


def test_times_and_timezones():
    t = parse_time("2026-12-14T06:30:00Z")
    assert t == datetime(2026, 12, 14, 6, 30, tzinfo=timezone.utc)
    assert parse_time("2026-12-14T12:00:00+05:30") == t
    assert parse_time("not a date") is None and parse_time(None) is None
    assert local(t, "Asia/Kolkata") == "Mon 14 Dec 2026, 12:00"
    assert local(t, "Europe/London") == "Mon 14 Dec 2026, 06:30"


# ---------------------------------------------------------------- insights
def test_stalled_threshold_domestic_vs_international():
    dom = parcel([(4, "In transit", m.IN_TRANSIT, "InTransit_Other")])
    assert analyse(dom, NOW).stalled and analyse(dom, NOW).stalled_threshold == 3
    intl = parcel([(4, "In transit", m.IN_TRANSIT, "InTransit_Other")], carrier="UPS", origin="US")
    assert not analyse(intl, NOW).stalled
    intl8 = parcel([(8, "In transit", m.IN_TRANSIT, "InTransit_Other")], carrier="UPS", origin="US")
    ins = analyse(intl8, NOW)
    assert ins.stalled and "stalled" in [a.kind for a in ins.alerts]


def test_customs_vs_customer_wording():
    customs = parcel([(1, "Held by customs, duty payable", m.EXCEPTION, "Exception_Security")], origin="GB")
    kinds = [a.kind for a in analyse(customs, NOW).alerts]
    assert kinds == ["customs"]
    assert any("UPI" in s for s in analyse(customs, NOW).alerts[0].steps)
    failed = parcel([(0.2, "Attempted: customer not reachable", m.EXCEPTION, "DeliveryFailure_NoBody")])
    assert [a.kind for a in analyse(failed, NOW).alerts] == ["failed"]
    released = parcel([(1, "Cleared", m.IN_TRANSIT, "InTransit_CustomsReleased")], origin="GB")
    assert "customs" not in [a.kind for a in analyse(released, NOW).alerts]


def test_eta_carrier_estimate_and_overdue():
    carrier_eta = parcel([(1, "In transit", m.IN_TRANSIT, "")], eta_from=NOW + D, eta_to=NOW + 2 * D,
                         eta_source="carrier")
    e = analyse(carrier_eta, NOW).eta
    assert (e.source, e.start, e.end) == ("carrier", NOW + D, NOW + 2 * D)
    est = analyse(parcel([(1, "Picked up", m.IN_TRANSIT, "")]), NOW).eta
    assert est.source == "estimate" and est.start == NOW + D and est.end == NOW + 6 * D   # first scan + 2..7 days
    caught_up = analyse(parcel([(3, "Picked up", m.IN_TRANSIT, "")]), NOW).eta
    assert caught_up.start == NOW and caught_up.end == NOW + 4 * D                        # never starts in the past
    late = analyse(parcel([(1, "In transit", m.IN_TRANSIT, ""), (10, "Booked", m.INFO_RECEIVED, "")]), NOW).eta
    assert late.start is None and late.overdue_days == 3 and "Later than usual" in late.note
    ofd = analyse(parcel([(0.1, "Out for delivery", m.OUT_FOR_DELIVERY, "")]), NOW).eta
    assert ofd.source == "estimate" and ofd.end.date() == NOW.date()


def test_delivered_and_not_picked_up():
    done = analyse(parcel([(1, "Delivered", m.DELIVERED, ""), (3, "Booked", m.INFO_RECEIVED, "")]), NOW)
    assert done.delivered_at == NOW - D and done.days_in_transit == pytest.approx(2) and done.eta.start is None
    assert not done.stalled and [a.kind for a in done.alerts] == ["delivered"]
    label = analyse(parcel([(3, "Label created", m.INFO_RECEIVED, "InfoReceived")]), NOW)
    assert "not_picked" in [a.kind for a in label.alerts]


def test_no_insights_without_events():
    assert analyse(m.Tracking("A", m.PENDING), NOW) is None


# ---------------------------------------------------------------- demo provider and routing
def test_demo_covers_every_situation():
    res = DemoProvider(NOW).track([Request(n) for n in DEMO_PARCELS])
    assert len(res) == 8 and all(t.state == m.OK and t.provider == "demo" for t in res.values())
    assert {t.status for t in res.values()} >= {m.DELIVERED, m.OUT_FOR_DELIVERY, m.IN_TRANSIT, m.EXCEPTION,
                                                m.RETURNED, m.INFO_RECEIVED}
    kinds = {a.kind for t in res.values() for a in analyse(t, NOW).alerts}
    assert kinds >= {"customs", "failed", "stalled", "returned", "delivered", "out_today"}
    assert res["10000000002"].events[0].time == NOW - 6 * D
    assert all(t.events == sorted(t.events, key=lambda e: e.time, reverse=True) for t in res.values())
    assert DemoProvider(NOW).track([Request("NOTDEMO1")])["NOTDEMO1"].state == m.ERROR


class SpyLive:
    name = "spy"

    def __init__(self):
        self.seen = []

    def track(self, reqs):
        self.seen += reqs
        return {r.number: m.Tracking(r.number, m.PENDING, r.carrier_name, "spy") for r in reqs}


def test_demo_numbers_never_reach_the_live_api():
    spy = SpyLive()
    res = track({"EE000000120IN": "india_post", "797843158299": "fedex", "ee000000120in": ""}, live=spy)
    assert [r.number for r in spy.seen] == ["797843158299"]
    assert spy.seen[0].carrier_code == 100003 and spy.seen[0].carrier_name == "FedEx"
    assert res["EE000000120IN"].provider == "demo" and res["ee000000120in"].provider == "demo"
    assert is_demo("rr000000561gb")


def test_without_live_provider_results_are_link_only():
    res = track({"797843158299": "fedex"})
    assert res["797843158299"].state == m.LINK_ONLY and res["797843158299"].message == NO_LIVE


# ---------------------------------------------------------------- watchlist
def test_watchlist_change_detection(tmp_path):
    wl = Watchlist(tmp_path / "w.db")
    wl.add("X1", "Shoes", "delhivery")
    t1 = parcel([(2, "Picked up", m.IN_TRANSIT, "")])
    assert wl.update(t1) is False                       # first check: nothing to compare with
    assert wl.update(t1) is False                       # same data: no change
    t2 = parcel([(0.1, "Out for delivery", m.OUT_FOR_DELIVERY, ""), (2, "Picked up", m.IN_TRANSIT, "")])
    assert wl.update(t2) is True
    item = wl.items()[0]
    assert item.changed and item.change_note == "In transit → Out for delivery" and item.nickname == "Shoes"
    assert item.tracking.events[0].description == "Out for delivery"         # snapshot round-trips
    t3 = parcel([(0, "Arrived at hub", m.OUT_FOR_DELIVERY, ""), (0.1, "Out for delivery", m.OUT_FOR_DELIVERY, "")])
    assert wl.update(t3) is True and wl.items()[0].change_note.startswith("New update")
    assert wl.update(m.Tracking("X1", m.ERROR, message="quota")) is False   # keeps the last good snapshot
    assert wl.items()[0].tracking.events[0].description == "Arrived at hub"
    wl.add("X1", "Running shoes")                                              # re-adding renames
    assert wl.items()[0].nickname == "Running shoes"
    assert wl.update(parcel([(1, "x", m.IN_TRANSIT, "")]).__class__("NOPE", m.OK)) is False   # not watched
    wl.remove(["X1"])
    assert wl.items() == []


def test_tracking_roundtrip():
    t = parcel([(1, "A", m.IN_TRANSIT, "s")], eta_from=NOW, eta_to=NOW + D, eta_source="carrier")
    assert m.Tracking.from_dict(t.to_dict()) == t


# ---------------------------------------------------------------- explanations
@pytest.fixture
def customs_parcel():
    return DemoProvider(NOW).track([Request("RR000000561GB")])["RR000000561GB"]


@pytest.mark.parametrize("lang,status_text,heading", [
    ("English", "There is a problem with your parcel", "What to do now"),
    ("Hindi", "आपके पार्सल में एक समस्या है", "अब क्या करें"),
    ("Malayalam", "നിങ്ങളുടെ പാഴ്സലിന് ഒരു പ്രശ്നമുണ്ട്", "ഇനി എന്ത് ചെയ്യണം"),
])
def test_offline_summary_languages(customs_parcel, lang, status_text, heading):
    text, by = explain.summary(customs_parcel, analyse(customs_parcel, NOW), lang, "Asia/Kolkata")
    assert by == "built-in template" and status_text in text and heading in text
    assert "Mumbai FPO" in text                                   # carrier event quoted as written


def test_offline_templates_have_every_key():
    for lang, tpl in explain.T.items():
        assert set(tpl["status"]) == set(m.STATUSES), lang
        if lang != "English":
            assert set(tpl["action"]) == {"delivered", "returned", "customs", "failed", "stalled", "not_picked",
                                          "out_today"}, lang


def test_unsupported_offline_language_falls_back(customs_parcel):
    text, _ = explain.summary(customs_parcel, analyse(customs_parcel, NOW), "Tamil", "Asia/Kolkata")
    assert "What to do now" in text and "no Tamil template" in text


def test_offline_letters(customs_parcel):
    ins = analyse(customs_parcel, NOW)
    to_seller, _ = explain.letter(customs_parcel, ins, "seller", "English", "Asia/Kolkata")
    assert "RR000000561GB" in to_seller and "[Order number]" in to_seller and "customs duty" in to_seller
    to_courier, _ = explain.letter(customs_parcel, ins, "courier", "Hindi", "Asia/Kolkata")
    assert "Dear Royal Mail Customer Care" in to_courier and "English only" in to_courier
    stalled = DemoProvider(NOW).track([Request("10000000002")])["10000000002"]
    s, _ = explain.letter(stalled, analyse(stalled, NOW), "seller", "English", "Asia/Kolkata")
    assert "no movement for 6 days" in s


class FakeClaude:
    def __init__(self, text="**On its way.**", stop="end_turn"):
        self.calls = []
        self.text, self.stop = text, stop
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kw):
        self.calls.append(kw)
        return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="text", text=self.text)])


def test_claude_summary_and_letter_use_only_given_facts(monkeypatch, customs_parcel):
    fake = FakeClaude("**Held at customs.** Pay only on the official site.")
    monkeypatch.setattr(llm, "_client", lambda: fake)
    ins = analyse(customs_parcel, NOW)
    text, by = explain.summary(customs_parcel, ins, "Tamil", "Asia/Kolkata")
    assert (text, by) == ("**Held at customs.** Pay only on the official site.", "Claude")
    call = fake.calls[0]
    assert call["model"] == llm.MODEL and call["fallbacks"] == "default"
    prompt = call["messages"][0]["content"]
    assert "Write in Tamil" in prompt and "RR000000561GB" in prompt and "Mumbai FPO" in prompt
    assert "Never invent" in call["system"]
    body, by = explain.letter(customs_parcel, ins, "courier", "Hindi", "Asia/Kolkata")
    assert by == "Claude" and "the courier (Royal Mail)" in fake.calls[1]["messages"][0]["content"]


def test_claude_refusal_falls_back_to_template(monkeypatch, customs_parcel):
    monkeypatch.setattr(llm, "_client", lambda: FakeClaude(stop="refusal"))
    text, by = explain.summary(customs_parcel, analyse(customs_parcel, NOW), "English", "Asia/Kolkata")
    assert by == "built-in template" and "What to do now" in text
