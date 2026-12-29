"""Intraday (30-min) replay of every candidate day, 2025-06 → 2026-11. One result per trade — no opt/pess.

Candidates: every (ticker, S) in allrules.pkl (our screener) + hisuni_new.pkl (his scan), S ≥ 2025-05-28.
Entry on D = next session, real 30-min bars: trigger = max(first 30-min bar high (ORH), 3–7-day range high);
the FIRST bar from 10:00 that crosses it (fill = trigger, or the bar's open if it gapped through), or closes
above it after the previous bar already closed above (fill = that close). Stop = low of day so far including
the fill bar (cautious). No gates here — recorded: lod_dist_atr / _adr, rvol (cum. volume before the bar vs
the same slot over the last ≤50 sessions, ≥10 needed), fill time.
Exits: rest of the entry day bar by bar (stop only); later days on daily bars (stop hit at min(open, stop);
closes, partials at the close). Variants:
  k10      day-3 close sells ½, stop → breakeven, rest: first close < 10 SMA (day 4+)
  k10nobe  same without breakeven
  k10d5    the ½ on the day-5 close instead (breakeven then), close < 10 SMA after
  thirds   ⅓ day-3 close, ⅓ day-5 close, breakeven after day 3, rest close < 10 SMA
  e20      ⅓ on the day-3 close only if in profit, no breakeven, rest close < 20 EMA (day 4+)
  adrtr    k10 but trail the 10 SMA if ADR ≥ 5.5% else the 20 SMA
  adrnobe  adrtr without breakeven
  sma10    no partial, no breakeven, stop then first close < 10 SMA (day 4+)
"""
import sys
from multiprocessing import Pool

import numpy as np
import pandas as pd

from agents.evaluator.momentum import longhist as lh, breakouts as bo

S_DIR = sys.argv[1]
BARS = lh.FULL_BARS.parent.parent / "intraday_full" / "bars30"
START_S = pd.Timestamp("2025-05-28")
VARIANTS = ("k10", "k10nobe", "k10d5", "thirds", "e20", "adrtr", "adrnobe", "sma10")
QQQ = None


def exits(var, o, l, c, ma, d0, fill, stop, k_first, stop_hit0):
    """d0 = entry-day index in the daily arrays; k_first = first daily index after it."""
    if stop_hit0 is not None:
        return [(d0, 1.0, stop_hit0)], False
    out, left, cur = [], 1.0, stop
    be = var not in ("k10nobe", "e20", "adrnobe", "sma10")
    for k in range(k_first, len(c)):
        n = k - d0
        if l[k] <= cur:
            out.append((k, left, min(o[k], cur))); return out, False
        if var in ("k10", "k10nobe", "adrtr", "adrnobe") and n == 3:
            out.append((k, 0.5, c[k])); left = 0.5
            if be: cur = max(cur, fill)
        elif var == "k10d5" and n == 5:
            out.append((k, 0.5, c[k])); left = 0.5; cur = max(cur, fill)
        elif var == "thirds" and n in (3, 5):
            out.append((k, 1 / 3, c[k])); left -= 1 / 3; cur = max(cur, fill)
        elif var == "e20" and n == 3 and c[k] > fill:
            out.append((k, 1 / 3, c[k])); left -= 1 / 3
        if n > 3 and c[k] < ma[k]:
            out.append((k, left, c[k])); return out, False
    out.append((len(c) - 1, left, c[-1]))
    return out, True


