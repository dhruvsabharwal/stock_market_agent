import numpy as np, pandas as pd, sys
from agents.evaluator.momentum import longhist as lh
from agents.evaluator.data import store
pd.set_option("display.width", 250)
S = sys.argv[1]
df = pd.read_pickle(S + "/exit_variants.pkl"); reg = lh.regime()
def sim(o, l, c, e10, e20, d, fill, stop, pd0, part):
    if pd0: return [(d, 1.0, stop, "stop d0")]
    out, left, cur, stepped = [], 1.0, stop, False
    for k in range(d + 1, len(c)):
        if l[k] <= cur:
            out.append((k, left, min(o[k], cur), "stop")); return out
        if k - d == 3:
            if c[k] > fill and part > 0:
                out.append((k, part, c[k], "day3 partial")); left -= part
        elif k - d > 3:
            if c[k] < e20[k]:
                out.append((k, left, c[k], "close < 20 EMA")); return out
            if not stepped and c[k] < e10[k]:
                out.append((k, left / 2, c[k], "first close < 10 EMA: sell half")); left /= 2; stepped = True
    out.append((len(c) - 1, left, c[-1], "open")); return out
names = {f"p{round(p*100)}_nobe_step": p for p in (0.0, 1/3, 0.5)}
cols = {}
for t, g in df.groupby("ticker"):
    px = store.load(t).sort_index()[["Open","High","Low","Close"]].dropna()
    o, l, c = px.Open.to_numpy(), px.Low.to_numpy(), px.Close.to_numpy()
    e10 = px.Close.ewm(span=10, adjust=False).mean().to_numpy(); e20 = px.Close.ewm(span=20, adjust=False).mean().to_numpy()
    for r in g.itertuples():
        d = px.index.get_loc(r.D); R = r.entry - r.stop
        for pess in (False, True):
            tag = "pess" if pess else "opt"
            for n, p in names.items():
                ex = sim(o, l, c, e10, e20, d, r.entry, r.stop, pess and r.day0_closed_below_trigger, p)
                cols[(r.Index, f"{n}_{tag}_r")] = sum(f * (q - r.entry) for _, f, q, _ in ex) / R
                cols[(r.Index, f"{n}_{tag}_exits")] = [(str(px.index[k].date()), f, q, w) for k, f, q, w in ex]
df = df.join(pd.Series(cols).unstack())
df.to_pickle(S + "/exit_variants.pkl")
rows = []
for name in ["CURRENT", "p0_nobe_e20", "p33_nobe_e20", "p50_nobe_e20", *names]:
    for tag in ("opt", "pess"):
        p = lh.portfolio(df, name, tag == "pess", reg); eq = p["equity"]; t = p["trades"]; t = t[t.taken]; r = t.r; w = r[r > 0.05]
        yrs = t.assign(y=t.D.dt.year).groupby("y").r.sum()
        rows.append({"variant": name, "case": tag, "n": len(t), "win%": 100*len(w)/len(t), "med_win": w.median(), "avg_win": w.mean(),
                     "≥2R%": 100*(r>=2).mean(), "avg_loss": r[r<-0.05].mean(), "exp_R": r.mean(),
                     "R_2015-20": r[t.D < "2021"].mean(), "R_2021-26": r[t.D >= "2021"].mean(), "R_2022-24": r[t.D.dt.year.between(2022,2024)].mean(),
                     "losing_yrs": int((yrs < 0).sum()), "total_ret%": (eq.iloc[-1]/lh.START_EQUITY - 1)*100,
                     "max_dd%": ((eq / eq.cummax()) - 1).min()*100})
O = pd.DataFrame(rows)
for tag in ("opt", "pess"):
    print(f"\n===== {tag}"); print(O[O.case==tag].drop(columns="case").round(2).to_string(index=False))
# year by year for the main candidates
for tag in ("opt","pess"):
    yy = {}
    for name in ["CURRENT", "p0_nobe_e20", "p33_nobe_e20", "p33_nobe_step"]:
        eq = lh.portfolio(df, name, tag=="pess", reg)["equity"]
        ye = eq.groupby(eq.index.year).last(); yy[name] = (ye / ye.shift(1, fill_value=lh.START_EQUITY) - 1) * 100
    print(f"\nyear return % ({tag})"); print(pd.DataFrame(yy).round(1).to_string())
