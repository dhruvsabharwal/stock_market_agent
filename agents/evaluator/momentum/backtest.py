"""Daily system, phase 4 — historical replay of the whole system. A BACKTEST: it replays past
sessions on purpose. It never touches the live journal.

For every session D in the window (default: as far back as TradingView's 30-minute bars reach,
~1.5 years):

  1. Move        the user's three screeners rebuilt from daily bars as of S (= the session
                 before D): 1/3/6-month performance (calendar months, by closes), multiple of the
                 52-week low, 60-day average volume, 1-month volatility (average daily high/low
                 range — matches TradingView's "Volatility, 1M" to ~0.1), volume, and market cap =
                 TODAY's share count × that day's price.
  2. Tightness   the scorecard as of S for every screened stock; focus list = all setup gates.
  3. Market      the regime as of S → risk % and max new trades (``system.REGIME_RISK``), plus
                 Jeff Sun's SPY brake.
  4. Entry       TradingView 30-minute bars on D: trigger = higher of the first 30-min bar's high
                 (the ORH — exact) and the 3–7-day range high; first bar from 10:00 that crosses
                 it (fill at the trigger, or the bar's open if it gapped through) or closes above
                 it — valid when the entry is ≤ 0.6 ATR above the low of day and RVOL (30-min
                 volume so far vs the same time over the last 50 sessions, known BEFORE the bar)
                 ≥ 1.2. Earnings within 5 sessions blocks (Yahoo's past earnings dates).
  5. Budget      valid entries in time order, within the day's max new trades, not already
                 held, cash available (no margin), 20% position cap.
  6. Exits       ``journal.simulate`` — jeff / kulla10 / kulla20 — on the same bars.

Every valid entry is also kept WITHOUT the budget ("all signals"), so the effect of the regime
budget is visible. Results by style: n, win rate, average win / loss R, expectancy, total R, by
regime and by month; and a portfolio equity curve per style (start $100k, sized by the regime's
risk %, compounding).

Known biases — read the results with them in mind:
  * survivorship: the universe is today's listed stocks (mcap > $100M, 60-day avg volume > 100K);
    stocks that collapsed and delisted are missing, which flatters buying strategies.
  * market cap uses today's share count; performance uses calendar-month closes (TradingView's
    own Perf.1M can differ by several points).
  * 30-minute resolution: within the fill bar, if it also made a new low we take that low as the
    stop (wider = smaller size); exits on the entry day are checked bar by bar after the fill bar.
  * RVOL uses TradingView's single-venue intraday volume (a steady ~6–8% share), compared only
    with itself.

    .venv/bin/python -m agents.evaluator.momentum.backtest download     # one-time data (~5–10 min)
    .venv/bin/python -m agents.evaluator.momentum.backtest run           # replay + report
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

from . import breakouts as bo
from . import focus as fc
from . import journal
from . import live
from . import scorecard as sc
from . import system as sy

BT_DIR = sy.SYSTEM_DIR / "backtest"
DATA = BT_DIR / "data"
BAR_MIN = 30                                           # intraday bar size used for entries (30 or 60)
FULL_SESSION_BARS = {30: 13, 60: 7}                   # bars in a full regular session


def use(data_dir: str | Path | None = None, bar_minutes: int = 30) -> None:
    """Point the module at a data folder (default ``backtest/data``; e.g. ``data_holdout`` — its own
    daily bars, intraday cache and earnings) and an intraday bar size: 30-minute bars reach ~1.5
    years back, 60-minute ~3 years. With 60-minute bars the opening range is the first HOUR (its
    high = the ORH) and the first entry bar starts at 10:30."""
    global DATA, BAR_MIN
    DATA = BT_DIR / data_dir if data_dir and not Path(data_dir).is_absolute() else Path(data_dir) if data_dir else BT_DIR / "data"
    BAR_MIN = int(bar_minutes)
    assert BAR_MIN in FULL_SESSION_BARS, "bar_minutes must be 30 or 60"
UNIVERSE_MCAP, UNIVERSE_AVGVOL = 100e6, 100_000      # wider than the screener, to catch past members
START_EQUITY = 100_000.0
MAX_OPEN = 12                                          # Jeff Sun: 5–15 open (≤ ~12 typical)


# ---------------------------------------------------------------- data (one-time download)
def build_universe() -> pd.DataFrame:
    from ..market import context as mkt

    cols = ["name", "exchange", "close", "market_cap_basic", "industry", "sector"]
    _, d = mkt._scan([{"left": "type", "operation": "equal", "right": "stock"},
                      {"left": "exchange", "operation": "in_range", "right": ["NASDAQ", "NYSE"]},
                      {"left": "market_cap_basic", "operation": "greater", "right": UNIVERSE_MCAP},
                      {"left": "average_volume_60d_calc", "operation": "greater", "right": UNIVERSE_AVGVOL}],
                     cols, 6000)
    d = d.drop_duplicates("name")
    d["ticker"] = d.name.str.replace(".", "-", regex=False)
    d["shares"] = d.market_cap_basic / d.close
    return d


def download(years: int = 3) -> None:
    """Universe (TradingView screener) + daily bars (yfinance, batched) → ``backtest/data``."""
    DATA.mkdir(parents=True, exist_ok=True)
    u = build_universe()
    u.to_csv(DATA / "universe.csv", index=False)
    print(f"universe: {len(u)} stocks — downloading {years} years of daily bars")
    t0 = time.time()
    d = live.fetch_recent(u.ticker.tolist() + ["SPY"], end=pd.Timestamp.now().normalize(), years=years)
    long = pd.concat([df[["Open", "High", "Low", "Close", "Volume"]].assign(ticker=t) for t, df in d.items()])
    long.index.name = "date"
    long.reset_index().to_parquet(DATA / "daily.parquet", index=False)
    print(f"daily bars: {len(d)} stocks in {time.time() - t0:.0f}s → {DATA / 'daily.parquet'}")


def load_daily() -> dict[str, pd.DataFrame]:
    long = pd.read_parquet(DATA / "daily.parquet")
    long["date"] = pd.to_datetime(long.date)
    return {t: g.drop(columns="ticker").set_index("date").sort_index() for t, g in long.groupby("ticker")}


def fetch_bars(symbols: dict[str, str]) -> dict[str, pd.DataFrame]:
    """TradingView ``BAR_MIN``-minute bars (5,000 ≈ 1.5 years at 30, ~3 years at 60), cached in
    ``<DATA>/intraday<BAR_MIN>.parquet``."""
    import asyncio
    from tvkit.api.chart.ohlcv import OHLCV

    path = DATA / f"intraday{BAR_MIN}.parquet"
    have = {}
    if path.exists():
        long = pd.read_parquet(path)
        long["ts"] = pd.to_datetime(long.ts, utc=True).dt.tz_convert(bo.NY)
        have = {t: g.drop(columns="ticker").set_index("ts").sort_index() for t, g in long.groupby("ticker")}
    need = {t: s for t, s in symbols.items() if t not in have}

    async def one(t, sym, sem):
        async with sem:
            try:
                async with OHLCV() as c:
                    return t, bo._tv_bars(await c.get_historical_ohlcv(sym, str(BAR_MIN), bars_count=5000))
            except Exception:  # noqa: BLE001
                return t, None

    async def go():
        sem = asyncio.Semaphore(5)
        return await asyncio.gather(*[one(t, s, sem) for t, s in need.items()])

    if need:
        print(f"{BAR_MIN}-min bars: fetching {len(need)} stocks from TradingView", flush=True)
        for t, df in asyncio.run(go()):
            if df is not None and len(df):
                have[t] = df
        long = pd.concat([df.assign(ticker=t) for t, df in have.items()])
        long.index.name = "ts"
        long.reset_index().to_parquet(path, index=False)
    return {t: have[t] for t in symbols if t in have}


fetch_30m = fetch_bars          # old name


def earnings_dates(tickers: list[str]) -> dict[str, list[str]]:
    """Past and upcoming earnings dates per stock (Yahoo), cached in ``data/earnings.json``."""
    from concurrent.futures import ThreadPoolExecutor
    import yfinance as yf

    path = DATA / "earnings.json"
    have = json.loads(path.read_text()) if path.exists() else {}
    need = [t for t in tickers if t not in have]

    def one(t):
        try:
            e = yf.Ticker(t).get_earnings_dates(limit=12)
            return t, sorted({str(pd.Timestamp(x).date()) for x in e.index}) if e is not None else []
        except Exception:  # noqa: BLE001
            return t, []
    if need:
        print(f"earnings dates: {len(need)} stocks from Yahoo")
        with ThreadPoolExecutor(8) as ex:
            have.update(dict(ex.map(one, need)))
        path.write_text(json.dumps(have))
    return have


# ---------------------------------------------------------------- 1. the screeners, historically
def screener_history(daily: dict, u: pd.DataFrame) -> pd.DataFrame:
    """One row per (date, ticker) that passed at least one of the three screeners."""
    shares = dict(zip(u.ticker, u.shares))
    out = []
    for t, x in daily.items():
        if t == "SPY" or t not in shares or len(x) < 260:
            continue
        c = x.Close
        perf = {k: _perf(c, n) for k, n in (("1M", 1), ("3M", 3), ("6M", 6))}
        low52 = x.Low.rolling(252, min_periods=200).min()
        base = ((shares[t] * c > 300e6) & (x.Volume.rolling(60).mean() > 300_000)
                & (((x.High / x.Low - 1) * 100).rolling(21).mean() > 3) & (x.Volume > 100_000))
        lists = {k: base & (perf[k] > sy.SCREENS[k][1]) & (c >= sy.SCREENS[k][2] * low52) for k in ("1M", "3M", "6M")}
        hit = lists["1M"] | lists["3M"] | lists["6M"]
        if hit.any():
            idx = hit[hit].index
            out.append(pd.DataFrame({"date": idx, "ticker": t,
                                     "lists": ["+".join(k for k in ("1M", "3M", "6M") if lists[k].loc[d]) for d in idx]}))
    return pd.concat(out, ignore_index=True) if out else pd.DataFrame(columns=["date", "ticker", "lists"])


def _perf(c: pd.Series, months: int) -> pd.Series:
    """Return vs the last close on or before the same day ``months`` calendar months earlier."""
    pos = c.index.searchsorted(c.index - pd.DateOffset(months=months), side="right") - 1
    ref = pd.Series(np.where(pos >= 0, c.to_numpy()[np.clip(pos, 0, None)], np.nan), index=c.index)
    return (c / ref - 1) * 100


# ---------------------------------------------------------------- 2. focus list as of S
def focus_list(S: pd.Timestamp, tickers: list[str], daily: dict) -> pd.DataFrame:
    """The OLD focus list (all model-case gates), ranked by final score."""
    df = score_rows(S, tickers, daily)
    if not len(df):
        return df
    df["focus"] = df.all_gates.map(lambda v: bool(v) if pd.notna(v) else False)
    return df[df.focus].sort_values("final_score", ascending=False)


def score_rows(S: pd.Timestamp, tickers: list[str], daily: dict) -> pd.DataFrame:
    """Scorecard + gates + entry measures as of S for every ticker (nothing filtered)."""
    rows = []
    sc.market_measures = lambda *_a, **_k: {}     # context columns aren't part of the final score; skip (speed)
    for t in tickers:
        if t not in daily:
            continue
        px = daily[t].loc[:S]
        if len(px) < 126:
            continue
        r = live.score_one(t, px)
        if "error" in r:
            continue
        m = bo.daily_measures(px)
        adr_d = m["adr_pct_20"] / 100 * m["prev_close"]
        rd, rh = bo.range_high(px, adr_d)
        r.update({"range_days": rd, "range_high": rh, "atr": m["atr"], "atr_pct": m["atr_pct"],
                  "adr_pct": m["adr_pct_20"], "close": m["prev_close"],
                  "ext_50ma_atr": (m["prev_close"] / m["sma50"] - 1) * 100 / m["atr_pct"]})
        rows.append(r)
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    for c in live.LIVE_COLS:
        if c not in df and c not in sc.SCORE_COLS:
            df[c] = np.nan
    return sc.score(df)


# ---------------------------------------------------------------- 4. entries on 30-min bars
def _curve30(bars: pd.DataFrame, day: pd.Timestamp, n: int = bo.RVOL_SESSIONS) -> pd.Series | None:
    """Average cumulative volume at each bar END over the last ``n`` full sessions (``BAR_MIN`` bars)."""
    x = bars[bars.index.normalize().tz_localize(None) < day]
    x = x[(x.index.time >= bo.OPEN) & (x.index.time < bo.CLOSE)]
    if not len(x):
        return None
    d = x.index.normalize()
    cnt = x.groupby(d).size()
    full = cnt[cnt >= FULL_SESSION_BARS[BAR_MIN]].index[-n:]
    if len(full) < bo.MIN_RVOL_SESSIONS:
        return None
    x = x[x.index.normalize().isin(full)]
    slot = x.index.hour * 60 + x.index.minute
    piv = pd.DataFrame({"d": x.index.normalize(), "s": slot, "v": x.Volume.values}) \
        .pivot_table(index="s", columns="d", values="v", aggfunc="sum").fillna(0).cumsum()
    return piv.mean(axis=1)


def stop_limit_usd(r, max_stop: tuple[str, float] | None) -> float:
    """The widest allowed entry-to-low-of-day distance in $: ("atr", k) = k × ATR, ("adr", k) =
    k × ADR% × close, None = no limit."""
    if max_stop is None:
        return np.inf
    unit, k = max_stop
    return k * (float(r.atr) if unit == "atr" else float(r.adr_pct) / 100 * float(r.close))


def entry_30m(t: str, bars: pd.DataFrame, day: pd.Timestamp, r: pd.Series, rvol_min: float = bo.RVOL_MIN,
              max_stop: tuple[str, float] | None = ("atr", bo.LOD_MAX_ATR)) -> dict | None:
    x = bars[bars.index.normalize().tz_localize(None) == day]
    x = x[(x.index.time >= bo.OPEN) & (x.index.time < bo.CLOSE)]
    if len(x) < 2 or x.index[0].time() != bo.OPEN:
        return None
    curve = _curve30(bars, day)
    orh = float(x.High.iloc[0])
    trigger = max(orh, float(r.range_high))
    atr = float(r.atr)
    adr_d = float(r.adr_pct) / 100 * float(r.close)
    limit = stop_limit_usd(r, max_stop)
    first_fail = None
    for i in range(1, len(x)):
        b, prev = x.iloc[i], x.iloc[:i]
        lod_prior = float(prev.Low.min())
        slot_prev = prev.index[-1].hour * 60 + prev.index[-1].minute
        cum_prev = float(prev.Volume.sum())
        rvol_prev = cum_prev / curve.loc[slot_prev] if curve is not None and slot_prev in curve.index and curve.loc[slot_prev] > 0 else np.nan
        crossed = prev.Close.iloc[-1] <= trigger < b.High
        if crossed:
            fill, rv, ts = max(trigger, float(b.Open)), rvol_prev, x.index[i]
        elif prev.Close.iloc[-1] > trigger and b.Close > trigger:
            slot = x.index[i].hour * 60 + x.index[i].minute
            cum = cum_prev + float(b.Volume)
            rv = cum / curve.loc[slot] if curve is not None and slot in curve.index and curve.loc[slot] > 0 else np.nan
            fill, ts = float(b.Close), x.index[i] + pd.Timedelta(minutes=BAR_MIN - 1)
        else:
            continue
        stop = min(lod_prior, float(b.Low))          # ambiguous bar → the wider (cautious) stop
        dist = (fill - stop) / atr
        rec = {"ticker": t, "fill_ts": ts, "entry": fill, "stop": stop, "lod_dist_atr": dist,
               "lod_dist_adr": (fill - stop) / adr_d, "rvol": rv,
               "trigger": trigger, "orh": orh, "range_high": float(r.range_high)}
        too_far = (fill - stop) > limit
        if not too_far and pd.notna(rv) and rv >= rvol_min and fill > stop:
            return {**rec, "valid": True, "reason": ""}
        if first_fail is None:
            first_fail = {**rec, "valid": False, "reason": "too far from LoD" if too_far else "low RVOL"}
    return first_fail


# ---------------------------------------------------------------- run
def run(start: str | None = None, end: str | None = None, *, styles=journal.STYLES, label: str | None = None,
        variant: str | None = None, max_stop: tuple[str, float] | None = ("atr", bo.LOD_MAX_ATR),
        rvol_min: float = bo.RVOL_MIN) -> dict:
    """Replay. The focus lists (the slow part) are cached in the run folder (``focus.parquet``,
    ``days.csv``); a ``variant`` reuses them and writes its results to ``<run>/<variant>/``."""
    from ..market import context as mkt

    u = pd.read_csv(DATA / "universe.csv")
    daily = load_daily()
    print(f"loaded {len(daily)} stocks of daily bars")
    scr = screener_history(daily, u)
    spy = daily["SPY"]
    sessions = spy.index
    R = mkt.regime_series(mkt.fetch_series(), mkt.fetch_stockbee())
    ex = dict(zip(u.ticker, u.exchange))

    # the window: where 30-min bars exist (probe SPY)
    spy30 = fetch_30m({"SPY": "AMEX:SPY"})["SPY"]
    first30 = spy30.index.normalize().tz_localize(None).min() + pd.Timedelta(days=80)   # room for the RVOL baseline
    days = [d for d in sessions if d >= max(first30, pd.Timestamp(start) if start else first30)
            and (end is None or d <= pd.Timestamp(end)) and d < live.last_finished_day() + pd.Timedelta(days=1)]
    print(f"replaying {len(days)} sessions: {days[0].date()} → {days[-1].date()}")

    # 1–3: focus lists per session (as of the session before) — cached per run
    base = BT_DIR / (label or pd.Timestamp.now().strftime("run_%Y%m%d_%H%M"))
    base.mkdir(parents=True, exist_ok=True)
    focus, budgets = {}, {}
    t0 = time.time()
    if (base / "focus.parquet").exists() and (base / "days.csv").exists():
        fz = pd.read_parquet(base / "focus.parquet")
        fz["session"] = pd.to_datetime(fz.session)
        dd = pd.read_csv(base / "days.csv")
        budgets = {pd.Timestamp(r.session): {"regime": r.regime, "risk_pct": r.risk_pct, "max_new": r.max_new,
                                             "screened": r.screened, "focus": r.focus} for r in dd.itertuples()}
        days = [d for d in days if d in budgets]
        focus = {D: fz[fz.session == D] for D in days}
        print(f"focus lists loaded from {base.name} ({len(fz)} focus stock-days)")
    for D in ([] if budgets else days):
        S = sessions[sessions.get_loc(D) - 1]
        names = scr[scr.date == S].ticker.tolist()
        focus[D] = focus_list(S, names, daily) if names else pd.DataFrame()
        reg = R.regime.asof(S) if len(R) else None
        risk, max_new = sy.REGIME_RISK.get(reg, (0.0, 0))
        m = bo.daily_measures(spy.loc[:S])
        if (m["prev_close"] / m["sma50"] - 1) * 100 / m["atr_pct"] > bo.EXT_MAX_ATR:
            risk, max_new = 0.0, 0
        budgets[D] = {"regime": reg, "risk_pct": risk, "max_new": max_new, "screened": len(names),
                      "focus": len(focus[D])}
    if not (base / "focus.parquet").exists():
        keep = ["ticker", "final_score", "tightness_score", "range_days", "range_high", "atr", "atr_pct", "adr_pct",
                "close", "ext_50ma_atr"]
        fz = pd.concat([f[[c for c in keep if c in f]].assign(session=D) for D, f in focus.items() if len(f)],
                       ignore_index=True)
        fz.to_parquet(base / "focus.parquet", index=False)
        pd.DataFrame([{"session": d.date(), **b} for d, b in budgets.items()]).to_csv(base / "days.csv", index=False)
        print(f"focus lists built in {time.time() - t0:.0f}s; {len(fz)} focus stock-days (cached)")

    tick = sorted({t for f in focus.values() for t in (f.ticker if len(f) else [])})
    bars = fetch_30m({t: f"{ex.get(t, 'NASDAQ')}:{t.replace('-', '.')}" for t in tick})
    er = earnings_dates(tick)

    # 4: entries (every valid one, before any budget)
    sigs = []
    for D in days:
        f = focus[D]
        for _, r in f.iterrows():
            if r.ticker not in bars:
                continue
            e = entry_30m(r.ticker, bars[r.ticker], D, r, rvol_min=rvol_min, max_stop=max_stop)
            if not e:
                continue
            nxt = sessions[sessions.get_loc(D):sessions.get_loc(D) + bo.EARNINGS_SESSIONS + 1]
            e.update({"session": D, "regime": budgets[D]["regime"], "final_score": r.final_score,
                      "tightness_score": r.tightness_score, "ext_50ma_atr": r.ext_50ma_atr,
                      "earnings_5d": any(str(d.date()) in er.get(r.ticker, []) for d in nxt)})
            sigs.append(e)
    sig = pd.DataFrame(sigs)
    if not len(sig):
        print("no entries found")
        return {}
    print(f"{int(sig.valid.sum())} valid entries, {int((~sig.valid).sum())} crosses that weren't valid")

    # 6: exits for every valid entry (the "all signals" view)
    valid = sig[sig.valid].copy()
    for s in styles:
        res = [journal.simulate(r.ticker, r.entry, r.stop, r.session, r.fill_ts, s, daily, {}, {r.ticker: bars[r.ticker]})
               for r in valid.itertuples()]
        valid[f"{s}_r"] = [x.get("total_r") for x in res]
        valid[f"{s}_status"] = [x.get("status") for x in res]
        valid[f"{s}_days"] = [x.get("days") for x in res]
        valid[f"{s}_exits"] = [x.get("exits") for x in res]
        valid["last_close"] = [x.get("last_close") for x in res]

    # 5: the budgeted portfolio, per style
    port = {s: portfolio(valid, budgets, s) for s in styles}
    out = summarize(valid, sig, port, budgets, styles)
    out["settings"] = {"max_stop": max_stop, "rvol_min": rvol_min}
    folder = base / variant if variant else base
    folder.mkdir(parents=True, exist_ok=True)
    valid.drop(columns=[c for c in valid if c.endswith("_exits")]).round(4).to_csv(folder / "all_valid_entries.csv", index=False)
    sig[~sig.valid].round(4).to_csv(folder / "invalid_crosses.csv", index=False)
    for s, p in port.items():
        p["trades"].round(4).to_csv(folder / f"portfolio_trades_{s}.csv", index=False)
        p["equity"].to_csv(folder / f"equity_{s}.csv")
    (folder / "summary.json").write_text(json.dumps(out, indent=1, default=str))
    (folder / "summary.md").write_text(_md(out))
    out["folder"] = str(folder)
    return out


# ---------------------------------------------------------------- focus-list test (weekly list vs old)
SCORED_KEEP = ["ticker", "final_score", "move_score", "base_score", "tightness_score", "support_score",
               "support_bounces", "bounce_days", "ext_10ema_adr", "base_low", "td_vol_vs_base", "base_days", "c_liquid", "c_adr", "c_tight_day",
               "c_fresh", "all_gates", "range_days", "range_high", "atr", "atr_pct", "adr_pct", "close", "ext_50ma_atr"]
FOCUS_VARIANTS = ("old_gates", "daily_new", "daily_new_ready_no_vol", "daily_new_ready", "weekly", "weekly_ready")


def focus_lists(scored: pd.DataFrame, days: list) -> dict[str, dict]:
    """{variant: {session: rows}} from the scored table.

    old_gates        the old focus list: every model-case gate, re-chosen daily
    daily_new        the new rules (``focus.select``), re-chosen daily
    weekly           the new rules on the week's first session (= last week's close), kept all week;
                     a name leaves when its base breaks (``focus.broken``); nothing added mid-week
    *_ready          the same, entering only on days whose ready flags all pass (``focus.flags``)
    daily_new_ready_no_vol   ready without the quiet-volume flag (for comparison)
    """
    scored = fc.flags(scored)
    out = {v: {} for v in FOCUS_VARIANTS}
    by_day = {D: g for D, g in scored.groupby("session")}
    week, members, gone = None, {}, set()
    for D in days:
        g = by_day.get(D, scored.iloc[:0])
        scr = g[g.screened]
        out["old_gates"][D] = scr[scr.all_gates.map(lambda v: bool(v) if pd.notna(v) else False)] \
            .sort_values("final_score", ascending=False)
        new = scr[fc.select(scr)]
        out["daily_new"][D] = fc.rank(new)
        out["daily_new_ready"][D] = fc.rank(new[new.ready])
        out["daily_new_ready_no_vol"][D] = fc.rank(new[new.ready_no_vol])
        wk = D.to_period("W-FRI")
        if wk != week:                                   # the weekend build
            week, gone = wk, set()
            members = dict(zip(new.ticker, new.base_low))
        rows = g[g.ticker.isin(members)].drop_duplicates("ticker")
        for r in rows.itertuples():
            if r.ticker not in gone and fc.broken(r.close, members[r.ticker], r.ext_50ma_atr < 0):
                gone.add(r.ticker)
        rows = rows[~rows.ticker.isin(gone)]
        out["weekly"][D] = fc.rank(rows)
        out["weekly_ready"][D] = fc.rank(rows[rows.ready])
    return out


def focus_test(label: str = "focus_test", *, max_stop: tuple[str, float] | None = ("adr", 1.0),
               rvol_min: float = bo.RVOL_MIN, start: str | None = None, end: str | None = None,
               styles=journal.STYLES, spy_brake: bool = True, data_dir: str | None = None,
               bar_minutes: int = 30) -> dict:
    """Old focus list vs the new weekly list, on the same sessions, entries and exits.

    Scores EVERY screened stock each session (plus the week's listed names, so they're followed
    after leaving the screener) → ``<label>/scored.parquet`` (cached). Entries and exits are found
    once per (session, ticker) and shared by all variants; each variant gets its own folder.
    ``spy_brake=False`` budgets by the regime alone (no Jeff Sun SPY-extension brake) → ``<stop>_nobrake``.
    ``data_dir`` / ``bar_minutes`` → ``use()`` (the holdout: ``data_holdout``, 60)."""
    import pickle
    from ..market import context as mkt

    use(data_dir, bar_minutes)

    base = BT_DIR / label
    base.mkdir(parents=True, exist_ok=True)
    u = pd.read_csv(DATA / "universe.csv")
    daily = load_daily()
    sessions = daily["SPY"].index
    ex = dict(zip(u.ticker, u.exchange))
    path = base / "scored.parquet"
    if path.exists() and (base / "days.csv").exists():
        scored = pd.read_parquet(path)
        scored["session"] = pd.to_datetime(scored.session)
        dd = pd.read_csv(base / "days.csv")
        budgets = {pd.Timestamp(r.session): {"regime": r.regime, "risk_pct": r.risk_pct, "max_new": r.max_new,
                                             "screened": r.screened, "focus": 0} for r in dd.itertuples()}
        days = sorted(budgets)
        print(f"scored rows loaded ({len(scored)})")
    else:
        scr = screener_history(daily, u)
        spy = daily["SPY"]
        R = mkt.regime_series(mkt.fetch_series(), mkt.fetch_stockbee())
        spy30 = fetch_30m({"SPY": "AMEX:SPY"})["SPY"]
        first30 = spy30.index.normalize().tz_localize(None).min() + pd.Timedelta(days=80)
        days = [d for d in sessions if d >= max(first30, pd.Timestamp(start) if start else first30)
                and (end is None or d <= pd.Timestamp(end)) and d <= live.last_finished_day()]
        print(f"scoring {len(days)} sessions: {days[0].date()} → {days[-1].date()}")
        t0, parts, budgets = time.time(), [], {}
        week, members = None, set()
        for n, D in enumerate(days):
            S = sessions[sessions.get_loc(D) - 1]
            names = scr[scr.date == S].ticker.tolist()
            wk = D.to_period("W-FRI")
            extra = [t for t in members if t not in names] if wk == week else []
            df = score_rows(S, names + extra, daily)
            if len(df):
                df["screened"] = df.ticker.isin(names)
                df["session"] = D
                parts.append(df[[c for c in SCORED_KEEP if c in df] + ["screened", "session"]])
                if wk != week:
                    week = wk
                    members = set(df[df.screened & fc.select(df)].ticker)
            reg = R.regime.asof(S) if len(R) else None
            risk, max_new = sy.REGIME_RISK.get(reg, (0.0, 0))
            m = bo.daily_measures(spy.loc[:S])
            if (m["prev_close"] / m["sma50"] - 1) * 100 / m["atr_pct"] > bo.EXT_MAX_ATR:
                risk, max_new = 0.0, 0
            budgets[D] = {"regime": reg, "risk_pct": risk, "max_new": max_new, "screened": len(names), "focus": 0}
            if n % 25 == 0:
                print(f"  {D.date()}  {n + 1}/{len(days)}  {time.time() - t0:.0f}s", flush=True)
        scored = pd.concat(parts, ignore_index=True)
        for c in ("c_liquid", "c_adr", "c_tight_day", "c_fresh", "all_gates"):
            scored[c] = scored[c].astype("boolean")
        scored.to_parquet(path, index=False)
        pd.DataFrame([{"session": d.date(), **b} for d, b in budgets.items()]).to_csv(base / "days.csv", index=False)
        print(f"scored {len(scored)} stock-days in {time.time() - t0:.0f}s")

    if not spy_brake:                                   # the regime's own budget, brake ignored
        for D, b in budgets.items():
            b["risk_pct"], b["max_new"] = sy.REGIME_RISK.get(b["regime"], (0.0, 0))
    lists = focus_lists(scored, days)
    pairs = {(D, r.ticker): r for v in lists.values() for D, f in v.items() for r in f.itertuples()}
    tick = sorted({t for _, t in pairs})
    bars = fetch_30m({t: f"{ex.get(t, 'NASDAQ')}:{t.replace('-', '.')}" for t in tick})
    er = earnings_dates(tick)

    cache = base / (f"entries_{max_stop[0] if max_stop else 'none'}{max_stop[1] if max_stop else ''}_rvol{rvol_min}"
                    + ("" if BAR_MIN == 30 else f"_{BAR_MIN}m") + ".pkl")
    have = pickle.loads(cache.read_bytes()) if cache.exists() else {}
    todo = [k for k in pairs if k not in have]
    print(f"entries: {len(pairs)} (session, ticker) pairs, {len(todo)} new")
    for i, (D, t) in enumerate(todo):
        r = pairs[(D, t)]
        e = entry_30m(t, bars[t], D, r, rvol_min=rvol_min, max_stop=max_stop) if t in bars else None
        if e:
            nxt = sessions[sessions.get_loc(D):sessions.get_loc(D) + bo.EARNINGS_SESSIONS + 1]
            e.update({"session": D, "regime": budgets[D]["regime"],
                      "earnings_5d": any(str(d.date()) in er.get(t, []) for d in nxt)})
            if e["valid"]:
                for s in styles:
                    x = journal.simulate(t, e["entry"], e["stop"], D, e["fill_ts"], s, daily, {}, {t: bars[t]})
                    e.update({f"{s}_r": x.get("total_r"), f"{s}_status": x.get("status"), f"{s}_days": x.get("days"),
                              f"{s}_exits": x.get("exits"), "last_close": x.get("last_close")})
        have[(D, t)] = e
        if i % 500 == 499:
            cache.write_bytes(pickle.dumps(have))
            print(f"  entries {i + 1}/{len(todo)}", flush=True)
    cache.write_bytes(pickle.dumps(have))

    meas = ["final_score", "move_score", "base_score", "tightness_score", "support_bounces", "ext_10ema_adr",
            "td_vol_vs_base", "ext_50ma_atr", "tight_day", "fresh", "not_extended", "quiet_volume", "ready"]
    stop_tag = ((f"{max_stop[0]}{max_stop[1]}" if max_stop else "nolimit") + ("" if spy_brake else "_nobrake")
                + ("" if BAR_MIN == 30 else f"_{BAR_MIN}m"))
    results = {}
    for v, per_day in lists.items():
        sig = []
        for D, f in per_day.items():
            for r in f.itertuples():
                e = have.get((D, r.ticker))
                if e:
                    sig.append({**e, **{k: getattr(r, k) for k in meas}})
        sig = pd.DataFrame(sig)
        b = {D: {**x, "focus": len(per_day.get(D, []))} for D, x in budgets.items()}
        if not len(sig) or not sig.valid.any():
            results[v] = {"valid_entries": 0}
            continue
        # same-bar triggers keep the list's rank order (stable sort) — the budget takes the first ones
        valid = sig[sig.valid].sort_values(["session", "fill_ts"], kind="stable").copy()
        # a re-entry = the same name had a valid entry earlier the same week (weekly lists keep shaken-out names)
        wk = pd.to_datetime(valid.session).dt.to_period("W-FRI")
        valid["reentry"] = valid.groupby([wk, valid.ticker]).cumcount() > 0
        port = {s: portfolio(valid, b, s) for s in styles}
        out = summarize(valid, sig, port, b, styles)
        out["settings"] = {"variant": v, "max_stop": max_stop, "rvol_min": rvol_min, "rules": fc.RULES}
        folder = base / stop_tag / v
        folder.mkdir(parents=True, exist_ok=True)
        valid.drop(columns=[c for c in valid if c.endswith("_exits")]).round(4).to_csv(folder / "all_valid_entries.csv", index=False)
        sig[~sig.valid].round(4).to_csv(folder / "invalid_crosses.csv", index=False)
        for s, p in port.items():
            p["trades"].round(4).to_csv(folder / f"portfolio_trades_{s}.csv", index=False)
            p["equity"].to_csv(folder / f"equity_{s}.csv")
        (folder / "summary.json").write_text(json.dumps(out, indent=1, default=str))
        (folder / "summary.md").write_text(_md(out))
        results[v] = out
    (base / stop_tag / "comparison.md").write_text(_compare_md(results, styles))
    print((base / stop_tag / "comparison.md").read_text())
    return results


def _compare_md(results: dict, styles) -> str:
    L = ["# Focus-list test — every valid entry (no budget) and the budgeted portfolio", "",
         "| variant | focus/day | entries | " + " | ".join(f"{s} exp R" for s in styles)
         + " | " + " | ".join(f"{s} port %" for s in styles) + " |",
         "|---|---|---|" + "---|" * (2 * len(styles))]
    for v, o in results.items():
        if not o.get("valid_entries"):
            L.append(f"| {v} | – | 0 |" + " – |" * (2 * len(styles)))
            continue
        L.append(f"| {v} | {o['avg_focus']} | {o['valid_entries']} | "
                 + " | ".join(str(o["all_signals"][s].get("expectancy_r")) for s in styles) + " | "
                 + " | ".join(str(o["portfolio"][s]["return_pct"]) for s in styles) + " |")
    return "\n".join(L) + "\n"


def portfolio(valid: pd.DataFrame, budgets: dict, style: str) -> dict:
    """Take valid entries day by day in time order within the budget; size by the regime's risk %
    of current equity (20% cap, cash only, ≤ MAX_OPEN open); realize each simulated exit on its
    date. Returns the trades taken and the equity curve (realized + open at cost)."""
    eq = START_EQUITY
    open_pos: dict[str, dict] = {}
    taken, curve = [], {}
    events: dict[pd.Timestamp, list] = {}
    for D in sorted(budgets):
        # exits due today
        for ev in events.pop(D, []):
            p = open_pos.get(ev["id"])
            if not p:
                continue
            sh = p["shares"] * ev["frac_of_entry"]
            eq += sh * (ev["price"] - p["entry"])
            p["left"] -= ev["frac_of_entry"]
            if p["left"] <= 0.005:            # fully exited (allows rounding)
                open_pos.pop(ev["id"])
        b = budgets[D]
        todays = valid[valid.session == D].sort_values("fill_ts", kind="stable")   # ties keep list rank
        n_new = 0
        for r in todays.itertuples():
            reason = ""
            held = {p["ticker"] for p in open_pos.values()}
            cost = sum(p["shares"] * p["entry"] * p["left"] for p in open_pos.values())
            if b["risk_pct"] <= 0:
                reason = "regime: no new risk"
            elif r.earnings_5d:
                reason = "earnings within 5 sessions"
            elif r.ticker in held:
                reason = "already held"
            elif n_new >= b["max_new"]:
                reason = "max new trades reached"
            elif len(open_pos) >= MAX_OPEN:
                reason = "max open positions"
            risk_ps = r.entry - r.stop
            sh = 0
            if not reason:
                sh = min(eq * b["risk_pct"] / 100 / risk_ps, eq * bo.MAX_POSITION_PCT / 100 / r.entry,
                         max(eq - cost, 0) / r.entry)
                if sh * r.entry < 100:
                    reason = "no cash"
            if reason:
                taken.append({"session": D.date(), "ticker": r.ticker, "taken": False, "reason": reason})
                continue
            n_new += 1
            tid = f"{D.date()}-{r.ticker}"
            open_pos[tid] = {"ticker": r.ticker, "entry": r.entry, "shares": sh, "left": 1.0}
            for e in getattr(r, f"{style}_exits") or []:
                d = pd.Timestamp(str(e["date"])[:10])
                events.setdefault(d, []).append({"id": tid, "price": e["price"], "frac_of_entry": e["frac"]})
            ex = getattr(r, f"{style}_exits") or []
            sold = sum(e["frac"] for e in ex)
            pnl_closed = sum(e["frac"] * (e["price"] - r.entry) for e in ex) * sh
            last_px = float(r.last_close) if hasattr(r, "last_close") and pd.notna(getattr(r, "last_close", np.nan)) else np.nan
            open_frac = max(1 - sold, 0.0)
            taken.append({"session": D.date(), "ticker": r.ticker, "taken": True, "reason": "", "shares": round(sh, 2),
                          "entry": r.entry, "stop": r.stop, "position_usd": round(sh * r.entry, 2),
                          "risk_usd": round(sh * risk_ps, 2), "regime": b["regime"], "risk_pct": b["risk_pct"],
                          "status": "open" if open_frac > 0.005 else "closed",
                          "exit_date": str(ex[-1]["date"])[:10] if ex else None,
                          "avg_exit_price": round(sum(e["frac"] * e["price"] for e in ex) / sold, 4) if sold else None,
                          "exits": " | ".join(f"{e['date']} {e['why']} {e['frac']:.2f}@{e['price']:.2f}" for e in ex),
                          "pnl_usd": round(pnl_closed + (open_frac * sh * (last_px - r.entry) if open_frac > 0.005 and pd.notna(last_px) else 0), 2),
                          "r": getattr(r, f"{style}_r"),
                          "equity_at_entry": round(eq, 2)})
        # same-day exits (entry-day stops) are dated today: realize them now
        for ev in events.pop(D, []):
            p = open_pos.get(ev["id"])
            if p:
                eq += p["shares"] * ev["frac_of_entry"] * (ev["price"] - p["entry"])
                p["left"] -= ev["frac_of_entry"]
                if p["left"] <= 0.005:            # fully exited (allows rounding)
                    open_pos.pop(ev["id"])
        curve[D] = eq
    return {"trades": pd.DataFrame(taken), "equity": pd.Series(curve, name="equity"),
            "open_at_end": len(open_pos)}


def rebuild_portfolio(label: str, styles=journal.STYLES) -> dict:
    """Re-simulate exits for a saved run's valid entries and rebuild the portfolio files and the
    summary — without rebuilding the focus lists (minutes instead of the full run)."""
    folder = BT_DIR / label
    valid = pd.read_csv(folder / "all_valid_entries.csv")
    valid["session"] = pd.to_datetime(valid.session)
    valid["fill_ts"] = pd.to_datetime(valid.fill_ts, utc=True).dt.tz_convert(bo.NY)
    days = pd.read_csv(folder / "days.csv")
    budgets = {pd.Timestamp(r.session): {"regime": r.regime, "risk_pct": r.risk_pct, "max_new": r.max_new,
                                         "screened": r.screened, "focus": r.focus} for r in days.itertuples()}
    daily = load_daily()
    bars = fetch_30m({t: "" for t in valid.ticker.unique()})
    for s_ in styles:
        res = [journal.simulate(r.ticker, r.entry, r.stop, r.session, r.fill_ts, s_, daily, {}, {r.ticker: bars[r.ticker]})
               if r.ticker in bars else {} for r in valid.itertuples()]
        valid[f"{s_}_r"] = [x.get("total_r") for x in res]
        valid[f"{s_}_status"] = [x.get("status") for x in res]
        valid[f"{s_}_days"] = [x.get("days") for x in res]
        valid[f"{s_}_exits"] = [x.get("exits") for x in res]
        valid["last_close"] = [x.get("last_close") for x in res]
    port = {s_: portfolio(valid, budgets, s_) for s_ in styles}
    for s_, p in port.items():
        p["trades"].round(4).to_csv(folder / f"portfolio_trades_{s_}.csv", index=False)
        p["equity"].to_csv(folder / f"equity_{s_}.csv")
    inv = pd.read_csv(folder / "invalid_crosses.csv") if (folder / "invalid_crosses.csv").exists() else pd.DataFrame()
    sig = pd.concat([valid.assign(valid=True), inv.assign(valid=False)], ignore_index=True) if len(inv) else valid.assign(valid=True)
    out = summarize(valid, sig, port, budgets, styles)
    (folder / "summary.json").write_text(json.dumps(out, indent=1, default=str))
    (folder / "summary.md").write_text(_md(out))
    out["folder"] = str(folder)
    return out


def _stats(r: pd.Series) -> dict:
    r = pd.to_numeric(r, errors="coerce").dropna()
    if not len(r):
        return {"n": 0}
    w, l = r[r > 0], r[r <= 0]
    return {"n": len(r), "win_rate_pct": round(len(w) / len(r) * 100, 1),
            "avg_win_r": round(w.mean(), 2) if len(w) else None, "avg_loss_r": round(l.mean(), 2) if len(l) else None,
            "expectancy_r": round(r.mean(), 3), "total_r": round(r.sum(), 1)}


def summarize(valid, sig, port, budgets, styles) -> dict:
    days = pd.DataFrame(budgets).T
    out = {"sessions": len(budgets), "avg_screened": round(days.screened.mean(), 1),
           "avg_focus": round(days.focus.mean(), 1),
           "regime_days": days.regime.value_counts().to_dict(),
           "valid_entries": len(valid), "invalid_crosses": int((~sig.valid).sum()),
           "invalid_reasons": sig[~sig.valid].reason.value_counts().to_dict(),
           "all_signals": {s: _stats(valid[f"{s}_r"]) for s in styles},
           "all_signals_by_regime": {s: {k: _stats(g[f"{s}_r"]) for k, g in valid.groupby("regime")} for s in styles},
           "all_signals_by_month": {s: {str(k): _stats(g[f"{s}_r"]) for k, g in
                                        valid.groupby(pd.to_datetime(valid.session).dt.to_period("M"))} for s in styles},
           "portfolio": {}}
    for s, p in port.items():
        t = p["trades"]
        tk = t[t.taken] if len(t) else t
        eq = p["equity"]
        dd = (eq / eq.cummax() - 1).min() * 100 if len(eq) else None
        out["portfolio"][s] = {"start": START_EQUITY, "end": round(float(eq.iloc[-1]), 0) if len(eq) else None,
                               "return_pct": round((eq.iloc[-1] / START_EQUITY - 1) * 100, 1) if len(eq) else None,
                               "max_drawdown_pct": round(dd, 1) if dd is not None else None,
                               "trades_taken": int(len(tk)), "open_at_end": p["open_at_end"],
                               "taken_stats": _stats(tk["r"]) if len(tk) else {"n": 0},
                               "skipped": t[~t.taken].reason.value_counts().to_dict() if len(t) else {}}
    return out


def _md(o: dict) -> str:
    L = [f"# Backtest — {o['sessions']} sessions", "",
         f"Average screened {o['avg_screened']} / focus {o['avg_focus']} per day. Regime days: {o['regime_days']}.",
         f"Valid entries {o['valid_entries']}; crosses that weren't valid {o['invalid_crosses']} {o['invalid_reasons']}.", "",
         "## Every valid entry (no budget)", "", "| style | n | win % | avg win R | avg loss R | expectancy R | total R |",
         "|---|---|---|---|---|---|---|"]
    for s, v in o["all_signals"].items():
        L.append(f"| {s} | {v.get('n')} | {v.get('win_rate_pct')} | {v.get('avg_win_r')} | {v.get('avg_loss_r')} | "
                 f"{v.get('expectancy_r')} | {v.get('total_r')} |")
    L += ["", "## By regime (expectancy R, n)", ""]
    for s, g in o["all_signals_by_regime"].items():
        L.append(f"- **{s}:** " + "; ".join(f"{k}: {v.get('expectancy_r')} (n={v.get('n')})" for k, v in g.items()))
    L += ["", "## Portfolio (regime budget, $100k start)", "",
          "| style | end $ | return % | max DD % | trades | win % | expectancy R |", "|---|---|---|---|---|---|---|"]
    for s, v in o["portfolio"].items():
        ts = v["taken_stats"]
        L.append(f"| {s} | {v['end']:,.0f} | {v['return_pct']} | {v['max_drawdown_pct']} | {v['trades_taken']} | "
                 f"{ts.get('win_rate_pct')} | {ts.get('expectancy_r')} |")
    L += ["", "Biases: survivorship (today's listings), today's share count for market cap, 30-min bars, "
          "single-venue RVOL. See backtest.py."]
    return "\n".join(L) + "\n"


def main(argv: list[str]) -> None:
    if argv and argv[0] == "focus-test":
        def o(n):
            return argv[argv.index(n) + 1] if n in argv else None
        st = o("--stop") or "adr:1"
        focus_test(o("--label") or "focus_test", max_stop=None if st == "none" else (st.split(":")[0], float(st.split(":")[1])),
                   rvol_min=float(o("--rvol") or bo.RVOL_MIN), start=o("--start"), end=o("--end"),
                   spy_brake="--no-brake" not in argv, data_dir=o("--data"), bar_minutes=int(o("--bars") or 30))
        return
    if argv and argv[0] == "download" and "--data" in argv:
        use(argv[argv.index("--data") + 1])
        download(int(argv[argv.index("--years") + 1]) if "--years" in argv else 3)
        return
    if not argv or argv[0] not in ("download", "run", "portfolio"):
        sys.exit("usage: python -m agents.evaluator.momentum.backtest download | run [--start D --end D --label L]"
                 " | portfolio --label L")
    if argv[0] == "download":
        download()
        return
    def opt(n):
        return argv[argv.index(n) + 1] if n in argv else None
    if argv[0] == "portfolio":
        out = rebuild_portfolio(opt("--label"))
        print(Path(out["folder"], "summary.md").read_text())
        return
    stop = opt("--stop")                 # e.g. atr:0.6, adr:1, none
    max_stop = None if stop == "none" else (stop.split(":")[0], float(stop.split(":")[1])) if stop else ("atr", bo.LOD_MAX_ATR)
    out = run(opt("--start"), opt("--end"), label=opt("--label"), variant=opt("--variant"), max_stop=max_stop,
              rvol_min=float(opt("--rvol") or bo.RVOL_MIN))
    print(Path(out["folder"], "summary.md").read_text() if out else "nothing to report")


if __name__ == "__main__":
    main(sys.argv[1:])
