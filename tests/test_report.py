"""Report numbers, attribution models, output formats and the two CLIs."""
import csv

import make_links
import report as report_cli
from funnel import report
from funnel.store import Event, Store


def ev(store, i, user, event, source, touch=None, value=0, ts="2026-11-20T10:00:00Z"):
    store.add_event(Event(f"e{i:04d}", ts, user, event, source, touch or source, value))


def sample_store() -> Store:
    s = Store()
    n = iter(range(10_000))
    # user 1: ig_reel_12, full funnel, buys; opens free chapter twice (counted once)
    for e in ["start", "language", "free_open", "free_open", "file_download", "checkout"]:
        ev(s, next(n), 1, e, "ig_reel_12")
    ev(s, next(n), 1, "purchase", "ig_reel_12", value=250)
    # user 2: ig_reel_12, starts and leaves
    ev(s, next(n), 2, "start", "ig_reel_12")
    # user 3: tt_bio first, comes back via yt_desc and buys; later refunded
    ev(s, next(n), 3, "start", "tt_bio")
    ev(s, next(n), 3, "start", "tt_bio", touch="yt_desc", ts="2026-11-22T10:00:00Z")
    ev(s, next(n), 3, "checkout", "tt_bio", touch="yt_desc", ts="2026-11-22T10:01:00Z")
    ev(s, next(n), 3, "purchase", "tt_bio", touch="yt_desc", value=250, ts="2026-11-22T10:02:00Z")
    ev(s, next(n), 3, "refund", "tt_bio", touch="yt_desc", value=-250, ts="2026-11-23T10:00:00Z")
    # user 4: tt_video_31, buys
    ev(s, next(n), 4, "start", "tt_video_31", ts="2026-11-24T09:00:00Z")
    ev(s, next(n), 4, "purchase", "tt_video_31", value=250, ts="2026-11-24T09:05:00Z")
    return s


def by_key(rows):
    return {r.key: r for r in rows}


def test_first_touch_counts_unique_users_and_net_revenue():
    rows, total = report.build(sample_store())
    r = by_key(rows)
    assert r["ig_reel_12"].n("start") == 2 and r["ig_reel_12"].n("free_open") == 1
    assert r["ig_reel_12"].n("purchase") == 1 and r["ig_reel_12"].conversion == 0.5
    assert (r["tt_bio"].purchases, r["tt_bio"].refunds, r["tt_bio"].revenue) == (1, 1, 0)
    assert (total.n("start"), total.n("purchase"), total.revenue) == (4, 3, 500)
    assert [x.key for x in rows][0] in ("ig_reel_12", "tt_video_31")   # sorted by revenue


def test_last_touch_moves_the_sale():
    rows, _ = report.build(sample_store(), model="last")
    r = by_key(rows)
    assert r["yt_desc"].purchases == 1 and r["tt_bio"].purchases == 0


def test_group_by_platform():
    rows, _ = report.build(sample_store(), by="platform")
    r = by_key(rows)
    assert r["TikTok"].n("start") == 2 and r["Instagram"].revenue == 250
    assert r["TikTok"].revenue == 250        # tt_bio refunded (0) + tt_video_31 (250)


def test_date_filter():
    rows, total = report.build(sample_store(), since="2026-11-24")
    assert [x.key for x in rows] == ["tt_video_31"] and total.revenue == 250


def test_text_csv_html(tmp_path):
    rows, total = report.build(sample_store())
    text = report.to_text(rows, total, star_usd=0.013)
    assert "TOTAL" in text and "50.0%" in text and "6.50" in text      # 500 Stars * 0.013
    path = tmp_path / "r.csv"
    report.to_csv(rows, total, str(path))
    data = list(csv.DictReader(path.open()))
    assert data[-1]["source"] == "TOTAL" and data[-1]["revenue_stars"] == "500"
    page = report.to_html(rows, total)
    assert page.startswith("<!doctype html>") and "ig_reel_12" in page and "<script" not in page


def test_html_escapes_source_names():
    s = Store()
    ev(s, 1, 1, "start", "<b>x</b>")
    rows, total = report.build(s)
    assert "<b>x</b>" not in report.to_html(rows, total)


def test_report_cli(tmp_path, capsys):
    db = tmp_path / "f.db"
    src = sample_store()
    src.db.execute(f"VACUUM INTO '{db}'")
    out_csv, out_html = tmp_path / "o.csv", tmp_path / "o.html"
    assert report_cli.main(["--db", str(db), "--csv", str(out_csv), "--html", str(out_html)]) == 0
    printed = capsys.readouterr().out
    assert "ig_reel_12" in printed and out_csv.exists() and out_html.exists()
    assert report_cli.main(["--db", str(tmp_path / "missing.db")]) == 1


def test_make_links_cli(tmp_path, capsys):
    out = tmp_path / "links.csv"
    assert make_links.main(["--bot", "your_funnel_bot", "ig_reel_12", "TT_bio", "--out", str(out)]) == 0
    assert "https://t.me/your_funnel_bot?start=tt_bio" in capsys.readouterr().out
    rows = list(csv.DictReader(out.open()))
    assert [r["platform"] for r in rows] == ["Instagram", "TikTok"]
    assert make_links.main(["--bot", "your_funnel_bot", "ig reel"]) == 2
    assert make_links.main(["--bot", "your_funnel_bot", "tt_bio", "tt_bio"]) == 2
