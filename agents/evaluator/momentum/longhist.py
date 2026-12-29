"""Long-history test — a DAILY-BAR PROXY of the momentum system, year by year (2015 → today).

Why a proxy: TradingView's intraday bars reach only ~3 years back, so the real entry rules (30-min
ORH, RVOL, low of day at the fill) can't be replayed before 2024. Daily bars can replay the SETUP
rules exactly (screeners, scorecard, ``focus.py``) and approximate the entry and exits.

Universe: the cached price store (``data/store``, ~1,260 stocks — today's survivors, so results are
flattered). Per stock and day S:
  screened   1M (21 bars) > 30% & close ≥ 1.5× 52-week low, or 3M (63) > 70% & ≥ 2×, or 6M (126) > 100%
             & ≥ 2×; price ≥ $5, 20-day $ volume ≥ $500k, ADR20 ≥ 3%
  focus      ``focus.select`` + ``focus.flags`` ready (tight day, fresh, ≤ 1 ADR above the 10 EMA, quiet
             volume) — the live rules
Entry on D = S+1: trigger = the 3–7-day range high (``breakouts.range_high``; no ORH on daily bars);
fill = max(trigger, D's open) if D's high crosses it; stop = D's low, at least ¼ ADR below the fill;
skipped if fill − stop > 1 ADR. No RVOL or earnings checks (no data that far back).
Exits on daily bars from D+1 (journal.py's three styles, simplified):
  kulla10 / kulla20  day-3 close sells ½ and moves the stop to breakeven; the rest exits on a close below
                     the 10- / 20-day SMA; a gap below a stop fills at the open
  jeff               ⅓ each at stops entry − ⅓R / − ⅔R / the low; days 1–2: +2R sells ⅓; +4R before day 4
                     → all stops to breakeven; day-3 close sells ⅓ and moves stops to breakeven; day 4+:
                     the rest exits on a close below the 10-day SMA; a close ≥ 8× ATR% above the 50-day
                     sells ⅓ (once). Partial sales come off the tranches pro rata.
The entry day can't be judged on daily bars (did the low come before or after the fill?):
  optimistic   never stopped on the entry day (its low IS the stop)
  pessimistic  stopped on the entry day whenever D closes back below the trigger (full loss)
The real result sits between them — compare with the intraday backtests on 2024–26.

Portfolio: start $100k, the regime's risk % and max new trades per day (``system.REGIME_RISK``, no SPY
brake), ≤ 12 open, ≤ 20% of equity per position, cash only, compounding; same-day candidates in
focus-rank order (bounces, then tightness). Equity = cash + open positions at cost (realized P&L).

    .venv/bin/python -m agents.evaluator.momentum.longhist trades      # ~5 min, cached
    .venv/bin/python -m agents.evaluator.momentum.longhist trades --full   # every US stock listed today
    .venv/bin/python -m agents.evaluator.momentum.longhist years       # year-by-year table
"""
from __future__ import annotations

import sys
from multiprocessing import Pool
from pathlib import Path

import numpy as np
import pandas as pd

from . import scorecard as sc

OUT = sc.RUNS.parent / "system" / "longhist"
START = pd.Timestamp("2015-01-01")
STYLES = ("jeff", "kulla10", "kulla20")
START_EQUITY, MAX_OPEN, MAX_POS_PCT = 100_000.0, 12, 20.0


# ---------------------------------------------------------------- exits on daily bars
def _kulla(o, h, l, c, sma, d, fill, stop, pess_day0):
    if pess_day0:
        return [(d, 1.0, stop, "stop (entry day, closed back below the trigger)")]
    out, left, cur = [], 1.0, stop
    for k in range(d + 1, len(c)):
        if l[k] <= cur:
            out.append((k, left, min(o[k], cur), "stop" if cur < fill else "breakeven stop")); return out
        if k - d == 3 and left == 1.0:
            out.append((k, 0.5, c[k], "day-3 close: sell ½")); left, cur = 0.5, max(cur, fill)
        elif k - d > 3 and c[k] < sma[k]:
            out.append((k, left, c[k], "close below the MA")); return out
    if left > 0:
        out.append((len(c) - 1, left, c[-1], "open (marked at the last close)"))
    return out


