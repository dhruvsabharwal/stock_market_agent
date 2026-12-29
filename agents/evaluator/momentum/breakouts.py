"""Intraday breakout scanner — which of your stocks are breaking out right now, and the trade.

Run it any time during the session (or replay a past session at a chosen clock time).
For each stock:

  Trigger      price above the 30-minute opening-range high (ORH, the 09:30–10:00 candle)
               AND above the recent range high: the highest high of the longest window of
               3–7 sessions (through yesterday) whose high-to-low span is within 1.5 ADR —
               the top of the tight area (``range_days`` fixes the window instead). trigger =
               the higher of the two. Breaking the whole base's high is NOT required (only 37%
               of 743 past breakout days traded above it vs 84% for this range high); the 7-day
               and base highs are shown as overhead, with the room to them in ADR.
  Tightness    entry within ``LOD_MAX_ADR`` (1) × ADR of the low of day — Kullamägi's "stop no
               wider than about one ADR". (Was Jeff Sun's 0.6 ATR until 11/2026: in the 2025-08 →
               2026-11 replay 1 ADR took 61 vs 23 ready-list trades with similar R per trade.)
               The ATR distance is shown too.
  RVOL         today's volume so far vs what the stock normally trades by this clock time:
               ``rvol`` over the last 50 sessions (Jeff Sun's baseline; the gate, at
               ``rvol_min`` = 1.2×, and the score) and ``rvol_10d`` over the last 10 (fast,
               like TradingView's). Live runs also show ``rvol_tv_screener`` — TradingView's
               own RVOL at time (10-day, 15 minutes delayed). Kullamägi gives no RVOL period;
               his EP check is a day's average volume in the first 15–30 min (``pct_of_avg_day``).
  Setup        the momentum scorecard as of YESTERDAY (= the tight day), so today's breakout
               never feeds its own score; VARS 1M/3M vs SPY (21/63 sessions, ATR%).
  Checklist    Jeff Sun: wait 30 min · < 4× ATR% above the 50-day · not into a falling
               200-day (≥ 3 ADR clear) · no earnings within 5 sessions · no biotech.
               Kullamägi: stop no wider than 1 ADR. Bonde: ≥ 4% up on volume above yesterday's.
               Market: the regime as of yesterday; SPY > 4× ATR% above its 50-day is shown as
               information only (the user dropped Jeff's brake 11/2026: brake days weren't worse).
  Trade        entry = price now, or the trigger as a buy-stop if it hasn't triggered;
               stop = low of day; shares = equity × risk% ÷ (entry − stop), capped at
               ``max_position_pct`` of equity; 3-stop tranches (⅓ each at entry − ⅓R, − ⅔R, LoD).

Ranking: status, then hard-rule flags, then ``entry_score`` = equal-weight average of
tightness (LoD distance vs the 1-ADR limit: 0 → full, 1 ADR → none), RVOL (1× → 0, 3×+ →
full) and the setup's final score. The equal weights are a starting choice, not fitted.

Data (all free, no login):
  * TradingView intraday bars (tvkit): 1-minute for the session (price, ORH, LoD) and
    5-minute for ~65 sessions (RVOL baseline). Anonymous TradingView intraday volume covers
    one venue only (~6–8% of consolidated volume, a steady share), so it is only ever compared
    with itself.
  * Yahoo live quote (yfinance, "Nasdaq Real Time Price") during the session: last price and
    the day's consolidated volume. Live RVOL = that volume ÷ (50-day average daily volume ×
    the share of a day normally traded by now). Replays use TradingView volume vs its own
    same-time average. ``rvol_source`` says which.
    Yahoo's own intraday bars are NOT used: their volumes carry bogus spikes (NVDA 11/23
    summed to 15× its real daily volume).
  * Daily bars: yfinance (3 years, consolidated). Sector / industry / exchange / next earnings:
    one TradingView screener call.
Every row carries ``last_bar`` and, live, ``bar_age_min``. Nothing is cached; each run writes
``runs/momentum/live/breakouts_<date>_<HHMM>.csv``. It sizes trades; it places no orders.

    .venv/bin/python -m agents.evaluator.momentum.breakouts --equity 100000             # watchlist
    .venv/bin/python -m agents.evaluator.momentum.breakouts NVDA PLTR --equity 100000
    .venv/bin/python -m agents.evaluator.momentum.breakouts NVDA --equity 100000 --date 2026-11-23 --at 10:45

    from agents.evaluator.momentum import breakouts
    df = breakouts.scan(["NVDA", "PLTR"], equity=100_000)
"""
from __future__ import annotations

