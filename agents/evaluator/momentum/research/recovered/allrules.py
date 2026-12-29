"""Every screened + liquid day S for every stock (full universe, 2015→): all focus-rule values, plus
two entries — next day (D = S+1, the live rule) and the first range-high cross within 3 days — each
with outcomes for the current exit (kulla10) and ⅓ + 20 EMA (no breakeven), optimistic / pessimistic."""
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
from agents.evaluator.momentum import longhist as lh, scorecard as sc, focus as fc, breakouts as bo
S_DIR = sys.argv[1]

def e20_exit(o, l, c, e20, d, fill, stop, pd0):
    if pd0: return [(d, 1.0, stop)]
    out, left, cur = [], 1.0, stop
    for k in range(d + 1, len(c)):
        if l[k] <= cur: out.append((k, left, min(o[k], cur))); return out
        if k - d == 3:
            if c[k] > fill: out.append((k, 1/3, c[k])); left -= 1/3
        elif k - d > 3 and c[k] < e20[k]: out.append((k, left, c[k])); return out
    out.append((len(c) - 1, left, c[-1])); return out

def outcomes(o, h, l, c, sma10, e20, d, rh, adr_d, idx):
    fill = max(rh, o[d]); stop = min(l[d], fill - 0.25 * adr_d)
    if not (fill - stop <= adr_d and fill > stop): return {"ok": False}
    R = fill - stop; r = {"ok": True, "D": idx[d], "risk_adr": R / adr_d, "day0_below": bool(c[d] < rh), "entry": fill, "stop": stop}
    for pess in (False, True):
        tag = "pess" if pess else "opt"; pd0 = pess and c[d] < rh
        ex = lh._kulla(o, h, l, c, sma10, d, fill, stop, pd0)
        r[f"cur_{tag}"] = sum(f * (p - fill) for _, f, p, _ in ex) / R
        r[f"cur_{tag}_last"] = idx[ex[-1][0]]
        ex = e20_exit(o, l, c, e20, d, fill, stop, pd0)
        r[f"e20_{tag}"] = sum(f * (p - fill) for _, f, p in ex) / R
        r[f"e20_{tag}_last"] = idx[ex[-1][0]]
    return r

def one(t):
    try:
        px = lh._load(t, "full")[["Open","High","Low","Close","Volume"]].dropna()
    except Exception:  # noqa: BLE001
        return []
    px = px[px.index >= lh.START - pd.DateOffset(years=2)]
    if len(px) < 300: return []
    O, H, L, C, V = (px[k] for k in ("Open","High","Low","Close","Volume"))
    adr = (H / L - 1).rolling(20).mean() * 100; dv = (C * V).rolling(20).mean(); low52 = L.rolling(252, min_periods=200).min()
    perf = {n: (C / C.shift(n) - 1) * 100 for n in (21, 63, 126)}
    scr = (((perf[21] > 30) & (C >= 1.5*low52)) | ((perf[63] > 70) & (C >= 2*low52)) | ((perf[126] > 100) & (C >= 2*low52)))
    chg = C.pct_change()*100; body = (C - O)/O*100
    tight = (body.abs() <= 2) & (chg.abs() <= 3)
    tight_adr = (body.abs() <= 0.4*adr) & (chg.abs() <= 0.6*adr)
    streak = (chg > 0) & (chg.shift(1) > 0) & (chg.shift(2) > 0) & ((chg + chg.shift(1) + chg.shift(2)) >= adr)
    fresh = (chg.shift(1) < 4) & ~streak
    cand = scr & (C >= 5) & (dv >= 500_000) & (adr >= 3) & (px.index >= lh.START)
    o, h, l, c = (s.to_numpy(float) for s in (O, H, L, C))
    sma10 = C.rolling(10).mean().to_numpy(); e20 = C.ewm(span=20, adjust=False).mean().to_numpy()
    idx = px.index; rows = []
    for i in np.flatnonzero(cand.to_numpy()):
        if i + 1 >= len(px): continue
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
            rec.update({f"n1_{k}": v for k, v in outcomes(o, h, l, c, sma10, e20, i + 1, rh, adr_d, idx).items()})
        for k in range(1, 4):
            d = i + k
            if d < len(px) and h[d] > rh:
                rec.update({f"w3_{kk}": v for kk, v in outcomes(o, h, l, c, sma10, e20, d, rh, adr_d, idx).items()}); rec["w3_k"] = k
                break
        rows.append(rec)
    return rows

if __name__ == "__main__":
    tick = sorted(p.stem for p in lh.FULL_BARS.glob("*.parquet"))
    with Pool(6) as p:
        res = p.map(one, tick, chunksize=8)
    D = pd.DataFrame([r for rr in res for r in rr]); D.to_pickle(S_DIR + "/allrules.pkl")
    print(len(D), "screened days;", D.get("n1_ok", pd.Series(dtype=bool)).fillna(False).sum(), "next-day entries within 1 ADR")
