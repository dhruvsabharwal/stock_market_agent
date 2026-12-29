"""Market context on demand — today or any past date, nothing saved.

Everything is free data fetched at call time: TradingView (tvkit series + the
screener), Pradeep Bonde's published Stockbee Market Monitor sheet, and yfinance for
group ETFs:

  regime    the market's state, from standard practitioner rules (nothing fitted):
              trend     SPY / QQQ / IWM each: uptrend (above a rising 50-day, 10-day >
                        20-day), pullback (above a rising 200-day), correction, downtrend
                        (below a falling 200-day); the market = 2 of 3
              breadth   broad when MMFI's 10-day average >= 50, else narrow
              events    capitulation (Bonde: < 200 stocks up 25% in a quarter or T2108 <
                        20; or >= 86% of NYSE+Nasdaq issues declining), breadth thrust
                        (Bonde's 10-day 4% ratio >= 2) coming off a low, overheated
                        (T2108 > 70 or 50%-in-a-month >= 20)
            → one of: New uptrend attempt (thrust) · Confirmed uptrend (broad) · Uptrend
              (narrow) · Pullback in uptrend · Capitulation (rally watch) · Correction ·
              Downtrend — with an exposure guide. Trend changes need 3 sessions to
              confirm; events apply the day they happen.
  timeline  the regime for every session since 2007 → current regime since when, the
            previous one, the last broad uptrend and thrust, monthly calendar
  stockbee  Bonde's Market Monitor for the day + his readings at his own thresholds
  timeline  the light for every session since 2007 → current stretch and since when,
            the last stretch of the other colour, recent stretches, % green lately
  breadth   MMFI / MMTW / MMTH, advances vs declines, new highs vs new lows
  indexes   SPY / QQQ / IWM vs their 10/20/50/200-day averages, off 52-week high
  today     (latest session only) screener counts of 4% movers, intraday breakout
            attempts and how many held, current leader stocks
  groups    TradingView's own ETF classification (sector → industry niche, themes):
            each group's largest ETF, its 1W/1M/3M return vs SPY, above its 50-day,
            rotation (Leading / Weakening / Lagging / Improving vs SPY) and — for the
            latest session — the leading groups' top holdings with their performance

    from agents.evaluator.market import context
    ctx = context.market_context()              # latest finished session
    ctx = context.market_context("2022-06-16")  # any past session
    .venv/bin/python -m agents.evaluator.market.context [YYYY-MM-DD]
"""
from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import datetime, time as dtime
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

# ---- regime rules: standard practitioner settings, none fitted to outcomes ----
CONFIRM_SESSIONS = 3        # a trend-regime change counts after holding this many sessions
BROAD_MMFI = 50.0           # broad participation: MMFI's 10-day average >= 50 (most stocks above their 50-day)
WASHOUT_DECLINE_SHARE = 0.86
WASHOUT_LOOKBACK = 5        # sessions a capitulation stays "recent"
THRUST_RATIO10 = 2.0        # Bonde's bullish breadth thrust
THRUST_LOW_LOOKBACK = 30    # a thrust counts as a new-uptrend signal if a low came in this many sessions before
THRUST_ACTIVE = 20          # sessions a thrust keeps the "new uptrend attempt" label
REGIMES = {                 # regime → exposure guide (practitioner logic; ordering checked on whole-market data)
    "New uptrend attempt (thrust)": "Build exposure — historically the best stretch for breakouts; the attempt fails if SPY undercuts its low",
    "Confirmed uptrend (broad)": "Normal — trade breakouts with full size",
    "Uptrend (narrow)": "Selective — leaders in leading groups only, reduced size",
    "Pullback in uptrend": "Selective — wait for tight setups, reduced size",
    "Capitulation (rally watch)": "Pilot only — rebounds tend to be strong but volatile; small size, tight stops",
    "Correction": "Defensive — little or no new breakout buying",
    "Downtrend": "Cash — avoid breakouts",
}
# Bonde's own extreme-bearish thresholds (from his Market Monitor posts)
CAPITULATION_Q25UP = 200
CAPITULATION_T2108 = 20
STOCKBEE_PUB = "https://docs.google.com/spreadsheet/pub?key=0Am_cU8NLIU20dEhiQnVHN3Nnc3B1S3J6eGhKZFo0N3c"

