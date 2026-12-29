"""Live scorecard — score the stocks you pass as of the latest FINISHED day.

The latest finished day is treated as the tight day S, and every score is
measured from bars up to and including S — the same ``scorecard`` rules as the
historical file, which never look past S either. The breakout hasn't happened
yet, so there is no breakout gate and no forward return.

Every stock you pass gets a row and all scores — nothing is filtered out. The
model-case gates (``model_cases.apply_rules``, same thresholds) are columns
instead, so near-misses stay visible:

    c_liquid     20-day avg $ volume ≥ 500k and close ≥ $5
    c_adr        ADR% ≥ 3
    c_tight_day  S: |open→close| ≤ 2% and |close-to-close| ≤ 3%
    c_fresh      no ≥4% up day just before S, and S isn't the 3rd straight up
                 close adding up to ≥ 1 ADR
    all_gates    all four

Data — one batched yfinance download of the last ``HISTORY_YEARS`` years (3 years
gives scores identical to full history on all 743 historical setups; 2 changed
3 of them). It's kept in memory: the price cache isn't touched, because
Yahoo's prices are split-adjusted as of the download and mixing them into an
older cache could break it after a split. Breadth (``data/breadth``), QQQ / IWM
and the stocks' group ETFs are refreshed in their caches first.

A bar dated today counts only after ``MARKET_CLOSE_NY`` New York time; before
that the last finished day is the previous session. Complete days only — no
intraday scoring yet.

Missing closes — Yahoo sometimes publishes a day's bar with open/high/low/volume
but no close for hours after the bell (its end-of-day job runs late). That close
is taken from the day's last 5-minute bar if it is the session's last bar (SPY's),
else Yahoo's official close from its quote data (``close_source`` = "5m bars" /
"Yahoo close", else "daily"; "cache" for ``offline``). ``stale`` = the stock's last bar is older than
the day being scored (no close anywhere yet, or no trading).

Output: ``runs/momentum/live/live_scores_<S>.csv``. The comment columns work like the
historical file's: your feedback there goes into the feedback log (source
"live", keyed on ticker + tight day), so it follows the setup into the
historical file if it breaks out.

    .venv/bin/python -m agents.evaluator.momentum.live                  # watchlist.txt
    .venv/bin/python -m agents.evaluator.momentum.live NVDA PLTR HOOD   # these stocks
    .venv/bin/python -m agents.evaluator.momentum.live --universe       # all_tickers.txt
    .venv/bin/python -m agents.evaluator.momentum.live NVDA --asof 2024-01-05   # a past day
    .venv/bin/python -m agents.evaluator.momentum.live NVDA --asof 2024-01-05 --offline  # from the cache, no network

    from agents.evaluator.momentum import live
    df = live.run(["NVDA", "PLTR"])
"""
from __future__ import annotations

import inspect as _inspect
import sys
import time
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from ..data import breadth, sectors, store
from ..strategy import benchmark_map
from . import feedback
from . import model_cases as mc
from . import scorecard as sc

LIVE_DIR = sc.RUNS / "live"
WATCHLIST = Path(__file__).resolve().parent / "watchlist.txt"
HISTORY_YEARS = 3
MARKET_CLOSE_NY = dtime(16, 30)
CHUNK = 200                       # tickers per yfinance batch download

# the model-case gate thresholds — read from apply_rules so they never drift
GATE = {k: v.default for k, v in _inspect.signature(mc.apply_rules).parameters.items()
        if v.default is not _inspect.Parameter.empty}
GATE_COLS = ["all_gates", "c_liquid", "c_adr", "c_tight_day", "c_fresh"]
INFO_COLS = ["close", "close_source", "avg_dollar_vol_20d", "s_body_pct", "s_chg_pct"]
LIVE_COLS = (["ticker", "tight_day", "stale"] + sc.SCORE_COLS + GATE_COLS + sc.REVIEW_COLS
             + INFO_COLS + sc.MEASURE_COLS + ["bars", "error"])


# ---------------------------------------------------------------- data
def last_finished_day(now: datetime | None = None) -> pd.Timestamp:
    """Today if New York is past ``MARKET_CLOSE_NY``, else yesterday (a bar dated
    after this is still forming)."""
    now = now or datetime.now(ZoneInfo("America/New_York"))
    d = pd.Timestamp(now.date())
    return d if now.time() >= MARKET_CLOSE_NY else d - pd.Timedelta(days=1)


