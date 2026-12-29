"""Review workbooks for the trades the final-rules portfolio TOOK (stop ≤ 1 ADR, flat 0.5 %, exit = his rule by
speed) — the same format as the feedback workbooks (``review_charts``): one row per trade, a daily chart with the
entry day ▲, the trigger (dotted) and each sale (dash), a TradingView link + go_to_date, the trade's numbers, and
my_verdict / my_tags / my_comments for you.

One file per year (2025, 2026) so Excel stays quick. Re-running keeps anything already typed in the my_ columns
(matched on ticker + entry day); the previous file is copied to ``*_prev.xlsx`` first.

    .venv/bin/python -m agents.evaluator.momentum.research.taken_trades_review
"""
from __future__ import annotations

import shutil

import numpy as np
import pandas as pd
from openpyxl import Workbook
from openpyxl.drawing.image import Image as XImage
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from agents.evaluator.momentum import longhist as lh, modelbook as mb, review_charts as rc
from agents.evaluator.momentum.research import final_rules_breakdown as fb

OUT = fb.OUT / "review"
MINE = ["my_verdict", "my_tags", "my_comments"]
VERDICTS = '"good trade,bad trade,good entry - bad exit,bad entry,would have skipped,unsure"'
INFO = [("result", 12), ("R", 7), ("best_R_while_held", 9), ("R_e20", 7), ("days_held", 7), ("fill_time", 12),
        ("entry", 9), ("stop", 9), ("stop_ADR", 8), ("stop_pct", 8), ("how_exited", 34), ("tightness_best3", 9),
        ("tightness_today", 9), ("bounces", 7), ("above_10ema_ADR", 9), ("rvol", 7), ("tightday_vol_vs_base", 9),
        ("adr_pct", 7), ("gap_pct", 7), ("entry_kind", 14), ("in_100pct_move", 12), ("regime", 16), ("sector", 16),
        ("industry", 18)]


def rows() -> pd.DataFrame:
    S = fb.frame()
    T = S[S.taken == True].sort_values("fill_ts").copy()
    T["R"] = T.R.round(2)
    T["R_e20"] = T.e20_r.round(2)
    T["best_R_while_held"] = T.adrtr_best_r.round(1)
    T["result"] = np.select([T.R >= 5, T.R >= 2, T.R > 0.05, T.R >= -0.05], ["big winner ≥5R", "winner 2–5R", "small winner",
                                                                           "breakeven"], "loser")
    T["stop_ADR"], T["stop_pct"] = T.lod_dist_adr.round(2), T.stop_pct.round(2)
    T["tightness_best3"], T["tightness_today"] = T.best3.round(0), T.tightness.round(0)
    T["above_10ema_ADR"], T["tightday_vol_vs_base"] = T.ext.round(2), T.tdvol.round(2)
    T["in_100pct_move"] = np.where(T.move_id >= 0, "yes", "no")
    for c in ("rvol", "adr_pct", "gap_pct", "bounces", "entry", "stop"):
        T[c] = T[c].round(2)
    T["how_exited"] = T.adrtr_exits.map(lambda e: "; ".join(f"{pd.Timestamp(d):%m-%d} {f:.0%} @ {p:.2f}" for d, f, p in e))
    return T


def _chart(r, png) -> bool:
    try:
        px = lh._load(r.ticker, "full")
    except Exception:  # noqa: BLE001
        return False
    D = pd.Timestamp(r.D)
    if D not in px.index or r.S not in px.index:
        return False
    k = px.Close.loc[r.S] / r.close_S                                   # intraday price scale → daily-chart scale
    rc.AFTER = int(max(25, r.days_held + 8))                            # show the whole trade
    title = (f"{r.ticker}  ·  entry {D:%Y-%m-%d} {r.fill_time}  ·  {r.R:+.2f}R  ·  best {r.best_R_while_held:+.1f}R while held"
             f"  ·  {r.days_held} days")
    note = (f"tightness best3 {r.tightness_best3:.0f} (today {r.tightness_today:.0f}) · stop {r.stop_ADR:.2f} ADR "
            f"({r.stop_pct:.1f}%) · RVOL {r.rvol:.2f} · {r.entry_kind} · {r.regime}")
    try:
        rc.chart(px, D, png, title, note, trigger=r.trigger * k, entry=r.entry * k, stop=r.stop * k,
                 exits=[(d, p * k) for d, _, p in r.adrtr_exits])
    except Exception as e:  # noqa: BLE001
        print(f"chart failed {r.ticker} {D.date()}: {e}")
        return False
    finally:
        rc.AFTER = 25
    return True