SERIES = {
    "mmfi": "INDEX:MMFI", "mmtw": "INDEX:MMTW", "mmth": "INDEX:MMTH",
    "adv_ny": "USI:ADVN.NY", "dec_ny": "USI:DECL.NY", "adv_q": "USI:ADVQ", "dec_q": "USI:DECLQ",
    "nh_ny": "INDEX:MAHN", "nl_ny": "INDEX:MALN", "nh_q": "INDEX:MAHQ", "nl_q": "INDEX:MALQ",
}
INDEXES = {"SPY": "AMEX:SPY", "QQQ": "NASDAQ:QQQ", "IWM": "AMEX:IWM"}
NY = ZoneInfo("America/New_York")
SCAN_URL = "https://scanner.tradingview.com/america/scan"
SCAN_HEADERS = {"User-Agent": "Mozilla/5.0", "Content-Type": "application/json"}
LIQUID = [{"left": "type", "operation": "equal", "right": "stock"},
          {"left": "subtype", "operation": "equal", "right": "common"},
          {"left": "close", "operation": "egreater", "right": 5},
          {"left": "average_volume_10d_calc", "operation": "egreater", "right": 300_000}]
CACHE_SECONDS = 600
# not a sector/theme view: single-stock option-income and other derivative wrappers
EXCLUDE_ETF = r"Option Income|YieldMax|Covered Call|Premium Income|Income Strategy|BuyWrite|Daily Target|\b[23]X\b"
_cache: dict = {}


def _cached(key, fn):
    """In-memory only (nothing written to disk): reuse a fetch for CACHE_SECONDS."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SECONDS:
        return hit[1]
    val = fn()
    _cache[key] = (time.time(), val)
    return val


def last_finished_session(now: datetime | None = None) -> pd.Timestamp:
    now = now or datetime.now(NY)
    d = pd.Timestamp(now.date())
    return d if now.time() >= dtime(16, 30) else d - pd.Timedelta(days=1)


# ------------------------------------------------------------------ data
def fetch_series() -> pd.DataFrame:
    """Daily closes of the breadth / internals / index series (~20 years), one tvkit session."""
    def pull():
        from tvkit.api.chart.ohlcv import OHLCV

        async def go():
            out = {}
            async with OHLCV() as c:
                for name, sym in {**SERIES, **{k.lower(): v for k, v in INDEXES.items()}}.items():
                    bars = await c.get_historical_ohlcv(sym, "1D", bars_count=5000)
                    s = pd.Series([b.close for b in bars],
                                  index=pd.to_datetime([b.timestamp for b in bars], unit="s").normalize())
                    out[name] = s[~s.index.duplicated(keep="last")]
            return pd.DataFrame(out).sort_index()
        return asyncio.run(go())
    return _cached("series", pull)


def _scan(filters, columns, n=1, sort=None):
    import httpx

    body = {"filter": filters, "columns": columns, "range": [0, n], "markets": ["america"],
            "options": {"lang": "en"}}
    if sort:
        body["sort"] = {"sortBy": sort, "sortOrder": "desc"}
    r = httpx.post(SCAN_URL, json=body, headers=SCAN_HEADERS, timeout=60)
    r.raise_for_status()
    j = r.json()
    return j.get("totalCount", 0), pd.DataFrame([x["d"] for x in j.get("data", [])], columns=columns)


def _count(*extra):
    return _scan(LIQUID + list(extra), ["name"], 1)[0]


# ------------------------------------------------------------------ Bonde's Market Monitor (public sheet)
def _mm_columns(header: list[str]) -> dict:
    """Column positions by name — the sheet's headers changed over the years."""
    m = {}
    for i, raw in enumerate(header):
        s = raw.lower()
        put = lambda k: m.setdefault(k, i)
        if s.strip() == "date": put("date")
        elif "t2108" in s: put("t2108")
        elif ("universe" in s or "common stock" in s or "worden" in s) and "4%" not in s: put("universe")
        elif "4%" in s and "100%" not in s and "200%" not in s: put("dn4" if "down" in s else "up4")
        elif "25" in s and "quarter" in s: put("q25dn" if "down" in s else "q25up")
        elif "25" in s and "month" in s: put("m25dn" if "down" in s else "m25up")
        elif "50%" in s and ("month" in s or s.strip() in ("50% up", "50% down")): put("m50dn" if "down" in s else "m50up")
    return m


