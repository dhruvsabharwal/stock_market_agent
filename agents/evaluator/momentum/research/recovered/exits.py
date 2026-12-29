import numpy as np, pandas as pd, sys, itertools
from agents.evaluator.momentum import longhist as lh
from agents.evaluator.data import store
pd.set_option("display.width", 250); pd.set_option("display.max_rows", 200)
S = sys.argv[1]
df = lh.trades(); reg = lh.regime()

def respected(bd):
    ks = [x.split(":")[1] for x in str(bd).split() if ":" in x]
    if not ks: return "e10"
    cnt = pd.Series(ks).value_counts()
    top = cnt[cnt == cnt.max()].index
    return max(top, key=lambda k: {"e10": 0, "e20": 1, "s50": 2}[k])   # tie → the slower MA
df["resp"] = df.bounce_days.map(respected)

def sim(o, h, l, c, ma, d, fill, stop, pess_day0, part, be, buf):
    if pess_day0: return [(d, 1.0, stop, "stop d0")]
    out, left, cur = [], 1.0, stop
    for k in range(d + 1, len(c)):
        if l[k] <= cur:
            out.append((k, left, min(o[k], cur), "stop" if cur < fill else "breakeven")); return out
        if k - d == 3:
            if c[k] > fill:
                if part > 0:
                    out.append((k, part, c[k], "day3 partial")); left -= part
                if be: cur = max(cur, fill)
        elif k - d > 3 and c[k] < ma[k] - buf:
            out.append((k, left, c[k], "MA")); return out
    out.append((len(c) - 1, left, c[-1], "open")); return out

VARS = {}
for part, be, trail in itertools.product((0.0, 1/3, 0.5), (True, False), ("s10", "e10", "e20", "resp", "resp_buf")):
    VARS[f"p{round(part*100)}_{'be' if be else 'nobe'}_{trail}"] = (part, be, trail)
VARS["CURRENT"] = None   # existing kulla10
cols = {}
for t, g in df.groupby("ticker"):
    px = store.load(t).sort_index()[["Open","High","Low","Close"]].dropna()
    o, h, l, c = (px[k].to_numpy() for k in ("Open","High","Low","Close"))
    adr = ((px.High / px.Low - 1).rolling(20).mean()).to_numpy()
    MA = {"s10": px.Close.rolling(10).mean().to_numpy(), "e10": px.Close.ewm(span=10, adjust=False).mean().to_numpy(),
          "e20": px.Close.ewm(span=20, adjust=False).mean().to_numpy(), "s50": px.Close.rolling(50).mean().to_numpy()}
    for r in g.itertuples():
        d = px.index.get_loc(r.D); R = r.entry - r.stop
        rm = {"e10": "e10", "e20": "e20", "s50": "s50"}[r.resp]
        for pess in (False, True):
            tag = "pess" if pess else "opt"
            pd0 = pess and r.day0_closed_below_trigger
            for name, v in VARS.items():
                if v is None: continue
                part, be, trail = v
                ma = MA[rm] if trail.startswith("resp") else MA[trail]
                buf = 0.5 * adr[d] * c[d] if trail == "resp_buf" else 0.0
                ex = sim(o, h, l, c, ma, d, r.entry, r.stop, pd0, part, be, buf)
                cols.setdefault((r.Index, f"{name}_{tag}_r"), sum(f * (p - r.entry) for _, f, p, _ in ex) / R)
                cols[(r.Index, f"{name}_{tag}_exits")] = [(str(px.index[k].date()), f, p, w) for k, f, p, w in ex]
X = pd.Series(cols).unstack()
df = df.join(X)
for tag in ("opt", "pess"):
    df[f"CURRENT_{tag}_r"] = df[f"kulla10_{tag}_r"]; df[f"CURRENT_{tag}_exits"] = df[f"kulla10_{tag}_exits"]
df.to_pickle(S + "/exit_variants.pkl")
print("respected MA mix:", df.resp.value_counts().to_dict())
rows = []
for name in VARS:
    for tag in ("opt", "pess"):
        p = lh.portfolio(df, name, tag == "pess", reg)
        eq = p["equity"]; t = p["trades"]; t = t[t.taken]; r = t.r; w = r[r > 0.05]
        yrs = t.assign(y=t.D.dt.year).groupby("y").r.sum()
        rows.append({"variant": name, "case": tag, "n": len(t), "win%": 100 * len(w) / len(t), "med_win": w.median(),
                     "avg_win": w.mean(), "≥2R%": 100 * (r >= 2).mean(), "≥5R%": 100 * (r >= 5).mean(),
                     "avg_loss": r[r < -0.05].mean(), "exp_R": r.mean(),
                     "R_2015-20": r[t.D < "2021"].mean(), "R_2021-26": r[t.D >= "2021"].mean(),
                     "R_2022-24": r[t.D.dt.year.between(2022, 2024)].mean(),
                     "losing_yrs": int((yrs < 0).sum()), "total_ret%": (eq.iloc[-1] / lh.START_EQUITY - 1) * 100})
O = pd.DataFrame(rows); O.to_pickle(S + "/exit_summary.pkl")
for tag in ("opt", "pess"):
    print(f"\n===== {tag} =====")
    print(O[O.case == tag].drop(columns="case").sort_values("exp_R", ascending=False).round(2).to_string(index=False))
