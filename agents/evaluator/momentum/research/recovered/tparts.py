"""Recompute the 5 tightness parts for every crossed 2025-26 entry (ticker, S) → tparts.pkl."""
import sys, time
import numpy as np, pandas as pd
from agents.evaluator.momentum import longhist as lh, scorecard as sc
I = "agents/evaluator/runs/system/intraday_full/"
C = pd.read_pickle(I + "icross.pkl")
U = C[["ticker", "S", "tightness"]].drop_duplicates(["ticker", "S"])
if len(sys.argv) > 2:
    U = U.sample(int(sys.argv[2]), random_state=1)
rows, t0 = [], time.time()
for t, g in U.groupby("ticker"):
    try:
        px = lh._load(t, "full")
    except Exception:
        continue
    for r in g.itertuples():
        try:
            m = sc.split_and_measure(px.loc[:r.S])
        except Exception:
            continue
        rows.append({"ticker": t, "S": r.S, "tight_old": r.tightness, **{k: m.get(k) for k in sc.TIGHTNESS}})
T = pd.DataFrame(rows)
for k in sc.TIGHTNESS:
    T["p_" + k] = sc.points(k, T[k])
P = T[["p_" + k for k in sc.TIGHTNESS]]
T["mean5"] = P.mean(axis=1)          # today's score (missing parts drop out)
T["best3"] = P.apply(lambda r: r.dropna().nlargest(3).mean(), axis=1)
T.to_pickle(sys.argv[1])
print(len(T), f"{time.time()-t0:.0f}s", "max |mean5 - stored|:", (T.mean5 - T.tight_old).abs().max().round(2))
