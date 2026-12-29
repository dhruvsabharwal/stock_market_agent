"""Model book — each year's biggest winners in the WHOLE US market, as an Excel review sheet.

Why: the system's setup filters were tuned on the trades it already takes. The model book goes the
other way — find the stocks that actually made the big moves, look at where they set up, and mark the
entries a trader could have taken. That tells us what to screen for.

Universe: every US-listed common stock and ADR on NASDAQ / NYSE / AMEX today (TradingView screener,
one call) — ~5,500 names. Still today's listings only: winners that were later delisted or acquired
are missing (no free source for those).

Data: yfinance daily bars (split/dividend-adjusted), downloaded once and cached in
``runs/system/modelbook/daily.parquet`` (separate from ``data/cache`` so the long-history test's
universe doesn't change).

A "move" (per stock, per calendar year of its start): the largest rise from a closing low to the
highest close within the next ``WINDOW`` sessions (63 ≈ 3 months). Closes, not highs/lows, so a bad
tick can't fake a move. Tradable at the start: close ≥ ``MIN_PRICE`` and 20-day average dollar volume (split-proof;
≥ ``MIN_DVOL``); the peak at least ``MIN_SESSIONS`` after the start. One move per stock per year; the top ``TOP_N`` per year go in the sheet.

    .venv/bin/python -m agents.evaluator.momentum.modelbook download   # ~10–20 min, once
    .venv/bin/python -m agents.evaluator.momentum.modelbook build      # moves + Excel
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import backtest as bt
from . import review_charts as rc

OUT = bt.BT_DIR.parent / "modelbook"
START = "2014-06-01"
WINDOW = 63
MIN_PRICE = 3.0
MIN_DVOL = 10_000_000          # $10M/day at the start: a $100k position ≈ 1% of a day
TOP_N = 30
MIN_SESSIONS = 5                # a one- or two-day spike isn't a tradable move
YEARS = range(2015, 2027)


# ---------------------------------------------------------------- universe + data
def universe() -> pd.DataFrame:
    from ..market import context as mkt
    _, d = mkt._scan([{"left": "exchange", "operation": "in_range", "right": ["NASDAQ", "NYSE", "AMEX"]},
                      {"left": "type", "operation": "in_range", "right": ["stock", "dr"]}],
                     ["name", "exchange", "type", "subtype", "sector", "industry", "market_cap_basic"], 20000)
    d = d[(d.type == "dr") | (d.subtype == "common")].copy()
    d["ticker"] = d.name.str.replace(".", "-", regex=False)          # yfinance spelling (BRK.B → BRK-B)
    d = d.drop_duplicates("ticker")
    OUT.mkdir(parents=True, exist_ok=True)
    d.to_csv(OUT / "universe.csv", index=False)
    return d


def download(batch: int = 100) -> pd.DataFrame:
    """Daily bars for the whole universe since ``START``; resumes from what's already cached."""
    import yfinance as yf
    u = universe() if not (OUT / "universe.csv").exists() else pd.read_csv(OUT / "universe.csv")
    path = OUT / "daily.parquet"
    have = pd.read_parquet(path) if path.exists() else pd.DataFrame()
    done = set(have.ticker.unique()) if len(have) else set()
    todo = [t for t in u.ticker if t not in done]
    print(f"{len(u)} in universe, {len(done)} cached, {len(todo)} to fetch")
    parts = [have] if len(have) else []
    for i in range(0, len(todo), batch):
        chunk = todo[i:i + batch]
        for attempt in range(3):
            try:
                raw = yf.download(chunk, start=START, auto_adjust=True, progress=False, threads=True,
                                  group_by="ticker")
                break
            except Exception as e:  # noqa: BLE001
                print("retry", e); time.sleep(10)
        else:
            continue
        rows = []
        for t in chunk:
            try:
                x = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            x = x[["Open", "High", "Low", "Close", "Volume"]].dropna()
            if len(x):
                x = x.reset_index().rename(columns={"Date": "date"})
                x["ticker"] = t
                rows.append(x)
        if rows:
            parts.append(pd.concat(rows))
        if (i // batch) % 10 == 9 or i + batch >= len(todo):              # checkpoint
            pd.concat(parts).to_parquet(path, index=False)
            print(f"  {min(i + batch, len(todo))}/{len(todo)}")
        time.sleep(1)
    df = pd.concat(parts)
    df.to_parquet(path, index=False)
    return df


def load() -> dict[str, pd.DataFrame]:
    d = pd.read_parquet(OUT / "daily.parquet")
    d["date"] = pd.to_datetime(d.date).dt.tz_localize(None)
    return {t: g.drop(columns="ticker").set_index("date").sort_index() for t, g in d.groupby("ticker")}


# ---------------------------------------------------------------- moves
def best_moves(px: pd.DataFrame) -> list[dict]:
    """The largest close-to-close rise within ``WINDOW`` sessions, one per start year."""
    c = px.Close.to_numpy()
    if len(c) < WINDOW + 25:
        return []
    dvol = (px.Close * px.Volume).rolling(20).mean().to_numpy()
    n = len(c)
    # forward max close over the next WINDOW sessions (excluding today) and where it happens
    pad = np.r_[c[1:], np.full(WINDOW, -np.inf)]                          # c[i+1 … i+WINDOW] for each i
    win = np.lib.stride_tricks.sliding_window_view(pad, WINDOW)[:n]
    arg = win.argmax(axis=1)
    fwd_idx = np.arange(n) + 1 + arg
    fwd_max = np.where(np.arange(n) < n - 1, win[np.arange(n), arg], np.nan)
    fwd_idx = np.minimum(fwd_idx, n - 1)
    gain = fwd_max / c - 1
    long_enough = (fwd_idx - np.arange(n)) >= MIN_SESSIONS
    gain = np.where(long_enough, gain, np.nan)
    ok = (c >= MIN_PRICE) & (dvol >= MIN_DVOL) & np.isfinite(gain)
    years = px.index.year.to_numpy()
    out = []
    for y in np.unique(years):
        if y not in YEARS:
            continue
        m = np.where(ok & (years == y))[0]
        if not len(m):
            continue
        i = m[np.argmax(gain[m])]
        k = fwd_idx[i]
        out.append({"year": int(y), "start": px.index[i], "peak": px.index[k], "gain_pct": gain[i] * 100,
                    "sessions": int(k - i), "start_close": c[i], "peak_close": c[k], "start_dvol_m": dvol[i] / 1e6,
                    "peak_dvol_m": dvol[k] / 1e6, "_i": i, "_k": k})
    # a move across New Year is found in both years — keep the bigger one, drop overlaps
    keep = []
    for m in sorted(out, key=lambda m: -m["gain_pct"]):
        if all(m["_k"] < o["_i"] or m["_i"] > o["_k"] for o in keep):
            keep.append(m)
    return [{k: v for k, v in m.items() if not k.startswith("_")} for m in sorted(keep, key=lambda m: m["year"])]


def moves(daily: dict | None = None) -> pd.DataFrame:
    daily = load() if daily is None else daily
    rows = []
    for t, px in daily.items():
        for m in best_moves(px):
            rows.append({"ticker": t, **m})
    df = pd.DataFrame(rows)
    df.to_parquet(OUT / "moves.parquet", index=False)
    return df


# ---------------------------------------------------------------- chart + workbook
def chart(px: pd.DataFrame, start: pd.Timestamp, peak: pd.Timestamp, out: Path, title: str, note: str = "") -> Path:
    """Daily candles from ~60 sessions before the move to ~20 after the peak; 10 / 20 EMA, 50 / 200 SMA;
    the move as a faint green band; month ticks so entry dates are easy to read off."""
    import matplotlib.pyplot as plt
    i0, i1 = px.index.get_loc(start), px.index.get_loc(peak)
    a, b = max(0, i0 - 60), min(len(px), i1 + 21)
    w = px.iloc[a:b]
    x = np.arange(len(w))
    mas = {"10 EMA": px.Close.ewm(span=10, adjust=False).mean(), "20 EMA": px.Close.ewm(span=20, adjust=False).mean(),
           "50 SMA": px.Close.rolling(50).mean(), "200 SMA": px.Close.rolling(200).mean()}
    fig, (ax, av) = plt.subplots(2, 1, figsize=(10, 5.6), dpi=100, sharex=True,
                                 gridspec_kw={"height_ratios": [4.5, 1], "hspace": 0.03})
    for axx in (ax, av):
        axx.set_facecolor("white"); axx.tick_params(labelsize=8, colors="#787B86", length=0)
        for side, s in axx.spines.items():
            s.set_visible(side in ("bottom", "right")); s.set_color("#e0e3eb")
    up = (w.Close >= w.Open).to_numpy()
    col = np.where(up, rc.UP, rc.DOWN)
    ax.vlines(x, w.Low, w.High, color=col, linewidth=0.9)
    lo_b, hi_b = np.minimum(w.Open, w.Close).to_numpy(), np.maximum(w.Open, w.Close).to_numpy()
    ax.bar(x, np.maximum(hi_b - lo_b, (w.High.max() - w.Low.min()) * 0.002), bottom=lo_b, width=0.7, color=col, linewidth=0)
    for name, s in mas.items():
        ax.plot(x, s.iloc[a:b].to_numpy(), color=rc.MA_STYLE[name], linewidth=0.9, alpha=0.85, label=name)
    ax.axvspan(i0 - a - 0.5, i1 - a + 0.5, color="#26a69a", alpha=0.07, linewidth=0)
    ax.set_yscale("log")                                                 # big moves stay readable
    ax.yaxis.tick_right()
    from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter, NullLocator
    ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 1.5, 2, 3, 5, 7)))
    ax.yaxis.set_minor_locator(NullLocator())
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.3g}")); ax.yaxis.set_minor_formatter(NullFormatter())
    ax.legend(loc="upper left", fontsize=7, frameon=False, ncol=4, labelcolor="#787B86")
    ax.set_title(title, fontsize=10, loc="left", color="#131722")
    if note:
        ax.text(0.995, 0.02, note, transform=ax.transAxes, fontsize=7.5, ha="right", va="bottom", color="#787B86")
    av.bar(x, w.Volume.to_numpy(), color=col, alpha=0.45, width=0.7)
    av.plot(x, px.Volume.rolling(50).mean().iloc[a:b].to_numpy(), color="#787B86", linewidth=0.8)
    av.set_yticks([])
    months = [k for k in range(1, len(w)) if w.index[k].month != w.index[k - 1].month]
    av.set_xticks(months); av.set_xticklabels([w.index[k].strftime("%b %d '%y") for k in months], fontsize=7.5)
    av.set_xlim(-1, len(w))
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return out


