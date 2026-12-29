"""For each model-book winner: every day during the move (start → peak) that passed the momentum
screener, evaluate every focus rule and the next-day entry, exactly as longhist does."""
import numpy as np, pandas as pd, sys
from multiprocessing import Pool
from agents.evaluator.momentum import longhist as lh, modelbook as mb, scorecard as sc, focus as fc, breakouts as bo
S = sys.argv[1]
R = fc.RULES

def one(args):
    t, start, peak, year, gain = args
    px = lh._load(t, "full")[["Open","High","Low","Close","Volume"]].dropna()
    O, H, L, C, V = (px[k] for k in ("Open","High","Low","Close","Volume"))
    adr = (H / L - 1).rolling(20).mean() * 100; dv20 = (C * V).rolling(20).mean(); low52 = L.rolling(252, min_periods=200).min()
    perf = {n: (C / C.shift(n) - 1) * 100 for n in (21, 63, 126)}
    scr = (((perf[21] > 30) & (C >= 1.5*low52)) | ((perf[63] > 70) & (C >= 2*low52)) | ((perf[126] > 100) & (C >= 2*low52)))
    chg = C.pct_change()*100; body = (C - O)/O*100
    tight = (body.abs() <= 2) & (chg.abs() <= 3)
    streak = (chg > 0) & (chg.shift(1) > 0) & (chg.shift(2) > 0) & ((chg + chg.shift(1) + chg.shift(2)) >= adr)
    fresh = (chg.shift(1) < 4) & ~streak
    i0, i1 = px.index.get_loc(start), px.index.get_loc(peak)
    h, o = H.to_numpy(), O.to_numpy(); l = L.to_numpy(); c = C.to_numpy()
    rows = []
    for i in range(i0, i1):                       # S = i, entry day i+1 (must be ≤ peak)
        if not scr.iloc[i]:
            continue
        r = {"ticker": t, "year": year, "gain": gain, "S": px.index[i], "pct_into_move": (i - i0) / max(1, i1 - i0) * 100,
             "price≥$5": C.iloc[i] >= 5, "$vol≥500k": dv20.iloc[i] >= 500_000, "ADR≥3%": adr.iloc[i] >= 3,
             "tight_day": bool(tight.iloc[i]), "fresh": bool(fresh.iloc[i])}
        try:
            hist = px.iloc[: i + 1]; adr_d = adr.iloc[i] / 100 * c[i]
            m = sc.split_and_measure(hist); _, rh = bo.range_high(hist, adr_d)
            row = sc.score(pd.DataFrame([{**m, "c_liquid": True, "c_adr": True, "c_tight_day": True, "c_fresh": True}]))
            row = fc.flags(row).iloc[0]
        except Exception:  # noqa: BLE001
            continue
        r.update({"move≥30": row.move_score >= R["min_move"], "base≥20": row.base_score >= R["min_base"],
                  "tightness≥60": row.tightness_score >= R["min_tightness"], "bounce≥1": row.support_bounces >= R["min_bounces"],
                  "not_extended": bool(row.not_extended), "quiet_volume": bool(row.quiet_volume),
                  "move_score": row.move_score, "base_score": row.base_score, "tightness_score": row.tightness_score,
                  "bounces": row.support_bounces, "ext_10ema_adr": row.ext_10ema_adr, "td_vol_vs_base": row.td_vol_vs_base})
        d = i + 1
        r["next_day_breaks_range_high"] = bool(h[d] > rh)
        fill = max(rh, o[d]); stop = min(l[d], fill - 0.25*adr_d)
        r["stop≤1ADR"] = bool(fill - stop <= adr_d) if h[d] > rh else np.nan
        rows.append(r)
    return rows

if __name__ == "__main__":
    x = pd.read_excel(mb.OUT / "model_book_top30.xlsx")
    args = [(r.ticker, pd.Timestamp(r.start), pd.Timestamp(r.peak), r.year, r.gain_pct) for r in x.itertuples()]
    with Pool(6) as p:
        res = p.map(one, args, chunksize=2)
    D = pd.DataFrame([r for rr in res for r in rr]); D.to_pickle(S + "/blockers.pkl")
    print(len(D), "screened days over", D.ticker.nunique(), "winners")
