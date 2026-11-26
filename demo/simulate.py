"""Fill a demo database by driving the REAL bot handlers with ~2 500 simulated users.

    python demo/simulate.py            # -> data/demo.db, data/demo_events.csv, prints the report

No Telegram, no network: updates go through aiogram's Dispatcher into a fake Bot API session.
Payments use the real Stars path (invoice -> pre_checkout_query -> successful_payment).
Traffic and conversion rates below are invented for the demo, not real campaign data.
"""
from __future__ import annotations

import asyncio
import random
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from funnel import report  # noqa: E402
from funnel.bot import App  # noqa: E402
from funnel.config import Settings  # noqa: E402
from funnel.store import Store  # noqa: E402
from funnel.testing import Harness, tg_user  # noqa: E402
from funnel.tracker import CsvSink, Tracker  # noqa: E402

# tag: (users, p_lang, p_free, p_file, p_checkout, p_pay)
SOURCES = {
    "ig_reel_12":      (520, .96, .70, .62, .20, .46),
    "ig_reel_07":      (290, .95, .60, .50, .12, .40),
    "ig_bio":          (180, .97, .66, .58, .18, .48),
    "tt_video_31":     (480, .90, .45, .32, .06, .33),
    "tt_bio":          (310, .92, .50, .38, .08, .36),
    "yt_desc":         (240, .98, .76, .68, .24, .52),
    "yt_shorts_04":    (210, .94, .55, .44, .11, .40),
    "tg_channel_post": (150, .98, .80, .70, .28, .55),
    "direct":          (110, .95, .58, .48, .15, .45),
    "invalid":         (12,  .90, .50, .40, .10, .40),
}
START = datetime(2026, 11, 8, 8, 0, tzinfo=timezone.utc)
DAYS = 14


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> str:
        return self.now.strftime("%Y-%m-%dT%H:%M:%SZ")

    def tick(self, lo: int = 5, hi: int = 120) -> None:
        self.now += timedelta(seconds=rng.randint(lo, hi))


rng = random.Random(2611)


async def run(db_path: Path, csv_path: Path) -> tuple[Store, Settings]:
    for p in (db_path, csv_path):
        p.unlink(missing_ok=True)
    clock = Clock()
    settings = Settings(payment_mode="stars", price_stars=250, admin_ids={1})
    store = Store(str(db_path))
    app = App(settings, store, Tracker(store, csv_sink=CsvSink(str(csv_path)), clock=clock))
    h = Harness(app)

    plan = [tag for tag, cfg in SOURCES.items() for _ in range(cfg[0])]
    rng.shuffle(plan)
    span = DAYS * 86400 / len(plan)
    paid: list[tuple[int, str]] = []
    for i, tag in enumerate(plan):
        clock.now = START + timedelta(seconds=i * span + rng.randint(0, int(span)))
        _, p_lang, p_free, p_file, p_checkout, p_pay = SOURCES[tag]
        u = tg_user(10_000_000 + i * 7919, lang=rng.choice(["en", "uk", "de"]))
        arg = {"direct": "", "invalid": "ig reel%2012"}.get(tag, tag)
        await h.send(u, f"/start {arg}".strip())
        if rng.random() > p_lang:
            continue
        clock.tick()
        await h.tap(u, "lang:" + ("uk" if rng.random() < .35 else "en"))
        warm = 0.5                      # skipped the free chapter: less likely to buy
        if rng.random() < p_free:
            clock.tick()
            await h.tap(u, "free")
            warm = 0.9
            if rng.random() < p_file / p_free:
                clock.tick(20, 300)
                await h.tap(u, "file")
                warm = 1.5
        # Some come back days later from another post: shows first- vs last-touch.
        if rng.random() < .08:
            clock.now += timedelta(days=rng.randint(1, 3))
            await h.send(u, "/start " + rng.choice(["yt_desc", "tg_channel_post", "ig_reel_12"]))
        if rng.random() < p_checkout * warm:
            clock.tick(30, 900)
            await h.tap(u, "buy")
            if rng.random() < p_pay:
                clock.tick(10, 90)
                charge = f"stxDEMO{i:06d}"
                await h.pay_stars(u, charge_id=charge)
                paid.append((u.id, charge))
    # Two refunds handled by the admin command, like in real life.
    admin = tg_user(1, "Owner")
    for _, charge in rng.sample(paid, 2):
        clock.tick(3600, 7200)
        await h.send(admin, f"/refund {charge}")
    await app.tracker.drain()
    return store, settings


def main() -> None:
    db, csv_path = ROOT / "data" / "demo.db", ROOT / "data" / "demo_events.csv"
    store, settings = asyncio.run(run(db, csv_path))
    rows, total = report.build(store)
    n = store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
    print(f"{n} events -> {db.relative_to(ROOT)} and {csv_path.relative_to(ROOT)}\n")
    print(report.to_text(rows, total, settings.star_usd))


if __name__ == "__main__":
    main()