def workbook(top_n: int = TOP_N, layout: str | None = None) -> Path:
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment, Font
    from openpyxl.worksheet.datavalidation import DataValidation

    daily = load()
    mv = pd.read_parquet(OUT / "moves.parquet") if (OUT / "moves.parquet").exists() else moves(daily)
    u = pd.read_csv(OUT / "universe.csv").set_index("ticker")
    ours = {p.stem for p in (bt.BT_DIR.parents[2] / "data" / "cache").glob("*.parquet")}
    top = (mv.sort_values("gain_pct", ascending=False).groupby("year").head(top_n)
             .sort_values(["year", "gain_pct"], ascending=[True, False]))
    img_dir = OUT / "charts"
    info = ["year", "gain_pct", "sessions", "start", "peak", "start_close", "start_dvol_m", "sector", "industry",
            "in_our_universe"]
    user = ["entry_1_date", "entry_1_setup", "entry_2_date", "entry_2_setup", "my_comments"]
    wb = Workbook(); ws = wb.active; ws.title = "model book"
    head = ["#", "chart", "ticker", "go_to_date (Alt+G)", "TradingView"] + info + user
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "C2"
    setup = DataValidation(type="list", allow_blank=True,
                           formula1='"breakout,episodic pivot,pullback / reclaim,base breakout (long base),parabolic,other,no clean entry"')
    ws.add_data_validation(setup)
    for k, v in {"A": 5, "B": 92, "C": 8, "D": 12, "E": 12}.items():
        ws.column_dimensions[k].width = v
    n = 0
    for r in top.itertuples():
        px = daily.get(r.ticker)
        if px is None:
            continue
        n += 1
        start, peak = pd.Timestamp(r.start), pd.Timestamp(r.peak)
        png = img_dir / f"{r.year}_{n:04d}_{r.ticker}.png"
        sec = u.sector.get(r.ticker, "") if r.ticker in u.index else ""
        ind = u.industry.get(r.ticker, "") if r.ticker in u.index else ""
        title = f"{r.ticker}  ·  +{r.gain_pct:.0f}% in {r.sessions} sessions  ·  {start:%Y-%m-%d} → {peak:%Y-%m-%d}"
        note = f"{ind} · start \\${r.start_close:.2f} · \\${r.start_dvol_m:.0f}M a day"
        try:
            chart(px, start, peak, png, title, note)
        except Exception as e:  # noqa: BLE001
            print(f"chart failed {r.ticker} {r.year}: {e}"); n -= 1; continue
        ex = u.exchange.get(r.ticker, "NASDAQ") if r.ticker in u.index else "NASDAQ"
        go = (start - pd.Timedelta(days=30)).strftime("%Y-%m-%d")
        ws.append([n, "", r.ticker, go, "open", r.year, round(r.gain_pct), r.sessions, start.date(), peak.date(),
                   round(r.start_close, 2), round(r.start_dvol_m, 1), sec, ind, "yes" if r.ticker in ours else "no",
                   "", "", "", "", ""])
        rr = ws.max_row
        ws.cell(rr, 5).hyperlink = rc.tv_link(r.ticker, ex, layout); ws.cell(rr, 5).style = "Hyperlink"
        img = XImage(str(png)); s = 640 / img.width
        img.width, img.height = int(img.width * s), int(img.height * s)
        ws.add_image(img, f"B{rr}")
        ws.row_dimensions[rr].height = img.height * 0.75 + 6
        for c in ws[rr]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
        for col in (head.index("entry_1_setup") + 1, head.index("entry_2_setup") + 1):
            setup.add(ws.cell(rr, col))
    for k in range(6, len(head) + 1):
        ws.column_dimensions[ws.cell(1, k).column_letter].width = 13
    ws.column_dimensions[ws.cell(1, len(head)).column_letter].width = 40
    out = OUT / f"model_book_top{top_n}.xlsx"
    wb.save(out)
    print(f"{n} rows → {out}")
    return out


def main(argv: list[str]) -> None:
    cmd = argv[0] if argv else "build"
    if cmd == "download":
        download()
    elif cmd == "build":
        moves(); workbook()


if __name__ == "__main__":
    main(sys.argv[1:])
