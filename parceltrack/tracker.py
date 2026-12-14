"""Send each number to the right provider.

Demo numbers always go to the demo provider and are never sent to a live API. Other numbers go to the
live provider when one is configured; without one, the result says so and the app shows the carrier's
official tracking link instead.
"""
from __future__ import annotations

from typing import Optional

from . import models as m
from .carriers import CARRIERS
from .providers.base import Provider, Request
from .providers.demo import DemoProvider, is_demo

NO_LIVE = ("Live status needs a 17TRACK API key (free tier available; see the sidebar). "
           "Until then, use the official tracking link.")


def track(numbers: dict[str, str], live: Optional[Provider] = None,
          demo: Optional[DemoProvider] = None) -> dict[str, m.Tracking]:
    """``numbers`` maps tracking number -> chosen carrier id ('' when unknown)."""
    demo = demo or DemoProvider()
    demo_reqs, live_reqs, out = [], [], {}
    for number, cid in numbers.items():
        carrier = CARRIERS.get(cid)
        req = Request(number, carrier.seventeen_code if carrier else None, carrier.name if carrier else "")
        (demo_reqs if is_demo(number) else live_reqs).append(req)
    if demo_reqs:
        out.update(demo.track(demo_reqs))
    if live_reqs:
        if live is None:
            for r in live_reqs:
                out[r.number] = m.Tracking(r.number, m.LINK_ONLY, r.carrier_name, message=NO_LIVE)
        else:
            out.update(live.track(live_reqs))
    return out
