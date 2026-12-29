"""Two review workbooks for June 2025 → Nov 2026, where we have real 30-minute entries.

1. ``winners_marking.xlsx`` lists 60 stocks that rose ≥ 100% (close to close, within 63 sessions) while our
   screener had them, starting at ≥ $5 and ≥ $20M a day. Each chart shows the whole move with our intraday
   entries marked under the bars: green ▲ = made money with the 20 EMA exit, red ▲ = stopped / lost,
   black ◆ = the system actually took it. You mark where you would have entered, re-entered or added,
   and sold.
2. ``blind_entries.xlsx`` lists 60 entry days from our screener (stop ≤ 1 ADR, ≥ $20M a day). Each chart
   is cut at the day before the entry. Half the stocks were inside a ≥ 100% move and half were not. The
   ticker, the dates and the outcome are hidden. You mark take or skip. The answers are in
   ``blind_key.csv``; don't open it until you're done.

Inputs (runs/system/intraday_full): icross.pkl (every crossed 30-min entry), coverage.pkl (the winner
funnel), system_taken.parquet (what the live rules and the set-3 portfolio took).

    .venv/bin/python -m agents.evaluator.momentum.review_2025_26
"""
from __future__ import annotations

from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from . import longhist as lh, modelbook as mb, review_charts as rc  # noqa: E402

IN = lh.FULL_BARS.parent.parent / "intraday_full"
OUT = lh.FULL_BARS.parent.parent / "review_2025_26"
N_MARK, N_BLIND = 60, 60
MIN_DVOL_M = 20
SEED = 7
QUOTA = {"2025Q2": 6, "2025Q3": 12, "2025Q4": 10, "2026Q1": 16, "2026Q2": 10, "2026Q3": 6}   # marking set, by start quarter
WIN, LOSS, TOOK = "#26a69a", "#ef5350", "#131722"


def _px(t: str) -> pd.DataFrame | None:
    try:
        return lh._load(t, "full")[["Open", "High", "Low", "Close", "Volume"]].dropna()
    except Exception:  # noqa: BLE001
        return None


def _frame(figsize=(10, 5.6)):
    fig, (ax, av) = plt.subplots(2, 1, figsize=figsize, dpi=100, sharex=True,
                                 gridspec_kw={"height_ratios": [4.5, 1], "hspace": 0.03})
    for axx in (ax, av):
        axx.set_facecolor("white"); axx.tick_params(labelsize=8, colors="#787B86", length=0)
        for side, s in axx.spines.items():
            s.set_visible(side in ("bottom", "right")); s.set_color("#e0e3eb")
    return fig, ax, av


def _candles(ax, av, px, a, b, log=False):
    w = px.iloc[a:b]; x = np.arange(len(w))
    col = np.where((w.Close >= w.Open).to_numpy(), rc.UP, rc.DOWN)
    ax.vlines(x, w.Low, w.High, color=col, linewidth=0.9)
    lo_b, hi_b = np.minimum(w.Open, w.Close).to_numpy(), np.maximum(w.Open, w.Close).to_numpy()
    ax.bar(x, np.maximum(hi_b - lo_b, (w.High.max() - w.Low.min()) * 0.002), bottom=lo_b, width=0.7, color=col, linewidth=0)
    mas = {"10 EMA": px.Close.ewm(span=10, adjust=False).mean(), "20 EMA": px.Close.ewm(span=20, adjust=False).mean(),
           "50 SMA": px.Close.rolling(50).mean(), "200 SMA": px.Close.rolling(200).mean()}
    for name, s in mas.items():
        ax.plot(x, s.iloc[a:b].to_numpy(), color=rc.MA_STYLE[name], linewidth=0.9, alpha=0.85, label=name)
    if log:
        from matplotlib.ticker import FuncFormatter, LogLocator, NullFormatter, NullLocator
        ax.set_yscale("log")
        ax.yaxis.set_major_locator(LogLocator(base=10, subs=(1, 1.5, 2, 3, 5, 7)))
        ax.yaxis.set_minor_locator(NullLocator())
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.3g}")); ax.yaxis.set_minor_formatter(NullFormatter())
    ax.yaxis.tick_right()
    ax.legend(loc="upper left", fontsize=7, frameon=False, ncol=4, labelcolor="#787B86")
    av.bar(x, w.Volume.to_numpy(), color=col, alpha=0.45, width=0.7)
    av.plot(x, px.Volume.rolling(50).mean().iloc[a:b].to_numpy(), color="#787B86", linewidth=0.8)
    av.set_yticks([]); av.set_xlim(-1, len(w))
    return w, x


