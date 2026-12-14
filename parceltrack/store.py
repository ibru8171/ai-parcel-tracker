"""Watchlist: parcels the user wants to keep an eye on, stored in a local SQLite file.

For each parcel it keeps the nickname, the chosen carrier and the last result. On refresh it compares the
new status and latest event with the previous ones, so the app can highlight what changed.
"""
from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import models as m

SCHEMA = """
CREATE TABLE IF NOT EXISTS parcels (
    number      TEXT PRIMARY KEY,
    nickname    TEXT NOT NULL DEFAULT '',
    carrier_id  TEXT NOT NULL DEFAULT '',
    added_at    TEXT NOT NULL,
    checked_at  TEXT,
    status      TEXT NOT NULL DEFAULT 'unknown',
    last_event  TEXT NOT NULL DEFAULT '',
    changed     INTEGER NOT NULL DEFAULT 0,
    change_note TEXT NOT NULL DEFAULT '',
    snapshot    TEXT
)
"""


@dataclass
class Item:
    number: str
    nickname: str
    carrier_id: str
    added_at: datetime
    checked_at: Optional[datetime]
    status: str
    last_event: str
    changed: bool
    change_note: str
    tracking: Optional[m.Tracking]


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _event_key(t: m.Tracking) -> str:
    e = t.latest
    return f"{e.time.isoformat()}|{e.description}" if e else ""


class Watchlist:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(":memory:") if self.path == ":memory:" else None
        with closing(self._conn()) as c, c:
            c.execute(SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        if self._mem is not None:
            return _NoClose(self._mem)
        return sqlite3.connect(self.path)

    def add(self, number: str, nickname: str = "", carrier_id: str = "") -> None:
        with closing(self._conn()) as c, c:
            c.execute("INSERT INTO parcels(number, nickname, carrier_id, added_at) VALUES (?,?,?,?) "
                      "ON CONFLICT(number) DO UPDATE SET nickname=excluded.nickname, carrier_id=excluded.carrier_id",
                      (number, nickname.strip(), carrier_id, _now().isoformat()))

    def remove(self, numbers: list[str]) -> None:
        with closing(self._conn()) as c, c:
            c.executemany("DELETE FROM parcels WHERE number=?", [(n,) for n in numbers])

    def update(self, t: m.Tracking, checked_at: Optional[datetime] = None) -> bool:
        """Save a fresh result. Returns True when the status or latest event changed since the last check."""
        with closing(self._conn()) as c, c:
            row = c.execute("SELECT status, last_event, checked_at FROM parcels WHERE number=?",
                            (t.number,)).fetchone()
            if row is None:
                return False
            old_status, old_event, old_checked = row
            if t.state != m.OK:                        # keep the last good snapshot; just record the check
                c.execute("UPDATE parcels SET checked_at=?, changed=0 WHERE number=?",
                          ((checked_at or _now()).isoformat(), t.number))
                return False
            new_event = _event_key(t)
            changed = old_checked is not None and (t.status != old_status or new_event != old_event)
            note = ""
            if changed and t.status != old_status:
                note = f"{m.LABEL.get(old_status, old_status)} → {m.LABEL[t.status]}"
            elif changed:
                note = f"New update: {t.latest.description}" if t.latest else "New update"
            c.execute("UPDATE parcels SET checked_at=?, status=?, last_event=?, changed=?, change_note=?, "
                      "snapshot=? WHERE number=?",
                      ((checked_at or _now()).isoformat(), t.status, new_event, int(changed), note,
                       json.dumps(t.to_dict()), t.number))
            return changed

    def items(self) -> list[Item]:
        with closing(self._conn()) as c:
            rows = c.execute("SELECT number, nickname, carrier_id, added_at, checked_at, status, last_event, "
                             "changed, change_note, snapshot FROM parcels ORDER BY added_at").fetchall()
        out = []
        for r in rows:
            snap = m.Tracking.from_dict(json.loads(r[9])) if r[9] else None
            out.append(Item(r[0], r[1], r[2], datetime.fromisoformat(r[3]),
                            datetime.fromisoformat(r[4]) if r[4] else None, r[5], r[6], bool(r[7]), r[8], snap))
        return out

    def numbers(self) -> list[str]:
        return [i.number for i in self.items()]


class _NoClose:
    """Wraps the shared in-memory connection so ``closing`` does not destroy it (used by tests)."""

    def __init__(self, conn: sqlite3.Connection):
        self._c = conn

    def __getattr__(self, name):
        return getattr(self._c, name)

    def __enter__(self):
        return self._c.__enter__()

    def __exit__(self, *exc):
        return self._c.__exit__(*exc)

    def close(self):
        pass
