import numpy as np, pandas as pd, sys
from agents.evaluator.momentum import longhist as lh
from agents.evaluator.data import store
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
df = lh.trades(); reg = lh.regime()
# MFE: best high within 10/20/40 sessions after D, in R; plus whether price closed below 10 SMA within 5 days
cache = {}
def px(t):
    if t not in cache:
        cache[t] = store.load(t).sort_index()[["Open","High","Low","Close"]].dropna()
    return cache[t]
mfe = {}
for r in df.itertuples():
    p = px(r.ticker); R = r.entry - r.stop
    i = p.index.get_loc(r.D)
    out = {}
    for n in (10, 20, 40):
        w = p.iloc[i:i+n+1]
        out[f"mfe{n}"] = (w.High.max() - r.entry) / R
    out["ret20_close"] = (p.Close.iloc[min(i+20, len(p)-1)] - r.entry) / R
    mfe[(r.D, r.ticker)] = out
m = pd.DataFrame(mfe).T; m.index.names = ["D", "ticker"]
df = df.join(m, on=["D", "ticker"])
df.to_pickle(sys.argv[1])
rows = []
for style in ("kulla10", "kulla20", "jeff"):
  for pess in (False, True):
    tag = "pess" if pess else "opt"
    t = lh.portfolio(df, style, pess, reg)["trades"]; t = t[t.taken].merge(df, on=["D","ticker"], suffixes=("","_x"))
    t["year"] = t.D.dt.year
    t["style"], t["case"] = style, tag
    rows.append(t)
T = pd.concat(rows); T.to_pickle(sys.argv[2])
def summ(g):
    r = g.r; w = r[r > 0.05]; l = r[r < -0.05]
    return pd.Series({"n": len(g), "win%": 100*len(w)/len(g), "be%": 100*((r.abs()<=0.05).sum())/len(g),
      "avg_win": w.mean(), "med_win": w.median(), "win≥2R%": 100*(r>=2).mean(), "win≥5R%": 100*(r>=5).mean(),
      "best": r.max(), "avg_loss": l.mean(), "exp_R": r.mean(),
      "mfe20≥3R%": 100*(g.mfe20>=3).mean(), "med_mfe20": g.mfe20.median()})
for (s, c), g in T.groupby(["style","case"]):
    if s != "kulla10": continue
    print(f"\n=== {s} {c} ==="); print(g.groupby("year").apply(summ).round(2).to_string())
    print("ALL", summ(g).round(2).to_dict())
for (s, c), g in T.groupby(["style","case"]):
    print(s, c, summ(g).round(2).to_dict())