def chart_move(px, start, peak, first_screen, entries, out: Path, title: str, note: str) -> Path:
    """The whole move (60 sessions before → 20 after the peak), log scale. ``entries`` = [(D, r, took)]."""
    i0, i1 = px.index.get_loc(start), px.index.get_loc(peak)
    a, b = max(0, i0 - 60), min(len(px), i1 + 21)
    fig, ax, av = _frame()
    w, x = _candles(ax, av, px, a, b, log=True)
    pos = {d: k for k, d in enumerate(w.index)}
    ax.axvspan(i0 - a - 0.5, i1 - a + 0.5, color="#26a69a", alpha=0.07, linewidth=0)
    if first_screen in pos:                                              # when our screener first had it
        ax.axvline(pos[first_screen], color="#787B86", linestyle=":", linewidth=0.8, alpha=0.8)
    for D, r, took in entries:
        if D not in pos:
            continue
        y = w.Low.loc[D] * 0.955
        ax.plot(pos[D], y, marker="^", markersize=5.5, linestyle="none", color=WIN if r > 0.05 else LOSS)
        if took:
            ax.plot(pos[D], y * 0.955, marker="D", markersize=3.5, linestyle="none", color=TOOK)
    ax.set_title(title, fontsize=10, loc="left", color="#131722")
    ax.text(0.995, 0.02, note, transform=ax.transAxes, fontsize=7.5, ha="right", va="bottom", color="#787B86")
    months = [k for k in range(1, len(w)) if w.index[k].month != w.index[k - 1].month]
    av.set_xticks(months); av.set_xticklabels([w.index[k].strftime("%b %d '%y") for k in months], fontsize=7.5)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white"); plt.close(fig)
    return out


def chart_blind(px, S, trigger, out: Path, title: str, note: str) -> Path:
    """120 sessions up to and including S (the day before the entry); no dates; the trigger as a dotted line."""
    i = px.index.get_loc(S)
    a, b = max(0, i - 119), i + 1
    fig, ax, av = _frame()
    w, x = _candles(ax, av, px, a, b)
    ax.hlines(trigger, len(w) - 10, len(w) + 0.5, color="#131722", linestyle=":", linewidth=0.9, alpha=0.8)
    rng = w.High.max() - w.Low.min()
    ax.set_ylim(w.Low.min() - rng * 0.05, max(w.High.max(), trigger) + rng * 0.04)
    ax.set_xlim(-1, len(w) + 1)
    ax.set_title(title, fontsize=10, loc="left", color="#131722")
    ax.text(0.995, 0.02, note, transform=ax.transAxes, fontsize=7.5, ha="right", va="bottom", color="#787B86")
    av.set_xticks([])
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white"); plt.close(fig)
    return out