def fetch_stockbee() -> pd.DataFrame:
    """Every yearly tab of Bonde's published Market Monitor (2007 → today), one row per
    session: up4/dn4 (stocks up/down 4% on volume), q25up/q25dn (25% in a quarter),
    m25/m50 (25%/50% in a month), t2108, universe."""
    def pull():
        import csv
        import io
        import re
        from concurrent.futures import ThreadPoolExecutor
        import httpx

        get = lambda url: httpx.get(url, headers=SCAN_HEADERS, timeout=60, follow_redirects=True).text
        gids = sorted(set(re.findall(r"gid=(\d+)", get(STOCKBEE_PUB + "&output=html"))))
        with ThreadPoolExecutor(8) as ex:
            tabs = list(ex.map(lambda g: get(f"{STOCKBEE_PUB}&single=true&gid={g}&output=csv"), gids))
        num = lambda x: float(x.replace(",", "")) if re.fullmatch(r"-?[\d,.]+", x.strip() or "x") else np.nan
        parsed, yearless = [], []
        for text in tabs:
            lines = list(csv.reader(io.StringIO(text)))
            hi = next((i for i, r in enumerate(lines[:5]) if any(c.strip().lower() == "date" for c in r)), None)
            if hi is None:
                continue
            m = _mm_columns(lines[hi])
            if "up4" not in m:
                continue
            for r in lines[hi + 1:]:
                ds = r[m["date"]].strip() if len(r) > m["date"] else ""
                if not re.fullmatch(r"\d{1,2}/\d{1,2}(/\d{2,4})?", ds):
                    continue
                rec = {k: num(r[i]) for k, i in m.items() if k != "date" and i < len(r)}
                (yearless if ds.count("/") == 1 else parsed).append((ds, rec))
        def when(d):                                    # the sheet has the odd typo (e.g. year 0213)
            t = pd.to_datetime(d, format="mixed", errors="coerce")
            return t if pd.notna(t) and 2000 <= t.year <= 2100 else None
        rows = [{"date": t, **r} for d, r in parsed if (t := when(d)) is not None]
        years = {x["date"].year for x in rows}
        missing = [y for y in range(2007, max(years)) if y not in years]
        if yearless and len(missing) == 1:              # one old tab has no years in its dates
            rows += [{"date": t, **r} for d, r in yearless if (t := when(f"{d}/{missing[0]}")) is not None]
        B = pd.DataFrame(rows).dropna(subset=["up4", "dn4"]).sort_values("date")
        B = B.drop_duplicates("date", keep="last").set_index("date")
        B["ratio5"] = B.up4.rolling(5).sum() / B.dn4.rolling(5).sum()
        B["ratio10"] = B.up4.rolling(10).sum() / B.dn4.rolling(10).sum()
        return B
    return _cached("stockbee", pull)


def stockbee_section(B: pd.DataFrame, day: pd.Timestamp) -> dict:
    """Bonde's Market Monitor for ``day`` and his readings at his own thresholds."""
    b = B.loc[:day]
    if not len(b):
        return {"error": "no Market Monitor row on or before this date"}
    r = b.iloc[-1]
    v = lambda k: (None if k not in r or pd.isna(r[k]) else round(float(r[k]), 2))
    reads = []
    if v("ratio10") is not None:
        reads.append("10-day ratio >= 2: bullish thrust" if r.ratio10 >= 2 else
                     "10-day ratio <= 0.5: bearish" if r.ratio10 <= 0.5 else "10-day ratio neutral")
    if v("q25up") is not None and v("q25dn") is not None:
        reads.append("primary (25% in a quarter): " + ("bullish (up > down)" if r.q25up > r.q25dn else "bearish (down > up)"))
        if r.q25up < CAPITULATION_Q25UP:
            reads.append(f"< {CAPITULATION_Q25UP} stocks up 25% in a quarter: extremely bearish = bullish")
    if r.up4 >= 1000: reads.append("1000+ stocks up 4%: extreme buying (turns often start here)")
    if r.dn4 >= 1000: reads.append("1000+ stocks down 4%: extreme selling (bear-market rallies start after these)")
    if v("m50up") is not None:
        reads.append("50% in a month >= 20: overheated" if r.m50up >= 20 else
                     "50% in a month < 3: extreme bearishness" if r.m50up < 3 else
                     "50% in a month < 10: bullish move can resume" if r.m50up < 10 else "50% in a month normal")
    if v("t2108") is not None:
        reads.append("T2108 < 20: extremely oversold" if r.t2108 < CAPITULATION_T2108 else
                     "T2108 > 70: extended" if r.t2108 > 70 else "T2108 normal")
    return {"date": str(b.index[-1].date()),
            "stocks_up_4pct": v("up4"), "stocks_down_4pct": v("dn4"),
            "ratio_5d": v("ratio5"), "ratio_10d": v("ratio10"),
            "up_25pct_quarter": v("q25up"), "down_25pct_quarter": v("q25dn"),
            "up_25pct_month": v("m25up"), "down_25pct_month": v("m25dn"),
            "up_50pct_month": v("m50up"), "down_50pct_month": v("m50dn"),
            "t2108_pct_above_40d": v("t2108"), "universe": v("universe"),
            "bonde_readings": reads,
            "source": "stockbee.blogspot.com/p/mm.html (Pradeep Bonde's published Market Monitor)"}


# ------------------------------------------------------------------ regime + timeline
def index_state(c: pd.Series) -> pd.Series:
    """Daily trend state of one index from its 10/20/50/200-day averages."""
    s10, s20, s50, s200 = (c.rolling(n).mean() for n in (10, 20, 50, 200))
    up = (c > s50) & (s50 > s50.shift(10)) & (s10 > s20)
    pull = (c > s200) & (s200 > s200.shift(20)) & ~up
    down = (c < s200) & (s200 < s200.shift(20))
    return pd.Series(np.select([up, pull, down], ["uptrend", "pullback", "downtrend"], "correction"), index=c.index)