def _jeff(o, h, l, c, sma10, ext8, d, fill, stop, pess_day0):
    R = fill - stop
    if pess_day0:
        return [(d, 1.0, stop, "stop (entry day, closed back below the trigger)")]
    tr = [[1 / 3, fill - R / 3], [1 / 3, fill - 2 * R / 3], [1 / 3, stop]]     # [fraction, stop]
    out, shaved, day3, ext_sold = [], False, False, False

    def sell(k, frac, px, why):
        tot = sum(f for f, _ in tr)
        if tot <= 1e-9:
            return
        frac = min(frac, tot)
        for t in tr:
            t[0] -= frac * t[0] / tot
        out.append((k, frac, px, why))

    for k in range(d + 1, len(c)):
        for t in sorted(tr, key=lambda t: -t[1]):                    # highest stop first
            if t[0] > 1e-9 and l[k] <= t[1]:
                out.append((k, t[0], min(o[k], t[1]), "stop" if t[1] < fill else "breakeven stop")); t[0] = 0.0
        if sum(f for f, _ in tr) <= 1e-9:
            return out
        n = k - d
        if n <= 2 and not shaved and h[k] >= fill + 2 * R:
            sell(k, 1 / 3, fill + 2 * R, "+2R shave"); shaved = True
        if n < 4 and h[k] >= fill + 4 * R:
            for t in tr:
                t[1] = max(t[1], fill)
        if n == 3 and not day3:
            sell(k, 1 / 3, c[k], "day-3 close: sell ⅓"); day3 = True
            for t in tr:
                t[1] = max(t[1], fill)
        if not ext_sold and c[k] >= ext8[k]:
            sell(k, 1 / 3, c[k], "≥ 8× ATR% above the 50-day: sell ⅓"); ext_sold = True
        if n >= 4 and c[k] < sma10[k]:
            sell(k, 1.0, c[k], "close below the 10-day"); return out
        if sum(f for f, _ in tr) <= 1e-9:
            return out
    left = sum(f for f, _ in tr)
    if left > 1e-9:
        out.append((len(c) - 1, left, c[-1], "open (marked at the last close)"))
    return out


# ---------------------------------------------------------------- candidate trades for one stock
FULL_BARS = sc.RUNS.parent / "system" / "modelbook" / "bars"     # one parquet per ticker (``split_full``)


def split_full() -> int:
    """Split the model book's full-market download (``modelbook/daily.parquet``, ~5,500 US stocks and
    ADRs listed today) into one file per ticker so the workers can read them cheaply."""
    d = pd.read_parquet(FULL_BARS.parent / "daily.parquet")
    d["date"] = pd.to_datetime(d.date).dt.tz_localize(None)
    FULL_BARS.mkdir(parents=True, exist_ok=True)
    n = 0
    for t, g in d.groupby("ticker"):
        g.drop(columns="ticker").set_index("date").sort_index().to_parquet(FULL_BARS / f"{t}.parquet")
        n += 1
    return n


def _load(t: str, source: str) -> pd.DataFrame:
    if source == "full":
        return pd.read_parquet(FULL_BARS / f"{t}.parquet")
    from ..data import store
    return store.load(t).sort_index()


def _one_src(args) -> list[dict]:
    return _one(*args)