def fetch_recent(tickers: list[str], end=None,
                 years: int = HISTORY_YEARS) -> dict[str, pd.DataFrame]:
    """{ticker: daily OHLCV} for the ``years`` years up to ``end`` (default today),
    batched; in memory only."""
    import yfinance as yf

    end = pd.Timestamp(end) if end is not None else pd.Timestamp.today().normalize()
    start = (end - pd.DateOffset(years=years, days=10)).strftime("%Y-%m-%d")
    stop = (end + pd.Timedelta(days=1)).strftime("%Y-%m-%d")      # yfinance's end is exclusive
    out, missing = {}, {}
    for i in range(0, len(tickers), CHUNK):
        chunk = tickers[i:i + CHUNK]
        raw = yf.download(chunk, start=start, end=stop, interval="1d", auto_adjust=False,
                          group_by="ticker", progress=False, threads=True)
        for t in chunk:
            try:
                df = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
            except KeyError:
                continue
            df = store.normalise(df)
            last = df.iloc[-1] if len(df) else None
            if last is not None and pd.isna(last.Close) and pd.notna(last.High) and pd.notna(last.Low):
                missing[t] = df.index[-1]          # Yahoo's bar has no close yet (see below)
            df = df[df.Close.notna() | (df.index == (missing.get(t, pd.NaT)))].copy()
            df["close_source"] = "daily"
            if len(df):
                out[t] = df
        if i + CHUNK < len(tickers):
            time.sleep(1.0)
    for t, (close, source) in fill_closes(missing).items():
        df = out[t]
        day = missing[t]
        df.loc[day, "Close"] = close
        if "Adj Close" in df:
            df.loc[day, "Adj Close"] = close
        df.loc[day, "close_source"] = source
    for t in missing:                              # no 5-minute data either: drop the bar
        if t in out and pd.isna(out[t].Close.iloc[-1]):
            out[t] = out[t].iloc[:-1]
    return out


SESSION_REF = "SPY"          # always trades the full session: its last 5-minute bar = the session's end
NY = "America/New_York"


def _bars_on(raw: pd.DataFrame, t: str, day: pd.Timestamp) -> pd.DataFrame:
    """One ticker's 5-minute bars on ``day`` (New York time), empty if none."""
    try:
        x = raw[t] if isinstance(raw.columns, pd.MultiIndex) else raw
    except KeyError:
        return pd.DataFrame()
    x = x.dropna(subset=["Close"])
    if not len(x):
        return x
    ny = x.index.tz_convert(NY) if x.index.tz is not None else x.index
    keep = ny.normalize().tz_localize(None) == day if x.index.tz is not None else ny.normalize() == day
    x = x[keep]
    x.index = ny[keep]
    return x


def session_closes(raw: pd.DataFrame, tickers: list[str], day: pd.Timestamp):
    """From one day's 5-minute download: the session's last bar time (SPY's; else the
    latest seen) and {ticker: close} for tickers whose last bar IS that bar — a
    ticker whose bars stop earlier (late data, or no trade at the end) is left out."""
    last = {t: _bars_on(raw, t, day) for t in tickers + [SESSION_REF]}
    ends = {t: x.index[-1] for t, x in last.items() if len(x)}
    if not ends:
        return None, {}
    session_end = ends.get(SESSION_REF, max(ends.values()))
    closes = {t: float(last[t]["Close"].iloc[-1]) for t in tickers
              if t in ends and ends[t] == session_end}
    return session_end, closes


def official_close(t: str, day: pd.Timestamp, session_end) -> float | None:
    """Yahoo's own regular-session close for ``day`` (its quote data: the price and
    time it stamps at the bell), if it was stamped at or after the session's end."""
    import yfinance as yf

    try:
        tk = yf.Ticker(t)
        tk.history(period="5d", interval="1d", auto_adjust=False)
        md = tk.history_metadata or {}
        price, ts = md.get("regularMarketPrice"), md.get("regularMarketTime")
        if price is None or ts is None:
            return None
        stamped = pd.Timestamp(ts, unit="s", tz="UTC").tz_convert(NY)
        bell = (session_end + pd.Timedelta(minutes=5)) if session_end is not None else None
        if stamped.normalize().tz_localize(None) != day or (bell is not None and stamped < bell):
            return None
        return float(price)
    except Exception:  # noqa: BLE001
        return None


