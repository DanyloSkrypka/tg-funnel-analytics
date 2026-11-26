"""Event tracking: SQLite (always) + optional CSV + optional Google Sheets via Apps Script.

The bot must never wait for, or crash because of, Google. `track()` writes to SQLite and
returns; pushing to Sheets happens in the background and failures are retried later.
"""
from __future__ import annotations

import asyncio
import csv
import hashlib
import json
import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Awaitable, Callable

from .sources import DIRECT, platform_of
from .store import Event, Store

log = logging.getLogger("funnel.tracker")

CSV_FIELDS = ["event_id", "ts", "user_id", "event", "source", "touch_source", "platform",
              "value", "lang", "meta"]

# (url, json_body) -> (http_status, parsed_json_or_empty_dict)
Poster = Callable[[str, dict], Awaitable[tuple[int, dict]]]


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


async def aiohttp_poster(url: str, body: dict) -> tuple[int, dict]:
    """POST JSON to an Apps Script web app.

    Apps Script answers a POST with 302 to script.googleusercontent.com; aiohttp follows
    it as GET (like curl -L), which is exactly how the web app returns its JSON output.
    """
    import aiohttp

    timeout = aiohttp.ClientTimeout(total=15)
    async with aiohttp.ClientSession(timeout=timeout) as s:
        async with s.post(url, json=body, allow_redirects=True) as r:
            try:
                data = json.loads(await r.text())
            except ValueError:
                data = {}
            return r.status, data if isinstance(data, dict) else {}


class CsvSink:
    def __init__(self, path: str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, ev: Event) -> None:
        new = not self.path.exists() or self.path.stat().st_size == 0
        with self.path.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(CSV_FIELDS)
            w.writerow([ev.event_id, ev.ts, ev.user_id, ev.event, ev.source, ev.touch_source,
                        platform_of(ev.source), ev.value, ev.lang or "",
                        json.dumps(ev.meta, ensure_ascii=False) if ev.meta else ""])


class SheetsSync:
    """Pushes unsynced events from SQLite to the Apps Script webhook in batches."""

    def __init__(self, store: Store, url: str, secret: str, poster: Poster = aiohttp_poster,
                 hash_ids: bool = True, salt: str = "", batch: int = 100) -> None:
        self.store, self.url, self.secret = store, url, secret
        self.poster, self.hash_ids, self.salt, self.batch = poster, hash_ids, salt, batch
        self._lock = asyncio.Lock()
        self.failures = 0
        self.retry_at = 0.0          # monotonic time; after a failure wait before trying again
        self.backoff = 0.0

    def user_key(self, user_id: int) -> str:
        if not self.hash_ids:
            return str(user_id)
        return hashlib.sha256(f"{self.salt}:{user_id}".encode()).hexdigest()[:12]

    def row(self, ev: Event) -> dict:
        return {"event_id": ev.event_id, "ts": ev.ts, "user": self.user_key(ev.user_id),
                "event": ev.event, "source": ev.source, "touch_source": ev.touch_source,
                "platform": platform_of(ev.source), "value": ev.value, "lang": ev.lang or "",
                "meta": json.dumps(ev.meta, ensure_ascii=False) if ev.meta else ""}

    def _failed(self) -> None:
        self.failures += 1
        self.backoff = min(max(self.backoff * 2, 15.0), 300.0)   # 15 s, 30 s, ... 5 min
        self.retry_at = time.monotonic() + self.backoff

    async def flush(self, force: bool = False) -> int:
        """Send everything that is not synced yet. Returns the number of events confirmed.
        After a failure, calls are skipped until the backoff expires (unless force=True), so
        a dead endpoint isn't hit on every user action."""
        sent = 0
        if not force and time.monotonic() < self.retry_at:
            return 0
        async with self._lock:
            while True:
                events = self.store.unsynced(self.batch)
                if not events:
                    return sent
                body = {"secret": self.secret, "events": [self.row(e) for e in events]}
                try:
                    status, data = await self.poster(self.url, body)
                except Exception as exc:  # network down, DNS, timeout...
                    self._failed()
                    log.warning("sheets push failed (%s), %d events wait in SQLite", exc, len(events))
                    return sent
                if status == 200 and data.get("error") == "invalid events":
                    # Retrying can't fix bad data: park the batch, keep the queue moving.
                    log.error("sheets refused %d events as invalid: %s", len(events),
                              data.get("details"))
                    self.store.mark_rejected([e.event_id for e in events])
                    continue
                if status != 200 or not data.get("ok"):
                    self._failed()
                    log.warning("sheets push rejected: HTTP %s %s", status, data.get("error", ""))
                    return sent
                # The script dedupes by event_id, so a retry after a lost response is safe.
                self.store.mark_synced([e.event_id for e in events])
                sent += len(events)
                self.backoff, self.retry_at = 0.0, 0.0


class Tracker:
    def __init__(self, store: Store, csv_sink: CsvSink | None = None,
                 sheets: SheetsSync | None = None, clock: Callable[[], str] = utcnow) -> None:
        self.store, self.csv, self.sheets, self.clock = store, csv_sink, sheets, clock
        self._task: asyncio.Task | None = None

    def track(self, user_id: int, event: str, value: int = 0, meta: dict | None = None,
              touch_source: str | None = None) -> Event:
        u = self.store.get_user(user_id)
        ev = Event(event_id=uuid.uuid4().hex, ts=self.clock(), user_id=user_id, event=event,
                   source=u.first_source if u else DIRECT,
                   touch_source=touch_source or (u.last_source if u else DIRECT),
                   value=value, lang=u.lang if u else None, meta=meta or {})
        self.store.add_event(ev)
        if self.csv:
            try:
                self.csv.write(ev)
            except OSError as exc:
                log.warning("csv write failed: %s", exc)
        self._kick()
        return ev

    def _kick(self) -> None:
        if not self.sheets or (self._task and not self._task.done()):
            return
        try:
            self._task = asyncio.get_running_loop().create_task(self.sheets.flush())
        except RuntimeError:  # no loop (sync scripts): the periodic flush will pick it up
            pass

    async def drain(self) -> None:
        """Wait for the background push (tests, shutdown) and push whatever is left."""
        if self._task:
            await asyncio.gather(self._task, return_exceptions=True)
        if self.sheets:
            await self.sheets.flush(force=True)

    async def run_periodic_flush(self, every: float = 30.0) -> None:
        while True:
            await asyncio.sleep(every)
            try:
                if self.sheets and self.store.count_unsynced():
                    await self.sheets.flush()
            except Exception:  # never let the retry loop die
                log.exception("periodic flush failed")
