"""Sheets webhook sync and CSV sink, with a fake webhook (no network)."""
import asyncio
import csv
import hashlib

from conftest import SHEETS_SECRET, SHEETS_URL, make_harness

from funnel.store import Store
from funnel.testing import tg_user
from funnel.tracker import CsvSink, SheetsSync, Tracker


class FakeWebhook:
    """Behaves like the Apps Script web app: dedupes by event_id, can be made to fail."""

    def __init__(self):
        self.calls, self.rows, self.mode = [], {}, "ok"

    async def __call__(self, url, body):
        self.calls.append((url, body))
        if self.mode == "down":
            raise ConnectionError("network unreachable")
        if self.mode == "500":
            return 500, {}
        if body.get("secret") != SHEETS_SECRET:
            return 200, {"ok": False, "error": "unauthorized"}
        added = 0
        for ev in body["events"]:
            if ev["event_id"] not in self.rows:
                self.rows[ev["event_id"]] = ev
                added += 1
        return 200, {"ok": True, "added": added, "duplicates": len(body["events"]) - added}


async def test_events_reach_sheets_with_hashed_user_ids():
    hook = FakeWebhook()
    h = make_harness("stars", poster=hook)
    u = tg_user(424242)
    await h.send(u, "/start ig_reel_12")
    await h.tap(u, "lang:en")
    await h.app.tracker.drain()
    assert h.app.store.count_unsynced() == 0
    rows = list(hook.rows.values())
    assert [r["event"] for r in rows] == ["start", "language"]
    url, body = hook.calls[0]
    assert url == SHEETS_URL and body["secret"] == SHEETS_SECRET
    expected = hashlib.sha256(b"salt:424242").hexdigest()[:12]
    assert all(r["user"] == expected for r in rows)          # Telegram id never leaves the server
    assert rows[0]["platform"] == "Instagram" and rows[1]["lang"] == "en"


async def test_sheets_down_events_wait_and_are_retried():
    hook = FakeWebhook()
    hook.mode = "down"
    h = make_harness("stars", poster=hook)
    u = tg_user(1)
    await h.send(u, "/start tt_bio")                 # the bot answers even though Sheets is down
    await h.tap(u, "lang:en")
    await h.app.tracker.drain()
    assert h.session.calls("EditMessageText")        # menu shown
    assert h.app.store.count_unsynced() == 2 and not hook.rows
    hook.mode = "500"
    await h.app.tracker.drain()
    assert h.app.store.count_unsynced() == 2
    hook.mode = "ok"
    await h.app.tracker.drain()
    assert h.app.store.count_unsynced() == 0 and len(hook.rows) == 2


async def test_wrong_secret_keeps_events_in_sqlite():
    hook = FakeWebhook()
    store = Store()
    sync = SheetsSync(store, SHEETS_URL, "wrong", poster=hook)
    tr = Tracker(store, sheets=sync)
    tr.track(1, "start")
    await tr.drain()
    assert store.count_unsynced() == 1 and sync.failures >= 1


async def test_retry_after_lost_response_does_not_duplicate():
    hook = FakeWebhook()
    store = Store()
    sync = SheetsSync(store, SHEETS_URL, SHEETS_SECRET, poster=hook)
    tr = Tracker(store, sheets=sync)
    tr.track(1, "start")
    await tr.drain()
    store.db.execute("UPDATE events SET synced=0")   # pretend the 200 response was lost
    await sync.flush()
    assert len(hook.calls) == 2 and len(hook.rows) == 1


async def test_large_backlog_is_sent_in_batches():
    hook = FakeWebhook()
    store = Store()
    sync = SheetsSync(store, SHEETS_URL, SHEETS_SECRET, poster=hook, batch=100)
    tr = Tracker(store)                               # tracked offline, synced later
    for i in range(250):
        tr.track(i, "start")
    assert await sync.flush() == 250
    assert [len(b["events"]) for _, b in hook.calls] == [100, 100, 50]


async def test_hashing_can_be_disabled():
    store = Store()
    sync = SheetsSync(store, SHEETS_URL, SHEETS_SECRET, poster=FakeWebhook(), hash_ids=False)
    assert sync.user_key(77) == "77"


async def test_csv_sink_writes_header_once(tmp_path):
    path = tmp_path / "events.csv"
    h = make_harness("demo", csv_sink=CsvSink(str(path)))
    u = tg_user(5)
    await h.send(u, "/start yt_desc")
    await h.tap(u, "lang:uk")
    await h.tap(u, "buy")
    await h.tap(u, "demo_pay")
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert [r["event"] for r in rows] == ["start", "language", "checkout", "purchase"]
    assert rows[-1]["value"] == "250" and rows[-1]["platform"] == "YouTube"
    assert path.read_text(encoding="utf-8").count("event_id,ts") == 1


async def test_real_http_poster_follows_apps_script_redirect():
    """Apps Script answers POST /exec with 302 -> GET googleusercontent.com/echo (JSON).
    Reproduced on 127.0.0.1 with aiohttp's own server: no internet involved."""
    from aiohttp import web
    from aiohttp.test_utils import TestServer

    from funnel.tracker import aiohttp_poster

    received = []

    async def exec_(request):
        received.append(await request.json())
        raise web.HTTPFound("/echo?user_content_key=abc")

    async def echo(request):
        assert request.method == "GET"
        return web.Response(text='{"ok": true, "added": 1, "duplicates": 0}',
                            content_type="application/json")

    app = web.Application()
    app.router.add_post("/macros/s/FAKE/exec", exec_)
    app.router.add_get("/echo", echo)
    async with TestServer(app, host="127.0.0.1") as server:
        status, data = await aiohttp_poster(str(server.make_url("/macros/s/FAKE/exec")),
                                            {"secret": "s", "events": [{"event_id": "x"}]})
    assert status == 200 and data["ok"] is True
    assert received == [{"secret": "s", "events": [{"event_id": "x"}]}]


async def test_backoff_after_failure_then_forced_drain():
    hook = FakeWebhook()
    hook.mode = "down"
    store = Store()
    sync = SheetsSync(store, SHEETS_URL, SHEETS_SECRET, poster=hook)
    tr = Tracker(store, sheets=sync)
    tr.track(1, "start")
    await tr.drain()
    calls = len(hook.calls)
    for i in range(5):                                # users keep clicking while Google is down
        tr.track(1, "free_open")
        await asyncio.sleep(0)
    await sync.flush()
    assert len(hook.calls) == calls                   # no request per click during backoff
    hook.mode = "ok"
    await tr.drain()                                  # shutdown / periodic retry forces a try
    assert store.count_unsynced() == 0 and sync.backoff == 0


async def test_invalid_batch_is_parked_and_queue_moves_on():
    seen = []

    async def picky(url, body):
        seen.append(len(body["events"]))
        if any(e["source"] == "bad source" for e in body["events"]):
            return 200, {"ok": False, "error": "invalid events", "details": ["0: bad source"]}
        return 200, {"ok": True}

    store = Store()
    sync = SheetsSync(store, SHEETS_URL, SHEETS_SECRET, poster=picky, batch=2)
    tr = Tracker(store)
    store.touch_user(1, "bad source", "2026-11-20T10:00:00Z")   # e.g. written by an old version
    tr.track(1, "start")
    tr.track(1, "language")
    store.touch_user(2, "yt_desc", "2026-11-20T10:00:00Z")
    tr.track(2, "start")
    assert await sync.flush() == 1
    assert store.count_unsynced() == 0
    parked = store.db.execute("SELECT COUNT(*) FROM events WHERE synced=2").fetchone()[0]
    assert parked == 2