import sys
from datetime import datetime, time as dtime

import numpy as np
import pandas as pd

from . import live
from . import scorecard as sc

NY = "America/New_York"
OPEN, OR_END, CLOSE = dtime(9, 30), dtime(10, 0), dtime(16, 0)

# ---- Jeff Sun's numbers (artifacts/Jeff_Sun_Process_Report.html §0, §5, §6) ----
RISK_PCT = 0.25            # % of equity risked per trade (he uses 0.15–0.25)
MAX_POSITION_PCT = 20.0    # position cap, % of equity (his 15–20%, ≤ 30%)
LOD_MAX_ATR = 0.6          # Jeff Sun's limit — no longer the gate (kept for the old replays)
LOD_MAX_ADR = 1.0          # the gate: entry at most 1 ADR above the low of day (user, 11/2026)
EXT_MAX_ATR = 4.0          # "extended" flag beyond 4× ATR% above the 50-day (SPY: information only)
SMA200_CLEAR_ADR = 3.0     # a falling 200-day needs ≥ 3 ADR of room above it
EARNINGS_SESSIONS = 5      # nothing with earnings within this many sessions
# ---- other settings ----
RVOL_MIN = 1.2             # the user's RVOL confirmation level
RVOL_SESSIONS = 50         # RVOL baseline (his "vs the 50-day average")
MIN_RVOL_SESSIONS = 10
KULLA_STOP_MAX_ADR = 1.0   # Kullamägi: stop no wider than about one ADR
BONDE_PCT = 4.0            # Bonde: 4% breakout on volume above yesterday's
RANGE_MIN_DAYS, RANGE_MAX_DAYS = 3, 7   # the range high looks back 3–7 sessions (user)
RANGE_TIGHT_ADR = 1.5      # "tight" = that window's high-to-low span ≤ 1.5 ADR (matched CDNA 11/23)
FRESH_BAR_MIN = 3.0       # live: latest TradingView bar opened longer ago than this → price from Yahoo's quote
ATR_N, ADR_N = 14, 20

STATUSES = ["BREAKOUT", "BREAKOUT – low RVOL", "Watch – buy-stop valid",
            "Pass – too far from LoD", "Watch – trigger too far from LoD",
            "Opening range forming", "No data"]


# ---------------------------------------------------------------- data
def _tv_bars(bars) -> pd.DataFrame:
    idx = pd.to_datetime([b.timestamp for b in bars], unit="s", utc=True).tz_convert(NY)
    df = pd.DataFrame({"Open": [b.open for b in bars], "High": [b.high for b in bars],
                       "Low": [b.low for b in bars], "Close": [b.close for b in bars],
                       "Volume": [b.volume for b in bars]}, index=idx)
    return df[~df.index.duplicated(keep="last")].sort_index()


def fetch_intraday(symbols: dict[str, str], one_min: bool) -> tuple[dict, dict]:
    """TradingView bars (tvkit, anonymous): ({ticker: 5-minute bars, ~65 sessions},
    {ticker: 1-minute bars, ~12 sessions — only if ``one_min``}). ``symbols`` maps
    ticker → "EXCHANGE:SYMBOL". Five tickers at a time."""
    import asyncio
    from tvkit.api.chart.ohlcv import OHLCV

    async def one(t, sym, sem):
        async with sem:
            try:
                async with OHLCV() as c:
                    five = _tv_bars(await c.get_historical_ohlcv(sym, "5", bars_count=5000))
                    one_ = _tv_bars(await c.get_historical_ohlcv(sym, "1", bars_count=5000)) if one_min else None
                return t, five, one_
            except Exception:  # noqa: BLE001 — that ticker shows "No data"
                return t, None, None

    async def go():
        sem = asyncio.Semaphore(5)
        return await asyncio.gather(*[one(t, s, sem) for t, s in symbols.items()])

    res = asyncio.run(go())
    return ({t: f for t, f, _ in res if f is not None and len(f)},
            {t: o for t, _, o in res if o is not None and len(o)})


