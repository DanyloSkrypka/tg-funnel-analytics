"""Source report from the bot's SQLite database.

    python report.py                                  # data/funnel.db, by source, first-touch
    python report.py --db data/demo.db --by platform
    python report.py --db data/demo.db --model last --since 2026-11-20
    python report.py --db data/demo.db --csv report.csv --html report.html
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from funnel import report
from funnel.store import Store


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="source -> starts -> purchases -> revenue")
    ap.add_argument("--db", default=os.environ.get("DB_PATH", "data/funnel.db"))
    ap.add_argument("--by", choices=["source", "platform"], default="source")
    ap.add_argument("--model", choices=["first", "last"], default="first",
                    help="attribution: first touch (default) or last touch")
    ap.add_argument("--since", help="YYYY-MM-DD, inclusive (UTC)")
    ap.add_argument("--until", help="YYYY-MM-DD, exclusive (UTC)")
    ap.add_argument("--csv", help="also write the table to this CSV file")
    ap.add_argument("--html", help="also write a standalone HTML report")
    ap.add_argument("--title", default="Telegram funnel report", help="HTML page title")
    ap.add_argument("--star-usd", type=float, default=float(os.environ.get("STAR_USD", "0.013")),
                    help="approx. USD per Star for the ~USD column (default 0.013)")
    a = ap.parse_args(argv)

    if not Path(a.db).exists():
        print(f"No database at {a.db}. Run the bot, or `python demo/simulate.py` for demo data.",
              file=sys.stderr)
        return 1
    store = Store(a.db)
    rows, total = report.build(store, by=a.by, model=a.model, since=a.since, until=a.until)
    if not rows:
        print("No events in this period.")
        return 0
    first, last = store.db.execute("SELECT MIN(ts), MAX(ts) FROM events").fetchone()
    period = f"{a.since or first[:10]} .. {a.until or last[:10]}"
    title = f"Funnel by {a.by} ({a.model}-touch), {period}"
    print(report.to_text(rows, total, a.star_usd, title=title))
    if a.csv:
        report.to_csv(rows, total, a.csv, a.star_usd)
        print(f"\nCSV  -> {a.csv}")
    if a.html:
        Path(a.html).write_text(report.to_html(rows, total, a.star_usd, title=a.title,
                                               subtitle=title), encoding="utf-8")
        print(f"HTML -> {a.html}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
