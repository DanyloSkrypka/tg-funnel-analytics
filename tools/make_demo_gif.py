"""Render docs/demo.gif from a real run of the bot handlers (fake Telegram, no network).

    python tools/make_demo_gif.py      # needs data/demo.db + docs/report.png for the last frame

Left: the chat exactly as the handlers produced it. Right: the events written to SQLite
(and mirrored to Google Sheets) after each step. Last frame: the report from demo data.
"""
from __future__ import annotations

import asyncio
import re
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from funnel.bot import App  # noqa: E402
from funnel.config import Settings  # noqa: E402
from funnel.store import Store  # noqa: E402
from funnel.testing import Harness, tg_user  # noqa: E402
from funnel.tracker import Tracker  # noqa: E402

W, H = 1200, 700
UNI = "/System/Library/Fonts/Supplemental/Arial Unicode.ttf"
MONO = "/System/Library/Fonts/Menlo.ttc"


def f(size, mono=False):
    try:
        return ImageFont.truetype(MONO if mono else UNI, size)
    except OSError:
        return ImageFont.load_default()


F_TXT, F_SMALL, F_BTN, F_MONO, F_H = f(15), f(12), f(14), f(13, True), f(20)
C = {"bg": "#0f1420", "chat": "#99b7d3", "bot": "#ffffff", "user": "#e1f8cb", "btn": "#5b8fc4",
     "ink": "#141824", "mute": "#6b7280", "panel": "#161c2b", "line": "#273047", "acc": "#4ea1ff",
     "new": "#2c4a2a", "txt": "#e8ecf4", "gold": "#f2b51d"}


def clean(s: str) -> str:
    return re.sub(r"<[^>]+>", "", s or "").replace("⭐", "★")


def wrap(draw, text, font, width):
    out = []
    for para in text.split("\n"):
        words, line = para.split(" "), ""
        for w in words:
            test = (line + " " + w).strip()
            if draw.textlength(test, font=font) <= width:
                line = test
            else:
                out.append(line)
                line = w
        out.append(line)
    return out


async def record():
    """Run one user through the funnel; after each action keep (action, new msgs, new events)."""
    store = Store()
    t = iter(["19:04:05", "19:04:11", "19:04:30", "19:05:02", "19:07:40", "19:08:15"])
    clock = lambda: f"2026-11-24T{next(t, '19:09:00')}Z"  # noqa: E731
    app = App(Settings(payment_mode="stars", price_stars=250), store, Tracker(store, clock=clock))
    h = Harness(app)
    u = tg_user(31337, "Maria")
    steps = []

    async def act(label, coro):
        n_log = len(h.session.log)
        n_ev = store.db.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        await coro
        msgs = [m for m in h.session.log[n_log:]
                if m.method in ("SendMessage", "EditMessageText", "SendDocument", "SendInvoice")]
        evs = store.db.execute("SELECT ts, event, source, touch_source, value FROM events ORDER BY rowid LIMIT -1 OFFSET ?",
                               (n_ev,)).fetchall()
        steps.append((label, msgs, [tuple(e) for e in evs]))

    await act("Taps the link in an Instagram Reel:  t.me/your_funnel_bot?start=ig_reel_12",
              h.send(u, "/start ig_reel_12"))
    await act("English", h.tap(u, "lang:en"))
    await act("Read the free chapter", h.tap(u, "free"))
    await act("Download the chapter (PDF)", h.tap(u, "file"))
    await act("Buy the e-book — 250 ★", h.tap(u, "buy"))
    await act("Pays 250 ★ in the Telegram payment sheet", h.pay_stars(u, charge_id="stxDEMO"))
    return steps


def bubble_items(steps, upto):
    """Inline-button taps send no chat message in Telegram, so they are shown as a small
    note; an edited message replaces the bot message it edits (language prompt -> menu)."""
    items = []
    for i, (label, msgs, _) in enumerate(steps[:upto]):
        items.append(("note", label if i in (0, 5) else f"taps  “{label}”", []))
        for m in msgs:
            if m.method == "SendDocument":
                items.append(("doc", m.payload["filename"], []))
            elif m.method == "SendInvoice":
                items.append(("invoice", f"{clean(m.text)}\n250 ★  ·  Telegram Stars", []))
            else:
                item = ("bot", clean(m.text), [[clean(b[0]) for b in row] for row in m.buttons])
                if m.method == "EditMessageText":
                    j = max(k for k, it in enumerate(items) if it[0] == "bot")
                    items[j] = item
                else:
                    items.append(item)
    return items


