"""Breakdown of the final-rules signals (stop ≤ 1 ADR) and the trades the flat 0.5 % portfolio took.

Every signal from ``final_rules_2025_26`` variant 7, split by fill time, stop, tightness, volume, price, month,
regime, sector, re-entry and more; R = the main exit (his rule by speed). Writes an Excel workbook with one
sheet per split, a chart per split and a sheet of every signal.

    .venv/bin/python -m agents.evaluator.momentum.research.final_rules_breakdown
"""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

from agents.evaluator.momentum.research import final_rules_2025_26 as fr

OUT = fr.OUT
VARIANT = "7 FINAL, stop ≤ 1 ADR"
EX = fr.MAIN
POS, NEG, INK, INK2, GRID = "#257de0", "#ec4647", "#191919", "#666666", "#e6e6e6"


def frame() -> pd.DataFrame:
    C, _ = fr.entries()
    m, reentry = fr.variants(C)[VARIANT]
    S = C[m].copy()
    _, tk = fr.portfolio(S, EX, regime=False, reentry=reentry)
    S = S.merge(tk[["ticker", "D", "taken", "why"]], on=["ticker", "D"], how="left")
    S["R"] = S[f"{EX}_r"]
    S["fill_time"] = S.fill_slot.map(lambda v: f"{int(v // 60):02d}:{int(v % 60):02d}–{int((v + 30) // 60):02d}:{int((v + 30) % 60):02d}")
    S["stop_pct"] = (S.entry - S.stop) / S.entry * 100
    S["dvol_m"] = S.dv / 1e6
    last = S[f"{EX}_exits"].map(lambda x: pd.Timestamp(x[-1][0]))
    S["days_held"] = np.busday_count(S.D.values.astype("datetime64[D]"), last.values.astype("datetime64[D]"))
    S = S.sort_values("fill_ts")
    prev = S.groupby("ticker").D.shift()
    S["entry_kind"] = np.where(prev.notna() & ((S.D - prev).dt.days <= 30), "re-entry (signal ≤ 30 days earlier)", "first entry")
    S["in_100pct_winner"] = np.where(S.move_id >= 0, "inside a 100%+ move", "not")
    S["month"] = S.D.dt.strftime("%Y-%m")
    S["outcome"] = pd.cut(S.R, [-99, -1.0001, -0.0001, 1, 2, 5, 10, 999],
                          labels=["worse than −1R", "−1R to 0", "0 to 1R", "1–2R", "2–5R", "5–10R", "10R+"])
    return S


SPLITS = {  # name: (column, bins or None for categories, labels)
    "fill time": ("fill_time", None),
    "stop distance (ADR)": ("lod_dist_adr", [0, 0.25, 0.5, 0.75, 1.0001]),
    "stop (% of price)": ("stop_pct", [0, 2, 4, 6, 8, 100]),
    "ADR %": ("adr_pct", [0, 5, 7, 10, 15, 100]),
    "tightness best 3 of 5": ("best3", [50, 60, 70, 80, 101]),
    "tightness (today's avg)": ("tightness", [-1, 20, 40, 60, 80, 101]),
    "above 10 EMA (ADR)": ("ext", [-99, 0, 0.25, 0.5, 0.75, 1.0001]),
    "RVOL at fill": ("rvol", [0, 0.5, 1, 1.5, 2, 3, 999]),
    "tight-day volume vs base": ("tdvol", [0, 0.5, 0.8, 1, 1.5, 999]),
    "gap at open %": ("gap_pct", [-99, 0, 1, 2, 4, 999]),
    "price $": ("close_S", [0, 10, 20, 50, 100, 99999]),
    "$ volume (M/day)": ("dvol_m", [0, 20, 50, 100, 500, 1e9]),
    "move score": ("move", [30, 50, 70, 90, 101]),
    "bounces": ("bounces", [0, 1.5, 2.5, 3.5, 99]),
    "days held": ("days_held", [-1, 0, 2, 5, 10, 20, 999]),
    "month": ("month", None),
    "market regime": ("regime", None),
    "sector": ("sector", None),
    "first entry vs re-entry": ("entry_kind", None),
    "inside a 100%+ move": ("in_100pct_winner", None),
    "R outcome": ("outcome", None),
}