def _confirm(s: pd.Series, n: int, immediate=()) -> pd.Series:
    """A new regime counts after holding n sessions; ``immediate`` ones count at once."""
    vals = s.to_numpy(); out = vals.copy(); cur = vals[0]
    for i in range(len(vals)):
        if vals[i] != cur and (vals[i] in immediate or
                               (i >= n - 1 and all(vals[i - k] == vals[i] for k in range(n)))):
            cur = vals[i]
        out[i] = cur
    return pd.Series(out, index=s.index)


def regime_series(S: pd.DataFrame, B: pd.DataFrame | None = None) -> pd.DataFrame:
    """Every session: each index's trend, the market trend, breadth, events, regime."""
    d = S.dropna(subset=["mmfi"]).copy()
    for k in ("spy", "qqq", "iwm"):
        d[f"{k}_state"] = index_state(S[k].dropna()).reindex(d.index)
    st = d[["spy_state", "qqq_state", "iwm_state"]]
    n_up, n_pull, n_down = ((st == x).sum(axis=1) for x in ("uptrend", "pullback", "downtrend"))
    d["trend"] = np.select([n_up >= 2, n_down >= 2, (n_up + n_pull) >= 2],
                           ["uptrend", "downtrend", "pullback"], "correction")
    d["mmfi_avg10"] = d.mmfi.rolling(10).mean()
    d["broad"] = d.mmfi_avg10 >= BROAD_MMFI
    adv, dec = d.adv_ny + d.adv_q, d.dec_ny + d.dec_q
    d["decline_share"] = dec / (adv + dec)
    b = B.reindex(d.index) if B is not None and len(B) else pd.DataFrame(index=d.index, columns=["q25up", "q25dn", "t2108", "ratio10", "m50up"], dtype=float)
    d["capitulation"] = ((b.q25up < CAPITULATION_Q25UP) | (b.t2108 < CAPITULATION_T2108)
                         | (d.decline_share >= WASHOUT_DECLINE_SHARE)).fillna(False)
    d["overheated"] = ((b.t2108 > 70) | (b.m50up >= 20)).fillna(False)
    weak = (d.trend.isin(["correction", "downtrend"]) | d.capitulation).astype(float) \
        .rolling(THRUST_LOW_LOOKBACK, min_periods=1).max().astype(bool)
    d["thrust"] = (b.ratio10 >= THRUST_RATIO10).fillna(False) & weak.shift(1, fill_value=False)
    recent = lambda s, n: s.astype(float).rolling(n, min_periods=1).max().astype(bool)
    cap_on = recent(d.capitulation, WASHOUT_LOOKBACK)
    # a thrust keeps the "attempt" label for THRUST_ACTIVE sessions — unless SPY closes below the
    # low it rallied from (O'Neil: a rally attempt fails when it undercuts its low)
    spy = S.spy.reindex(d.index)
    low_before = spy.rolling(THRUST_LOW_LOOKBACK, min_periods=1).min()
    thrust_on = pd.Series(False, index=d.index)
    t0, ref = None, None
    for i, (day, th) in enumerate(d.thrust.items()):
        if th:
            t0, ref = i, low_before.iloc[i]
        if t0 is not None:
            if i - t0 >= THRUST_ACTIVE or spy.iloc[i] < ref:
                t0 = None
            else:
                thrust_on.iloc[i] = True
    raw = np.select(
        [(d.trend == "uptrend") & d.broad, (d.trend == "uptrend") & ~d.broad,
         thrust_on, cap_on, d.trend == "pullback", d.trend == "downtrend"],
        ["Confirmed uptrend (broad)", "Uptrend (narrow)", "New uptrend attempt (thrust)",
         "Capitulation (rally watch)", "Pullback in uptrend", "Downtrend"], "Correction")
    d["regime"] = _confirm(pd.Series(raw, index=d.index), CONFIRM_SESSIONS,
                           immediate={"Capitulation (rally watch)", "New uptrend attempt (thrust)"})
    return d


def _runs(s: pd.Series) -> list[dict]:
    """Consecutive stretches of the same regime, oldest → newest."""
    grp = (s != s.shift()).cumsum()
    return [{"regime": g.iloc[0], "from": str(g.index[0].date()), "to": str(g.index[-1].date()),
             "sessions": len(g)} for _, g in s.groupby(grp)]