def _one(t: str, source: str = "cache") -> list[dict]:
    from . import breakouts as bo, focus as fc

    try:
        px = _load(t, source)
    except Exception:  # noqa: BLE001
        return []
    px = px[["Open", "High", "Low", "Close", "Volume"]].dropna()
    px = px[px.index >= START - pd.DateOffset(years=2)]
    if len(px) < 300:
        return []
    O, H, L, C, V = (px[k] for k in ("Open", "High", "Low", "Close", "Volume"))
    adr = (H / L - 1).rolling(20).mean() * 100
    dv20 = (C * V).rolling(20).mean()
    low52 = L.rolling(252, min_periods=200).min()
    perf = {n: (C / C.shift(n) - 1) * 100 for n in (21, 63, 126)}
    scr = (((perf[21] > 30) & (C >= 1.5 * low52)) | ((perf[63] > 70) & (C >= 2 * low52))
           | ((perf[126] > 100) & (C >= 2 * low52)))
    chg = C.pct_change() * 100
    body = (C - O) / O * 100
    tight = (body.abs() <= 2) & (chg.abs() <= 3)
    streak = (chg > 0) & (chg.shift(1) > 0) & (chg.shift(2) > 0) & ((chg + chg.shift(1) + chg.shift(2)) >= adr)
    fresh = (chg.shift(1) < 4) & ~streak
    cand = scr & (C >= 5) & (dv20 >= 500_000) & (adr >= 3) & tight & fresh & (px.index >= START)
    o, h, l, c = (s.to_numpy(float) for s in (O, H, L, C))
    sma = {10: C.rolling(10).mean().to_numpy(), 20: C.rolling(20).mean().to_numpy()}
    tr_ = pd.concat([H - L, (H - C.shift()).abs(), (L - C.shift()).abs()], axis=1).max(axis=1)
    atr_pct = tr_.rolling(14).mean() / C * 100
    ext8 = (C.rolling(50).mean() * (1 + 8 * atr_pct / 100)).to_numpy()
    rows = []
    for i in np.flatnonzero(cand.to_numpy()):
        d = i + 1
        if d >= len(px):
            continue
        hist = px.iloc[: i + 1]
        adr_d = adr.iloc[i] / 100 * c[i]
        try:
            _, rh = bo.range_high(hist, adr_d)
            m = sc.split_and_measure(hist)
        except Exception:  # noqa: BLE001
            continue
        row = sc.score(pd.DataFrame([{**m, "c_liquid": True, "c_adr": True, "c_tight_day": True, "c_fresh": True}]))
        row = fc.flags(row)
        if not (bool(fc.select(row).iloc[0]) and bool(row.ready.iloc[0])):
            continue
        if not h[d] > rh:
            continue
        fill = max(rh, o[d])
        stop = min(l[d], fill - 0.25 * adr_d)
        if fill - stop > adr_d or fill <= stop:
            continue
        R = fill - stop
        rec = {"ticker": t, "S": px.index[i], "D": px.index[d], "entry": fill, "stop": stop, "trigger": rh,
               "risk_adr": R / adr_d, "adr_pct": adr.iloc[i], "tightness": float(row.tightness_score.iloc[0]),
               "bounces": m["support_bounces"], "bounce_days": m["bounce_days"], "move": float(row.move_score.iloc[0]),
               "base": float(row.base_score.iloc[0]), "td_vol_vs_base": m["td_vol_vs_base"],
               "day0_closed_below_trigger": bool(c[d] < rh)}
        for pess in (False, True):
            tag = "pess" if pess else "opt"
            pd0 = pess and c[d] < rh
            for s in STYLES:
                ex = (_jeff(o, h, l, c, sma[10], ext8, d, fill, stop, pd0) if s == "jeff"
                      else _kulla(o, h, l, c, sma[10 if s == "kulla10" else 20], d, fill, stop, pd0))
                rec[f"{s}_{tag}_r"] = sum(f * (p - fill) for _, f, p, _ in ex) / R
                rec[f"{s}_{tag}_exits"] = [(str(px.index[k].date()), round(f, 4), round(float(p), 4), w) for k, f, p, w in ex]
                rec[f"{s}_{tag}_last"] = str(px.index[ex[-1][0]].date())
        rows.append(rec)
    return rows


def trades(refresh: bool = False, source: str = "cache") -> pd.DataFrame:
    """Every focus-list breakout since ``START`` (cached in ``longhist/trades.pkl``).
    ``source``: "cache" = the evaluator's price cache (``data/cache``, ~1,260 stocks — the original runs);
    "full" = every US stock and ADR listed today (the model book download, ~5,500; ``trades_full.pkl``)."""
    from ..data import store
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / ("trades.pkl" if source == "cache" else f"trades_{source}.pkl")
    if path.exists() and not refresh:
        return pd.read_pickle(path)
    if source == "full":
        if not FULL_BARS.exists():
            split_full()
        tick = sorted(p.stem for p in FULL_BARS.glob("*.parquet"))
    else:
        tick = store.cached_tickers()
    with Pool(6) as p:
        res = p.map(_one_src, [(t, source) for t in tick], chunksize=4)
    df = pd.DataFrame([r for rr in res for r in rr]).sort_values(["D", "bounces", "tightness"], ascending=[True, False, False])
    df.to_pickle(path)
    return df


def regime() -> pd.Series:
    path = OUT / "regime.pkl"
    if path.exists() and (pd.Timestamp.now() - pd.Timestamp(path.stat().st_mtime, unit="s")).days < 1:
        return pd.read_pickle(path)
    from ..market import context as mkt
    r = mkt.regime_series(mkt.fetch_series(), mkt.fetch_stockbee()).regime
    r.to_pickle(path)
    return r


