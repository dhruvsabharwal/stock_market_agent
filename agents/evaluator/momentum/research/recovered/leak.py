import numpy as np, pandas as pd, sys
from agents.evaluator.data import store
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
S = sys.argv[1]
T = pd.read_pickle(S + "/taken.pkl")
cache = {}
def px(t):
    if t not in cache: cache[t] = store.load(t).sort_index()[["Open","High","Low","Close"]].dropna()
    return cache[t]
def walk(r, style, case):
    p = px(r.ticker); R = r.entry - r.stop; i = p.index.get_loc(r.D)
    exits = r[f"{style}_{case}_exits"]
    last = pd.Timestamp(r[f"{style}_{case}_last"])
    j = p.index.get_loc(last) if last in p.index else i
    # held-period best high, R from first partial exit
    held = p.iloc[i:j+1]
    mfe_held = (held.High.max() - r.entry) / R
    # before initial stop (from D+1; D's low is the stop by construction)
    after = p.iloc[i+1:i+41]
    hit = np.where(after.Low.to_numpy() <= r.stop)[0]
    upto = after.iloc[:hit[0]] if len(hit) else after
    mfe_pre = (max(p.High.iloc[i], upto.High.max() if len(upto) else -np.inf) - r.entry) / R
    first = exits[0]
    d3 = sum(f*(x - r.entry)/R for d,f,x,why in exits if "day-3" in why)
    rest = sum(f*(x - r.entry)/R for d,f,x,why in exits if "day-3" not in why)
    return pd.Series({"mfe_held": mfe_held, "mfe_pre_stop40": mfe_pre, "days_held": j - i,
                      "r_day3": d3, "r_rest": rest, "first_why": first[3], "last_why": exits[-1][3],
                      "stopped_by_40": bool(len(hit))})
for style, case in [("kulla10","pess"),("kulla10","opt")]:
    t = T[(T["style"]==style)&(T["case"]==case)].copy()
    t = t.join(t.apply(lambda r: walk(r, style, case), axis=1))
    t.to_pickle(f"{S}/taken_{style}_{case}.pkl")
    w = t[t.r > 0.05]; l = t[t.r < -0.05]
    print(f"\n===== {style} {case}  n={len(t)}  winners={len(w)}  losers={len(l)}")
    print("R buckets:", pd.cut(t.r, [-9,-0.95,-0.05,0.05,1,2,3,5,10,99]).value_counts(sort=False).to_dict())
    print(f"winners: median best-high while held {w.mfe_held.median():.2f}R vs captured {w.r.median():.2f}R; "
          f"giveback median {(w.mfe_held-w.r).median():.2f}R")
    print(f"winners: R from day-3 half (median) {w.r_day3.median():.2f}, from the rest {w.r_rest.median():.2f}; median days held {w.days_held.median()}")
    print("winners: final exit reason", w.last_why.str.replace(r"\(.*","",regex=True).value_counts().to_dict())
    print(f"losers: median best high before stop {l.mfe_pre_stop40.median():.2f}R; ≥1R first {100*(l.mfe_pre_stop40>=1).mean():.0f}%; ≥2R first {100*(l.mfe_pre_stop40>=2).mean():.0f}%")
    print("losers: exit", l.last_why.str.replace(r"\(.*","",regex=True).value_counts().to_dict())
    print("losers: days held", l.days_held.describe()[["50%","mean"]].round(1).to_dict(), " stopped on entry day:", int((l.days_held==0).sum()))
    # big-runner capture: trades whose best high while held ≥ 5R
    big = t[t.mfe_held >= 5]
    print(f"trades that reached ≥5R while held: {len(big)} → captured median {big.r.median():.2f}R, mean {big.r.mean():.2f}R")
    ttl = t.r.sum()
    print(f"total R {ttl:.1f}; top-10 trades {t.r.nlargest(10).sum():.1f}R; by year:")
    print(t.groupby("year").apply(lambda g: pd.Series({"n":len(g),"win%":100*(g.r>0.05).mean(),"stopped_day0%":100*(g.days_held==0).mean(),
        "med_win_R":g.r[g.r>0.05].median(),"med_best_held_W":g.mfe_held[g.r>0.05].median(),
        "losers_≥1R_first%":100*(g[g.r<-0.05].mfe_pre_stop40>=1).mean(),"sumR":g.r.sum()})).round(2).to_string())