def _fmt_bin(iv) -> str:
    if not isinstance(iv, pd.Interval):
        return str(iv)
    f = lambda x: "∞" if x >= 998 else ("−∞" if x <= -98 else f"{x:g}")
    return f"{f(iv.left)}–{f(round(iv.right, 2))}"


def table(S: pd.DataFrame, col: str, bins) -> pd.DataFrame:
    key = pd.cut(S[col], bins) if bins else (S[col] if isinstance(S[col].dtype, pd.CategoricalDtype) else S[col].fillna("unknown"))
    rows = []
    for k, g in S.groupby(key, observed=True, sort=True):
        t = g[g.taken == True]
        rows.append({"bin": _fmt_bin(k), "signals": len(g), "taken": len(t),
                     "taken avg R": t.R.mean(), "taken total R": t.R.sum(),
                     "taken % profitable": 100 * (t.R > 0).mean() if len(t) else np.nan,
                     "taken avg win R": t.R[t.R > 0].mean(), "taken 5R+ %": 100 * (t.R >= 5).mean() if len(t) else np.nan,
                     "signals avg R": g.R.mean(), "signals total R": g.R.sum(), "signals 5R+ %": 100 * (g.R >= 5).mean(),
                     "share of taken total R %": np.nan})
    T = pd.DataFrame(rows)
    tot = S[S.taken == True].R.sum()
    T["share of taken total R %"] = 100 * T["taken total R"] / tot
    return T


