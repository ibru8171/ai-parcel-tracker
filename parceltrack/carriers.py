"""Carriers this app recognises: names, 17TRACK carrier codes and official tracking pages.

17TRACK carrier codes come from the official list
https://res.17track.net/asset/carrier/info/apicarrier.all.json (the ``key`` field).

Tracking links: a *deep* link opens the carrier's own tracking page with the number filled in. Where no
stable public deep link is known, the link is the carrier's tracking *landing* page and the user pastes
the number there. The universal 17TRACK page works for every number.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
from urllib.parse import quote


@dataclass(frozen=True)
class Carrier:
    id: str
    name: str
    region: str                       # "IN" for Indian domestic couriers, "INTL" for global, "POST" for UPU posts
    seventeen_code: Optional[int]     # 17TRACK carrier key; None = let 17TRACK auto-detect
    link: str                         # URL; "{id}" is replaced by the tracking number for deep links
    deep_link: bool

    def tracking_url(self, number: str) -> str:
        return self.link.replace("{id}", quote(number, safe="")) if self.deep_link else self.link


CARRIERS: dict[str, Carrier] = {c.id: c for c in [
    # Postal services (UPU S10 numbers). India Post and Royal Mail get their own entries; other posts are
    # reported as "<country> post" and use 17TRACK auto-detection.
    Carrier("india_post", "India Post", "POST", 9021, "https://www.indiapost.gov.in/", False),
    Carrier("royal_mail", "Royal Mail", "POST", 11031,
            "https://www.royalmail.com/track-your-item#/tracking-results/{id}", True),
    Carrier("upu_post", "National postal service", "POST", None, "https://t.17track.net/en#nums={id}", True),
    # Global express carriers
    Carrier("ups", "UPS", "INTL", 100002, "https://www.ups.com/track?tracknum={id}", True),
    Carrier("fedex", "FedEx", "INTL", 100003, "https://www.fedex.com/fedextrack/?trknbr={id}", True),
    Carrier("usps", "USPS", "INTL", 21051, "https://tools.usps.com/go/TrackConfirmAction?tLabels={id}", True),
    Carrier("dhl_express", "DHL Express", "INTL", 100001,
            "https://www.dhl.com/global-en/home/tracking/tracking-express.html?submit=1&tracking-id={id}", True),
    Carrier("amazon", "Amazon Shipping", "INTL", None, "https://track.amazon.in/", False),
    # Indian couriers
    Carrier("delhivery", "Delhivery", "IN", 100060, "https://www.delhivery.com/track-v2/package/{id}", True),
    Carrier("bluedart", "Blue Dart", "IN", 100055, "https://www.bluedart.com/tracking", False),
    Carrier("dtdc", "DTDC", "IN", 100069, "https://www.dtdc.com/track-your-shipment/", False),
    Carrier("ekart", "Ekart", "IN", 100056,
            "https://ekartlogistics.com/ekartlogistics-web/shipmenttrack/{id}", True),
    Carrier("ecom_express", "Ecom Express", "IN", 100099, "https://www.ecomexpress.in/tracking/", False),
    Carrier("xpressbees", "Xpressbees", "IN", 100101, "https://www.xpressbees.com/shipment/tracking", False),
    Carrier("shadowfax", "Shadowfax", "IN", 100102, "https://www.shadowfax.in/", False),
]}

UNIVERSAL = "https://t.17track.net/en#nums={id}"


def universal_url(number: str) -> str:
    """17TRACK's public page: works for any number, any carrier."""
    return UNIVERSAL.replace("{id}", quote(number, safe=""))
