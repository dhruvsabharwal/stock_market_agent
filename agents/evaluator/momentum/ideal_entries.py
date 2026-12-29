"""Ideal-entry oracle — label, IN HINDSIGHT, the days that were great entries.

This is the ANSWER KEY, not a strategy: it deliberately looks forward to decide
whether a day *was* a good entry, so we can study what the stock looked like
(as of that day, leak-free) when it was. Never feed these labels into a live
decision.

A day D is an ideal entry when, all three:

  1. **Entry within ``max_entry_adr`` of the day's low** — the entry price is
     ``low_D + max_entry_adr × ADR$`` (ADR known before D's open: the trailing
     ``adr_window`` ADR% as of D−1, times D−1's close), capped at ``high_D``
     (price must have traded there). That is the WORST price the rule allows,
     so the label is conservative.
  2. **Stop = the day's low** (``low_D``). Optionally widened with
     ``min_stop_adr``: stop = min(low_D, entry − min_stop_adr × ADR$), for when a
     same-day low is noise-tight (NVDA's LoD stop is often ~1.3%).
  3. **Target hit before the stop** — from D+1, price reaches
     ``entry × (1 + target_pct/100)`` within ``horizon`` trading days without
     any low touching the stop. A day that touches both counts as STOPPED
     (daily bars can't tell which came first).

Successful days cluster (a run usually offers several adjacent entries), so
they are grouped into episodes — a new episode starts after more than
``episode_gap`` trading days without a success — and ONE entry per episode is
kept: the tightest stop (largest R for the same target), ties → earliest.

    from agents.evaluator.momentum import ideal_entries as ie
    from agents.evaluator.eval import viz
    book = ie.ideal_entries('NVDA', start='2019-01-01')
    viz.plot_ticker('NVDA', book, start='2023-01-01', label_trades=True)

The returned frame is trades-shaped (``ticker, entry_date, entry_price,
exit_date, exit_price, return_pct, peak_return_pct, days_held``) so
``viz.plot_ticker`` draws it directly: ▲ = the ideal entry, ▼ = the day the
target was hit.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data import store

DEFAULT_TICKERS = ["NVDA", "TSLA", "PLTR", "APP", "HOOD", "CRWD", "ANET", "SMCI",
                   "MSTR", "CVNA", "VST", "CEG", "CELH", "ENPH", "AXON"]


def label_days(px: pd.DataFrame, *, target_pct: float = 20.0, horizon: int = 25,
               max_entry_adr: float = 0.5, adr_window: int = 20,
               peak_horizon: int = 60, min_stop_adr: float | None = None,
               min_dollar_volume: float = 500_000,
               min_price: float = 5.0) -> pd.DataFrame:
    """Every day of ``px`` with its hindsight outcome. One row per bar.

    ``outcome``: ``hit`` (target before stop) / ``stopped`` / ``timeout`` (neither
    within ``horizon``) / None (not eligible: warm-up, illiquid, sub-``min_price``).
    ``peak_return_pct`` = best high from D+1 until the stop or ``peak_horizon``
    bars — how far the move actually ran, for context only.
    """
    px = px.sort_index()
    o, h, l, c, v = (px[k].to_numpy(float) for k in ("Open", "High", "Low", "Close", "Volume"))
    n = len(px)
    # everything the entry rule uses is known before D's open (as of D-1)
    adr_prev = ((px["High"] / px["Low"]).rolling(adr_window).mean() - 1).shift(1).to_numpy() * 100
    dv_prev = (px["Close"] * px["Volume"]).rolling(20).mean().shift(1).to_numpy()
    c_prev = np.r_[np.nan, c[:-1]]

    rows = []
    for d in range(n):
        rec = {"date": px.index[d], "adr_pct": adr_prev[d], "outcome": None}
        ok = (np.isfinite(adr_prev[d]) and np.isfinite(dv_prev[d])
              and dv_prev[d] >= min_dollar_volume and c_prev[d] >= min_price)
        if not ok or d + 1 >= n:
            rows.append(rec)
            continue
        adr_dollar = adr_prev[d] / 100 * c_prev[d]
        entry = min(l[d] + max_entry_adr * adr_dollar, h[d])
        stop = l[d]
        if min_stop_adr is not None:
            stop = min(stop, entry - min_stop_adr * adr_dollar)
        target = entry * (1 + target_pct / 100)
        outcome, k_hit, mae = "timeout", None, 0.0
        for k in range(d + 1, min(d + 1 + horizon, n)):
            if l[k] <= stop:
                outcome = "stopped"
                break
            mae = min(mae, (l[k] / entry - 1) * 100)
            if h[k] >= target:
                outcome, k_hit = "hit", k
                break
        peak, k_peak = entry, d
        for k in range(d + 1, min(d + 1 + peak_horizon, n)):
            if l[k] <= stop:
                break
            if h[k] > peak:
                peak, k_peak = h[k], k
        rec.update({
            "entry_price": entry, "stop": stop,
            "stop_dist_pct": (entry / stop - 1) * 100 if stop > 0 else np.nan,
            "entry_from_low_adr": (entry - l[d]) / adr_dollar if adr_dollar > 0 else np.nan,
            "outcome": outcome,
            "hit_date": px.index[k_hit] if k_hit is not None else pd.NaT,
            "days_to_target": (k_hit - d) if k_hit is not None else np.nan,
            "mae_before_target_pct": mae if k_hit is not None else np.nan,
            "peak_return_pct": (peak / entry - 1) * 100,
            "days_to_peak": k_peak - d,
        })
        rows.append(rec)
    return pd.DataFrame(rows).set_index("date")


def ideal_entries(ticker: str, *, start=None, end=None, target_pct: float = 20.0,
                  horizon: int = 25, max_entry_adr: float = 0.5, episode_gap: int = 5,
                  **label_kw) -> pd.DataFrame:
    """One ideal entry per episode for ``ticker`` in [start, end] — trades-shaped
    for ``viz.plot_ticker``. Labels use the full cached history (forward bars
    past ``end`` are allowed to resolve an outcome); only entry dates are windowed.
    """
    px = store.load(ticker)
    lab = label_days(px, target_pct=target_pct, horizon=horizon,
                     max_entry_adr=max_entry_adr, **label_kw)
    if start is not None:
        lab = lab[lab.index >= pd.Timestamp(start)]
    if end is not None:
        lab = lab[lab.index <= pd.Timestamp(end)]
    pos = pd.Series(np.arange(len(px)), index=px.sort_index().index)
    hits = lab[lab["outcome"] == "hit"].copy()
    if hits.empty:
        return _empty()
    hits["bar"] = pos.reindex(hits.index).to_numpy()
    hits["episode"] = (hits["bar"].diff().fillna(episode_gap + 1) > episode_gap).cumsum()

    out = []
    for ep, g in hits.groupby("episode"):
        best = g.sort_values(["stop_dist_pct", "bar"]).iloc[0]
        out.append({
            "ticker": ticker,
            "entry_date": best.name,
            "entry_price": round(best["entry_price"], 4),
            "exit_date": best["hit_date"],
            "exit_price": round(best["entry_price"] * (1 + target_pct / 100), 4),
            "return_pct": target_pct,
            "peak_return_pct": round(best["peak_return_pct"], 1),
            "days_held": int(best["days_to_target"]),
            "stop": round(best["stop"], 4),
            "stop_dist_pct": round(best["stop_dist_pct"], 2),
            "adr_pct": round(best["adr_pct"], 2),
            "r_to_target": round(target_pct / best["stop_dist_pct"], 1)
                           if best["stop_dist_pct"] > 0 else np.nan,
            "mae_before_target_pct": round(best["mae_before_target_pct"], 2),
            "episode": int(ep),
            "episode_first_day": g.index[0],
            "episode_last_day": g.index[-1],
            "episode_hit_days": len(g),
        })
    return pd.DataFrame(out)


def ideal_entries_many(tickers=DEFAULT_TICKERS, **kw) -> pd.DataFrame:
    """``ideal_entries`` pooled over ``tickers``."""
    books = [ideal_entries(t, **kw) for t in tickers]
    books = [b for b in books if len(b)]
    return pd.concat(books, ignore_index=True) if books else _empty()


def outcome_summary(tickers=DEFAULT_TICKERS, *, start=None, end=None, **label_kw) -> pd.DataFrame:
    """Per-ticker share of eligible days that were hit / stopped / timeout — how
    rare an ideal entry is, before any clustering."""
    rows = []
    for t in tickers:
        lab = label_days(store.load(t), **label_kw)
        if start is not None:
            lab = lab[lab.index >= pd.Timestamp(start)]
        if end is not None:
            lab = lab[lab.index <= pd.Timestamp(end)]
        e = lab[lab["outcome"].notna()]
        vc = e["outcome"].value_counts()
        rows.append({"ticker": t, "eligible_days": len(e),
                     **{f"{k}_pct": round(100 * vc.get(k, 0) / max(len(e), 1), 1)
                        for k in ("hit", "stopped", "timeout")},
                     "median_adr_pct": round(e["adr_pct"].median(), 2)})
    return pd.DataFrame(rows)


def _empty() -> pd.DataFrame:
    return pd.DataFrame(columns=["ticker", "entry_date", "entry_price", "exit_date",
                                 "exit_price", "return_pct", "peak_return_pct", "days_held"])
