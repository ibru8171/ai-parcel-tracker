"""Parcel tracker: paste tracking numbers (or a whole SMS / e-mail), see where each parcel is and what to do."""
from .carriers import CARRIERS, universal_url
from .detect import Candidate, detect, extract_ids, is_ambiguous
from .insights import analyse
from .models import LABEL, Tracking
from .store import Watchlist
from .tracker import track

__all__ = ["CARRIERS", "universal_url", "Candidate", "detect", "extract_ids", "is_ambiguous", "analyse",
           "LABEL", "Tracking", "Watchlist", "track"]
