"""apps_script.gs executed in Node with mocked Google services (tools/gas_harness.js).

Contract test: the exact JSON the Python bot sends is fed to the script's doPost, and the
script's Summary tab must match the Python report. Skipped if Node.js is not installed.
"""
import json
import shutil
import subprocess
from pathlib import Path

import pytest
from conftest import SHEETS_SECRET, make_harness

from funnel import report
from funnel.testing import tg_user

ROOT = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js not installed")


def run_gas(calls, secret=SHEETS_SECRET):
    payload = {"properties": {"SECRET": secret}, "calls": calls}
    out = subprocess.run(["node", str(ROOT / "tools" / "gas_harness.js"), str(ROOT / "apps_script.gs")],
                         input=json.dumps(payload), capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def ev(i, **kw):
    base = {"event_id": f"evt{i:08d}", "ts": "2026-11-20T10:00:00Z", "user": "u1", "event": "start",
            "source": "ig_reel_12", "touch_source": "ig_reel_12", "platform": "Instagram",
            "value": 0, "lang": "en", "meta": ""}
    base.update(kw)
    return base


def test_rejects_wrong_secret_and_bad_json():
    r = run_gas([{"fn": "doPost", "body": {"secret": "nope", "events": [ev(1)]}},
                 {"fn": "doPost", "raw": "{not json"}])
    assert r["results"][0] == {"ok": False, "error": "unauthorized"}
    assert r["results"][1]["error"] == "invalid JSON"
    assert "Events" not in r["sheets"]


def test_appends_and_dedupes_even_after_cache_eviction():
    batch = {"secret": SHEETS_SECRET, "events": [ev(1), ev(2, event="language")]}
    r = run_gas([{"fn": "doPost", "body": batch},
                 {"fn": "doPost", "body": batch},            # retry: served from cache
                 {"fn": "__evictCache"},
                 {"fn": "doPost", "body": batch},            # retry after cache expiry: sheet lookup
                 {"fn": "doGet"}])
    assert r["results"][0] == {"ok": True, "added": 2, "duplicates": 0}
    assert r["results"][1] == {"ok": True, "added": 0, "duplicates": 2}
    assert r["results"][3] == {"ok": True, "added": 0, "duplicates": 2}
    assert r["results"][4] == {"ok": True, "events": 2}
    events = r["sheets"]["Events"]
    assert events[0][:4] == ["event_id", "ts", "user", "event"] and len(events) == 3


def test_invalid_event_rejects_whole_batch():
    r = run_gas([{"fn": "doPost", "body": {"secret": SHEETS_SECRET, "events": [
        ev(1), ev(2, source="IG Reel"), ev(3, event="DROP TABLE")]}}])
    res = r["results"][0]
    assert res["ok"] is False and len(res["details"]) == 2


def test_manychat_style_event_without_ts():
    r = run_gas([{"fn": "doPost", "body": {"secret": SHEETS_SECRET, "events": [
        {"event_id": "mc-123456-ig_reel_12", "user": "mc_123456", "event": "ig_dm_sent",
         "source": "ig_reel_12"}]}}])
    assert r["results"][0]["added"] == 1
    row = r["sheets"]["Events"][1]
    assert row[1].startswith("20") and row[3] == "ig_dm_sent"


async def test_summary_matches_python_report():
    hook_rows = []

    async def capture(url, body):            # what the bot would POST to Apps Script
        hook_rows.extend(body["events"])
        return 200, {"ok": True}

    h = make_harness("stars", poster=capture)
    plan = [("ig_reel_12", True), ("ig_reel_12", False), ("ig_reel_12", True), ("tt_bio", False),
            ("yt_desc", True), ("tt_bio", True)]
    for i, (tag, buys) in enumerate(plan):
        u = tg_user(500 + i)
        await h.send(u, f"/start {tag}")
        await h.tap(u, "lang:en")
        await h.tap(u, "free")
        await h.tap(u, "buy")
        if buys:
            await h.pay_stars(u, charge_id=f"stx{i}")
    await h.send(tg_user(999), "/refund stx5")
    await h.app.tracker.drain()

    r = run_gas([{"fn": "doPost", "body": {"secret": SHEETS_SECRET, "events": hook_rows}},
                 {"fn": "rebuildSummary"}])
    assert r["results"][0]["added"] == len(hook_rows)
    header, *body = [row for row in r["sheets"]["Summary"] if len(row) > 2]
    gas = {row[0]: dict(zip(header, row)) for row in body}

    rows, _ = report.build(h.app.store)
    for py in rows:
        g = gas[py.key]
        assert [g[s] for s in ("start", "language", "free_open", "checkout", "purchase")] == \
               [py.n(s) for s in ("start", "language", "free_open", "checkout", "purchase")]
        assert (g["purchases"], g["refunds"], g["revenue_stars"]) == (py.purchases, py.refunds, py.revenue)
    assert gas["tt_bio"]["revenue_stars"] == 0 and gas["ig_reel_12"]["revenue_stars"] == 500


def test_big_batch_and_summary_order_and_dm_column():
    evs = [ev(i, user=f"u{i}") for i in range(150)]                       # 150 starts on ig_reel_12
    evs += [ev(1000 + i, user=f"t{i}", source="tt_bio", touch_source="tt_bio", platform="TikTok")
            for i in range(10)]
    evs += [ev(2000, user="t1", event="purchase", source="tt_bio", value=250, platform="TikTok")]
    evs += [{"event_id": f"mc-{i}-ig_reel_12", "user": f"mc_{i}", "event": "ig_dm_sent",
             "source": "ig_reel_12"} for i in range(40)]
    r = run_gas([{"fn": "doPost", "body": {"secret": SHEETS_SECRET, "events": evs}},
                 {"fn": "rebuildSummary"}])
    assert r["results"][0] == {"ok": True, "added": 201, "duplicates": 0}  # >100: cache in chunks
    header, *body = [row for row in r["sheets"]["Summary"] if len(row) > 2]
    assert header[:4] == ["source", "platform", "ig_dm_sent", "start"]
    assert [row[0] for row in body] == ["tt_bio", "ig_reel_12"]          # by revenue, not by starts
    ig = dict(zip(header, body[1]))
    assert (ig["ig_dm_sent"], ig["start"], ig["platform"]) == (40, 150, "Instagram")