def chart_reveal(px, S, D, entry, stop, exits, out: Path, title: str, note: str, before: int = 60,
                 after: int = 60) -> Path:
    """``before`` sessions up to S and ``after`` sessions past the entry day D, linear scale — what happened next. A faint
    line splits what you saw from the future; ▲ = the entry day; short black lines = entry and stop;
    small dashes = the 20 EMA exit's sales (``exits`` = [(date, price)], on the daily-bar scale)."""
    i, j = px.index.get_loc(S), px.index.get_loc(D)
    a, b = max(0, i - before + 1), min(len(px), j + after + 1)
    fig, ax, av = _frame()
    w, x = _candles(ax, av, px, a, b)
    pos = {d: k for k, d in enumerate(w.index)}
    xd = pos[D]
    ax.axvline(xd - 0.5, color="#787B86", linewidth=0.8, alpha=0.6)
    av.axvline(xd - 0.5, color="#787B86", linewidth=0.8, alpha=0.6)
    ax.axvspan(xd - 0.5, len(w), color="#787B86", alpha=0.04, linewidth=0)
    ax.hlines([entry, stop], xd - 3, xd + 3, color=TOOK, linewidth=1.0)
    ax.plot(xd, w.Low.loc[D] * 0.96, marker="^", markersize=6, linestyle="none", color=TOOK)
    for d, p in exits:
        if d in pos:
            ax.plot(pos[d], p, marker="_", markersize=9, markeredgewidth=1.6, color=TOOK, linestyle="none")
    ax.set_title(title, fontsize=10, loc="left", color="#131722")
    ax.text(0.995, 0.02, note, transform=ax.transAxes, fontsize=7.5, ha="right", va="bottom", color="#787B86")
    months = [k for k in range(1, len(w)) if w.index[k].month != w.index[k - 1].month]
    av.set_xticks(months); av.set_xticklabels([w.index[k].strftime("%b %d '%y") for k in months], fontsize=7.5)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, bbox_inches="tight", facecolor="white"); plt.close(fig)
    return out


def _sheet(head, widths):
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook(); ws = wb.active
    ws.append(head)
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "C2"
    for k in range(1, len(head) + 1):
        ws.column_dimensions[ws.cell(1, k).column_letter].width = widths.get(head[k - 1], 13)
    return wb, ws


def _put_image(ws, png: Path, rr: int, col: str = "B"):
    from openpyxl.drawing.image import Image as XImage
    from openpyxl.styles import Alignment
    img = XImage(str(png)); s = 640 / img.width
    img.width, img.height = int(img.width * s), int(img.height * s)
    ws.add_image(img, f"{col}{rr}")
    ws.row_dimensions[rr].height = img.height * 0.75 + 6
    for c in ws[rr]:
        c.alignment = Alignment(vertical="top", wrap_text=True)


def _inputs():
    C = pd.read_pickle(IN / "icross.pkl")
    C = C[(C.atr > 0) & (C.lod_dist_atr >= 0.05) & (C.D >= "2025-06-02")].copy()
    Z = pd.read_pickle(IN / "coverage.pkl").rename(columns={"gain_%": "gain_pct"})
    mv = pd.read_parquet(mb.OUT / "moves.parquet")
    mv["start"] = mv.start.dt.date
    Z = Z.merge(mv[["ticker", "start", "start_close", "peak_close", "start_dvol_m", "sessions"]], on=["ticker", "start"])
    Z["start"], Z["peak"] = pd.to_datetime(Z.start), pd.to_datetime(Z.peak)
    T = pd.read_parquet(IN / "system_taken.parquet")
    T = T[T.taken]
    u = pd.read_csv(mb.OUT / "universe.csv").set_index("ticker")
    A = pd.read_parquet(IN / "screener_days.parquet")                  # every (ticker, S) our screener had a setup
    return C, Z, T, u, A