def live_quotes(tickers: list[str]) -> dict[str, dict]:
    """Yahoo's live quote ("Nasdaq Real Time Price"): last price and the day's consolidated
    volume so far."""
    from concurrent.futures import ThreadPoolExecutor
    import yfinance as yf

    def q(t):
        try:
            fi = yf.Ticker(t).fast_info
            return t, {"price": float(fi["lastPrice"]), "volume": float(fi["lastVolume"])}
        except Exception:  # noqa: BLE001
            return t, None
    with ThreadPoolExecutor(8) as ex:
        return {t: v for t, v in ex.map(q, tickers) if v}


def screener_info(tickers: list[str]) -> pd.DataFrame:
    """Exchange, sector, industry, market cap and next earnings date (TradingView screener,
    one call)."""
    from ..market import context as mkt

    cols = ["name", "exchange", "sector", "industry", "market_cap_basic", "earnings_release_next_date",
            "relative_volume_intraday|5"]
    keep = ["exchange", "sector", "industry", "market_cap_basic", "next_earnings", "rvol_tv_10d"]
    try:
        _, d = mkt._scan([{"left": "name", "operation": "in_range",
                           "right": [t.replace("-", ".") for t in tickers]}], cols, 500)
    except Exception:  # noqa: BLE001 — the checklist just loses these columns
        return pd.DataFrame(columns=["name"] + keep).set_index("name")
    d = d.sort_values("market_cap_basic", ascending=False).drop_duplicates("name")
    d["name"] = d["name"].str.replace(".", "-", regex=False)
    d["next_earnings"] = pd.to_datetime(d.earnings_release_next_date, unit="s", errors="coerce").dt.date
    d["rvol_tv_10d"] = d["relative_volume_intraday|5"]     # TradingView's RVOL at time (10-day, 15-min delayed)
    return d.set_index("name")[keep]


# ---------------------------------------------------------------- measures
def _session(b: pd.DataFrame, day: pd.Timestamp) -> pd.DataFrame:
    x = b[b.index.normalize().tz_localize(None) == day]
    return x[(x.index.time >= OPEN) & (x.index.time < CLOSE)]


def _bars_today(b: pd.DataFrame, day: pd.Timestamp, T: pd.Timestamp, bar_min: int,
                live_now: bool) -> pd.DataFrame:
    """The session's bars known at clock time T (a live run keeps the forming bar)."""
    x = _session(b, day)
    return x[x.index < T] if live_now else x[x.index + pd.Timedelta(minutes=bar_min) <= T]


def volume_profile(five: pd.DataFrame, day: pd.Timestamp, T: pd.Timestamp,
                   n: int = RVOL_SESSIONS) -> dict:
    """From the last ``n`` prior full sessions' 5-minute bars (same feed as today's): the
    average volume traded by clock time T, the average day, and the median share of a day
    done by T."""
    x = five[five.index.normalize().tz_localize(None) < day]
    x = x[(x.index.time >= OPEN) & (x.index.time < CLOSE)]
    if not len(x):
        return {"sessions": 0}
    d = x.index.normalize()
    last_bar = pd.Series(x.index.time, index=x.index).groupby(d).max()
    full = last_bar[last_bar >= dtime(15, 55)].index[-n:]                      # skip half days
    x = x[x.index.normalize().isin(full)]
    if len(full) < min(MIN_RVOL_SESSIONS, n):
        return {"sessions": len(full)}
    clock = T.hour * 60 + T.minute + T.second / 60
    start = x.index.hour * 60 + x.index.minute
    w = np.clip((clock - start) / 5.0, 0, 1)                    # share of each bar before T
    by_t = (x.Volume * w).groupby(x.index.normalize()).sum()
    day_tot = x.Volume.groupby(x.index.normalize()).sum()
    return {"sessions": len(full), "avg_by_t": by_t.mean(), "avg_day": day_tot.mean(),
            "share_by_t": float((by_t / day_tot).median())}