def build(T: pd.DataFrame, year: int) -> None:
    out = OUT / f"taken_trades_{year}.xlsx"
    img_dir = OUT / f"charts_{year}"
    kept = {}
    if out.exists():                                                    # keep what was typed
        shutil.copy2(out, out.with_name(out.stem + "_prev.xlsx"))
        old = pd.read_excel(out)
        for o in old.itertuples(index=False):
            vals = {c: getattr(o, c) for c in MINE if pd.notna(getattr(o, c))}
            if vals:
                kept[(o.ticker, str(pd.Timestamp(o._3).date()))] = vals
    u = pd.read_csv(mb.OUT / "universe.csv").set_index("ticker")
    wb = Workbook(); ws = wb.active; ws.title = f"taken {year}"
    head = ["#", "chart", "ticker", "entry day", "go_to_date (Alt+G)", "TradingView"] + [c for c, _ in INFO] + MINE
    ws.append(head)
    grey = PatternFill("solid", fgColor="EEEEEE"); yellow = PatternFill("solid", fgColor="FFF6D5")
    for c in ws[1]:
        c.font = Font(bold=True); c.fill = yellow if c.value in MINE else grey
        c.alignment = Alignment(wrap_text=True, vertical="top")
    ws.freeze_panes = "C2"
    dv = DataValidation(type="list", formula1=VERDICTS, allow_blank=True); ws.add_data_validation(dv)
    for col, w in {"A": 5, "B": 92, "C": 8, "D": 11, "E": 12, "F": 11}.items():
        ws.column_dimensions[col].width = w
    for j, (_, w) in enumerate(INFO, 7):
        ws.column_dimensions[ws.cell(1, j).column_letter].width = w
    for j, c in enumerate(MINE, 7 + len(INFO)):
        ws.column_dimensions[ws.cell(1, j).column_letter].width = 22 if c != "my_comments" else 50
    n = 0
    for r in T.itertuples(index=False):
        png = img_dir / f"{n + 1:04d}_{r.ticker}_{pd.Timestamp(r.D):%Y-%m-%d}.png"
        if not _chart(r, png):
            continue
        n += 1
        D = pd.Timestamp(r.D)
        mine = kept.get((r.ticker, str(D.date())), {})
        ws.append([n, "", r.ticker, D.date(), D.strftime("%Y-%m-%d"), "open"] + [getattr(r, c) for c, _ in INFO]
                  + [mine.get(c, "") for c in MINE])
        rr = ws.max_row
        ex = u.exchange.get(r.ticker, "NASDAQ") if "exchange" in u and r.ticker in u.index else "NASDAQ"
        ws.cell(rr, 6).hyperlink = rc.tv_link(r.ticker, ex); ws.cell(rr, 6).style = "Hyperlink"
        img = XImage(str(png)); s = 640 / img.width
        img.width, img.height = int(img.width * s), int(img.height * s)
        ws.add_image(img, f"B{rr}")
        ws.row_dimensions[rr].height = img.height * 0.75 + 6
        for c in ws[rr]:
            c.alignment = Alignment(vertical="top", wrap_text=True)
        for c in MINE:
            ws.cell(rr, head.index(c) + 1).fill = yellow
        dv.add(ws.cell(rr, head.index("my_verdict") + 1))
    ws.auto_filter.ref = f"A1:{ws.cell(1, len(head)).column_letter}{ws.max_row}"
    OUT.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{year}: {n} trades → {out}  (kept notes on {len(kept)} rows)")


def main() -> None:
    T = rows()
    for y in sorted(T.D.dt.year.unique()):
        build(T[T.D.dt.year == y], int(y))


if __name__ == "__main__":
    main()