# ---------------------------------------------------------------- 1. marking set
def marking(C, Z, T, u, A, layout: str | None = None) -> Path:
    from openpyxl.worksheet.datavalidation import DataValidation
    pool = Z[(Z["gain_pct"] >= 100) & Z.ours & Z.crossed & (Z.start_dvol_m >= MIN_DVOL_M)].copy()
    pool["took"] = pool.taken_s3 | pool.taken_live
    pool = pool.sort_values(["took", "gain_pct"], ascending=False).drop_duplicates("ticker")
    pool["q"] = pool.start.dt.to_period("Q").astype(str)
    pick = pd.concat([g.head(QUOTA.get(q, 0)) for q, g in pool.groupby("q")]).sort_values("start")
    info = ["gain_%", "sessions", "start", "peak", "sector", "industry", "start_dvol_m", "first_screen",
            "move_done_at_screen_%", "our_entries", "our_entries_R", "system_took", "where_we_lost_it"]
    user = ["my_entry_1_date", "my_entry_1_setup", "my_entry_2_date", "my_entry_2_setup", "my_exit_date",
            "my_exit_reason", "my_comments"]
    head = ["#", "chart", "ticker", "go_to_date (Alt+G)", "TradingView"] + info + user
    wb, ws = _sheet(head, {"#": 5, "chart": 92, "ticker": 8, "our_entries_R": 34, "system_took": 22,
                           "where_we_lost_it": 30, "industry": 18, "my_exit_reason": 24, "my_comments": 40})
    ws.title = "winners"
    setup = DataValidation(type="list", allow_blank=True, formula1='"breakout,re-entry,add,episodic pivot,pullback / reclaim,'
                                                                   'no clean entry,other"')
    ws.add_data_validation(setup)
    img_dir = OUT / "winners_charts"
    n = 0
    for r in pick.itertuples():
        px = _px(r.ticker)
        if px is None or r.start not in px.index or r.peak not in px.index:
            continue
        e = C[(C.ticker == r.ticker) & (C.S >= r.start) & (C.S < r.peak)].sort_values("fill_ts").drop_duplicates("D")
        tk = T[(T.ticker == r.ticker) & (T.D >= r.start) & (T.D < r.peak)]
        took_d = set(tk.D)
        entries = [(D, rr, D in took_d) for D, rr in zip(e.D, e.e20_r)]
        fs = A[(A.ticker == r.ticker) & (A.S >= r.start) & (A.S < r.peak)].S.min()
        n += 1
        png = img_dir / f"{n:03d}_{r.ticker}.png"
        title = f"{r.ticker}  ·  +{r.gain_pct:.0f}% in {r.sessions} sessions  ·  {r.start:%Y-%m-%d} → {r.peak:%Y-%m-%d}"
        note = "▲ our entry (green = made money, red = stopped)  ◆ system took it  ┆ first in our screener"
        chart_move(px, r.start, r.peak, fs, entries, png, title, note)
        if r.taken_live or r.taken_s3:
            took = "; ".join(f"{s} {d:%m-%d} {v:+.1f}R" for s, d, v in zip(tk.system, tk.D, tk.r))
            lost = "taken"
        else:
            took = "none"
            lost = ("passed light rules; portfolio full or already held" if r.set3 else
                    "entry fired; failed light rules, stop > 1 ADR, or Nasdaq not go")
        ex = u.exchange.get(r.ticker, "NASDAQ") if r.ticker in u.index else "NASDAQ"
        ws.append([n, "", r.ticker, (r.start - pd.Timedelta(days=30)).strftime("%Y-%m-%d"), "open",
                   int(r.gain_pct), int(r.sessions), r.start.date(), r.peak.date(),
                   u.sector.get(r.ticker, "") if r.ticker in u.index else "",
                   u.industry.get(r.ticker, "") if r.ticker in u.index else "",
                   round(r.start_dvol_m), fs.date() if pd.notna(fs) else "", round(100 * r.ours_done),
                   len(e), "; ".join(f"{d:%m-%d} {v:+.1f}" for d, v in zip(e.D, e.e20_r)), took, lost,
                   "", "", "", "", "", "", ""])
        rr = ws.max_row
        ws.cell(rr, 5).hyperlink = rc.tv_link(r.ticker, ex, layout); ws.cell(rr, 5).style = "Hyperlink"
        _put_image(ws, png, rr)
        for c in ("my_entry_1_setup", "my_entry_2_setup"):
            setup.add(ws.cell(rr, head.index(c) + 1))
    out = OUT / "winners_marking.xlsx"
    OUT.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"marking set: {n} rows → {out}")
    return out


