import numpy as np, pandas as pd, sys
from agents.evaluator.momentum import backtest as bt, focus as fc, longhist as lh
pd.set_option("display.width", 250)
B = bt.BT_DIR
SETS = [("tuning 2025-26 (30m)", "focus_test_2026-11-24/entries_adr1.0_rvol1.2.pkl", "focus_test_2026-11-24/scored.parquet", None, 30),
        ("holdout 2024-25 (60m)", "holdout_2024-2025/entries_adr1.0_rvol1.2_60m.pkl", "holdout_2024-2025/scored.parquet", "data_holdout", 60)]
out = []
for name, ep, sp, dd, bars in SETS:
    bt.use(dd, bars)
    daily = bt.load_daily()
    intr = pd.read_parquet(bt.DATA / f"intraday{bars}.parquet")
    intr["ts"] = pd.to_datetime(intr.ts, utc=True).dt.tz_convert("America/New_York")
    intr["day"] = intr.ts.dt.tz_localize(None).dt.normalize()
    IB = {k: g for k, g in intr.groupby("ticker")}
    s = pd.read_parquet(B / sp); s["session"] = pd.to_datetime(s.session)
    s = fc.flags(s); s["focus"] = fc.select(s) & s.ready
    foc = s[s.focus]
    E = pd.read_pickle(B / ep)
    for (D, t), rec in E.items():
        if not rec: continue
        px = daily.get(t)
        if px is None or D not in px.index: continue
        i = px.index.get_loc(D); S = px.index[i-1]
        if i < 1: continue
        sr = s[(s.ticker == t) & (s.session == S)]
        if not len(sr): continue
        qual, rdy = bool(fc.select(sr).iloc[0]), bool(sr.ready.iloc[0])
        # entry-day stop: any later intraday bar on D with low ≤ stop
        ib = IB.get(t); day0 = False
        if ib is not None:
            ft = pd.Timestamp(rec["fill_ts"])
            ft = ft.tz_convert("America/New_York") if ft.tzinfo else ft.tz_localize("America/New_York")
            later = ib[(ib.day == D) & (ib.ts > ft)]
            day0 = bool(len(later) and later.Low.min() <= rec["stop"])
        o, h, l, c = (px[k].to_numpy() for k in ("Open", "High", "Low", "Close"))
        sma10 = px.Close.rolling(10).mean().to_numpy()
        ex = lh._kulla(o, h, l, c, sma10, i, rec["entry"], rec["stop"], day0)
        R = rec["entry"] - rec["stop"]
        r = sum(f * (p - rec["entry"]) for _, f, p, _ in ex) / R
        w = px.iloc[i+1:i+21]; hit = np.where(w.Low.to_numpy() <= rec["stop"])[0]
        upto = w.iloc[:hit[0]] if len(hit) else w
        mfe = ((max(h[i], upto.High.max() if len(upto) else -np.inf)) - rec["entry"]) / R if not day0 else (h[i]-rec["entry"])/R
        out.append({"set": name, "D": D, "ticker": t, "status": rec["reason"] or "taken (valid)", "rvol": rec["rvol"],
                    "lod_adr": rec["lod_dist_adr"], "fill_time": pd.Timestamp(rec["fill_ts"]).strftime("%H:%M"),
                    "day0_stop": day0, "kulla10_R": r, "run_before_stop_R": mfe, "qualifies": qual, "ready": rdy})
    print(name, "done", len(out))
X = pd.DataFrame(out); X.to_pickle(sys.argv[1])
def summ(g):
    return pd.Series({"n": len(g), "win%": 100*(g.kulla10_R > 0.05).mean(), "avg_R": g.kulla10_R.mean(), "med_R": g.kulla10_R.median(),
                      "≥2R%": 100*(g.kulla10_R >= 2).mean(), "ran≥3R_first%": 100*(g.run_before_stop_R >= 3).mean(),
                      "day0_stop%": 100*g.day0_stop.mean()})
print(X.groupby(["set", "status"]).apply(summ).round(2).to_string())
X["rvol_bin"] = pd.cut(X.rvol, [0, 0.5, 0.8, 1.0, 1.2, 1.5, 2, 3, 99])
print(X[X.status != "too far from LoD"].groupby(["set", "rvol_bin"]).apply(summ).round(2).to_string())
print(X[X.status != "too far from LoD"].groupby(["rvol_bin"]).apply(summ).round(2).to_string())
