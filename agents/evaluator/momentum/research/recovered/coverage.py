"""Did our screener have the big winners of 2025-06 → 2026-11, and where did we lose them?

Winners = whole-market model-book moves (moves.parquet, one biggest 63-session close-to-close rise per stock
per year), start ≥ 2025-06-02, peak ≤ 2026-11-30, gain ≥ 100%, start close ≥ $5 and 20-day $vol ≥ $5M
(my cut: tradable size, not a $1 micro-cap spike).
Funnel per winner, during start → peak:
  1 ours: a setup in our screener (allrules)         his: in his 1/3/6M scan (in_scan)
  2 cand: a candidate day in the intraday sim        3 crossed: the trigger was crossed intraday
  4 set1 (live rules) / set3 (light rules, ≤1 ADR, Nasdaq go)   5 taken by the set-3 portfolio (0.5% risk)
R: first crossed entry's e20 R vs "held to peak" R ((peak close − fill) / R, same stop).
"""
import sys
import numpy as np
import pandas as pd

S = sys.argv[1]; sys.path.insert(0, S)
import iport
from agents.evaluator.momentum import longhist as lh, modelbook as mb

pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40); pd.set_option("display.max_rows", 300)
M = pd.read_parquet(mb.OUT / "moves.parquet")
W = M[(M.start >= "2025-06-02") & (M.peak <= "2026-11-30") & (M.start_close >= 5) & (M.start_dvol_m >= 5)].copy()
A = pd.read_pickle(S + "/allrules.pkl")[["ticker", "S"]]
F = pd.read_pickle(S + "/hisscan_all.pkl"); F = F[F.in_scan][["ticker", "date"]]
X = pd.read_pickle(S + "/isim.pkl")[["ticker", "S", "D", "crossed"]]
C = pd.read_pickle(S + "/icross.pkl")
cur = lambda d: d.tight_day & d.fresh & (d.move >= 30) & (d.base >= 20) & (d.tightness >= 60) & (d.bounces >= 1) & (d.ext <= 1) & (d.tdvol < 0.8)
light = lambda d: (d.ext <= 1) & (d.bounces >= 1) & (d.tightness >= 40)
live_gate = lambda d: (d.lod_dist_adr <= 1) & (d.rvol >= 1.2) & (d.er_ahead5 != True)
C["set1"] = ((C.ours == True) & cur(C) & live_gate(C)).fillna(False)
C["set3"] = ((C.ours == True) & light(C) & (C.lod_dist_adr <= 1) & (C.nasdaq_go == True)).fillna(False)
s3 = C[C.set3].sort_values("fill_ts").drop_duplicates(["ticker", "D"])
iport.run(s3, "e20", regime=False, risk_pct=0.5, max_open=8, cap=25)
tk3 = iport.run.last_taken; tk3 = tk3[tk3.taken]
s1 = C[C.set1].sort_values("fill_ts").drop_duplicates(["ticker", "D"])
iport.run(s1, "k10", regime=True, risk_pct=0.25, max_open=12, cap=20)
tk1 = iport.run.last_taken; tk1 = tk1[tk1.taken]


def done(px, d, r):
    """Share of the move's gain already made by the close of d (0 = at the start, 1 = at the peak)."""
    c = px.Close.asof(d)
    return (c / r.start_close - 1) / (r.peak_close / r.start_close - 1)


rows = []
for r in W.itertuples():
    w = lambda df, col: df[(df.ticker == r.ticker) & (df[col] >= r.start) & (df[col] < r.peak)]
    try:
        px = lh._load(r.ticker, "full")
    except Exception:  # noqa: BLE001
        px = None
    a, f, x, c = w(A, "S"), w(F, "date"), w(X, "S"), w(C, "S")
    rec = {"ticker": r.ticker, "start": r.start.date(), "peak": r.peak.date(), "gain_%": round(r.gain_pct),
           "ours": len(a) > 0, "his": len(f) > 0, "cand": len(x) > 0, "crossed": len(c) > 0,
           "set1": bool(c.set1.any()) if len(c) else False, "set3": bool(c.set3.any()) if len(c) else False,
           "taken_live": len(w(tk1, "D")) > 0, "taken_s3": len(w(tk3, "D")) > 0}
    if px is not None and len(px):
        rec["ours_done"] = done(px, a.S.min(), r) if len(a) else np.nan
        rec["his_done"] = done(px, f.date.min(), r) if len(f) else np.nan
    if len(c):
        e = c.sort_values("fill_ts").iloc[0]
        scale = e.close_S / px.Close.asof(e.S) if px is not None else np.nan
        rec["entry_done"] = done(px, e.S, r) if px is not None else np.nan
        rec["e20_r"] = e.e20_r
        rec["peak_r"] = (r.peak_close * scale - e.entry) / e.R_usd
        rec["best_e20_r"] = c.e20_r.max()
        rec["n_entries"] = len(c)
        s = c[c.set3]
        rec["set3_e20_r"] = s.sort_values("fill_ts").e20_r.iloc[0] if len(s) else np.nan
    rows.append(rec)
Z = pd.DataFrame(rows).sort_values("gain_%", ascending=False)
Z.to_pickle(S + "/coverage.pkl")

for lo in (100, 50):
    z = Z[Z["gain_%"] >= lo] if lo == 100 else None
    if z is None:
        break
print(f"winners ≥100% (start ≥ $5, ≥ $5M/day): {len(Z)}")
for k in ("ours", "his", "cand", "crossed", "set1", "set3", "taken_live", "taken_s3"):
    print(f"  {k:11s} {int(Z[k].sum()):4d}  ({100 * Z[k].mean():.0f}%)")
print("  either screener:", int((Z.ours | Z.his).sum()))
print(f"median share of the move already done at: first our-screen {Z.ours_done.median():.0%}, "
      f"first his-scan {Z.his_done.median():.0%}, first intraday entry {Z.entry_done.median():.0%}")
cz = Z[Z.crossed]
print(f"crossed winners: first entry e20 R median {cz.e20_r.median():.2f} mean {cz.e20_r.mean():.2f}; "
      f"held-to-peak R median {cz.peak_r.median():.1f}; best e20 R over all entries median {cz.best_e20_r.median():.2f}")
print(f"  first entry e20 R ≤ 0 (stopped/BE): {(cz.e20_r <= 0.05).sum()} of {len(cz)}")
print(Z.round(2).to_string(index=False))