# ---------------------------------------------------------------- 2. blind set
def blind(C, Z, T, u) -> Path:
    from openpyxl.worksheet.datavalidation import DataValidation
    W = Z[Z["gain_pct"] >= 100]
    C = C[(C.ours == True) & (C.lod_dist_adr <= 1)].copy()
    C["in_win"], C["move_done"] = False, np.nan
    for r in W.itertuples():
        m = (C.ticker == r.ticker) & (C.S >= r.start) & (C.S < r.peak)
        if m.any():
            C.loc[m, "in_win"] = True
            px = _px(r.ticker)
            if px is not None:
                c = px.Close.reindex(C.loc[m, "S"]).to_numpy()
                C.loc[m, "move_done"] = (c / r.start_close - 1) / (r.peak_close / r.start_close - 1)
    rng = np.random.default_rng(SEED)
    # winners: entries made before half the move was done (an entry you could really have taken)
    wpool = C[C.in_win & (C.move_done <= 0.5)]
    lpool = C[~C.in_win]
    picks = []
    for grp, pool in (("winner", wpool), ("not winner", lpool)):
        pool = pool.iloc[rng.permutation(len(pool))]
        got, seen = [], set()
        for r in pool.itertuples():
            if r.ticker in seen:
                continue
            px = _px(r.ticker)
            if px is None or r.S not in px.index or px.index.get_loc(r.S) < 120:
                continue
            dv = (px.Close * px.Volume).rolling(20).mean().loc[r.S] / 1e6
            if dv < MIN_DVOL_M:
                continue
            seen.add(r.ticker); got.append((r, px, dv))
            if len(got) == N_BLIND // 2:
                break
        picks += [(grp, *g) for g in got]
    order = rng.permutation(len(picks))
    head = ["id", "chart", "sector", "industry", "adr_%", "dollar_vol_m", "Nasdaq_trend", "market_regime",
            "stop_ADR", "my_call", "my_confidence", "my_reason", "my_comments"]
    wb, ws = _sheet(head, {"id": 6, "chart": 92, "industry": 18, "my_reason": 30, "my_comments": 40})
    ws.title = "blind"
    call = DataValidation(type="list", allow_blank=True, formula1='"take,skip,unsure"')
    conf = DataValidation(type="list", allow_blank=True, formula1='"1 low,2 medium,3 high"')
    ws.add_data_validation(call); ws.add_data_validation(conf)
    key, img_dir = [], OUT / "blind_charts"
    for k, j in enumerate(order, 1):
        grp, r, px, dv = picks[j]
        bid = f"B{k:02d}"
        scale = px.Close.loc[r.S] / r.close_S                            # 30-min price scale → daily-bar scale
        sec = u.sector.get(r.ticker, "") if r.ticker in u.index else ""
        ind = u.industry.get(r.ticker, "") if r.ticker in u.index else ""
        nas = "up (10 > 20, both rising)" if r.nasdaq_go else "not up"
        png = img_dir / f"{bid}.png"
        chart_blind(px, r.S, r.trigger * scale, png, f"{bid}  ·  {ind}",
                    f"ADR {r.adr_pct:.1f}% · ${dv:.0f}M a day · Nasdaq {nas} · dotted = tomorrow's trigger")
        ws.append([bid, "", sec, ind, round(r.adr_pct, 1), round(dv), nas, r.regime, round(r.lod_dist_adr, 2),
                   "", "", "", ""])
        rr = ws.max_row
        _put_image(ws, png, rr)
        call.add(ws.cell(rr, head.index("my_call") + 1)); conf.add(ws.cell(rr, head.index("my_confidence") + 1))
        key.append({"id": bid, "ticker": r.ticker, "S": r.S.date(), "D": r.D.date(), "group": grp,
                    "move_done_at_entry": round(r.move_done, 2) if pd.notna(r.move_done) else None,
                    "e20_R": round(r.e20_r, 2), "k10_R": round(r.k10_r, 2), "best_R_while_held_e20": round(r.e20_best_r, 1),
                    "entry": round(r.entry, 2), "stop": round(r.stop, 2), "fill_time": r.fill_ts})
    out = OUT / "blind_entries.xlsx"
    wb.save(out)
    pd.DataFrame(key).to_csv(OUT / "blind_key.csv", index=False)
    print(f"blind set: {len(key)} rows → {out}  (key: {OUT / 'blind_key.csv'})")
    return out