def fill_closes(missing: dict[str, pd.Timestamp]) -> dict[str, tuple[float, str]]:
    """Closes for bars Yahoo published without one. Yahoo fills a day's daily close
    in a later end-of-day job — for some stocks hours after the bell — while the
    open/high/low/volume are already there. In order:
      1. the day's last 5-minute bar — only if it is the SESSION's last bar (the
         one SPY ends on: 15:55 normally, earlier on a half day), so a late or
         gappy intraday feed can't pass off a mid-afternoon price as the close;
      2. Yahoo's official close from its quote data, stamped at/after the bell;
      3. neither → left out (the bar is dropped; the stock shows ``stale``).
    Returns {ticker: (close, source)}."""
    import yfinance as yf

    out = {}
    by_day: dict[pd.Timestamp, list[str]] = {}
    for t, d in missing.items():
        by_day.setdefault(d, []).append(t)
    for day, tks in by_day.items():
        raw = yf.download(list(dict.fromkeys(tks + [SESSION_REF])), start=day.strftime("%Y-%m-%d"),
                          end=(day + pd.Timedelta(days=1)).strftime("%Y-%m-%d"),
                          interval="5m", auto_adjust=False, prepost=False,
                          group_by="ticker", progress=False, threads=True)
        session_end, closes = (session_closes(raw, tks, day)
                               if raw is not None and not raw.empty else (None, {}))
        for t in tks:
            if t in closes:
                out[t] = (closes[t], "5m bars")
            else:
                c = official_close(t, day, session_end)
                if c is not None:
                    out[t] = (c, "Yahoo close")
    return out


def _ends_before(df: pd.DataFrame | None, day: pd.Timestamp) -> bool:
    return df is None or not len(df) or df.index[-1] < day


def refresh_context(tickers: list[str], day: pd.Timestamp) -> None:
    """Make breadth, QQQ / IWM and the stocks' group ETFs reach ``day`` (the last
    trading day being scored) — each is re-fetched only if its cache ends before it."""
    def _series(name):
        try:
            return breadth.load(name)
        except FileNotFoundError:
            return None
    stale = [n for n in breadth.SERIES if _ends_before(_series(n), day)]
    if stale:
        for name, status in breadth.ingest(stale).items():
            if not status.startswith("ok"):
                print(f"breadth {name}: {status}")
    missing = [t for t in tickers if sectors.get(t) == (None, None)]
    if missing:
        sectors.ingest(missing, verbose=False)
        sectors.load_all(refresh=True)
    syms = {"QQQ", "IWM"} | {benchmark_map.resolve_cached(t) for t in tickers}
    for s in sorted(syms):
        if not _ends_before(sc._px(s), day):
            continue
        try:
            store.get(s, refresh=True)
        except Exception as e:  # noqa: BLE001
            print(f"context {s}: refresh failed ({e}) — using the cache")
    sc._px.cache_clear()
    sc._breadth.cache_clear()


# ---------------------------------------------------------------- scoring
def gates(px: pd.DataFrame, adr_pct: float) -> dict:
    """The model-case gates (all but the breakout) for S = the last bar of ``px``."""
    c, o = px.Close, px.Open
    chg = c.pct_change() * 100
    dv20 = (c * px.Volume).iloc[-20:].mean()
    body = (c.iloc[-1] - o.iloc[-1]) / o.iloc[-1] * 100
    lags = chg.iloc[-1 - GATE["prior_breakout_days"]:-1]
    streak = chg.iloc[-GATE["streak_days"]:]
    up_streak = bool((streak > 0).all() and streak.sum() >= GATE["streak_min_adr"] * adr_pct)
    r = {
        "close": c.iloc[-1], "avg_dollar_vol_20d": dv20,
        "s_body_pct": body, "s_chg_pct": chg.iloc[-1],
        "c_liquid": bool(dv20 >= GATE["min_dollar_volume"] and c.iloc[-1] >= GATE["min_price"]),
        "c_adr": bool(adr_pct >= GATE["min_adr"]),
        "c_tight_day": bool(abs(body) <= GATE["tight_day_max_body_pct"]
                            and abs(chg.iloc[-1]) <= GATE["tight_day_max_chg_pct"]),
        "c_fresh": bool((lags.max() if len(lags) else -np.inf) < GATE["prior_breakout_pct"]
                        and not up_streak),
    }
    r["all_gates"] = all(r[k] for k in GATE_COLS[1:])
    return r


