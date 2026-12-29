"""Test B — Qullamaggie's universe on the full US list (2015→).
Scan per day: among stocks with price ≥ $3, ADR20 ≥ ADR_MIN, 20-day $vol ≥ DV_MIN, rank close/min(low, 22/67/126)
cross-sectionally; in-scan if ≥ 93rd percentile in ANY of the three. For every in-scan day S compute the
focus-rule values and the next-day range-high entry + outcomes (same code as allrules.py). Days already in
allrules.pkl are reused; only new ones are computed."""
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

from agents.evaluator.momentum import longhist as lh, scorecard as sc, breakouts as bo

S_DIR = sys.argv[1]
sys.argv = [sys.argv[0], S_DIR]
sys.path.insert(0, S_DIR)
import allrules as ar  # noqa: E402

ADR_MIN, DV_MIN, PCT = 5.0, 5_000_000, 0.93


def scan() -> pd.DataFrame:
    d = pd.read_parquet(lh.FULL_BARS.parent / "daily.parquet")
    d["date"] = pd.to_datetime(d.date).dt.tz_localize(None)
    d = d.sort_values(["ticker", "date"])
    g = d.groupby("ticker", sort=False)
    d["adr"] = ((d.High / d.Low - 1).groupby(d.ticker).rolling(20).mean().reset_index(level=0, drop=True)) * 100
    d["dv"] = (d.Close * d.Volume).groupby(d.ticker).rolling(20).mean().reset_index(level=0, drop=True)
    for n in (22, 67, 126):
        mn = d.Low.groupby(d.ticker).rolling(n, min_periods=n).min().reset_index(level=0, drop=True)
        d[f"g{n}"] = d.Close / mn - 1
    f = d[(d.Close >= 3) & (d.adr >= ADR_MIN) & (d.dv >= DV_MIN) & (d.date >= lh.START)].copy()
    for n in (22, 67, 126):
        f[f"p{n}"] = f.groupby("date")[f"g{n}"].rank(pct=True)
    f["in_scan"] = (f[["p22", "p67", "p126"]] >= PCT).any(axis=1)
    f["n_filtered"] = f.groupby("date").ticker.transform("size")
    return f


def one(args):
    t, dates = args
    try:
        px = lh._load(t, "full")[["Open", "High", "Low", "Close", "Volume"]].dropna()
    except Exception:  # noqa: BLE001
        return []
    px = px[px.index >= lh.START - pd.DateOffset(years=2)]
    if len(px) < 150:
        return []
    O, H, L, C, V = (px[k] for k in ("Open", "High", "Low", "Close", "Volume"))
    adr = (H / L - 1).rolling(20).mean() * 100
    chg = C.pct_change() * 100; body = (C - O) / O * 100
    tight = (body.abs() <= 2) & (chg.abs() <= 3)
    tight_adr = (body.abs() <= 0.4 * adr) & (chg.abs() <= 0.6 * adr)
    streak = (chg > 0) & (chg.shift(1) > 0) & (chg.shift(2) > 0) & ((chg + chg.shift(1) + chg.shift(2)) >= adr)
    fresh = (chg.shift(1) < 4) & ~streak
    o, h, l, c = (s.to_numpy(float) for s in (O, H, L, C))
    sma10 = C.rolling(10).mean().to_numpy(); e20 = C.ewm(span=20, adjust=False).mean().to_numpy()
    idx = px.index; pos = {dt: i for i, dt in enumerate(idx)}; rows = []
    for dt in dates:
        i = pos.get(dt)
        if i is None or i + 1 >= len(px):
            continue
        hist = px.iloc[: i + 1]; adr_d = adr.iloc[i] / 100 * c[i]
        try:
            m = sc.split_and_measure(hist); _, rh = bo.range_high(hist, adr_d)
            row = sc.score(pd.DataFrame([{**m, "c_liquid": True, "c_adr": True, "c_tight_day": True, "c_fresh": True}])).iloc[0]
        except Exception:  # noqa: BLE001
            continue
        rec = {"ticker": t, "S": idx[i], "adr_pct": adr.iloc[i], "tight_day": bool(tight.iloc[i]), "tight_adr": bool(tight_adr.iloc[i]),
               "fresh": bool(fresh.iloc[i]), "move": row.move_score, "base": row.base_score, "tightness": row.tightness_score,
               "bounces": m["support_bounces"], "ext": m["ext_10ema_adr"], "tdvol": m["td_vol_vs_base"]}
        if h[i + 1] > rh:
            rec.update({f"n1_{k}": v for k, v in ar.outcomes(o, h, l, c, sma10, e20, i + 1, rh, adr_d, idx).items()})
        rows.append(rec)
    return rows


if __name__ == "__main__":
    f = scan()
    f.to_pickle(S_DIR + "/hisscan_all.pkl")
    s = f[f.in_scan]
    per_day = s.groupby("date").size()
    print(f"filtered stock-days {len(f):,}; in-scan {len(s):,}; per day median {per_day.median():.0f} "
          f"(p10 {per_day.quantile(.1):.0f}, p90 {per_day.quantile(.9):.0f}); filtered universe/day median {f.groupby('date').size().median():.0f}", flush=True)
    A = pd.read_pickle(S_DIR + "/allrules.pkl")
    have = set(zip(A.ticker, A.S))
    todo = s[[(t, d) not in have for t, d in zip(s.ticker, s.date)]]
    print(f"already in allrules: {len(s) - len(todo):,}; to compute: {len(todo):,}", flush=True)
    jobs = [(t, list(g.date)) for t, g in todo.groupby("ticker")]
    with Pool(6) as p:
        res = p.map(one, jobs, chunksize=4)
    N = pd.DataFrame([r for rr in res for r in rr])
    N.to_pickle(S_DIR + "/hisuni_new.pkl")
    print(len(N), "new rows computed")
