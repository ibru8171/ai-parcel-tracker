"""Rules that turn tracking events into plain facts, alerts with next steps, and an ETA range.

ETA: when the carrier publishes an estimated delivery window it is used as is. Otherwise the app gives a
rough range from typical transit times for that kind of service (counted from the first scan) and
labels it an estimate. The typical times are rules of thumb, not measured data.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from . import models as m

STALLED_DAYS_DOMESTIC = 3
STALLED_DAYS_INTERNATIONAL = 7

# (low, typical, high) days from first scan to delivery
TRANSIT = {
    "domestic_courier": (2, 4, 7),
    "domestic_speed_post": (2, 3, 6),
    "domestic_post": (3, 6, 10),
    "international_express": (3, 6, 9),
    "international_post": (8, 15, 30),
}
INDIAN_COURIERS = {"Delhivery", "Blue Dart", "DTDC", "Ekart", "Ecom Express", "Xpressbees", "Shadowfax",
                   "Amazon Shipping"}
EXPRESS = {"UPS", "FedEx", "DHL Express", "DHL", "Fedex"}


@dataclass
class Alert:
    level: str                 # "info", "warning" or "error"
    title: str
    steps: list[str] = field(default_factory=list)
    kind: str = ""             # delivered, returned, customs, failed, stalled, not_picked, out_today


@dataclass
class Eta:
    start: Optional[datetime]
    end: Optional[datetime]
    source: str                # "carrier", "estimate" or ""
    overdue_days: int = 0
    note: str = ""


@dataclass
class Insights:
    days_in_transit: Optional[float]
    last_scan_age_days: Optional[float]
    international: bool
    stalled: bool
    stalled_threshold: int
    alerts: list[Alert]
    eta: Eta
    delivered_at: Optional[datetime] = None


def is_international(t: m.Tracking) -> bool:
    if t.international is not None:
        return t.international
    return t.carrier_name in EXPRESS


def _service_kind(t: m.Tracking, intl: bool) -> str:
    if intl:
        return "international_express" if t.carrier_name in EXPRESS else "international_post"
    if t.carrier_name in INDIAN_COURIERS or t.carrier_name in EXPRESS:
        return "domestic_courier"
    if t.carrier_name == "India Post" and t.number[:1].upper() == "E":
        return "domestic_speed_post"
    if "post" in t.carrier_name.lower():
        return "domestic_post"
    return "domestic_courier"


def _has(t: m.Tracking, pattern: str, recent: int = 2) -> bool:
    text = " ".join([t.sub_status] + [f"{e.sub_status} {e.description}" for e in t.events[:recent]])
    return re.search(pattern, text, re.I) is not None


def analyse(t: m.Tracking, now: datetime) -> Optional[Insights]:
    """Facts, alerts and ETA for a tracked parcel; None when there are no events yet."""
    if t.state != m.OK or not t.events:
        return None
    first, last = t.events[-1], t.events[0]
    delivered = next((e for e in t.events if e.status == m.DELIVERED), None)
    end = delivered.time if delivered else now
    days = (end - first.time).total_seconds() / 86400
    age = (now - last.time).total_seconds() / 86400
    intl = is_international(t)
    threshold = STALLED_DAYS_INTERNATIONAL if intl else STALLED_DAYS_DOMESTIC
    active = t.status not in m.FINAL
    stalled = active and t.status != m.OUT_FOR_DELIVERY and (age >= threshold or t.sub_status.startswith("Expired"))
    alerts: list[Alert] = []

    customs = _has(t, r"\bcustoms\b|_Customs(?!Released)|\bdut(?:y|ies)\b|Exception_Security")
    address = _has(t, r"DeliveryFailure|address|not reachable|not available|attempt", recent=1)

    if t.status == m.DELIVERED:
        alerts.append(Alert("info", "Marked as delivered", [
            "If you have not received it, check with family, neighbours, the security desk or a parcel locker.",
            "Still missing after a few hours? Contact the seller within 48 hours with the tracking number. "
            "Sellers can open a 'delivered but not received' claim with the courier.",
        ], kind="delivered"))
    elif t.status == m.RETURNED:
        alerts.append(Alert("error", "Going back to the seller (return to origin)", [
            "Contact the seller: ask whether they will send it again or refund you.",
            "Prepaid orders are usually refunded once the seller receives the return; cash-on-delivery "
            "orders need nothing further.",
            "If you still want the item, confirm your full address and phone number before it is re-sent.",
        ], kind="returned"))
    if active and customs:
        alerts.append(Alert("warning", "Held at customs", [
            "Look for an SMS, e-mail or card from the carrier with the duty amount and how to pay.",
            "Pay only on the carrier's official website or at the post office. Couriers do not ask you to pay "
            "customs duty to a personal UPI ID or bank account: such messages are scams.",
            "Keep the invoice or order confirmation ready: customs may ask for proof of value.",
            "If nothing changes in 5 working days, contact the carrier with the tracking number.",
        ], kind="customs"))
    if active and address and not customs:
        alerts.append(Alert("warning", "Delivery attempt failed", [
            "Contact the courier with the tracking number and give your full address, a landmark and a phone "
            "number that will be answered.",
            "Ask for a re-attempt on a day you are home, or for self-collection from the delivery hub.",
            "Couriers usually try 2-3 times before returning the parcel, so act today.",
            "Check that the seller has your correct address and phone number.",
        ], kind="failed"))
    if stalled:
        alerts.append(Alert("warning", f"No update for {int(age)} days", [
            "Some carriers do not scan at every stop, so a gap is not always a problem.",
            "Contact the seller with the tracking number: they are the courier's customer and can raise an "
            "investigation faster than you can.",
            f"If there is still no movement after {threshold + 4} days, ask the seller for a replacement or a "
            "refund.",
        ], kind="stalled"))
    if t.status == m.INFO_RECEIVED and age >= 2:
        alerts.append(Alert("warning", "Label created, but not picked up yet", [
            "The seller printed a label but has not handed the parcel over, or the courier has not scanned it.",
            "If it is still like this tomorrow, ask the seller when it will be dispatched.",
        ], kind="not_picked"))
    if t.status == m.OUT_FOR_DELIVERY:
        alerts.append(Alert("info", "Arriving today", [
            "Keep your phone reachable: the delivery agent may call before arriving.",
            "Have the OTP ready if your order needs one, and the exact cash for cash on delivery.",
        ], kind="out_today"))

    eta = _eta(t, first.time, now, intl, delivered)
    return Insights(days, age, intl, stalled, threshold, alerts, eta, delivered.time if delivered else None)


def _eta(t: m.Tracking, first: datetime, now: datetime, intl: bool, delivered) -> Eta:
    if delivered or t.status == m.RETURNED:
        return Eta(None, None, "")
    if t.status == m.EXCEPTION:
        return Eta(None, None, "", note="No delivery estimate while the parcel needs attention")
    if t.eta_from or t.eta_to:
        return Eta(t.eta_from or t.eta_to, t.eta_to or t.eta_from, "carrier", note="Carrier's estimate")
    if t.status == m.OUT_FOR_DELIVERY:
        day = now.replace(hour=23, minute=59)
        return Eta(now, day, "estimate", note="Out for delivery: usually the same day")
    low, typical, high = TRANSIT[_service_kind(t, intl)]
    start, end = first + timedelta(days=low), first + timedelta(days=high)
    if now > end:
        overdue = int((now - end).total_seconds() // 86400)
        return Eta(None, None, "estimate", overdue,
                   note=f"Later than usual: this kind of service normally arrives within {high} days")
    if start < now:
        start = now
    return Eta(start, end, "estimate",
               note=f"Estimate from typical transit times ({low}-{high} days, usually about {typical})")
