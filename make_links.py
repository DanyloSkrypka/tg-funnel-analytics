"""Tracked links for social media: one tag per post / bio / ad.

    python make_links.py --bot your_funnel_bot ig_reel_12 tt_bio yt_desc
    python make_links.py --bot your_funnel_bot --from campaigns.txt --out links.csv

campaigns.txt: one tag per line, "#" starts a comment. Tags are checked against Telegram's
rules (1-64 chars, a-z 0-9 _ -); a bad tag stops the run so a broken link never gets posted.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys

from funnel.sources import make_link, platform_of, validate_tag

WHERE = {
    "Instagram": "Reel caption / ManyChat DM button / bio link",
    "TikTok": "Bio link / pinned comment",
    "YouTube": "Description / pinned comment",
    "Telegram": "Channel post button",
}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Generate t.me deep links with source tags")
    ap.add_argument("tags", nargs="*")
    ap.add_argument("--bot", default=os.environ.get("BOT_USERNAME", ""), help="bot username")
    ap.add_argument("--from", dest="src", help="file with one tag per line")
    ap.add_argument("--out", help="write links to CSV")
    a = ap.parse_args(argv)

    tags = list(a.tags)
    if a.src:
        with open(a.src, encoding="utf-8") as f:
            tags += [ln.split("#", 1)[0].strip() for ln in f if ln.split("#", 1)[0].strip()]
    if not a.bot or not tags:
        ap.error("need --bot (or BOT_USERNAME) and at least one tag")

    errors, rows, seen = [], [], set()
    for raw in tags:
        try:
            tag = validate_tag(raw)
        except ValueError as e:
            errors.append(str(e))
            continue
        if tag in seen:
            errors.append(f"{tag}: duplicate tag")
            continue
        seen.add(tag)
        try:
            link = make_link(a.bot, tag)
        except ValueError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        rows.append((tag, platform_of(tag), link, WHERE.get(platform_of(tag), "")))
    if errors:
        print("Fix these tags first:\n  " + "\n  ".join(errors), file=sys.stderr)
        return 2

    w = max(len(r[0]) for r in rows)
    for tag, platform, link, _ in rows:
        print(f"{tag.ljust(w)}  {platform:<10}  {link}")
    if a.out:
        with open(a.out, "w", newline="", encoding="utf-8") as f:
            cw = csv.writer(f)
            cw.writerow(["tag", "platform", "link", "where_to_put_it"])
            cw.writerows(rows)
        print(f"\n{len(rows)} links -> {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