def daily_measures(px: pd.DataFrame) -> dict:
    """ATR / ADR / averages / VARS inputs as of the last bar of ``px`` (= yesterday)."""
    h, l, c = px.High, px.Low, px.Close
    pc = c.shift(1)
    tr = np.maximum(h - l, np.maximum((h - pc).abs(), (l - pc).abs()))
    atr = tr.rolling(ATR_N).mean().iloc[-1]
    s200 = c.rolling(200).mean()
    return {
        "prev_close": c.iloc[-1], "prev_volume": px.Volume.iloc[-1],
        "adv50": px.Volume.iloc[-50:].mean(), "adv10": px.Volume.iloc[-10:].mean(),
        "atr": atr, "atr_pct": atr / c.iloc[-1] * 100,
        "adr_pct_20": (h / l - 1).iloc[-ADR_N:].mean() * 100,
        "sma50": c.rolling(50).mean().iloc[-1], "sma200": s200.iloc[-1],
        "sma200_falling": bool(s200.iloc[-1] < s200.iloc[-21]) if len(s200.dropna()) > 21 else False,
        "ret_1m": (c.iloc[-1] / c.iloc[-22] - 1) * 100 if len(c) > 22 else np.nan,
        "ret_3m": (c.iloc[-1] / c.iloc[-64] - 1) * 100 if len(c) > 64 else np.nan,
    }


def range_high(px: pd.DataFrame, adr_d: float, days: int | None = None) -> tuple[int, float]:
    """(window, its highest high) of the recent range as of the last bar of ``px``.
    ``days`` fixes the window; otherwise the longest window of RANGE_MIN_DAYS–RANGE_MAX_DAYS
    sessions whose whole span (highest high − lowest low) is within RANGE_TIGHT_ADR × ADR —
    the top of the tight area. Falls back to RANGE_MIN_DAYS."""
    h, l = px.High, px.Low
    if days:
        return int(days), float(h.iloc[-int(days):].max())
    best = RANGE_MIN_DAYS
    for k in range(RANGE_MIN_DAYS, RANGE_MAX_DAYS + 1):
        if h.iloc[-k:].max() - l.iloc[-k:].min() <= RANGE_TIGHT_ADR * adr_d:
            best = k
    return best, float(h.iloc[-best:].max())


def _clip01(x):
    return float(np.clip(x, 0, 1)) if pd.notna(x) else np.nan


def _tv_symbol(t: str, info: pd.DataFrame) -> str:
    ex = info.at[t, "exchange"] if t in info.index and pd.notna(info.at[t, "exchange"]) else "NASDAQ"
    return f"{ex}:{t.replace('-', '.')}"


