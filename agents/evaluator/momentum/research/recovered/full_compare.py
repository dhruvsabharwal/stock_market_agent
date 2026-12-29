import numpy as np, pandas as pd, sys
from agents.evaluator.momentum import longhist as lh
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
S = sys.argv[1]
reg = lh.regime()

def sim(o, l, c, ma, d, fill, stop, pd0, part=1/3):
    if pd0: return [(d, 1.0, stop, "stop d0")]
    out, left, cur = [], 1.0, stop
    for k in range(d + 1, len(c)):
        if l[k] <= cur: out.append((k, left, min(o[k], cur), "stop")); return out
        if k - d == 3:
            if c[k] > fill: out.append((k, part, c[k], "day3 ⅓")); left -= part
        elif k - d > 3 and c[k] < ma[k]: out.append((k, left, c[k], "close < 20 EMA")); return out
    out.append((len(c) - 1, left, c[-1], "open")); return out

def add_e20(df, source):
    cols = {}
    for t, g in df.groupby("ticker"):
        px = lh._load(t, source)[["Open","High","Low","Close"]].dropna()
        o, l, c = px.Open.to_numpy(), px.Low.to_numpy(), px.Close.to_numpy()
        e20 = px.Close.ewm(span=20, adjust=False).mean().to_numpy()
        for r in g.itertuples():
            d = px.index.get_loc(r.D); R = r.entry - r.stop
            for pess in (False, True):
                tag = "pess" if pess else "opt"
                ex = sim(o, l, c, e20, d, r.entry, r.stop, pess and r.day0_closed_below_trigger)
                cols[(r.Index, f"E20_{tag}_r")] = sum(f*(p - r.entry) for _, f, p, _ in ex) / R
                cols[(r.Index, f"E20_{tag}_exits")] = [(str(px.index[k].date()), f, p, w) for k, f, p, w in ex]
    df = df.join(pd.Series(cols).unstack())
    for tag in ("opt", "pess"):
        df[f"CURRENT_{tag}_r"] = df[f"kulla10_{tag}_r"]; df[f"CURRENT_{tag}_exits"] = df[f"kulla10_{tag}_exits"]
    return df

U = {"old 1,261": add_e20(lh.trades(source="cache"), "cache"), "full 5,556": add_e20(lh.trades(source="full"), "full")}
pd.to_pickle(U, S + "/full_vs_old.pkl")
rows, yearly = [], {}
for uname, df in U.items():
    for ex in ("CURRENT", "E20"):
        for tag in ("opt", "pess"):
            p = lh.portfolio(df, ex, tag == "pess", reg); eq = p["equity"]; t = p["trades"]; tk = t[t.taken]; r = tk.r; w = r[r > 0.05]
            yrs = (eq.index[-1] - eq.index[0]).days / 365.25
            rows.append({"universe": uname, "exit": ex, "case": tag, "candidates": len(df), "taken": len(tk),
                         "skipped": len(t) - len(tk), "win%": 100*len(w)/len(tk), "med_win": w.median(), "≥2R%": 100*(r>=2).mean(),
                         "≥5R%": 100*(r>=5).mean(), "exp_R": r.mean(), "sum_R": r.sum(),
                         "CAGR%": ((eq.iloc[-1]/lh.START_EQUITY)**(1/yrs) - 1)*100, "total%": (eq.iloc[-1]/lh.START_EQUITY - 1)*100,
                         "maxDD%": ((eq/eq.cummax()) - 1).min()*100})
            ye = eq.groupby(eq.index.year).last(); yearly[(uname, ex, tag)] = (ye / ye.shift(1, fill_value=lh.START_EQUITY) - 1)*100
            tk2 = tk.assign(year=tk.D.dt.year)
            yearly[(uname, ex, tag, "n")] = tk2.groupby("year").size()
O = pd.DataFrame(rows); print(O.round(2).to_string(index=False))
Y = pd.DataFrame({k: v for k, v in yearly.items() if len(k) == 3}).round(1)
print("\nyear return %"); print(Y.to_string())
N = pd.DataFrame({k[:3]: v for k, v in yearly.items() if len(k) == 4})
print("\ntrades taken per year"); print(N.xs("opt", axis=1, level=2).to_string())
# candidates per year (before portfolio limits)
print("\ncandidates per year:"); print(pd.DataFrame({u: d.D.dt.year.value_counts().sort_index() for u, d in U.items()}).to_string())
