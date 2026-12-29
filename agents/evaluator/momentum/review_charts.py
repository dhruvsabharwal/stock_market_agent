"""Chart review workbooks — one Excel row per trade or setup, with a chart image, a TradingView link and
columns for your verdict. Everything is drawn by Python from the backtest's daily bars (no tokens per
chart, no TradingView login).

Each chart (daily bars): candles in TradingView colors, no weekend gaps, ~100 sessions before the breakout
day to 25 after it; 10 / 20 EMA, 50 / 200 SMA; volume with its 50-day average. Kept deliberately quiet: the
base is a faint gray band (the scorecard's split as of the day before), held bounces are small dots in their
MA's color, the breakout day is a black ▲ under its candle, and a short dotted line marks the trigger.

The TradingView link opens the stock's daily chart — pass ``layout`` (the id in your chart URL,
tradingview.com/chart/<layout>/) to open your own layout with your indicators. TradingView links can't
jump to a date: click it, press Alt+G, paste the ``go_to_date`` cell.

    from agents.evaluator.momentum import review_charts as rc
    rc.near_misses()                     # the 179 ready / nearly-ready breakouts that ran → review/near_misses.xlsx
"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from . import backtest as bt  # noqa: E402
from . import scorecard as sc  # noqa: E402

REVIEW = bt.BT_DIR / "review"
UP, DOWN = "#26a69a", "#ef5350"                       # TradingView candle colors
MA_STYLE = {"10 EMA": "#2962FF", "20 EMA": "#FF9800", "50 SMA": "#E91E63", "200 SMA": "#787B86"}
WINDOW_DATA = {"tuning 2025-26": None, "holdout 2024-25": "data_holdout", "long history": "store"}
BEFORE, AFTER = 100, 25


class _Store:
    """The long-history price store (``data/store``), loaded per ticker on demand."""
    def get(self, t):
        from ..data import store
        try:
            return store.load(t).sort_index()[["Open", "High", "Low", "Close", "Volume"]].dropna()
        except Exception:  # noqa: BLE001
            return None


def _daily(data_dir):
    if data_dir == "store":                                             # exchanges from the backtest universes
        u = pd.concat([pd.read_csv(bt.BT_DIR / d / "universe.csv") for d in ("data", "data_holdout")
                       if (bt.BT_DIR / d / "universe.csv").exists()]).drop_duplicates("ticker")
        return _Store(), u
    bt.use(data_dir, 30)
    return bt.load_daily(), pd.read_csv(bt.DATA / "universe.csv")


def chart(px: pd.DataFrame, D: pd.Timestamp, out: Path, title: str, note: str = "",
          trigger: float | None = None, entry: float | None = None, stop: float | None = None,
          exits: list | None = None) -> Path:
    """One PNG. ``px`` = the stock's daily bars (full history), ``D`` = the breakout day. ``exits`` =
    [(date, price), ...] — each sale is a small black dash at its price (taken-trade review)."""
    i = px.index.get_loc(D)
    S = px.index[i - 1]
    hist = px.iloc[:i]                                                  # up to S, for the scorecard split
    m = sc.split_and_measure(hist)
    adr_d = m["adr_pct"] / 100 * hist.Close.iloc[-1]
    mas_full = {"10 EMA": px.Close.ewm(span=10, adjust=False).mean(), "20 EMA": px.Close.ewm(span=20, adjust=False).mean(),
                "50 SMA": px.Close.rolling(50).mean(), "200 SMA": px.Close.rolling(200).mean()}
    _, bounce = sc.bounces(hist, int(m["base_days"]), adr_d,
                           {"e10": mas_full["10 EMA"].loc[:S], "e20": mas_full["20 EMA"].loc[:S], "s50": mas_full["50 SMA"].loc[:S]})
    a, b = max(0, i - BEFORE), min(len(px), i + AFTER + 1)
    w = px.iloc[a:b]
    x = np.arange(len(w))
    pos = {d: k for k, d in enumerate(w.index)}

    fig, (ax, av) = plt.subplots(2, 1, figsize=(10, 5.6), dpi=100, sharex=True,
                                 gridspec_kw={"height_ratios": [4.5, 1], "hspace": 0.03})
    for axx in (ax, av):                                                # clean: no grid, light frame
        axx.set_facecolor("white"); axx.tick_params(labelsize=8, colors="#787B86", length=0)
        for side, s in axx.spines.items():
            s.set_visible(side in ("bottom", "right")); s.set_color("#e0e3eb")
    up = (w.Close >= w.Open).to_numpy()
    col = np.where(up, UP, DOWN)
    ax.vlines(x, w.Low, w.High, color=col, linewidth=0.9)
    body_lo, body_hi = np.minimum(w.Open, w.Close).to_numpy(), np.maximum(w.Open, w.Close).to_numpy()
    ax.bar(x, np.maximum(body_hi - body_lo, (w.High.max() - w.Low.min()) * 0.002), bottom=body_lo, width=0.7, color=col, linewidth=0)
    for name, s in mas_full.items():
        ax.plot(x, s.iloc[a:b].to_numpy(), color=MA_STYLE[name], linewidth=0.9, alpha=0.85, label=name)
    # the base (as of the day before the breakout) — a faint band, nothing else
    me = pd.Timestamp(m["move_end"])
    if me in pos and S in pos:
        ax.axvspan(pos[me] + 0.5, pos[S] + 0.5, color="#787B86", alpha=0.06, linewidth=0)
    for d, k in bounce:                                                 # held bounces: small dots under the bar
        if d in pos:
            ax.plot(pos[d], w.Low.loc[d] - (w.High.max() - w.Low.min()) * 0.025, marker="o", markersize=3.5, linestyle="none",
                    color=MA_STYLE["10 EMA" if k == "e10" else "20 EMA" if k == "e20" else "50 SMA"])
    xd = pos[D]
    rng = w.High.max() - w.Low.min()
    ax.plot(xd, w.Low.loc[D] - rng * 0.05, marker="^", markersize=7, color="#131722", linestyle="none")   # the breakout day
    if trigger:                                                         # where it had to break: a short dotted line up to the day
        ax.hlines(trigger, max(0, xd - 8), xd, color="#131722", linestyle=":", linewidth=0.9, alpha=0.7)
    for d, p in exits or []:                                            # sales: a small dash at the price
        d = pd.Timestamp(d)
        if d in pos:
            ax.plot(pos[d], p, marker="_", markersize=9, markeredgewidth=1.6, color="#131722", linestyle="none")
    lo, hi = w.Low.min(), w.High.max()
    ax.set_ylim(lo - rng * 0.08, hi + rng * 0.04)
    ax.yaxis.tick_right()
    ax.legend(loc="upper left", fontsize=7, frameon=False, ncol=4, labelcolor="#787B86")
    ax.set_title(title, fontsize=10, loc="left", color="#131722")
    if note:
        ax.text(0.995, 0.02, note, transform=ax.transAxes, fontsize=7.5, ha="right", va="bottom", color="#787B86")
    # volume
    av.bar(x, w.Volume.to_numpy(), color=col, alpha=0.45, width=0.7)
    av.plot(x, px.Volume.rolling(50).mean().iloc[a:b].to_numpy(), color="#787B86", linewidth=0.8)
    av.yaxis.tick_right(); av.set_yticks([])
    ticks = list(range(0, len(w), 15))
    av.set_xticks(ticks); av.set_xticklabels([w.index[k].strftime("%b %d '%y") for k in ticks], fontsize=7.5)
    av.set_xlim(-1, len(w))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def tv_link(ticker: str, exchange: str, layout: str | None = None) -> str:
    sym = f"{exchange}:{ticker.replace('-', '.')}"
    return f"https://www.tradingview.com/chart/{layout + '/' if layout else ''}?symbol={sym}&interval=D"


def workbook(rows: pd.DataFrame, out: Path, img_dir: Path, *, layout: str | None = None,
             info_cols: list[str] | None = None) -> Path:
    """``rows`` needs: window, session (breakout day), ticker, title, note, and optional trigger / entry / stop.
    Writes the PNGs and an .xlsx with each chart embedded in its row."""
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment, Font
    from openpyxl.worksheet.datavalidation import DataValidation

    data = {w: _daily(d) for w, d in WINDOW_DATA.items() if w in set(rows.window)}
    info_cols = info_cols or []
    wb = Workbook(); ws = wb.active; ws.title = "review"
    head = ["#", "chart", "ticker", "breakout day", "go_to_date (Alt+G)", "TradingView"] + info_cols + ["my_verdict", "my_tags", "my_comments"]
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "C2"
    dv = DataValidation(type="list", formula1='"good setup,bad setup,unsure,would have entered,would have skipped"', allow_blank=True)
    ws.add_data_validation(dv)
    widths = {"A": 5, "B": 92, "C": 9, "D": 12, "E": 12, "F": 14}
    for k, v in widths.items():
        ws.column_dimensions[k].width = v
    n = 0
    for r in rows.itertuples():
        daily, u = data[r.window]
        D = pd.Timestamp(r.session)
        px = daily.get(r.ticker)
        if px is None or D not in px.index:
            continue
        n += 1
        png = img_dir / f"{n:04d}_{r.ticker}_{D:%Y-%m-%d}.png"
        try:
            chart(px, D, png, r.title, r.note, getattr(r, "trigger", None), getattr(r, "entry", None), getattr(r, "stop", None),
                  getattr(r, "exits", None))
        except Exception as e:  # noqa: BLE001
            print(f"chart failed {r.ticker} {D.date()}: {e}")
            continue
        ex = dict(zip(u.ticker, u.exchange)).get(r.ticker, "NASDAQ")
        link = tv_link(r.ticker, ex, layout)
        row = [n, "", r.ticker, D.date(), (D - pd.Timedelta(days=0)).strftime("%Y-%m-%d"), "open"] + \
              [getattr(r, c) for c in info_cols] + ["", "", ""]
        row = [str(v) if isinstance(v, (list, tuple, dict)) else v for v in row]
        ws.append(row)
        rr = ws.max_row
        ws.cell(rr, 6).hyperlink = link
        ws.cell(rr, 6).style = "Hyperlink"
        img = XImage(str(png))
        scale = 640 / img.width
        img.width, img.height = int(img.width * scale), int(img.height * scale)
        ws.add_image(img, f"B{rr}")
        ws.row_dimensions[rr].height = img.height * 0.75 + 6
        for c in ws[rr]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
        dv.add(ws.cell(rr, len(head) - 2))
    for k in range(7, len(head) + 1):
        ws.column_dimensions[ws.cell(1, k).column_letter].width = 16
    ws.column_dimensions[ws.cell(1, len(head)).column_letter].width = 40
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{n} rows → {out}  (images in {img_dir})")
    return out


def near_misses(layout: str | None = None, limit: int | None = None) -> Path:
    """The breakouts that were ready (or qualified, not ready) on the day and ran ≥ 3 ADR — the 179 from
    ``review/missed_breakouts.csv`` (stages 5 and 6) — oldest first."""
    m = pd.read_csv(REVIEW / "missed_breakouts.csv")
    m = m[m.stage.isin(["5 not ready", "6 entry"])].copy()
    m["session"] = pd.to_datetime(m.session)
    m = m.sort_values("session")
    if limit:
        m = m.head(limit)
    why = np.where(m.stage == "6 entry", "ready — entry: " + m.entry_note.fillna(""), "not ready: " + m.failed_rules.fillna(""))
    m["why_not_traded"] = why
    m["title"] = m.ticker + "  ·  breakout " + m.session.dt.strftime("%Y-%m-%d") + "  ·  " + m.why_not_traded
    m["note"] = ("tightness " + m.tightness_score.round(0).astype(int).astype(str) + " · bounces " + m.support_bounces.round(1).astype(str)
                 + " · vol " + m.td_vol_vs_base.round(2).astype(str) + "× base · ran " + m.adr_before_stop.round(1).astype(str)
                 + " ADR (" + m.max_gain20_pct.round(0).astype(int).astype(str) + "% in 20d)")
    m = m.rename(columns={"range_high": "trigger", "entry_proxy": "entry", "stop_proxy": "stop"})
    info = ["window", "why_not_traded", "adr_before_stop", "max_gain20_pct", "tightness_score", "support_bounces",
            "move_score", "base_score", "td_vol_vs_base", "ext_10ema_adr"]
    for c in ["adr_before_stop", "max_gain20_pct", "tightness_score", "support_bounces", "move_score", "base_score",
              "td_vol_vs_base", "ext_10ema_adr"]:
        m[c] = m[c].round(2)
    name = "near_misses" if not limit else f"near_misses_sample{limit}"
    return workbook(m, REVIEW / f"{name}.xlsx", REVIEW / f"{name}_charts", layout=layout, info_cols=info)


def taken_trades(years=(2022, 2023, 2024), style: str = "kulla10", pess: bool = False,
                 layout: str | None = None) -> Path:
    """The trades the long-history proxy (``longhist``) actually TOOK in ``years`` — winners and losers —
    with each sale marked. Columns show the result, how far it ran while held, and how it was exited."""
    from . import longhist as lh
    tag = "pess" if pess else "opt"
    df = lh.trades()
    t = lh.portfolio(df, style, pess)["trades"]
    t = t[t.taken].merge(df, on=["D", "ticker"])
    t = t[t.D.dt.year.isin(years)].sort_values("D").copy()
    st = _Store()
    best, held = [], []
    for r in t.itertuples():
        px = st.get(r.ticker)
        last = pd.Timestamp(getattr(r, f"{style}_{tag}_last"))
        w = px.loc[r.D:last] if px is not None else None
        best.append((w.High.max() - r.entry) / (r.entry - r.stop) if w is not None and len(w) else np.nan)
        held.append(len(w) - 1 if w is not None else np.nan)
    t["best_while_held_R"], t["days_held"] = np.round(best, 2), held
    risk_pct = (t.entry - t.stop) / t.entry * 100
    t["stop_pct"] = risk_pct.round(2)                                    # entry → stop, % of the entry price
    t["gain_loss_pct"] = (t[f"{style}_{tag}_r"] * risk_pct).round(2)     # the trade's result in %
    t["best_while_held_pct"] = (t.best_while_held_R * risk_pct).round(2)
    t["R"] = t[f"{style}_{tag}_r"].round(2)
    t["R_other_case"] = t[f"{style}_{'opt' if pess else 'pess'}_r"].round(2)
    t["result"] = np.select([t.R >= 2, t.R > 0.05, t.R >= -0.05], ["winner ≥2R", "small winner", "breakeven"], "loser")
    ex = t[f"{style}_{tag}_exits"]
    t["exits"] = [[(d, p) for d, _, p, _ in e] for e in ex]
    t["how_exited"] = ["; ".join(f"{d[5:]} {f:.0%} @ {p:.2f} ({why})" for d, f, p, why in e) for e in ex]
    t["window"], t["session"], t["year"] = "long history", t.D, t.D.dt.year
    t["title"] = (t.ticker + "  ·  entry " + t.D.dt.strftime("%Y-%m-%d") + "  ·  " + t.R.map("{:+.2f}R".format)
                  + "  ·  best " + t.best_while_held_R.map("{:+.1f}R".format) + " while held")
    t["note"] = ("tightness " + t.tightness.round(0).astype(int).astype(str) + " · bounces " + t.bounces.round(1).astype(str)
                 + " · vol " + t.td_vol_vs_base.round(2).astype(str) + "× base · risk " + t.risk_adr.round(2).astype(str)
                 + " ADR · regime: " + t.regime.astype(str))
    for c in ("tightness", "bounces", "td_vol_vs_base", "risk_adr", "move", "base"):
        t[c] = t[c].round(2)
    info = ["year", "result", "R", "gain_loss_pct", "stop_pct", "R_other_case", "best_while_held_R",
            "best_while_held_pct", "days_held", "how_exited", "regime",
            "tightness", "bounces", "move", "base", "td_vol_vs_base", "risk_adr"]
    name = f"taken_{style}_{tag}_{min(years)}-{max(years)}"
    return workbook(t, REVIEW / f"{name}.xlsx", REVIEW / f"{name}_charts", layout=layout, info_cols=info)
