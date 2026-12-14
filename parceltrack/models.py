"""Common shapes every provider returns, whatever API the data came from."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Optional

# The seven statuses the app works with.
INFO_RECEIVED = "info_received"
IN_TRANSIT = "in_transit"
OUT_FOR_DELIVERY = "out_for_delivery"
DELIVERED = "delivered"
EXCEPTION = "exception"
RETURNED = "returned"
UNKNOWN = "unknown"

STATUSES = [INFO_RECEIVED, IN_TRANSIT, OUT_FOR_DELIVERY, DELIVERED, EXCEPTION, RETURNED, UNKNOWN]
LABEL = {
    INFO_RECEIVED: "Info received", IN_TRANSIT: "In transit", OUT_FOR_DELIVERY: "Out for delivery",
    DELIVERED: "Delivered", EXCEPTION: "Needs attention", RETURNED: "Returned", UNKNOWN: "Unknown",
}
ICON = {
    INFO_RECEIVED: "📝", IN_TRANSIT: "🚚", OUT_FOR_DELIVERY: "🛵", DELIVERED: "✅", EXCEPTION: "⚠️",
    RETURNED: "↩️", UNKNOWN: "❔",
}
FINAL = {DELIVERED, RETURNED}

# What happened when we asked a provider.
OK = "ok"                # tracking events available
PENDING = "pending"      # registered / no data yet: check again later
ERROR = "error"          # the provider refused (bad number, quota, key...)
LINK_ONLY = "link_only"  # no live provider configured: the official link is all we have


@dataclass
class Event:
    time: datetime               # timezone-aware (UTC)
    description: str
    location: str = ""
    status: str = UNKNOWN        # one of STATUSES
    sub_status: str = ""         # provider detail such as "InTransit_CustomsProcessing"


@dataclass
class Tracking:
    number: str
    state: str                               # OK, PENDING, ERROR or LINK_ONLY
    carrier_name: str = ""
    provider: str = ""                       # "demo", "17track", ...
    status: str = UNKNOWN
    sub_status: str = ""
    events: list[Event] = field(default_factory=list)     # newest first
    eta_from: Optional[datetime] = None
    eta_to: Optional[datetime] = None
    eta_source: str = ""                     # e.g. "carrier" when the carrier published it
    origin_country: str = ""
    destination_country: str = ""
    message: str = ""                        # for PENDING / ERROR / LINK_ONLY
    carrier_tips: str = ""

    @property
    def latest(self) -> Optional[Event]:
        return self.events[0] if self.events else None

    @property
    def international(self) -> Optional[bool]:
        if self.origin_country and self.destination_country:
            return self.origin_country != self.destination_country
        return None

    def to_dict(self) -> dict:
        d = asdict(self)
        for key in ("eta_from", "eta_to"):
            d[key] = d[key].isoformat() if d[key] else None
        for e in d["events"]:
            e["time"] = e["time"].isoformat()
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "Tracking":
        d = dict(d)
        d["events"] = [Event(**{**e, "time": datetime.fromisoformat(e["time"])}) for e in d.get("events", [])]
        for key in ("eta_from", "eta_to"):
            d[key] = datetime.fromisoformat(d[key]) if d.get(key) else None
        return cls(**d)
