"""SQLite store: users (first/last source), events (also the outbox for Sheets), purchases.

SQLite is the source of truth. Google Sheets is a mirror: if Sheets is down, events wait
here with synced=0 and are pushed later, so the report never loses a sale.
"""
from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    user_id      INTEGER PRIMARY KEY,
    first_source TEXT NOT NULL,
    last_source  TEXT NOT NULL,
    lang         TEXT,
    created_at   TEXT NOT NULL,
    last_seen    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    event_id     TEXT PRIMARY KEY,
    ts           TEXT NOT NULL,
    user_id      INTEGER NOT NULL,
    event        TEXT NOT NULL,
    source       TEXT NOT NULL,     -- first-touch source of the user
    touch_source TEXT NOT NULL,     -- source of the latest /start before this event
    value        INTEGER NOT NULL DEFAULT 0,   -- Stars (purchase > 0, refund < 0)
    lang         TEXT,
    meta         TEXT,
    synced       INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_events_event ON events(event);
CREATE INDEX IF NOT EXISTS ix_events_synced ON events(synced);
CREATE TABLE IF NOT EXISTS purchases (
    charge_id    TEXT PRIMARY KEY,  -- telegram_payment_charge_id: one row per real payment
    user_id      INTEGER NOT NULL,
    product_id   TEXT NOT NULL,
    stars        INTEGER NOT NULL,
    touch_source TEXT NOT NULL DEFAULT 'direct',  -- last touch at purchase time (for refunds)
    ts           TEXT NOT NULL,
    refunded     INTEGER NOT NULL DEFAULT 0
);
"""


@dataclass
class User:
    user_id: int
    first_source: str
    last_source: str
    lang: str | None


@dataclass
class Event:
    event_id: str
    ts: str
    user_id: int
    event: str
    source: str
    touch_source: str
    value: int = 0
    lang: str | None = None
    meta: dict = field(default_factory=dict)


class Store:
    def __init__(self, path: str = ":memory:") -> None:
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    # --- users ---------------------------------------------------------------
    def touch_user(self, user_id: int, tag: str, now: str) -> bool:
        """Remember the source. First touch is kept forever, last touch is updated.

        A bare /start (direct) never overwrites a real last-touch tag: people often reopen
        the bot from the chat list, and that is not a new marketing touch. A broken tag
        (invalid) does not overwrite it either.
        Returns True if the user is new.
        """
        row = self.db.execute("SELECT last_source FROM users WHERE user_id=?", (user_id,)).fetchone()
        if row is None:
            self.db.execute(
                "INSERT INTO users(user_id, first_source, last_source, created_at, last_seen)"
                " VALUES(?,?,?,?,?)", (user_id, tag, tag, now, now))
            self.db.commit()
            return True
        last = row["last_source"] if tag in ("direct", "invalid") else tag
        self.db.execute("UPDATE users SET last_source=?, last_seen=? WHERE user_id=?",
                        (last, now, user_id))
        self.db.commit()
        return False

    def get_user(self, user_id: int) -> User | None:
        r = self.db.execute("SELECT * FROM users WHERE user_id=?", (user_id,)).fetchone()
        return User(r["user_id"], r["first_source"], r["last_source"], r["lang"]) if r else None

    def set_lang(self, user_id: int, lang: str) -> None:
        self.db.execute("UPDATE users SET lang=? WHERE user_id=?", (lang, user_id))
        self.db.commit()

    # --- events --------------------------------------------------------------
    def add_event(self, ev: Event) -> None:
        self.db.execute(
            "INSERT INTO events(event_id, ts, user_id, event, source, touch_source, value, lang, meta)"
            " VALUES(?,?,?,?,?,?,?,?,?)",
            (ev.event_id, ev.ts, ev.user_id, ev.event, ev.source, ev.touch_source, ev.value,
             ev.lang, json.dumps(ev.meta, ensure_ascii=False) if ev.meta else None))
        self.db.commit()

    def unsynced(self, limit: int = 200) -> list[Event]:
        rows = self.db.execute(
            "SELECT * FROM events WHERE synced=0 ORDER BY ts, rowid LIMIT ?", (limit,)).fetchall()
        return [Event(r["event_id"], r["ts"], r["user_id"], r["event"], r["source"],
                      r["touch_source"], r["value"], r["lang"],
                      json.loads(r["meta"]) if r["meta"] else {}) for r in rows]

    def mark_synced(self, event_ids: list[str]) -> None:
        self.db.executemany("UPDATE events SET synced=1 WHERE event_id=?", [(i,) for i in event_ids])
        self.db.commit()

    def mark_rejected(self, event_ids: list[str]) -> None:
        """The receiver refused these events as invalid: park them (synced=2) so they don't
        block everything behind them. They stay here for inspection and the local report."""
        self.db.executemany("UPDATE events SET synced=2 WHERE event_id=?", [(i,) for i in event_ids])
        self.db.commit()

    def count_unsynced(self) -> int:
        return self.db.execute("SELECT COUNT(*) FROM events WHERE synced=0").fetchone()[0]

    # --- purchases -----------------------------------------------------------
    def record_purchase(self, charge_id: str, user_id: int, product_id: str, stars: int,
                        now: str, touch_source: str = "direct") -> bool:
        """Insert a payment once. Returns False if this charge id was already recorded."""
        cur = self.db.execute(
            "INSERT OR IGNORE INTO purchases(charge_id, user_id, product_id, stars, touch_source, ts)"
            " VALUES(?,?,?,?,?,?)", (charge_id, user_id, product_id, stars, touch_source, now))
        self.db.commit()
        return cur.rowcount == 1

    def owns(self, user_id: int, product_id: str) -> bool:
        return self.db.execute(
            "SELECT 1 FROM purchases WHERE user_id=? AND product_id=? AND refunded=0",
            (user_id, product_id)).fetchone() is not None

    def get_purchase(self, charge_id: str) -> sqlite3.Row | None:
        return self.db.execute("SELECT * FROM purchases WHERE charge_id=?", (charge_id,)).fetchone()

    def mark_refunded(self, charge_id: str) -> bool:
        cur = self.db.execute("UPDATE purchases SET refunded=1 WHERE charge_id=? AND refunded=0",
                              (charge_id,))
        self.db.commit()
        return cur.rowcount == 1
