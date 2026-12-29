import sys, numpy as np, pandas as pd
from agents.evaluator.momentum import modelbook as mb
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
SP = sys.argv[1]; I = "agents/evaluator/runs/system/intraday_full/"
C = pd.read_pickle(I + "icross.pkl").merge(pd.read_pickle(SP + "/tparts.pkl")[["ticker", "S", "mean5", "best3"] + [c for c in pd.read_pickle(SP + "/tparts.pkl") if c.startswith("p_")]], on=["ticker", "S"])
C = C.sort_values("fill_ts").drop_duplicates(["ticker", "D"])
M = pd.read_parquet(mb.OUT / "moves.parquet")
W = M[(M.start >= "2025-06-02") & (M.peak <= "2026-11-30") & (M.start_close >= 5) & (M.start_dvol_m >= 5) & (M.gain_pct >= 100)]
C["in_winner"] = False
for r in W.itertuples():
    C.loc[(C.ticker == r.ticker) & (C.D >= r.start) & (C.D < r.peak), "in_winner"] = True
base = (C.ours == True) & (C.ext <= 1) & (C.bounces >= 1) & (C.lod_dist_adr <= 1)   # light minus tightness
B = C[base]
print(f"entries: all crossed {len(C)}, ours+ext≤1+bounce≥1+stop≤1ADR {len(B)} (winner entries {B.in_winner.sum()})")
print("score medians: today", B.mean5.median().round(1), " best3", B.best3.median().round(1))
rows = []
for name, col in [("today (avg of 5)", "mean5"), ("best 3 of 5", "best3")]:
    for thr in (0, 40, 50, 60, 70):
        x = B[B[col] >= thr]
        rows.append({"score": name, "≥": thr, "n": len(x), "% pass": 100 * len(x) / len(B),
                     "e20 avg R": x.e20_r.mean(), "k10 avg R": x.k10_r.mean(), "win %": 100 * (x.e20_r > 0).mean(),
                     "≥5R %": 100 * (x.e20_r >= 5).mean(), "winner entries kept": x.in_winner.sum(),
                     "% of winner entries": 100 * x.in_winner.sum() / B.in_winner.sum(),
                     "% of other kept": 100 * (~x.in_winner).sum() / (~B.in_winner).sum()})
print(pd.DataFrame(rows).round(2).to_string(index=False))
print("\nby best3 quintile:")
B = B.assign(q=pd.qcut(B.best3, 5, labels=False, duplicates="drop"))
print(B.groupby("q").agg(lo=("best3", "min"), hi=("best3", "max"), n=("e20_r", "size"), e20=("e20_r", "mean"), k10=("k10_r", "mean"),
                         win=("e20_r", lambda s: (s > 0).mean() * 100), winner_share=("in_winner", "mean")).round(2).to_string())
print("\nby today's quintile:")
B = B.assign(q=pd.qcut(B.mean5, 5, labels=False, duplicates="drop"))
print(B.groupby("q").agg(lo=("mean5", "min"), hi=("mean5", "max"), n=("e20_r", "size"), e20=("e20_r", "mean"), k10=("k10_r", "mean"),
                         win=("e20_r", lambda s: (s > 0).mean() * 100), winner_share=("in_winner", "mean")).round(2).to_string())
print("\ncases:")
pc = [c for c in C if c.startswith("p_")]
for t, d in [("BE", "2025-08-12"), ("KTOS", "2025-09-11"), ("KTOS", "2025-08-04"), ("RGTI", "2025-10-02"), ("STRL", "2025-09-10"), ("KTOS", "2025-09-18"), ("GFS", "2026-05-01")]:
    r = C[(C.ticker == t) & (C.D == d)]
    if len(r):
        r = r.iloc[0]
        print(f"{t} {d}: today {r.mean5:.0f} → best3 {r.best3:.0f}  parts " + " ".join(f"{p[2:]}={r[p]:.0f}" for p in pc) + f"  e20 {r.e20_r:+.1f}R")
