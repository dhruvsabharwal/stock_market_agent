"""Market-breadth cache: % of US stocks above their 20/50/200-day averages.

These are Barchart's breadth indexes as served by TradingView — the "situational
awareness" reads (Bonde's "are breakouts working?"). Yahoo doesn't carry them, so
the fetch goes through ``tvkit`` (unofficial TradingView client, anonymous mode:
no login, no browser cookies; ≤5,000 daily bars per fetch ≈ 20 years).

    MMTW  Percent of Stocks Above 20-Day Average
    MMFI  Percent of Stocks Above 50-Day Average
    MMTH  Percent of Stocks Above 200-Day Average

Same pattern as ``store``: ``ingest`` is the only network step; ``load`` /
``load_all`` are cache-only and offline. One parquet per series under
``data/breadth_cache/<NAME>.parquet`` (columns Open/High/Low/Close, tz-naive
``Date`` index = the trading day).

Each ingest re-pulls the latest 5,000 bars and merges them over the cache (new
values win on overlapping days), so history older than the fetch window is kept.
Run during market hours and the last bar is still forming; the next ingest
overwrites it.

    .venv/bin/python -m agents.evaluator.data.breadth          # refresh all three
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

BREADTH_CACHE_DIR = Path(__file__).resolve().parent / "breadth_cache"

SERIES = {
    "MMTW": "INDEX:MMTW",   # % above 20-day
    "MMFI": "INDEX:MMFI",   # % above 50-day
    "MMTH": "INDEX:MMTH",   # % above 200-day
}

MAX_BARS = 5000             # tvkit anonymous-mode cap per fetch

_COLS = ["Open", "High", "Low", "Close"]


def cache_path(name: str) -> Path:
    return BREADTH_CACHE_DIR / f"{name.upper()}.parquet"


def fetch(name: str) -> pd.DataFrame:
    """Download the latest ``MAX_BARS`` daily bars for one series. No caching."""
    import asyncio

    from tvkit.api.chart.ohlcv import OHLCV  # lazy: only the fetch step needs it

    async def _pull():
        async with OHLCV() as client:
            return await client.get_historical_ohlcv(
                SERIES[name.upper()], "1D", bars_count=MAX_BARS)

    bars = asyncio.run(_pull())
    idx = pd.DatetimeIndex(pd.to_datetime([b.timestamp for b in bars], unit="s"))
    df = pd.DataFrame(
        {"Open": [b.open for b in bars], "High": [b.high for b in bars],
         "Low": [b.low for b in bars], "Close": [b.close for b in bars]},
        index=idx.normalize().rename("Date"))
    return df[~df.index.duplicated(keep="last")].sort_index()


def save(name: str, df: pd.DataFrame) -> Path:
    """Merge ``df`` over the cached series (new values win) and write it."""
    BREADTH_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = cache_path(name)
    if path.exists():
        old = pd.read_parquet(path)
        df = pd.concat([old[~old.index.isin(df.index)], df]).sort_index()
    df[_COLS].to_parquet(path)
    return path


def ingest(names=None) -> dict:
    """Refresh each series into the cache. Returns {name: status}."""
    out = {}
    for name in (names or SERIES):
        try:
            df = fetch(name)
            save(name, df)
            out[name] = f"ok ({len(df)} bars, {df.index[0].date()} -> {df.index[-1].date()})"
        except Exception as e:  # noqa: BLE001 — report and carry on with the others
            out[name] = f"failed ({type(e).__name__}: {e})"
    return out


def load(name: str, *, start=None, end=None) -> pd.DataFrame:
    """Cached OHLC for one series, optionally sliced to [start, end]."""
    path = cache_path(name)
    if not path.exists():
        raise FileNotFoundError(
            f"No cached breadth for {name!r} at {path}. "
            f"Run: .venv/bin/python -m agents.evaluator.data.breadth")
    df = pd.read_parquet(path)
    if start is not None:
        df = df[df.index >= pd.Timestamp(start)]
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    return df


def load_all(*, start=None, end=None) -> pd.DataFrame:
    """Daily closes of all series side by side (columns mmtw / mmfi / mmth)."""
    return pd.DataFrame({n.lower(): load(n, start=start, end=end)["Close"] for n in SERIES})


if __name__ == "__main__":
    for n, status in ingest().items():
        print(f"{n}: {status}")