def timeline(R: pd.DataFrame) -> dict:
    runs = _runs(R.regime)
    last = lambda name: next((r for r in reversed(runs) if r["regime"] == name), None)
    when = lambda mask: str(R.index[mask][-1].date()) if mask.any() else None
    months = R.regime.groupby(R.index.to_period("M")).agg(lambda s: s.value_counts().index[0]).tail(12)
    return {
        "current": runs[-1], "previous": runs[-2] if len(runs) > 1 else None,
        "last_broad_uptrend": last("Confirmed uptrend (broad)"),
        "last_thrust_day": when(R.thrust), "last_capitulation_day": when(R.capitulation),
        "share_last_60_sessions": (R.regime.tail(60).value_counts(normalize=True) * 100).round(0).to_dict(),
        "share_last_250_sessions": (R.regime.tail(250).value_counts(normalize=True) * 100).round(0).to_dict(),
        "monthly_last_12": {str(k): v for k, v in months.items()},
        "last_stretches": runs[-8:],
    }


# ------------------------------------------------------------------ breadth + indexes
def breadth(L: pd.DataFrame) -> dict:
    t = L.iloc[-1]
    nh = L.nh_ny + L.nh_q
    nl = L.nl_ny + L.nl_q
    chg = lambda col, n: round(float(L[col].iloc[-1] - L[col].iloc[-1 - n]), 1) if len(L) > n else None
    wash = L[L.decline_share >= WASHOUT_DECLINE_SHARE].tail(3)
    return {
        "mmfi_pct_above_50d": round(float(t.mmfi), 1), "mmfi_chg_5d": chg("mmfi", 5), "mmfi_chg_20d": chg("mmfi", 20),
        "mmfi_avg10": round(float(t.mmfi_avg10), 1) if pd.notna(t.mmfi_avg10) else None,
        "mmtw_pct_above_20d": round(float(t.mmtw), 1), "mmtw_chg_5d": chg("mmtw", 5),
        "mmth_pct_above_200d": round(float(t.mmth), 1), "mmth_chg_20d": chg("mmth", 20),
        "advancers": int(t.adv_ny + t.adv_q), "decliners": int(t.dec_ny + t.dec_q),
        "decline_share_pct": round(float(t.decline_share) * 100, 1),
        "max_decline_share_last_5d_pct": round(float(L.decline_share.tail(5).max()) * 100, 1),
        "last_washout_days": [str(d.date()) for d in wash.index],
        "new_highs": int(nh.iloc[-1]), "new_lows": int(nl.iloc[-1]),
        "new_highs_minus_lows_avg20": round(float((nh - nl).tail(20).mean()), 1),
    }


def indexes(S: pd.DataFrame) -> dict:
    out = {}
    for k in INDEXES:
        c = S[k.lower()].dropna()
        if not len(c):
            continue
        s10, s20, s50, s200 = (c.rolling(n).mean() for n in (10, 20, 50, 200))
        hi = c.tail(252).max()
        out[k] = {"close": round(float(c.iloc[-1]), 2),
                  "vs_sma10_pct": round(float(c.iloc[-1] / s10.iloc[-1] - 1) * 100, 1),
                  "vs_sma20_pct": round(float(c.iloc[-1] / s20.iloc[-1] - 1) * 100, 1),
                  "vs_sma50_pct": round(float(c.iloc[-1] / s50.iloc[-1] - 1) * 100, 1),
                  "vs_sma200_pct": round(float(c.iloc[-1] / s200.iloc[-1] - 1) * 100, 1),
                  "sma10_above_rising_sma20": bool(s10.iloc[-1] > s20.iloc[-1] and s20.iloc[-1] > s20.iloc[-6]),
                  "off_52w_high_pct": round(float(c.iloc[-1] / hi - 1) * 100, 1),
                  "ret_1m_pct": round(float(c.iloc[-1] / c.iloc[-22] - 1) * 100, 1)}
    return out


