"""17TRACK API v2.4 client (https://api.17track.net/en/doc?version=v2.4).

How the API works, from the official docs:
- Every request is ``POST https://api.17track.net/track/v2.4/<endpoint>`` with the headers
  ``17token: <key>`` and ``Content-Type: application/json``, and a JSON body. At most 40 numbers per call,
  at most 3 requests per second (HTTP 429 above that).
- A number must be registered (``/register``) before ``/gettrackinfo`` returns data. Registering uses one
  unit of quota (USPS 5, Royal Mail 2). Results usually arrive within seconds, sometimes a few minutes.
- Responses look like ``{"code": 0, "data": {"accepted": [...], "rejected": [...]}}``, or
  ``{"code": 0, "data": {"errors": [...]}}`` for an invalid request. Each rejected item carries
  ``error.code`` (for example -18019902 "not registered yet").

The key is only sent in the request header. It is never logged, stored or put into error messages.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

import requests

from .. import models as m
from ..normalize import from_seventeen, parse_time
from .base import Request

BASE = "https://api.17track.net/track/v2.4"
BATCH = 40
MIN_INTERVAL = 0.34          # seconds between calls: stays under 3 requests per second

NOT_REGISTERED = -18019902
ALREADY_REGISTERED = -18019901
NO_INFO_YET = -18019909

CHECK_AGAIN = ("Registered with 17TRACK just now. The first results usually arrive within seconds, "
               "sometimes a few minutes: check again in a minute.")

ERRORS = {   # error code -> plain message (17TRACK v2.4 "List of Error Codes")
    -18010001: "Your IP address is not on the 17TRACK whitelist. Change it in the 17TRACK dashboard.",
    -18010002: "The 17TRACK key is not valid. Check the key in the sidebar.",
    -18010003: "17TRACK had an internal error. Please try again later.",
    -18010004: "The 17TRACK account is disabled.",
    -18010005: "This 17TRACK account is not allowed to make that request.",
    -18010010: "17TRACK needs more information for this number.",
    -18010011: "17TRACK says this tracking number is not valid.",
    -18010012: "17TRACK says the format of this tracking number is not valid.",
    -18010013: "17TRACK says the submitted data is not valid.",
    -18010014: "Too many numbers in one request (the limit is 40).",
    -18010018: "This carrier needs the destination country and postal code to track the parcel.",
    -18010019: "This carrier needs the destination postal code to track the parcel.",
    -18010020: "This carrier needs a phone number to track the parcel.",
    -18010022: "This carrier needs more information (such as the shipping date) to track the parcel.",
    -18019903: "17TRACK could not work out the carrier. Pick the carrier above and track again.",
    -18019907: "You have reached your daily 17TRACK limit. Try again tomorrow.",
    -18019908: "Your 17TRACK quota has run out. Add quota in the 17TRACK dashboard, or use the official link.",
    -18019909: "17TRACK has no tracking information for this number yet. Check again later.",
    -18019910: "The carrier code is not valid for 17TRACK. Pick another carrier or let it auto-detect.",
    -18019911: "17TRACK cannot register numbers for this carrier at the moment.",
}

HTTP_ERRORS = {
    401: "17TRACK refused the request (401): wrong key, IP not whitelisted or account disabled.",
    404: "17TRACK address not found (404). The API version may have changed.",
    429: "Too many requests to 17TRACK (the limit is 3 per second). Wait a few seconds and try again.",
    500: "17TRACK server error (500). Please try again later.",
    503: "17TRACK is temporarily unavailable (503). Please try again later.",
}


class SeventeenTrackError(Exception):
    """A whole request failed (network, key, server)."""


def error_text(code: Optional[int], fallback: str = "") -> str:
    return ERRORS.get(code or 0) or (f"17TRACK error {code}" + (f": {fallback}" if fallback else ""))


class SeventeenTrack:
    name = "17track"

    def __init__(self, key: str, post: Optional[Callable[..., Any]] = None, timeout: float = 15.0,
                 sleep: Callable[[float], None] = time.sleep):
        if not key or not key.strip():
            raise ValueError("A 17TRACK key is required.")
        self._key = key.strip()
        self._post_fn = post or requests.post
        self._timeout = timeout
        self._sleep = sleep
        self._last = 0.0

    def __repr__(self) -> str:           # never show the key
        return "SeventeenTrack(key=***)"

    # ------------------------------------------------------------ HTTP
    def _post(self, endpoint: str, payload: Any) -> dict:
        wait = MIN_INTERVAL - (time.monotonic() - self._last)
        if wait > 0:
            self._sleep(wait)
        self._last = time.monotonic()
        try:
            resp = self._post_fn(f"{BASE}/{endpoint}", json=payload, timeout=self._timeout,
                                 headers={"17token": self._key, "Content-Type": "application/json"})
        except requests.Timeout:
            raise SeventeenTrackError("17TRACK did not answer in time. Check your connection and try again.")
        except requests.RequestException:
            raise SeventeenTrackError("Could not reach 17TRACK. Check your internet connection.")
        if resp.status_code != 200:
            # 17TRACK often explains the failure in the body, e.g. HTTP 401 with
            # {"code": 401, "data": {"errors": [{"code": -18010002, "message": "Access token is invalid."}]}}
            try:
                errs = ((resp.json() or {}).get("data") or {}).get("errors") or []
            except (ValueError, AttributeError):
                errs = []
            code = (errs[0] or {}).get("code") if errs else None
            raise SeventeenTrackError(ERRORS.get(code) or HTTP_ERRORS.get(resp.status_code)
                                      or f"17TRACK HTTP error {resp.status_code}.")
        try:
            body = resp.json()
        except ValueError:
            raise SeventeenTrackError("17TRACK sent a reply that is not JSON.")
        data = body.get("data") or {}
        errors = data.get("errors") if isinstance(data, dict) else None
        if errors:
            first = errors[0] or {}
            raise SeventeenTrackError(error_text(first.get("code"), first.get("message", "")))
        if body.get("code") not in (0, None):
            raise SeventeenTrackError(error_text(body.get("code")))
        return data

    # ------------------------------------------------------------ public
    def quota(self) -> dict:
        """``quota_total``, ``quota_used``, ``quota_remain``, ``today_used``, ``max_track_daily``."""
        return self._post("getquota", [])

    def track(self, reqs: list[Request]) -> dict[str, m.Tracking]:
        out: dict[str, m.Tracking] = {}
        names = {r.number: r.carrier_name for r in reqs}
        for i in range(0, len(reqs), BATCH):
            batch = reqs[i:i + BATCH]
            try:
                out.update(self._track_batch(batch, names))
            except SeventeenTrackError as exc:
                for r in batch:
                    out[r.number] = m.Tracking(r.number, m.ERROR, r.carrier_name, self.name, message=str(exc))
        return out

    def _track_batch(self, batch: list[Request], names: dict[str, str]) -> dict[str, m.Tracking]:
        out: dict[str, m.Tracking] = {}
        data = self._post("gettrackinfo", [_item(r) for r in batch])
        for item in data.get("accepted") or []:
            t = parse_track_info(item, names.get(item.get("number", ""), ""))
            out[t.number] = t
        to_register: list[Request] = []
        by_number = {r.number: r for r in batch}
        for rej in data.get("rejected") or []:
            number = rej.get("number", "")
            code = (rej.get("error") or {}).get("code")
            if code == NOT_REGISTERED and number in by_number:
                to_register.append(by_number[number])
            elif code == NO_INFO_YET:
                out[number] = m.Tracking(number, m.PENDING, names.get(number, ""), self.name,
                                         message=error_text(code))
            else:
                out[number] = m.Tracking(number, m.ERROR, names.get(number, ""), self.name,
                                         message=error_text(code, (rej.get("error") or {}).get("message", "")))
        if to_register:
            reg = self._post("register", [_item(r) for r in to_register])
            for item in reg.get("accepted") or []:
                number = item.get("number", "")
                out[number] = m.Tracking(number, m.PENDING, names.get(number, ""), self.name, message=CHECK_AGAIN)
            for rej in reg.get("rejected") or []:
                number = rej.get("number", "")
                code = (rej.get("error") or {}).get("code")
                state = m.PENDING if code == ALREADY_REGISTERED else m.ERROR
                msg = CHECK_AGAIN if code == ALREADY_REGISTERED else error_text(
                    code, (rej.get("error") or {}).get("message", ""))
                out[number] = m.Tracking(number, state, names.get(number, ""), self.name, message=msg)
        for r in batch:                       # anything 17TRACK did not mention at all
            out.setdefault(r.number, m.Tracking(r.number, m.PENDING, r.carrier_name, self.name,
                                                message="No answer from 17TRACK for this number yet."))
        return out


def _item(r: Request) -> dict:
    item: dict[str, Any] = {"number": r.number}
    if r.carrier_code:
        item["carrier"] = r.carrier_code
    return item


def _event(e: dict) -> Optional[m.Event]:
    when = parse_time(e.get("time_utc")) or parse_time(e.get("time_iso"))
    if when is None:
        return None
    sub = e.get("sub_status") or ""
    main = sub.split("_")[0] if sub else (e.get("stage") or "")
    addr = e.get("address") or {}
    location = e.get("location") or ", ".join(x for x in (addr.get("city"), addr.get("state"),
                                                          addr.get("country")) if x)
    return m.Event(when, (e.get("description") or "").strip(), location or "", from_seventeen(main, sub), sub)


def parse_track_info(item: dict, carrier_name: str = "") -> m.Tracking:
    """One ``accepted`` element of ``/gettrackinfo`` -> Tracking."""
    number = item.get("number", "")
    info = item.get("track_info") or {}
    if not info:
        return m.Tracking(number, m.PENDING, carrier_name, "17track", message=CHECK_AGAIN)
    latest = info.get("latest_status") or {}
    status, sub = latest.get("status"), latest.get("sub_status") or ""
    providers = ((info.get("tracking") or {}).get("providers")) or []
    events: dict[tuple, m.Event] = {}
    tips = ""
    for p in providers:
        tips = tips or (p.get("provider_tips") or "")
        for raw in p.get("events") or []:
            ev = _event(raw)
            if ev:
                events.setdefault((ev.time, ev.description), ev)
    if providers and (providers[0].get("provider") or {}).get("name"):
        carrier_name = providers[0]["provider"]["name"]
    ordered = sorted(events.values(), key=lambda e: e.time, reverse=True)
    if status == "NotFound" and not ordered:
        if sub == "NotFound_InvalidCode":
            return m.Tracking(number, m.ERROR, carrier_name, "17track",
                              message="The carrier says this tracking number is not valid. Check it for typos.")
        return m.Tracking(number, m.PENDING, carrier_name, "17track",
                          message="17TRACK has not found any events yet. Check again later.")
    eta = (info.get("time_metrics") or {}).get("estimated_delivery_date") or {}
    ship = info.get("shipping_info") or {}
    return m.Tracking(
        number=number, state=m.OK, carrier_name=carrier_name, provider="17track",
        status=from_seventeen(status, sub), sub_status=sub, events=ordered,
        eta_from=parse_time(eta.get("from")), eta_to=parse_time(eta.get("to")),
        eta_source="carrier" if (eta.get("from") or eta.get("to")) else "",
        origin_country=((ship.get("shipper_address") or {}).get("country")) or "",
        destination_country=((ship.get("recipient_address") or {}).get("country")) or "",
        carrier_tips=tips or "",
    )