def draw_chat(img, items):
    d = ImageDraw.Draw(img)
    x0, y0, cw, ch = 40, 70, 440, 600
    d.rounded_rectangle((x0, y0, x0 + cw, y0 + ch), 22, fill=C["chat"])
    d.rounded_rectangle((x0, y0, x0 + cw, y0 + 48), 22, fill="#517da2")
    d.rectangle((x0, y0 + 26, x0 + cw, y0 + 48), fill="#517da2")
    d.text((x0 + 20, y0 + 8), "Focus Book", font=f(16), fill="white")
    d.text((x0 + 20, y0 + 28), "bot", font=F_SMALL, fill="#d6e4f0")
    chat = Image.new("RGB", (cw, ch - 60), C["chat"])
    cd = ImageDraw.Draw(chat)
    blocks = []
    for kind, text, buttons in items:
        maxw = 300 if kind != "note" else cw - 40
        font = F_SMALL if kind == "note" else F_TXT
        lines = wrap(cd, text if kind != "doc" else "PDF  " + text, font, maxw - 24)
        lh = 17 if kind == "note" else 20
        bh = len(lines) * lh + 16 + (len(buttons) * 34 if buttons else 0)
        blocks.append((kind, lines, buttons, bh, lh, font))
    y = ch - 70
    for kind, lines, buttons, bh, lh, font in reversed(blocks):
        y -= bh + 8
        if y < -bh:
            break
        if kind == "note":
            wmax = max(cd.textlength(ln, font=font) for ln in lines) + 20
            bx = (cw - wmax) / 2
            cd.rounded_rectangle((bx, y, bx + wmax, y + bh - (len(buttons) * 34)), 10, fill="#6f93b4")
            for i, ln in enumerate(lines):
                cd.text((bx + 10, y + 8 + i * lh), ln, font=font, fill="white")
            continue
        wmax = max([cd.textlength(ln, font=font) for ln in lines] + [180 if buttons else 0]) + 24
        if kind == "user":
            bx, fill = cw - wmax - 12, C["user"]
        else:
            bx, fill = 12, C["bot"] if kind != "invoice" else "#fff7df"
        text_h = len(lines) * lh + 16
        cd.rounded_rectangle((bx, y, bx + wmax, y + text_h), 12, fill=fill)
        for i, ln in enumerate(lines):
            cd.text((bx + 12, y + 8 + i * lh), ln, font=font,
                    fill=C["acc"] if kind == "doc" and i == 0 else C["ink"])
        by = y + text_h + 4
        for row in buttons:
            n = len(row)
            bw = (wmax - 4 * (n - 1)) / n
            for j, b in enumerate(row):
                bx2 = bx + j * (bw + 4)
                cd.rounded_rectangle((bx2, by, bx2 + bw, by + 30), 8, fill=C["btn"])
                tw = cd.textlength(b, font=F_BTN)
                cd.text((bx2 + (bw - tw) / 2, by + 6), b, font=F_BTN, fill="white")
            by += 34
    img.paste(chat, (x0, y0 + 56))


def draw_events(img, rows, fresh):
    d = ImageDraw.Draw(img)
    x0, y0 = 520, 70
    d.rounded_rectangle((x0, y0, W - 40, y0 + 600), 16, fill=C["panel"])
    d.text((x0 + 22, y0 + 16), "events  →  SQLite  →  Google Sheets (Apps Script)", font=f(16), fill=C["txt"])
    cols = [("time", 22), ("event", 110), ("source", 270), ("touch", 400), ("value", 540)]
    for name, cx in cols:
        d.text((x0 + cx, y0 + 56), name, font=F_MONO, fill="#8892a6")
    d.line((x0 + 18, y0 + 78, W - 58, y0 + 78), fill=C["line"])
    for i, (ts, ev, src, touch, val) in enumerate(rows):
        y = y0 + 88 + i * 30
        if i >= len(rows) - fresh:
            d.rounded_rectangle((x0 + 12, y - 4, W - 52, y + 22), 6, fill=C["new"])
        vals = [ts[11:16], ev, src, touch, f"+{val} ★" if val else ""]
        for (name, cx), v in zip(cols, vals):
            d.text((x0 + cx, y), v, font=F_MONO, fill=C["gold"] if name == "value" else C["txt"])
    if rows and rows[-1][1] == "purchase":
        y = y0 + 88 + len(rows) * 30 + 24
        d.text((x0 + 22, y), "Report:  python report.py", font=F_MONO, fill=C["acc"])
        d.text((x0 + 22, y + 24), "ig_reel_12  →  1 start  →  1 buyer  →  250 ★", font=F_MONO, fill=C["txt"])


def frame(steps, upto, title):
    img = Image.new("RGB", (W, H), C["bg"])
    d = ImageDraw.Draw(img)
    d.text((40, 24), title, font=F_H, fill=C["txt"])
    draw_chat(img, bubble_items(steps, upto))
    rows = [e for s in steps[:upto] for e in s[2]]
    draw_events(img, rows, len(steps[upto - 1][2]) if upto else 0)
    return img


def main() -> None:
    steps = asyncio.run(record())
    frames, durations = [], []
    for k in range(1, len(steps) + 1):
        frames.append(frame(steps, k, "Social post → Telegram bot → Stars payment, every step tracked"))
        durations.append(1900 if k < len(steps) else 3200)
    rep = ROOT / "docs" / "report.png"
    if rep.exists():
        r = Image.open(rep).convert("RGB")
        r.thumbnail((W - 80, H - 40))
        canvas = Image.new("RGB", (W, H), "#f6f7fb")
        canvas.paste(r, ((W - r.width) // 2, (H - r.height) // 2))
        frames.append(canvas)
        durations.append(4500)
    pal = [fr.convert("P", palette=Image.ADAPTIVE, colors=128) for fr in frames]
    out = ROOT / "docs" / "demo.gif"
    pal[0].save(out, save_all=True, append_images=pal[1:], duration=durations, loop=0, optimize=True)
    print(out, out.stat().st_size // 1024, "KB,", len(frames), "frames")


if __name__ == "__main__":
    main()