# ------------------------------------------------------------------ today's tape (screener, latest session only)
def today_tape() -> dict:
    cols = ["name", "high", "close", "change", "gap", "relative_volume_10d_calc", "industry", "Volatility.D"]
    rv = {"left": "relative_volume_10d_calc", "operation": "egreater", "right": 1}
    _, d1 = _scan(LIQUID + [rv, {"left": "Volatility.D", "operation": "egreater", "right": 4}], cols, 3000)
    _, d2 = _scan(LIQUID + [{"left": "gap", "operation": "egreater", "right": 4}], cols, 500)
    d = pd.concat([d1, d2]).drop_duplicates("name")
    d["prev_close"] = d.close / (1 + d.change / 100)
    d["high_vs_prev_pct"] = (d.high / d.prev_close - 1) * 100
    bo = d[d.high_vs_prev_pct >= 4]
    held = bo[bo.change >= 4]
    lead_cols = ["name", "description", "industry", "close", "Perf.1M", "Perf.3M", "price_52_week_high"]
    _, lead = _scan(LIQUID + [{"left": "Perf.3M", "operation": "egreater", "right": 30}], lead_cols, 300, sort="Perf.3M")
    lead = lead[lead.close >= 0.85 * lead.price_52_week_high].head(20)
    universe = _count()
    return {
        "liquid_stocks": universe,
        "up_4pct_on_volume": _count({"left": "change", "operation": "egreater", "right": 4}, rv),
        "down_4pct_on_volume": _count({"left": "change", "operation": "eless", "right": -4}, rv),
        "pct_above_50d": round(_count({"left": "close", "operation": "greater", "right": "SMA50"}) / universe * 100, 1),
        "up_25pct_3m": _count({"left": "Perf.3M", "operation": "egreater", "right": 25}),
        "down_25pct_3m": _count({"left": "Perf.3M", "operation": "eless", "right": -25}),
        "breakout_attempts": {
            "traded_4pct_above_prior_close": len(bo), "held_4pct_at_close": len(held),
            "closed_red": int((bo.change < 0).sum()),
            "held_share_pct": round(len(held) / len(bo) * 100, 1) if len(bo) else None,
            "top_held_by_rel_volume": held.sort_values("relative_volume_10d_calc", ascending=False).head(10)
                [["name", "change", "relative_volume_10d_calc", "industry"]].round(1).to_dict("records"),
        },
        "leaders_near_highs": lead[["name", "industry", "Perf.1M", "Perf.3M"]].round(1).to_dict("records"),
    }


# ------------------------------------------------------------------ leadership groups (TradingView ETF classification)
def etf_groups() -> pd.DataFrame:
    """Liquid, non-leveraged equity sector/theme ETFs with TradingView's own labels → one
    representative (largest AUM) per sector, industry niche and theme."""
    def pull():
        cols = ["name", "description", "focus.tr", "niche.tr", "category.tr", "asset_class.tr",
                "leveraged_flag", "aum"]
        _, d = _scan([{"left": "type", "operation": "equal", "right": "fund"},
                      {"left": "average_volume_10d_calc", "operation": "egreater", "right": 50_000}],
                     cols, 5000, sort="aum")
        d = d[(d["asset_class.tr"] == "Equity") & (d["leveraged_flag"] == "Non-leveraged")
              & (d["category.tr"] == "Sector")
              & ~d.description.str.contains(r"\b(?:Short|Inverse|Bear)\b", case=False, regex=True)
              & ~d.description.str.contains(EXCLUDE_ETF, case=False, regex=True)]
        d["level"] = np.where(d["focus.tr"] == "Theme", "theme",
                              np.where(d["niche.tr"] == "Broad-based", "sector", "industry"))
        d["group"] = np.where(d.level == "theme", d["niche.tr"],
                              np.where(d.level == "sector", d["focus.tr"], d["focus.tr"] + " / " + d["niche.tr"]))
        d = d.sort_values("aum", ascending=False)
        rep = d.groupby(["level", "group"]).agg(etf=("name", "first"), etf_name=("description", "first"),
                                                n_etfs=("name", "size"),
                                                members=("name", lambda s: list(s)[:3])).reset_index()
        return rep
    return _cached("etf_groups", pull)


STANCES = ("Bullish", "Improving", "Fading", "Bearish", "Unclassified")


def _stance(trend, rs_long) -> str:
    """Group stance = its trend state now (descriptive) × its long-term strength vs SPY
    (average of 6- and 12-month relative return — the part that carries forward: on group
    ETFs 2007–2026 the top fifth by 12-month strength beat the bottom fifth over the next 3
    months by +1.6 / +2.8 points in the two decades)."""
    if trend is None or rs_long is None or pd.isna(rs_long):
        return "Unclassified"
    up = trend in ("uptrend", "pullback")
    return ("Bullish" if rs_long > 0 else "Improving") if up else ("Fading" if rs_long > 0 else "Bearish")


def _rotation(rs3, rs1) -> str:
    """Relative-rotation quadrant vs SPY: 3-month relative strength (level) and
    1-month relative strength (direction)."""
    return ("Leading" if rs1 > 0 else "Weakening") if rs3 > 0 else ("Improving" if rs1 > 0 else "Lagging")


