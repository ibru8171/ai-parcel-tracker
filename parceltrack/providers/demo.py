"""Demo provider: eight fictional parcels that show every situation the app handles.

The numbers have valid formats (and valid check digits where a carrier has one), but they are made of
zeros so they are obviously not real shipments. ``is_demo`` lets the app keep them away from live APIs:
a demo number is never sent to 17TRACK or anywhere else.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from .. import models as m
from .base import Request

D = timedelta(days=1)
H = timedelta(hours=1)

# number: (carrier, origin, destination, summary used in the demo SMS)
DEMO_PARCELS = {
    "EE000000120IN": ("India Post", "IN", "IN", "Speed Post, delivered"),
    "FMPP0000000101": ("Ekart", "IN", "IN", "out for delivery"),
    "1Z999AA10123456784": ("UPS", "US", "IN", "in transit from the US"),
    "RR000000561GB": ("Royal Mail", "GB", "IN", "held at customs"),
    "1000000000001": ("Delhivery", "IN", "IN", "delivery failed: address issue"),
    "10000000002": ("Blue Dart", "IN", "IN", "no update for 6 days"),
    "D00000003": ("DTDC", "IN", "IN", "returned to the seller"),
    "CP000000345IN": ("India Post", "IN", "IN", "label created only"),
}

DEMO_TEXT = """Hi! Your Flipkart order OD123456789012345678 is out for delivery today via Ekart.
Track: FMPP0000000101. Delivery agent will call from 9876500000. OTP 4821.

Amazon order 402-1234567-1234567: your parcel from the US ships with UPS 1Z 999 AA1 01 2345 6784.