def reveal(after: int = 60) -> Path:
    """Rebuild ``blind_entries.xlsx`` with a second chart beside each blind one — the same window plus
    ``after`` sessions past the entry — and the answer columns (ticker, entry day, result). Your filled-in
    columns are carried over; the file before the first reveal is kept as ``blind_entries_before_reveal.xlsx``, the one before each later
    rebuild as ``blind_entries_prev.xlsx``."""
    import shutil
    path = OUT / "blind_entries.xlsx"
    mine = ["my_call", "my_confidence", "my_reason", "my_comments"]
    info = ["sector", "industry", "adr_%", "dollar_vol_m", "Nasdaq_trend", "market_regime", "stop_ADR"]
    old = pd.read_excel(path)[["id"] + info + mine]                     # only your columns + the blind info
    first = OUT / "blind_entries_before_reveal.xlsx"
    shutil.copy2(path, OUT / "blind_entries_prev.xlsx" if first.exists() else first)
    key = pd.read_csv(OUT / "blind_key.csv", parse_dates=["S", "D"])
    scored = pd.read_csv(OUT / "blind_scored.csv")[["id", "call", "reason"]] if (OUT / "blind_scored.csv").exists() else None
    df = old.merge(key, on="id")
    if scored is not None:
        df = df.merge(scored, on="id", how="left")
    C = pd.read_pickle(IN / "icross.pkl")
    answer = ["ticker", "entry_day", "group", "e20_R", "best_R_while_held_e20", "move_done_at_entry"] + \
             (["call_as_read", "reason_as_read"] if scored is not None else [])
    head = ["id", "chart", "what_happened_next"] + answer + info + mine
    wb, ws = _sheet(head, {"id": 6, "chart": 92, "what_happened_next": 92, "industry": 18, "reason_as_read": 26,
                           "my_reason": 30, "my_comments": 50})
    ws.title = "blind + reveal"
    ws.freeze_panes = "B2"
    img_dir = OUT / "blind_charts"
    for r in df.itertuples():
        px = _px(r.ticker)
        e = C[(C.ticker == r.ticker) & (C.D == r.D)].sort_values("fill_ts").iloc[0]
        scale = px.Close.loc[r.S] / e.close_S                            # 30-min price scale → daily-bar scale
        exits = [(pd.Timestamp(d), p * scale) for d, _, p in e.e20_exits]
        grp = "winner (stock rose ≥ 100%)" if r.group == "winner" else "not a ≥ 100% winner"
        png = img_dir / f"{r.id}_after.png"
        chart_reveal(px, r.S, r.D, e.entry * scale, e.stop * scale, exits, png,
                     f"{r.id}  ·  {r.ticker}  ·  entry {r.D:%Y-%m-%d}  ·  {r.e20_R:+.1f}R (20 EMA exit)  ·  {grp}",
                     "▲ entry day · black lines = entry & stop · dashes = sales · shaded = after your decision", after)
        row = [r.id, "", "", r.ticker, r.D.date(), r.group, r.e20_R, r.best_R_while_held_e20,
               r.move_done_at_entry if pd.notna(r.move_done_at_entry) else ""]
        if scored is not None:
            row += [r.call, r.reason if isinstance(r.reason, str) else ""]
        row += list(old.loc[old.id == r.id, info].iloc[0])
        row += ["" if pd.isna(v) else v for v in old.loc[old.id == r.id, mine].iloc[0]]
        ws.append(row)
        rr = ws.max_row
        _put_image(ws, img_dir / f"{r.id}.png", rr, "B")
        _put_image(ws, png, rr, "C")
    wb.save(path)
    print(f"reveal: {len(df)} rows → {path}  (previous version kept beside it)")
    return path


def main(layout: str | None = None) -> None:
    C, Z, T, u, A = _inputs()
    marking(C, Z, T, u, A, layout)
    blind(C, Z, T, u)


if __name__ == "__main__":
    main()