def holdings_leaders(etf: str, n: int = 6) -> list[dict]:
    """The ETF's top US holdings (from the fund itself, via Yahoo) with their current
    performance from the TradingView screener — no list to maintain."""
    def pull():
        import yfinance as yf
        h = yf.Ticker(etf).funds_data.top_holdings.reset_index()
        h.columns = ["symbol", "name", "weight"][:len(h.columns)]
        return h
    try:
        h = _cached(("holdings", etf), pull)
    except Exception:  # noqa: BLE001
        return []
    syms = [s for s in h.symbol if isinstance(s, str) and "." not in s]
    if not syms:
        return []
    cols = ["name", "description", "industry", "close", "Perf.1M", "Perf.3M", "price_52_week_high", "SMA50"]
    _, d = _scan([{"left": "name", "operation": "in_range", "right": syms}], cols, 100)
    d = d.drop_duplicates("name").merge(h[["symbol", "weight"]], left_on="name", right_on="symbol")
    d["off_52w_high"] = (d.close / d.price_52_week_high - 1) * 100
    d["above_50d"] = d.close > d.SMA50
    d["weight_pct"] = d.weight * 100
    d = d.sort_values("Perf.1M", ascending=False).head(n)
    return d[["name", "description", "industry", "weight_pct", "Perf.1M", "Perf.3M", "off_52w_high", "above_50d"]] \
        .round(1).to_dict("records")