Speed Post article EE 000 000 120 IN booked at Kochi HO 682001, Rs 85 paid.
Gift from London (Royal Mail): RR000000561GB
Delhivery AWB 1000000000001 / Blue Dart AWB 10000000002 / DTDC consignment D00000003
India Post parcel CP000000345IN (booked yesterday)"""


def is_demo(number: str) -> bool:
    return number.upper() in DEMO_PARCELS


def _ev(now, ago, text, where, status, sub=""):
    return m.Event(now - ago, text, where, status, sub)


def _events(number: str, now: datetime) -> tuple[list[m.Event], str, Optional[tuple]]:
    """(events newest first, sub_status, carrier ETA window or None)"""
    I, T, O, DL, X, R = m.INFO_RECEIVED, m.IN_TRANSIT, m.OUT_FOR_DELIVERY, m.DELIVERED, m.EXCEPTION, m.RETURNED
    if number == "EE000000120IN":
        evs = [_ev(now, 2 * D, "Item delivered (addressee)", "Thrissur HO", DL, "Delivered_Other"),
               _ev(now, 2 * D + 5 * H, "Out for delivery", "Thrissur HO", O, "OutForDelivery_Other"),
               _ev(now, 3 * D, "Item received", "Thrissur NSH", T, "InTransit_Other"),
               _ev(now, 3 * D + 10 * H, "Item dispatched", "Kochi NSH", T, "InTransit_Other"),
               _ev(now, 4 * D, "Item booked", "Kochi HO", I, "InfoReceived")]
        return evs, "Delivered_Other", None
    if number == "FMPP0000000101":
        evs = [_ev(now, 2 * H, "Out for delivery. Agent will call before arriving", "Ernakulam hub", O,
                   "OutForDelivery_Other"),
               _ev(now, 14 * H, "Reached delivery hub", "Ernakulam hub", T, "InTransit_Arrival"),
               _ev(now, 1 * D + 20 * H, "In transit", "Bengaluru mother hub", T, "InTransit_Other"),
               _ev(now, 2 * D + 18 * H, "Picked up from seller", "Bengaluru", T, "InTransit_PickedUp"),
               _ev(now, 3 * D, "Shipment details received", "Bengaluru", I, "InfoReceived")]
        return evs, "OutForDelivery_Other", (now - 2 * H, now + 6 * H)
    if number == "1Z999AA10123456784":
        evs = [_ev(now, 9 * H, "Departed from facility", "Cologne, DE", T, "InTransit_Other"),
               _ev(now, 1 * D + 4 * H, "Arrived at facility", "Cologne, DE", T, "InTransit_Arrival"),
               _ev(now, 2 * D, "Departed from origin country", "Louisville, KY, US", T, "InTransit_Departure"),
               _ev(now, 3 * D, "Picked up", "Newark, NJ, US", T, "InTransit_PickedUp"),
               _ev(now, 3 * D + 6 * H, "Shipper created a label", "United States", I, "InfoReceived")]
        return evs, "InTransit_Other", (now + 3 * D, now + 5 * D)
    if number == "RR000000561GB":
        evs = [_ev(now, 2 * D, "Held by customs: duty and taxes to be paid by the addressee", "Mumbai FPO",
                   X, "Exception_Security"),
               _ev(now, 4 * D, "Item presented to customs", "Mumbai FPO", T, "InTransit_CustomsProcessing"),
               _ev(now, 6 * D, "Arrived in destination country", "Mumbai FPO", T, "InTransit_Arrival"),
               _ev(now, 9 * D, "Left the UK", "London Heathrow", T, "InTransit_Departure"),
               _ev(now, 11 * D, "Item received", "London", I, "InfoReceived")]
        return evs, "Exception_Security", None
    if number == "1000000000001":
        evs = [_ev(now, 5 * H, "Delivery attempted: address incomplete, customer not reachable", "Kakkanad DC",
                   X, "DeliveryFailure_InvalidAddress"),
               _ev(now, 10 * H, "Out for delivery", "Kakkanad DC", O, "OutForDelivery_Other"),
               _ev(now, 1 * D + 3 * H, "Reached destination city", "Kochi", T, "InTransit_Arrival"),
               _ev(now, 2 * D + 6 * H, "Picked up", "Coimbatore", T, "InTransit_PickedUp"),
               _ev(now, 3 * D, "Manifested", "Coimbatore", I, "InfoReceived")]
        return evs, "DeliveryFailure_InvalidAddress", None
    if number == "10000000002":
        evs = [_ev(now, 6 * D, "Shipment in transit", "Chennai hub", T, "InTransit_Other"),
               _ev(now, 7 * D, "Shipment picked up", "Chennai", T, "InTransit_PickedUp"),
               _ev(now, 7 * D + 5 * H, "Booking details received", "Chennai", I, "InfoReceived")]
        return evs, "InTransit_Other", None
    if number == "D00000003":
        evs = [_ev(now, 1 * D, "Returned to sender (RTO delivered)", "Pune", R, "Exception_Returned"),
               _ev(now, 4 * D, "Return initiated: customer refused / not available after 3 attempts", "Kochi",
                   R, "Exception_Returning"),
               _ev(now, 6 * D, "Delivery attempt failed: customer not available", "Kochi", X,
                   "DeliveryFailure_NoBody"),
               _ev(now, 8 * D, "In transit", "Pune", T, "InTransit_Other"),
               _ev(now, 9 * D, "Booked", "Pune", I, "InfoReceived")]
        return evs, "Exception_Returned", None
    if number == "CP000000345IN":
        return [_ev(now, 20 * H, "Item booked (label created)", "Kozhikode HO", I, "InfoReceived")], "InfoReceived", None
    return [], "", None


class DemoProvider:
    name = "demo"

    def __init__(self, now: Optional[datetime] = None):
        self.now = now

    def track(self, reqs: list[Request]) -> dict[str, m.Tracking]:
        now = self.now or datetime.now(timezone.utc)
        out = {}
        for r in reqs:
            number = r.number.upper()
            if number not in DEMO_PARCELS:
                out[r.number] = m.Tracking(r.number, m.ERROR, r.carrier_name, self.name,
                                           message="Not a demo parcel.")
                continue
            carrier, origin, dest, _ = DEMO_PARCELS[number]
            evs, sub, eta = _events(number, now)
            out[r.number] = m.Tracking(
                number=r.number, state=m.OK, carrier_name=carrier, provider=self.name,
                status=evs[0].status, sub_status=sub, events=evs,
                eta_from=eta[0] if eta else None, eta_to=eta[1] if eta else None,
                eta_source="carrier" if eta else "", origin_country=origin, destination_country=dest)
        return out