def score_one(ticker: str, px: pd.DataFrame) -> dict:
    """One row: measures, market context and gates as of the last bar of ``px``."""
    S = px.index[-1]
    rec = {"ticker": ticker, "tight_day": S.date(), "bars": len(px),
           "close_source": px["close_source"].iloc[-1] if "close_source" in px else "cache"}
    try:
        m = sc.split_and_measure(px)
        rec.update(m)
        rec.update(sc.market_measures(ticker, S))
        rec.update(gates(px, m["adr_pct"]))
    except Exception as e:  # noqa: BLE001 — keep the row, say why it has no scores
        rec["error"] = f"{type(e).__name__}: {e}"
    return rec


def run(tickers=None, *, asof=None, offline: bool = False, out_path=None,
        refresh: bool = True) -> pd.DataFrame:
    """Score ``tickers`` (default: watchlist.txt) as of ``asof`` — default the latest
    finished day; a later day is pulled back to it. Prices are downloaded fresh,
    or with ``offline`` read from the price cache (no network at all). Writes the
    live review file (rows for other tickers already in that day's file are kept)."""
    tickers = list(dict.fromkeys(t.strip().upper() for t in (tickers or read_watchlist())))
    S = min(pd.Timestamp(asof), last_finished_day()) if asof is not None else last_finished_day()
    if offline:
        data = {}
        for t in tickers:
            try:
                data[t] = store.load(t).sort_index().loc[:S]
            except FileNotFoundError:
                pass
    else:
        data = {t: df.loc[:S] for t, df in fetch_recent(tickers, end=S).items()}
        last = max((df.index[-1] for df in data.values() if len(df)), default=None)
        if refresh and last is not None:
            refresh_context(tickers, last)

    rows = [score_one(t, data[t]) if t in data and len(data[t])
            else {"ticker": t, "error": "no price data"} for t in tickers]
    m = pd.DataFrame(rows)
    for c in LIVE_COLS:                       # a stock with no data still gets its row
        if c not in m and c not in sc.SCORE_COLS:
            m[c] = np.nan
    m = sc.score(m)
    m["user_example"] = ""
    m["my_comments"] = ""
    day = pd.to_datetime(m.tight_day).max()
    day = S if pd.isna(day) else day
    m["stale"] = pd.to_datetime(m.tight_day) < day     # last bar older than the scored day
    path = Path(out_path) if out_path else LIVE_DIR / f"live_scores_{day:%Y-%m-%d}.csv"

    added = feedback.harvest(path, generated=LIVE_COLS, source="live")
    if path.exists():                          # keep the day's other stocks from earlier runs
        prev = pd.read_csv(path, encoding="utf-8-sig")
        prev = prev[~prev.ticker.isin(m.ticker)]
        m = pd.concat([m, prev], ignore_index=True) if len(prev) else m
    for c in GATE_COLS:                        # merged rows can turn True/False into 1.0/0.0
        m[c] = m[c].map(lambda v: None if pd.isna(v) else bool(v)).astype(object)
    m, fields, _ = feedback.attach(m)
    out = m[sc.place_feedback(LIVE_COLS, fields)]
    out = out.sort_values("final_score", ascending=False, na_position="last").reset_index(drop=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    out.round(2).to_csv(path, index=False, encoding="utf-8-sig")
    out = out[out.ticker.isin(tickers)].reset_index(drop=True)
    stale = out[pd.to_datetime(out.tight_day) < day].ticker.tolist()
    print(f"{len(out)} stocks scored as of {day:%Y-%m-%d} → {path}"
          f"{f' | last bar older than that: {stale}' if stale else ''}"
          f" | feedback: {added} new/changed values logged")
    return out


def read_watchlist(path=WATCHLIST) -> list[str]:
    """Tickers from the watchlist file — one per line (or comma-separated); # comments."""
    text = Path(path).read_text()
    return [t for line in text.splitlines() for t in line.split("#")[0].replace(",", " ").split()]


def main(argv: list[str]) -> None:
    def opt(name):
        if name in argv:
            i = argv.index(name)
            v = argv[i + 1]
            del argv[i:i + 2]
            return v
        return None
    asof, wl, out = opt("--asof"), opt("--watchlist"), opt("--out")
    offline = "--offline" in argv
    universe = "--universe" in argv
    tickers = [a for a in argv if not a.startswith("--")]
    if universe:
        tickers = store.us_universe()
    elif not tickers:
        tickers = read_watchlist(wl or WATCHLIST)
    run(tickers, asof=asof, offline=offline, out_path=out)


if __name__ == "__main__":
    main(sys.argv[1:])