def group_strength(asof: pd.Timestamp, top: int = 8, leaders: bool = False, leader_groups: int = 4) -> dict:
    rep = etf_groups()
    tickers = sorted({t for m in rep.members for t in m} | {"SPY"})

    def pull():
        import logging
        import yfinance as yf
        logging.getLogger("yfinance").setLevel(logging.CRITICAL)
        raw = yf.download(tickers, start=(asof - pd.DateOffset(days=420)).strftime("%Y-%m-%d"),
                          end=(asof + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                          auto_adjust=True, progress=False, group_by="ticker", threads=True)
        return pd.DataFrame({t: raw[t]["Close"] for t in tickers if t in raw.columns.get_level_values(0)})
    px = _cached(("etf_px", str(asof.date())), pull).loc[:asof].dropna(how="all")
    spy = px["SPY"].dropna()

    def stats(t):
        c = px[t].dropna() if t in px else pd.Series(dtype=float)
        if len(c) < 64:
            return None
        r = lambda s, n: float(s.iloc[-1] / s.iloc[-1 - min(n, len(s) - 1)] - 1) * 100
        out = {"ret_1w": r(c, 5), "ret_1m": r(c, 21), "ret_3m": r(c, 63),
               "rs_1m_vs_spy": r(c, 21) - r(spy, 21), "rs_3m_vs_spy": r(c, 63) - r(spy, 63),
               "above_50d": bool(c.iloc[-1] > c.tail(50).mean()),
               "off_52w_high": float(c.iloc[-1] / c.tail(252).max() - 1) * 100,
               "trend": index_state(c).iloc[-1] if len(c) >= 230 else None}
        if len(c) >= 253:                       # long-term strength: the part that carries forward
            out["rs_6m_vs_spy"] = r(c, 126) - r(spy, 126)
            out["rs_12m_vs_spy"] = r(c, 252) - r(spy, 252)
            out["rs_long"] = (out["rs_6m_vs_spy"] + out["rs_12m_vs_spy"]) / 2
        return out
    rows = []
    for _, g in rep.iterrows():
        # the largest ETF with a full year of history on that date (trend + long-term strength),
        # else the largest one that traded at all
        cands = [(t, st) for t in g.members if (st := stats(t))]
        full = [c for c in cands if "rs_long" in c[1] and c[1]["trend"] is not None]
        if cands:
            t, st = (full or cands)[0]
            rows.append({"level": g.level, "group": g.group, "etf": t, **st})
    G = pd.DataFrame(rows)
    G["rotation"] = [_rotation(a, b) for a, b in zip(G.rs_3m_vs_spy, G.rs_1m_vs_spy)]
    G["stance"] = [_stance(tr, lr) for tr, lr in zip(G.trend, G.get("rs_long", pd.Series(np.nan, index=G.index)))]
    out = {}
    for level in ("sector", "industry", "theme"):
        x = G[G.level == level].sort_values("rs_1m_vs_spy", ascending=False).drop(columns="level")
        x = x.round(1)
        lead = x.head(top).to_dict("records")
        if leaders and level in ("industry", "theme"):
            for g in lead[:leader_groups]:
                g["top_holdings"] = holdings_leaders(g["etf"])
        bd = {}
        for st in STANCES:
            y = x[x.stance == st].sort_values("rs_long", ascending=False) if "rs_long" in x else x[x.stance == st]
            bd[st] = [{"group": g.group, "etf": g.etf, "trend": g.trend,
                       "rs_long_vs_spy": None if pd.isna(getattr(g, "rs_long", np.nan)) else round(float(g.rs_long), 1),
                       "rs_1m_vs_spy": g.rs_1m_vs_spy, "ret_1m": g.ret_1m} for g in y.itertuples()]
        out[level] = {"leading": lead,
                      "lagging": x.tail(min(top, max(len(x) - top, 0))).iloc[::-1].to_dict("records"),
                      "breakdown": bd,
                      "breakdown_counts": {st: len(v) for st, v in bd.items()},
                      "by_rotation": {q: x[x.rotation == q].group.tolist()
                                      for q in ("Leading", "Improving", "Weakening", "Lagging")}}
    return out


# ------------------------------------------------------------------ the whole picture
def market_context(date: str | None = None, *, include_groups: bool = True) -> dict:
    S = fetch_series()
    try:
        B, b_err = fetch_stockbee(), None
    except Exception as e:  # noqa: BLE001 — trend and breadth still work without Bonde's sheet
        B, b_err = None, f"{type(e).__name__}: {e}"
    latest = last_finished_session()
    asof = min(pd.Timestamp(date), latest) if date else latest
    R = regime_series(S.loc[:asof], B)
    if not len(R):
        raise ValueError(f"No data on or before {asof.date()}")
    day, t = R.index[-1], R.iloc[-1]
    tl = timeline(R)
    state = {
        "regime": t.regime, "exposure": REGIMES[t.regime],
        "trend": {"market": t.trend, "SPY": t.spy_state, "QQQ": t.qqq_state, "IWM": t.iwm_state},
        "breadth": {"broad": bool(t.broad), "mmfi_avg10": round(float(t.mmfi_avg10), 1), "needs": f">= {BROAD_MMFI:g}"},
        "events": {"capitulation_today": bool(t.capitulation), "thrust_today": bool(t.thrust),
                   "overheated_today": bool(t.overheated),
                   "last_capitulation_day": tl["last_capitulation_day"], "last_thrust_day": tl["last_thrust_day"]},
    }
    cur, prev = tl["current"], tl["previous"]
    summary = [f"{t.regime} as of {day.date()} (since {cur['from']}, {cur['sessions']} sessions). "
               f"Exposure: {REGIMES[t.regime]}."]
    if prev:
        summary.append(f"Before: {prev['regime']} {prev['from']} → {prev['to']}.")
    summary.append(f"Trend — SPY {t.spy_state}, QQQ {t.qqq_state}, IWM {t.iwm_state}; breadth "
                   f"{'broad' if t.broad else 'narrow'} (MMFI 10-day avg {t.mmfi_avg10:.0f}).")
    lb = tl["last_broad_uptrend"]
    if lb and t.regime != "Confirmed uptrend (broad)":
        summary.append(f"Last broad uptrend: {lb['from']} → {lb['to']}.")
    summary.append(f"Last capitulation {tl['last_capitulation_day']}; last thrust {tl['last_thrust_day']}.")
    out = {"as_of": str(day.date()), "regime": t.regime, "exposure": REGIMES[t.regime],
           "summary": " ".join(summary), "state": state, "timeline": tl,
           "stockbee": stockbee_section(B, day) if B is not None else {"error": b_err},
           "breadth": breadth(R), "indexes": indexes(S.loc[:asof])}
    if day >= latest and not date:
        try:
            out["today_tape"] = today_tape()
            out["today_tape"]["note"] = ("TradingView screener snapshot taken "
                                         f"{datetime.now(NY):%Y-%m-%d %H:%M} New York time")
        except Exception as e:  # noqa: BLE001
            out["today_tape"] = {"error": f"{type(e).__name__}: {e}"}
    if include_groups:
        try:
            out["groups"] = group_strength(day, leaders=bool(day >= latest and not date))
            out["groups"]["note"] = ("TradingView's ETF classification (today's list); each group = its largest "
                                     "ETF; ranked by 1-month return vs SPY as of " + str(day.date()))
            names = lambda lv, st, n=6: ", ".join(g["group"] for g in out["groups"][lv]["breakdown"][st][:n]) or "none"
            out["summary"] += (f" Sectors — bullish: {names('sector', 'Bullish')}; bearish: {names('sector', 'Bearish')}."
                               f" Themes — bullish: {names('theme', 'Bullish')}; improving: {names('theme', 'Improving')};"
                               f" fading: {names('theme', 'Fading')}; bearish: {names('theme', 'Bearish')}.")
        except Exception as e:  # noqa: BLE001
            out["groups"] = {"error": f"{type(e).__name__}: {e}"}
    out["method"] = ("Regime from standard rules (index 10/20/50/200-day trends, MMFI breadth, Bonde's "
                     "capitulation and thrust readings) — nothing fitted to outcomes. Checked on whole-market "
                     "data only (index/ETF forward returns and dips, Bonde's full-universe counts), 2007–2016 and "
                     "2017–2026: thrust and broad-uptrend stretches had the strongest momentum breadth ahead; "
                     "corrections and downtrends the deepest dips. See README.")
    return out


if __name__ == "__main__":
    ctx = market_context(sys.argv[1] if len(sys.argv) > 1 else None)
    print(ctx["summary"])
    print(json.dumps({k: v for k, v in ctx.items() if k != "summary"}, indent=1, default=str)[:6000])