def chart(T: pd.DataFrame, name: str, path) -> None:
    T = T[T.taken > 0]
    fig, ax = plt.subplots(1, 2, figsize=(11, 3.6), dpi=110)
    x = np.arange(len(T))
    labels = [f"{b}\nn={n}" for b, n in zip(T.bin, T.taken)]
    for a, col, title in [(ax[0], "taken avg R", "Avg R per taken trade"), (ax[1], "taken total R", "Total R of taken trades")]:
        v = T[col].fillna(0).to_numpy()
        a.bar(x, v, width=0.62, color=[POS if y >= 0 else NEG for y in v], zorder=3)
        a.axhline(0, color=INK2, lw=0.8, zorder=4)
        a.set_title(title, fontsize=10, color=INK, loc="left")
        a.set_xticks(x, labels, fontsize=7, color=INK2, rotation=0 if len(T) <= 7 else 45, ha="center" if len(T) <= 7 else "right")
        a.tick_params(axis="y", labelsize=8, colors=INK2)
        a.grid(axis="y", color=GRID, lw=0.6, zorder=0)
        for s in ("top", "right", "left"):
            a.spines[s].set_visible(False)
        a.spines["bottom"].set_color(GRID)
    fig.suptitle(f"{name} — final rules, stop ≤ 1 ADR, exit: his rule by speed (blue = positive, red = negative)",
                 fontsize=10, color=INK, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def main() -> None:
    S = frame()
    tk = S[S.taken == True]
    print(f"signals {len(S)}, taken {len(tk)}, skipped: " + ", ".join(f"{k} {v}" for k, v in S.why.value_counts().items() if k))
    charts = OUT / "breakdown_charts"
    charts.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws0 = wb.active; ws0.title = "summary"
    head = Font(bold=True); fill = PatternFill("solid", fgColor="EEEEEE")
    summary = [
        ("Rules", "final rules, stop ≤ 1 ADR (variant 7); exit = his rule by speed; flat 0.5 % risk, no position limit, cash only"),
        ("Signals", len(S)), ("Taken by the portfolio", len(tk)),
        ("Skipped: no cash", int((S.why == "no cash").sum())), ("Skipped: already holding the stock", int((S.why == "held").sum())),
        ("Taken total R", round(tk.R.sum(), 1)), ("Taken avg R", round(tk.R.mean(), 3)),
        ("Taken avg winner R", round(tk.R[tk.R > 0].mean(), 2)), ("Taken avg loser R", round(tk.R[tk.R <= 0].mean(), 2)),
        ("Taken 5R+ trades", int((tk.R >= 5).sum())), ("Taken 10R+ trades", int((tk.R >= 10).sum())),
        ("R from the top 10 taken trades", round(tk.R.nlargest(10).sum(), 1)),
        ("R from the other taken trades", round(tk.R.sum() - tk.R.nlargest(10).sum(), 1)),
        ("Median days held (taken)", float(tk.days_held.median())),
        ("", ""), ("How to read", "each sheet = one split; 'taken' = the portfolio's trades, 'signals' = every signal "
                                  "including the ones skipped for cash. Charts are on each sheet. Sheet 'trades' lists every signal."),
    ]
    for i, (k, v) in enumerate(summary, 1):
        ws0.cell(i, 1, k).font = head; ws0.cell(i, 2, v)
    ws0.column_dimensions["A"].width = 34; ws0.column_dimensions["B"].width = 110
    for name, (col, bins) in SPLITS.items():
        T = table(S, col, bins)
        if col == "fill_time":
            T = T.sort_values("bin")
        ws = wb.create_sheet(name[:31].replace("/", "-"))
        for j, c in enumerate(T.columns, 1):
            ws.cell(1, j, c).font = head; ws.cell(1, j).fill = fill
            ws.column_dimensions[get_column_letter(j)].width = 14 if j > 1 else 26
        for i, r in enumerate(T.itertuples(index=False), 2):
            for j, v in enumerate(r, 1):
                ws.cell(i, j, round(v, 2) if isinstance(v, float) and pd.notna(v) else (None if isinstance(v, float) else v))
        png = charts / f"{name.replace(' ', '_').replace('/', '-').replace('%', 'pct')}.png"
        chart(T, name, png)
        ws.add_image(XLImage(str(png)), f"A{len(T) + 4}")
        ws.freeze_panes = "B2"
    cols = ["ticker", "D", "fill_time", "taken", "why", "R", "e20_r", "days_held", "entry", "stop", "lod_dist_adr", "stop_pct",
            "adr_pct", "best3", "tightness", "ext", "bounces", "rvol", "tdvol", "gap_pct", "close_S", "dvol_m", "move", "base",
            "regime", "sector", "industry", "entry_kind", "in_100pct_winner"]
    ws = wb.create_sheet("trades")
    for j, c in enumerate(cols + ["TradingView"], 1):
        ws.cell(1, j, c).font = head; ws.cell(1, j).fill = fill
    for i, r in enumerate(S[cols].itertuples(index=False), 2):
        for j, v in enumerate(r, 1):
            if isinstance(v, pd.Timestamp):
                v = v.date()
            elif isinstance(v, (float, np.floating)):
                v = None if pd.isna(v) else round(float(v), 2)
            elif isinstance(v, (np.bool_, bool)):
                v = bool(v)
            ws.cell(i, j, v)
        c = ws.cell(i, len(cols) + 1, "open")
        c.hyperlink = f"https://www.tradingview.com/chart/?symbol={r.ticker}"; c.font = Font(color="1155CC", underline="single")
    ws.freeze_panes = "B2"; ws.auto_filter.ref = ws.dimensions
    path = OUT / "final_rules_breakdown.xlsx"
    wb.save(path)
    print("saved →", path)
    for name in ("fill time", "stop distance (ADR)", "RVOL at fill", "tightness best 3 of 5", "ADR %", "first entry vs re-entry",
                 "days held", "R outcome", "month", "market regime", "gap at open %", "above 10 EMA (ADR)", "price $"):
        col, bins = SPLITS[name]
        T = table(S, col, bins)
        print(f"\n— {name}")
        print(T[["bin", "signals", "taken", "taken avg R", "taken total R", "taken avg win R", "taken 5R+ %", "signals avg R",
                 "share of taken total R %"]].round(2).to_string(index=False))
    print("\ntop 10 taken trades:")
    print(tk.nlargest(10, "R")[["ticker", "D", "fill_time", "R", "days_held", "lod_dist_adr", "best3", "rvol", "sector"]].round(2).to_string(index=False))


if __name__ == "__main__":
    main()