# ---------------------------------------------------------------- scan
def scan(tickers=None, *, equity: float, risk_pct: float = RISK_PCT,
         max_position_pct: float = MAX_POSITION_PCT, rvol_min: float = RVOL_MIN,
         range_days: int | None = None,
         date: str | None = None, at: str | None = None, write: bool = True) -> pd.DataFrame:
    """Breakout status and trade plan for ``tickers`` (default: watchlist.txt).

    ``date`` = a past session (default today, or the last session when the market is
    closed); ``at`` = a clock time "HH:MM" New York to replay that moment (default now
    during the session, else the close)."""
    tickers = list(dict.fromkeys(t.strip().upper().replace(".", "-")
                                 for t in (tickers or live.read_watchlist())))
    now = pd.Timestamp.now(tz=NY)
    today = now.normalize().tz_localize(None)
    day = pd.Timestamp(date).normalize() if date else today
    info = screener_info(tickers)
    symbols = {t: _tv_symbol(t, info) for t in tickers}
    symbols["SPY"] = "AMEX:SPY"

    one_min = (today - day).days <= 14            # TradingView keeps ~12 sessions of 1-minute bars
    five, one = fetch_intraday(symbols, one_min)
    if "SPY" not in five:
        raise RuntimeError("TradingView returned no bars (SPY) — network or tvkit problem")
    sessions = sorted({d.tz_localize(None) for d in five["SPY"].index.normalize()})
    if day not in sessions:                       # weekend / holiday / before the open
        earlier = [d for d in sessions if d <= day]
        if not earlier:
            raise ValueError(f"No TradingView 5-minute bars on or before {day.date()} "
                             "(they reach back ~65 sessions)")
        day = earlier[-1]
    live_now = not date and not at and day == today and OPEN <= now.time() < CLOSE
    if at:
        hh, mm = (int(v) for v in at.split(":"))
        T = pd.Timestamp(datetime.combine(day.date(), dtime(hh, mm))).tz_localize(NY)
    elif live_now:
        T = now
    else:
        T = pd.Timestamp(datetime.combine(day.date(), CLOSE)).tz_localize(NY)
    quotes = live_quotes(list(symbols)) if live_now else {}

    daily = live.fetch_recent(list(symbols), end=day)
    daily = {t: df[df.index < day] for t, df in daily.items() if len(df[df.index < day])}
    if not daily:
        raise RuntimeError("Yahoo returned no daily bars — check the tickers / network")
    S = max(df.index[-1] for df in daily.values())
    try:
        live.refresh_context(tickers, S)
    except Exception:  # noqa: BLE001 — the market_score columns may be stale; scores still run
        pass
    scored = pd.DataFrame([live.score_one(t, daily[t]) if t in daily and len(daily[t])
                           else {"ticker": t, "error": "no daily data"} for t in tickers])
    for c in live.LIVE_COLS:
        if c not in scored and c not in sc.SCORE_COLS:
            scored[c] = np.nan
    scored = sc.score(scored).set_index("ticker")

    spy_m = daily_measures(daily["SPY"]) if "SPY" in daily else {}
    spy_px = _price(five, one, quotes, "SPY", day, T, live_now, now)[0]
    spy_ext = ((spy_px / spy_m["sma50"] - 1) * 100 / spy_m["atr_pct"]) if spy_m and pd.notna(spy_px) else np.nan
    regime = _regime(S)

    rows = [_row(t, five, one, quotes, daily, scored, info, spy_m, day, T, live_now, now,
                 equity, risk_pct, max_position_pct, rvol_min, range_days) for t in tickers]
    out = pd.DataFrame(rows)
    for c in ("entry_score", "n_flags"):
        if c not in out:
            out[c] = np.nan
    out["status_rank"] = out.status.map({s: i for i, s in enumerate(STATUSES)})
    out = out.sort_values(["status_rank", "n_flags", "entry_score"],
                          ascending=[True, True, False], na_position="last").drop(columns="status_rank")
    out.insert(0, "rank", range(1, len(out) + 1))
    out.attrs.update({
        "session": str(day.date()), "as_of": T.strftime("%Y-%m-%d %H:%M %Z"), "live": live_now,
        "scores_as_of": str(S.date()), "regime": regime,
        "spy_ext_50ma_atr": round(float(spy_ext), 2) if pd.notna(spy_ext) else None,
        "spy_extended": bool(spy_ext > EXT_MAX_ATR) if pd.notna(spy_ext) else None,
        "settings": {"equity": equity, "risk_pct": risk_pct, "max_position_pct": max_position_pct,
                     "rvol_min": rvol_min, "lod_max_adr": LOD_MAX_ADR,
                     "range_days": range_days or f"adaptive {RANGE_MIN_DAYS}-{RANGE_MAX_DAYS} (≤ {RANGE_TIGHT_ADR:g} ADR)"},
    })
    if write:
        path = live.LIVE_DIR / f"breakouts_{day:%Y-%m-%d}_{T:%H%M}.csv"
        path.parent.mkdir(parents=True, exist_ok=True)
        out.round(3).to_csv(path, index=False, encoding="utf-8-sig")
        out.attrs["file"] = str(path)
    return out