# ---------------------------------------------------------------- portfolio
def portfolio(df: pd.DataFrame, style: str = "kulla10", pess: bool = False, reg: pd.Series | None = None) -> dict:
    from .system import REGIME_RISK
    tag = "pess" if pess else "opt"
    reg = regime() if reg is None else reg
    df = df.copy()
    df["regime"] = reg.reindex(df.S, method="ffill").to_numpy()
    eq, cash = START_EQUITY, START_EQUITY
    open_pos, events, taken, curve = {}, {}, [], {}
    days = sorted(set(df.D) | {pd.Timestamp(e[0]) for x in df[f"{style}_{tag}_exits"] for e in x})
    by_day = {D: g for D, g in df.groupby("D")}
    for D in days:
        for tid, frac, px in events.pop(D, []):                      # exits due today (fills before new entries)
            p = open_pos.get(tid)
            if not p:
                continue
            sh = p["shares"] * frac
            cash += sh * px
            eq += sh * (px - p["entry"])
            p["left"] -= frac
            if p["left"] <= 0.005:          # fully exited (allows the 4-decimal rounding of thirds)
                open_pos.pop(tid)
        g = by_day.get(D)
        if g is not None:
            risk, max_new = REGIME_RISK.get(g.regime.iloc[0], (0.0, 0))
            n = 0
            for r in g.itertuples():
                why = ""
                if risk <= 0:
                    why = "regime: no new risk"
                elif n >= max_new:
                    why = "max new trades"
                elif len(open_pos) >= MAX_OPEN:
                    why = "max open"
                elif any(p["ticker"] == r.ticker for p in open_pos.values()):
                    why = "already held"
                sh = 0.0
                if not why:
                    sh = min(eq * risk / 100 / (r.entry - r.stop), eq * MAX_POS_PCT / 100 / r.entry, cash / r.entry)
                    if sh * r.entry < 100:
                        why = "no cash"
                taken.append({"D": D, "ticker": r.ticker, "taken": not why, "why": why, "regime": r.regime,
                              "risk_pct": risk, "r": getattr(r, f"{style}_{tag}_r")})
                if why:
                    continue
                n += 1
                tid = f"{D.date()}-{r.ticker}"
                cash -= sh * r.entry
                open_pos[tid] = {"ticker": r.ticker, "entry": r.entry, "shares": sh, "left": 1.0}
                for day, frac, px, _ in getattr(r, f"{style}_{tag}_exits"):
                    events.setdefault(pd.Timestamp(day), []).append((tid, frac, px))
                    if pd.Timestamp(day) == D:                     # entry-day stop (pessimistic)
                        pass
                for tid2, frac, px in events.pop(D, []):           # same-day exits
                    p = open_pos.get(tid2)
                    if p:
                        sh2 = p["shares"] * frac
                        cash += sh2 * px
                        eq += sh2 * (px - p["entry"])
                        p["left"] -= frac
                        if p["left"] <= 0.005:          # fully exited (allows the 4-decimal rounding of thirds)
                            open_pos.pop(tid2)
        curve[D] = eq
    return {"equity": pd.Series(curve).sort_index(), "trades": pd.DataFrame(taken)}


def years(style: str = "kulla10", pess: bool = False, df: pd.DataFrame | None = None, reg=None) -> pd.DataFrame:
    df = trades() if df is None else df
    p = portfolio(df, style, pess, reg)
    eq, t = p["equity"], p["trades"]
    tk = t[t.taken].copy()
    tk["year"] = pd.to_datetime(tk.D).dt.year
    rows = []
    prev = START_EQUITY
    for y in range(eq.index.min().year, eq.index.max().year + 1):
        e = eq[eq.index.year == y]
        if not len(e):
            continue
        g = tk[tk.year == y]
        w, lo = g.r[g.r > 0], g.r[g.r <= 0]
        dd = (e / np.maximum.accumulate(np.r_[prev, e.to_numpy()])[1:] - 1).min() * 100
        rows.append({"year": y, "return_pct": (e.iloc[-1] / prev - 1) * 100, "max_dd_pct": dd, "trades": len(g),
                     "win_pct": 100 * len(w) / len(g) if len(g) else np.nan, "avg_win_r": w.mean(), "avg_loss_r": lo.mean(),
                     "expectancy_r": g.r.mean(), "best_r": g.r.max(), "end_equity": e.iloc[-1]})
        prev = e.iloc[-1]
    return pd.DataFrame(rows)


def main(argv: list[str]) -> None:
    source = "full" if "--full" in argv else "cache"
    if argv and argv[0] == "trades":
        df = trades(refresh="--refresh" in argv, source=source)
        print(f"{len(df)} focus-list trades {df.D.min().date()} → {df.D.max().date()} ({source} universe)")
    elif argv and argv[0] == "years":
        for s in STYLES:
            for pess in (False, True):
                y = years(s, pess)
                print(f"\n## {s} — {'pessimistic' if pess else 'optimistic'} entry day")
                print(y.round(2).to_string(index=False))
    else:
        sys.exit("usage: python -m agents.evaluator.momentum.longhist trades [--refresh] [--full] | years")


if __name__ == "__main__":
    main(sys.argv[1:])