def one(args):
    t, Ss = args
    try:
        px = lh._load(t, "full")[["Open", "High", "Low", "Close", "Volume"]].dropna()
        b30 = pd.read_parquet(BARS / f"{t}.parquet")
    except Exception:  # noqa: BLE001
        return []
    b30 = b30[(b30.index.time >= bo.OPEN) & (b30.index.time < bo.CLOSE)]
    bday = b30.index.normalize().tz_localize(None)
    # put the (Yahoo, dividend/split-adjusted) daily bars on TradingView's intraday price scale
    agg_c = b30.Close.groupby(bday).last()
    ratio = (agg_c / px.Close.reindex(agg_c.index)).dropna()
    ratio = ratio[(ratio > 0.2) & (ratio < 5)].rolling(5, min_periods=1).median()
    if not len(ratio):
        return []
    ratio = ratio.reindex(px.index).ffill().bfill()
    for k in ("Open", "High", "Low", "Close"):
        px[k] = px[k] * ratio
    O, H, L, C, V = (px[k] for k in ("Open", "High", "Low", "Close", "Volume"))
    o, h, l, c = (s.to_numpy(float) for s in (O, H, L, C))
    adr = ((H / L - 1).rolling(20).mean() * 100).to_numpy()
    tr = pd.concat([H - L, (H - C.shift()).abs(), (L - C.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(14).mean().to_numpy()
    ma = {"s10": C.rolling(10).mean().to_numpy(), "s20": C.rolling(20).mean().to_numpy(),
          "e20": C.ewm(span=20, adjust=False).mean().to_numpy()}
    s20, s50 = C.rolling(20).mean(), C.rolling(50).mean()
    red20 = (C.diff() < 0).rolling(20).mean().to_numpy()
    hi20 = H.rolling(20).max().to_numpy()
    q = QQQ.reindex(px.index).ffill()
    rs20 = ((C / C.shift(20)) - (q / q.shift(20))).to_numpy() * 100
    slope20 = ((s20 / s20.shift(10) - 1) * 100).to_numpy()
    slope50 = ((s50 / s50.shift(10) - 1) * 100).to_numpy()
    idx = px.index; pos = {dt: i for i, dt in enumerate(idx)}
    # RVOL baseline: cumulative volume per slot per day
    slot = b30.index.hour * 60 + b30.index.minute
    piv = pd.DataFrame({"d": bday, "s": slot, "v": b30.Volume.to_numpy()}).pivot_table(index="d", columns="s", values="v", aggfunc="sum")
    full_days = piv.index[piv.notna().sum(axis=1) >= 13]
    cum = piv.fillna(0).cumsum(axis=1)
    rows = []
    for S in Ss:
        i = pos.get(S)
        if i is None or i + 1 >= len(px) or i < 60:
            continue
        d0 = i + 1; D = idx[d0]
        x = b30[bday == D]
        if len(x) < 2 or x.index[0].time() != bo.OPEN:
            continue
        adr_d = adr[i] / 100 * c[i]
        try:
            _, rh = bo.range_high(px.iloc[: i + 1], adr_d)
        except Exception:  # noqa: BLE001
            continue
        orh = float(x.High.iloc[0]); trig = max(orh, rh)
        prior = full_days[full_days < D][-50:]
        base = cum.loc[prior].mean() if len(prior) >= 10 else None
        hit = None
        for j in range(1, len(x)):
            b, prev = x.iloc[j], x.iloc[:j]
            if prev.Close.iloc[-1] <= trig < b.High:
                fill = max(trig, float(b.Open))
            elif prev.Close.iloc[-1] > trig and b.Close > trig:
                fill = float(b.Close)
            else:
                continue
            sl = prev.index[-1].hour * 60 + prev.index[-1].minute
            rv = float(prev.Volume.sum()) / base.loc[sl] if base is not None and sl in base.index and base.loc[sl] > 0 else np.nan
            hit = (j, fill, min(float(prev.Low.min()), float(b.Low)), rv, x.index[j])
            break
        rec = {"ticker": t, "S": S, "D": D, "orh": orh, "rh": rh, "trigger": trig, "crossed": hit is not None,
               "adr_pct": adr[i], "atr": atr[i], "close_S": c[i], "slope20": slope20[i], "slope50": slope50[i],
               "red20": red20[i], "rs20": rs20[i], "dist_hi_adr": (c[i] / hi20[i] - 1) * 100 / adr[i],
               "gap_pct": (o[d0] / c[i] - 1) * 100}
        if hit is None:
            rows.append(rec); continue
        j, fill, stop, rv, ts = hit
        if fill <= stop:
            rows.append({**rec, "crossed": False}); continue
        after = x.iloc[j + 1:]
        sh0 = None
        if len(after) and (after.Low <= stop).any():
            k = int(np.argmax((after.Low <= stop).to_numpy()))
            sh0 = min(float(after.Open.iloc[k]), stop)
        R = fill - stop
        rec.update({"fill_ts": ts, "fill_slot": ts.hour * 60 + ts.minute, "entry": fill, "stop": stop, "R_usd": R,
                    "stop_pct": R / fill * 100, "lod_dist_atr": R / atr[i], "lod_dist_adr": R / adr_d, "rvol": rv,
                    "stopped_day0": sh0 is not None, "close_D_vs_trig": c[d0] / trig - 1})
        for v in VARIANTS:
            m = ma["e20"] if v == "e20" else ma["s10"] if v not in ("adrtr", "adrnobe") else (ma["s10"] if adr[i] >= 5.5 else ma["s20"])
            ex, is_open = exits(v, o, l, c, m, d0, fill, stop, d0 + 1, sh0)
            rec[f"{v}_r"] = sum(f * (p - fill) for _, f, p in ex) / R
            rec[f"{v}_open"] = is_open
            rec[f"{v}_exits"] = [(idx[k], f, p) for k, f, p in ex]
            rec[f"{v}_best_r"] = (h[d0 + 1: ex[-1][0] + 1].max() - fill) / R if ex[-1][0] > d0 else (float(after.High.max()) - fill) / R if len(after) else 0.0
        rows.append(rec)
    return rows


def init(qqq):
    global QQQ
    QQQ = qqq


if __name__ == "__main__":
    import yfinance as yf
    qqq = yf.download("QQQ", start="2014-01-01", auto_adjust=True, progress=False)["Close"].squeeze()
    qqq.index = pd.to_datetime(qqq.index).tz_localize(None)
    qqq.to_pickle(S_DIR + "/qqq_daily.pkl")
    A = pd.read_pickle(S_DIR + "/allrules.pkl"); N = pd.read_pickle(S_DIR + "/hisuni_new.pkl")
    cand = pd.concat([A[["ticker", "S"]], N[["ticker", "S"]]]).drop_duplicates()
    cand = cand[cand.S >= START_S]
    have = {p.stem for p in BARS.glob("*.parquet")}
    cand = cand[cand.ticker.isin(have)]
    jobs = [(t, sorted(g.S)) for t, g in cand.groupby("ticker")]
    print(len(cand), "candidate days,", len(jobs), "stocks", flush=True)
    with Pool(6, initializer=init, initargs=(qqq,)) as p:
        res = p.map(one, jobs, chunksize=4)
    X = pd.DataFrame([r for rr in res for r in rr])
    X.to_pickle(S_DIR + "/isim.pkl")
    print(len(X), "rows;", int(X.crossed.sum()), "crossed")