def _price(five, one, quotes, t, day, T, live_now, now):
    """(price, today's bars, bar minutes, price source, bar age in minutes)."""
    b, n = (one[t], 1) if t in one and len(_session(one[t], day)) else (five.get(t), 5)
    if b is None:
        return np.nan, None, n, None, None
    x = _bars_today(b, day, T, n, live_now)
    if not len(x):
        return np.nan, x, n, None, None
    price, src, age = float(x.Close.iloc[-1]), "TradingView bar", None
    if live_now:
        age = round((now - x.index[-1]).total_seconds() / 60, 1)      # minutes since the last bar opened
        if age > FRESH_BAR_MIN and t in quotes:
            price, src = quotes[t]["price"], "Yahoo quote"
    return price, x, n, src, age


def _regime(S: pd.Timestamp) -> dict:
    try:
        from ..market import context as mkt
        ctx = mkt.market_context(str(S.date()), include_groups=False)
        return {"as_of": ctx["as_of"], "regime": ctx["regime"], "exposure": ctx["exposure"]}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


def _row(t, five, one, quotes, daily, scored, info, spy_m, day, T, live_now, now, equity,
         risk_pct, max_position_pct, rvol_min, range_days=None) -> dict:
    r = {"ticker": t}
    s = scored.loc[t] if t in scored.index else pd.Series(dtype=object)
    for k in ("final_score", "move_score", "base_score", "tightness_score", "support_score", "all_gates"):
        r[k] = s.get(k, np.nan)
    if t in info.index:
        r.update({"sector": info.at[t, "sector"], "industry": info.at[t, "industry"],
                  "next_earnings": info.at[t, "next_earnings"]})
    px = daily.get(t)
    price, x, bar_min, src, age = _price(five, one, quotes, t, day, T, live_now, now)
    if px is None or len(px) < 30 or x is None or not len(x) or pd.isna(price):
        return {**r, "status": "No data", "n_flags": 0}

    m = daily_measures(px)
    lod, hod = min(float(x.Low.min()), price), max(float(x.High.max()), price)
    orb = x[x.index.time < OR_END]
    orh, orl = float(orb.High.max()), float(orb.Low.min())
    or_done = T.time() >= OR_END
    E = pd.Timestamp(s.get("move_end")) if pd.notna(s.get("move_end", np.nan)) else px.index[-1]
    base_high = float(px.High.loc[E:].max())
    adr_d = m["adr_pct_20"] / 100 * m["prev_close"]
    rng_days, rng_high = range_high(px, adr_d, range_days)
    trigger = max(orh, rng_high)

    # ---- volume at time, vs the last 50 and the last 10 sessions ----
    # live = Yahoo's consolidated day volume ÷ (average daily volume × share of a day done by
    # now); replay = TradingView volume vs its own same-time average.
    tv_vol = float(x.Volume.sum())
    q = quotes.get(t) if live_now else None
    rv, vol_today, pct_day, rvol_src, n_sess = {}, np.nan, np.nan, None, None
    for n_, adv in ((RVOL_SESSIONS, m["adv50"]), (10, m["adv10"])):
        prof = volume_profile(five[t], day, T, n_) if t in five else {"sessions": 0}
        if q and prof.get("share_by_t"):
            rv[n_] = q["volume"] / (adv * prof["share_by_t"])
            if n_ == RVOL_SESSIONS:
                vol_today, rvol_src = q["volume"], "consolidated (Yahoo quote)"
                pct_day = vol_today / adv * 100
        elif prof.get("avg_by_t"):
            rv[n_] = tv_vol / prof["avg_by_t"]
            if n_ == RVOL_SESSIONS:
                vol_today = tv_vol / prof["avg_day"] * adv          # in consolidated-share units
                pct_day, rvol_src = tv_vol / prof["avg_day"] * 100, "TradingView bars"
        else:
            rv[n_] = np.nan
        if n_ == RVOL_SESSIONS:
            n_sess = prof.get("sessions")
    rvol, rvol10 = rv[RVOL_SESSIONS], rv[10]
    tv_screener = info.at[t, "rvol_tv_10d"] if live_now and t in info.index and "rvol_tv_10d" in info else np.nan

    atr = m["atr"]
    above = price > trigger
    entry = price if above else trigger                    # not triggered: a buy-stop at the trigger
    lod_atr = (entry - lod) / atr
    lod_adr = (entry - lod) / adr_d
    after_or = x[x.index.time >= OR_END]
    spy_1m = spy_m["ret_1m"] / spy_m["atr_pct"] if spy_m else np.nan
    spy_3m = spy_m["ret_3m"] / spy_m["atr_pct"] if spy_m else np.nan

    r.update({
        "price": price, "price_source": src, "chg_pct": (price / m["prev_close"] - 1) * 100,
        "orh": orh, "orl": orl, "range_days": rng_days, "range_high": rng_high,
        "trigger": trigger, "above_orh": price > orh, "above_range_high": price > rng_high,
        "high_7d": float(px.High.iloc[-RANGE_MAX_DAYS:].max()), "base_high": base_high, "move_end": E.date(),
        "room_to_7d_high_adr": (float(px.High.iloc[-RANGE_MAX_DAYS:].max()) - trigger) / adr_d,
        "room_to_base_high_adr": (base_high - trigger) / adr_d,
        "re_orh": bool(len(after_or) and (after_or.Low < orh).any() and price > orh),
        "lod": lod, "hod": hod, "lod_dist_atr": (price - lod) / atr, "lod_dist_adr": (price - lod) / adr_d,
        "rvol": rvol, "rvol_10d": rvol10, "rvol_tv_screener": tv_screener, "rvol_source": rvol_src,
        "pct_of_avg_day": pct_day, "rvol_sessions": n_sess,
        "atr_pct": m["atr_pct"], "adr_pct": m["adr_pct_20"],
        "ext_50ma_atr": (price / m["sma50"] - 1) * 100 / m["atr_pct"],
        "vars_1m": m["ret_1m"] / m["atr_pct"] - spy_1m, "vars_3m": m["ret_3m"] / m["atr_pct"] - spy_3m,
        "last_bar": x.index[-1].strftime("%H:%M"), "bar_age_min": age,
    })

    # ---- checklist (True = passes) ----
    ne = r.get("next_earnings")
    days_to_er = int(np.busday_count(day.date(), ne)) if pd.notna(ne) and ne >= day.date() else None
    ind = str(r.get("industry") or "")
    r.update({
        "c_after_30min": or_done,
        "c_lod_tight": lod_adr <= LOD_MAX_ADR,
        "c_rvol": bool(pd.notna(rvol) and rvol >= rvol_min),
        "c_not_extended": r["ext_50ma_atr"] < EXT_MAX_ATR,
        "c_clear_of_falling_200": not (m["sma200_falling"]
                                       and (price - m["sma200"]) / adr_d < SMA200_CLEAR_ADR),
        "c_no_earnings_5d": days_to_er is None or days_to_er > EARNINGS_SESSIONS,
        "c_not_biotech": "biotech" not in ind.lower(),
        "kulla_stop_within_adr": (entry - lod) / adr_d <= KULLA_STOP_MAX_ADR,
        "bonde_4pct_on_volume": bool(r["chg_pct"] >= BONDE_PCT and pd.notna(vol_today)
                                     and vol_today > m["prev_volume"]),
        "days_to_earnings": days_to_er,
    })
    hard = ["c_not_extended", "c_clear_of_falling_200", "c_no_earnings_5d", "c_not_biotech"]
    names = {"c_not_extended": "extended", "c_clear_of_falling_200": "into_falling_200",
             "c_no_earnings_5d": "earnings_5d", "c_not_biotech": "biotech"}   # what is WRONG, in words
    r["flags"] = ", ".join(names[k] for k in hard if not r[k])
    r["n_flags"] = sum(not r[k] for k in hard)

    # ---- status ----
    if not or_done:
        status = "Opening range forming"
    elif above:
        status = ("BREAKOUT" if r["c_rvol"] else "BREAKOUT – low RVOL") if r["c_lod_tight"] \
            else "Pass – too far from LoD"
    else:
        status = "Watch – buy-stop valid" if r["c_lod_tight"] else "Watch – trigger too far from LoD"
    r["status"] = status

    # ---- trade plan (entry now, or the buy-stop at the trigger) ----
    risk_ps = entry - lod
    r.update({"entry": entry, "entry_basis": "now" if above else "buy-stop at trigger",
              "stop": lod, "risk_per_share": risk_ps, "stop_pct": risk_ps / entry * 100,
              "lod_dist_atr_at_entry": lod_atr, "lod_dist_adr_at_entry": lod_adr})
    if risk_ps > 0 and equity:
        by_risk = int(equity * risk_pct / 100 // risk_ps)
        by_cap = int(equity * max_position_pct / 100 // entry)
        sh = min(by_risk, by_cap)
        r.update({"shares": sh, "position_usd": sh * entry, "position_pct": sh * entry / equity * 100,
                  "risk_usd": sh * risk_ps, "risk_pct_equity": sh * risk_ps / equity * 100,
                  "sized_by": "risk" if by_risk <= by_cap else f"{max_position_pct:g}% cap",
                  "stop_1": entry - risk_ps / 3, "stop_2": entry - 2 * risk_ps / 3, "stop_3": lod,
                  "shares_per_tranche": sh // 3})

    # ---- entry quality (equal weights — a starting choice, not fitted) ----
    parts = [_clip01(1 - lod_adr / LOD_MAX_ADR), _clip01((rvol - 1) / 2),
             _clip01(r["final_score"] / 100) if pd.notna(r["final_score"]) else 0.5]
    r["entry_score"] = round(100 * float(np.nanmean(parts)), 1)
    r["es_tightness"], r["es_rvol"], r["es_setup"] = (round(100 * p, 1) if pd.notna(p) else np.nan
                                                      for p in parts)
    return r


# ---------------------------------------------------------------- CLI
SHOW = ["rank", "ticker", "status", "flags", "price", "chg_pct", "orh", "range_days", "range_high",
        "trigger", "room_to_base_high_adr", "lod", "lod_dist_adr",
        "rvol", "rvol_10d", "pct_of_avg_day", "final_score", "entry_score", "entry", "stop", "stop_pct", "shares",
        "position_usd", "risk_usd", "last_bar"]


def main(argv: list[str]) -> None:
    def opt(name, cast=str, default=None):
        if name in argv:
            i = argv.index(name)
            v = argv[i + 1]
            del argv[i:i + 2]
            return cast(v)
        return default
    equity = opt("--equity", float)
    if not equity:
        sys.exit("--equity is required (your account size in $)")
    kw = dict(risk_pct=opt("--risk", float, RISK_PCT), max_position_pct=opt("--maxpos", float, MAX_POSITION_PCT),
              rvol_min=opt("--rvol", float, RVOL_MIN), date=opt("--date"), at=opt("--at"),
              range_days=opt("--range-days", int))
    wl = opt("--watchlist")
    tickers = [a for a in argv if not a.startswith("--")] or live.read_watchlist(wl or live.WATCHLIST)
    df = scan(tickers, equity=equity, **kw)
    a = df.attrs
    print(f"Session {a['session']} as of {a['as_of']}{' (live)' if a['live'] else ''} · scores as of "
          f"{a['scores_as_of']} · regime: {a['regime'].get('regime')} — {a['regime'].get('exposure')} · "
          f"SPY {a['spy_ext_50ma_atr']}× ATR from 50-day{' (extended — information only)' if a['spy_extended'] else ''}")
    with pd.option_context("display.width", 250, "display.max_columns", 40, "display.max_rows", 200):
        print(df[[c for c in SHOW if c in df]].round(2).to_string(index=False))
    print(f"→ {a.get('file')}")


if __name__ == "__main__":
    main(sys.argv[1:])
