"""Provider interface: anything that can turn tracking numbers into ``Tracking`` results.

To add another tracking service (for example AfterShip), write a class with a ``name`` and a ``track``
method that returns one ``Tracking`` per requested number, and register it in the app.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from ..models import Tracking


@dataclass(frozen=True)
class Request:
    number: str
    carrier_code: Optional[int] = None     # the provider's own carrier code, if the user picked one
    carrier_name: str = ""


class Provider(Protocol):
    name: str

    def track(self, requests: list[Request]) -> dict[str, Tracking]:
        """One result per requested number. Must not raise for per-number problems."""
        ...
