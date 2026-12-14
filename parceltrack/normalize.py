"""Map provider statuses to the app's seven statuses, and format times for the reader."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from zoneinfo import ZoneInfo

from . import models as m

# 17TRACK main statuses (API v2.4 docs, "Main Status of the Shipping Process").
SEVENTEEN_MAIN = {
    "NotFound": m.UNKNOWN,
    "InfoReceived": m.INFO_RECEIVED,
    "InTransit": m.IN_TRANSIT,
    "Expired": m.EXCEPTION,              # in transit for a long time without delivery
    "AvailableForPickup": m.OUT_FOR_DELIVERY,
    "OutForDelivery": m.OUT_FOR_DELIVERY,
    "DeliveryFailure": m.EXCEPTION,
    "Delivered": m.DELIVERED,
    "Exception": m.EXCEPTION,
}


def from_seventeen(status: Optional[str], sub_status: Optional[str] = None) -> str:
    """17TRACK (status, sub_status) -> one of models.STATUSES."""
    sub = sub_status or ""
    if sub in ("Exception_Returning", "Exception_Returned"):
        return m.RETURNED
    return SEVENTEEN_MAIN.get(status or "", m.UNKNOWN)


def parse_time(value: Optional[str]) -> Optional[datetime]:
    """ISO-8601 string -> aware UTC datetime (``Z`` accepted on Python 3.10)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def local(dt: Optional[datetime], tz: str) -> str:
    """'Mon 14 Dec, 18:05' in the reader's time zone."""
    if dt is None:
        return ""
    return dt.astimezone(ZoneInfo(tz)).strftime("%a %d %b %Y, %H:%M")


def local_date(dt: Optional[datetime], tz: str) -> str:
    if dt is None:
        return ""
    return dt.astimezone(ZoneInfo(tz)).strftime("%d %b %Y")


def short_date(dt: Optional[datetime], tz: str) -> str:
    return dt.astimezone(ZoneInfo(tz)).strftime("%d %b") if dt else ""


def ago(dt: Optional[datetime], now: datetime) -> str:
    if dt is None:
        return ""
    secs = max(0, (now - dt).total_seconds())
    if secs < 3600:
        return f"{int(secs // 60)} min ago"
    if secs < 86400:
        return f"{int(secs // 3600)} h ago"
    days = int(secs // 86400)
    return f"{days} day{'s' if days != 1 else ''} ago"
