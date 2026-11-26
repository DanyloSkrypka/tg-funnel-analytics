"""Source report: source -> starts -> ... -> purchases -> revenue.

Counts are unique users per step (a user who opens the free chapter 5 times counts once).
Two attribution models:
  first  - everything is credited to the tag that brought the user the first time (default)
  last   - each event is credited to the tag of the latest /start before it
"""
from __future__ import annotations

import csv
import html
from collections import defaultdict
from dataclasses import dataclass, field

from . import FUNNEL_STEPS
from .sources import platform_of
from .store import Store

STEP_TITLES = {"start": "Starts", "language": "Language", "free_open": "Free chapter",
               "file_download": "PDF sample", "checkout": "Checkout", "purchase": "Buyers"}


@dataclass
class Row:
    key: str
    users: dict[str, set] = field(default_factory=lambda: defaultdict(set))
    purchases: int = 0
    refunds: int = 0
    revenue: int = 0   # Stars, net of refunds

    def n(self, step: str) -> int:
        return len(self.users[step])

    @property
    def conversion(self) -> float:
        s = self.n("start")
        return self.n("purchase") / s if s else 0.0


def build(store: Store, by: str = "source", model: str = "first",
          since: str | None = None, until: str | None = None) -> tuple[list[Row], Row]:
    if by not in ("source", "platform"):
        raise ValueError("by must be 'source' or 'platform'")
    if model not in ("first", "last"):
        raise ValueError("model must be 'first' or 'last'")
    col = "source" if model == "first" else "touch_source"
    q = f"SELECT user_id, event, {col} AS k, value FROM events WHERE 1=1"
    args: list = []
    if since:
        q += " AND ts >= ?"
        args.append(since)
    if until:
        q += " AND ts < ?"
        args.append(until)
    rows: dict[str, Row] = {}
    total = Row("TOTAL")
    for r in store.db.execute(q, args):
        key = r["k"] if by == "source" else platform_of(r["k"])
        row = rows.setdefault(key, Row(key))
        ev = r["event"]
        for target in (row, total):
            if ev in FUNNEL_STEPS:
                target.users[ev].add(r["user_id"])
            if ev == "purchase":
                target.purchases += 1
                target.revenue += r["value"]
            elif ev == "refund":
                target.refunds += 1
                target.revenue += r["value"]
    ordered = sorted(rows.values(), key=lambda x: (-x.revenue, -x.n("start"), x.key))
    return ordered, total


def _usd(stars: int, rate: float) -> str:
    return f"{stars * rate:,.2f}"


def to_text(rows: list[Row], total: Row, star_usd: float = 0.013, title: str = "") -> str:
    head = ["Source", "Starts", "Lang", "Free", "PDF", "Checkout", "Buyers", "Conv", "Refunds",
            "Stars", "~USD"]
    body = []
    for r in rows + [total]:
        body.append([r.key, r.n("start"), r.n("language"), r.n("free_open"), r.n("file_download"),
                     r.n("checkout"), r.n("purchase"), f"{r.conversion * 100:.1f}%", r.refunds,
                     f"{r.revenue:,}".replace(",", " "), _usd(r.revenue, star_usd)])
    cells = [head] + [[str(c) for c in b] for b in body]
    w = [max(len(c[i]) for c in cells) for i in range(len(head))]

    def line(c):
        return "  ".join(c[0].ljust(w[0]) if i == 0 else c[i].rjust(w[i]) for i in range(len(c)))

    sep = "-" * (sum(w) + 2 * (len(w) - 1))
    out = [title] if title else []
    out += [line(cells[0]), sep] + [line(c) for c in cells[1:-1]] + [sep, line(cells[-1])]
    return "\n".join(out)


def to_csv(rows: list[Row], total: Row, path: str, star_usd: float = 0.013) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["source"] + FUNNEL_STEPS + ["purchases", "refunds", "conversion",
                                               "revenue_stars", "revenue_usd_approx"])
        for r in rows + [total]:
            w.writerow([r.key] + [r.n(s) for s in FUNNEL_STEPS] +
                       [r.purchases, r.refunds, round(r.conversion, 4), r.revenue,
                        round(r.revenue * star_usd, 2)])


def to_telegram(rows: list[Row], total: Row, top: int = 8) -> str:
    """Short version for the /stats admin command (HTML parse mode)."""
    lines = [f"<b>Funnel by source</b> — {total.n('start')} starts, {total.n('purchase')} buyers, "
             f"{total.revenue} ⭐", ""]
    for r in rows[:top]:
        lines.append(f"<code>{html.escape(r.key)}</code>: {r.n('start')} → {r.n('purchase')} "
                     f"({r.conversion * 100:.1f}%), {r.revenue} ⭐")
    if len(rows) > top:
        lines.append(f"... and {len(rows) - top} more")
    return "\n".join(lines)


def to_html(rows: list[Row], total: Row, star_usd: float = 0.013, title: str = "Funnel report",
            subtitle: str = "") -> str:
    """Standalone HTML page (no external files): totals, funnel, table by source."""
    esc = html.escape
    t0 = max(total.n("start"), 1)
    funnel = "".join(
        f'<div class="f-row"><span class="f-name">{STEP_TITLES[s]}</span>'
        f'<span class="f-bar"><i style="width:{total.n(s) / t0 * 100:.1f}%"></i></span>'
        f'<span class="f-num">{total.n(s):,}</span>'
        f'<span class="f-pct">{total.n(s) / t0 * 100:.0f}%</span></div>'
        for s in FUNNEL_STEPS)
    max_rev = max([r.revenue for r in rows] + [1])
    trs = []
    for r in rows:
        trs.append(
            f"<tr><td class='src'><b>{esc(r.key)}</b><small>{esc(platform_of(r.key))}</small></td>"
            + "".join(f"<td>{r.n(s):,}</td>" for s in FUNNEL_STEPS)
            + f"<td>{r.conversion * 100:.1f}%</td>"
            f"<td class='rev'><span class='rb' style='width:{r.revenue / max_rev * 100:.0f}%'></span>"
            f"<b>{r.revenue:,}</b> ⭐<small>≈ ${_usd(r.revenue, star_usd)}</small></td></tr>")
    tot = (f"<tr class='tot'><td class='src'><b>Total</b></td>"
           + "".join(f"<td>{total.n(s):,}</td>" for s in FUNNEL_STEPS)
           + f"<td>{total.conversion * 100:.1f}%</td><td class='rev'><b>{total.revenue:,}</b> ⭐"
           f"<small>≈ ${_usd(total.revenue, star_usd)}</small></td></tr>")
    best = max(rows, key=lambda r: (r.conversion if r.n("start") >= 30 else -1), default=None)
    kpis = [("Starts", f"{total.n('start'):,}"), ("Buyers", f"{total.n('purchase'):,}"),
            ("Conversion", f"{total.conversion * 100:.1f}%"),
            ("Revenue", f"{total.revenue:,} ⭐"),
            ("Best source", esc(best.key) if best else "—")]
    kpi_html = "".join(f"<div class='kpi'><small>{k}</small><b>{v}</b></div>" for k, v in kpis)
    heads = "".join(f"<th>{STEP_TITLES[s]}</th>" for s in FUNNEL_STEPS)
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{esc(title)}</title>
<style>
:root{{--bg:#f6f7fb;--card:#fff;--ink:#141824;--mute:#6b7280;--line:#e6e8ef;--acc:#2a7de1;--acc2:#e7f0fc;--gold:#f2b51d}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Roboto,sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:28px 24px}}h1{{font-size:22px;margin:0}}.sub{{color:var(--mute);margin:4px 0 20px}}
.kpis{{display:grid;grid-template-columns:repeat(5,1fr);gap:12px;margin-bottom:16px}}
.kpi,.card{{background:var(--card);border:1px solid var(--line);border-radius:12px}}.kpi{{padding:14px 16px}}
.kpi small{{display:block;color:var(--mute);font-size:12px}}.kpi b{{font-size:22px}}
.card{{padding:18px 20px;margin-bottom:16px}}.card h2{{font-size:14px;margin:0 0 12px;color:var(--mute);font-weight:600;text-transform:uppercase;letter-spacing:.04em}}
.f-row{{display:grid;grid-template-columns:120px 1fr 70px 48px;gap:12px;align-items:center;margin:6px 0}}
.f-bar{{height:14px;background:var(--acc2);border-radius:7px;overflow:hidden}}.f-bar i{{display:block;height:100%;background:var(--acc);border-radius:7px}}
.f-num{{text-align:right;font-variant-numeric:tabular-nums;font-weight:600}}.f-pct{{color:var(--mute);text-align:right}}
table{{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}}th{{text-align:right;font-size:12px;color:var(--mute);font-weight:600;padding:8px;border-bottom:1px solid var(--line)}}
th:first-child,td.src{{text-align:left}}td{{text-align:right;padding:9px 8px;border-bottom:1px solid var(--line)}}
td.src small,td.rev small{{display:block;color:var(--mute);font-size:11px}}td.rev{{position:relative;min-width:150px}}
.rb{{position:absolute;right:8px;bottom:4px;height:3px;background:var(--gold);border-radius:2px;max-width:calc(100% - 16px)}}
tr.tot td{{border-bottom:0;border-top:2px solid var(--ink);font-weight:600}}
@media (max-width:700px){{.kpis{{grid-template-columns:repeat(2,1fr)}}.card{{overflow-x:auto}}}}
</style></head><body><div class="wrap">
<h1>{esc(title)}</h1><div class="sub">{esc(subtitle)}</div>
<div class="kpis">{kpi_html}</div>
<div class="card"><h2>Funnel, all sources</h2>{funnel}</div>
<div class="card"><h2>By source</h2><table><thead><tr><th>Source</th>{heads}<th>Conv.</th><th>Revenue</th></tr></thead>
<tbody>{''.join(trs)}{tot}</tbody></table></div>
</div></body></html>"""
