"""Consolidation-first setups — find the base, THEN check the entry and outcome.

Runs on the every-day snapshot (``momentum/daily_snapshot.py``), so every column
is an EXISTING feature evaluated at the close of a candidate setup day S. The
draft filter (each condition kept as its own column so you can see what kills
what):

  * ``c_weekly``      — ``weekly_trend_state`` in {uptrend, basing}
  * ``c_adr``         — ``adr_pct >= 3``
  * ``c_cont_base``   — ``trend_state == 'basing'`` AND ``prev_trend_state == 'uptrend'``
                        (a pause that followed an uptrend, not a bottoming base)
  * ``c_contraction`` — ``vcp_contracting`` (Minervini legs) OR
                        ``vcp_tight_swing_adr_long >= 80`` (range unusually quiet
                        for THIS stock — the Kullamägi-style read)
  * ``c_volume``      — ``base_vol_ratio < 1`` (box volume below its trailing average)
  * ``c_tight_day``   — ``day_before_range_pct / adr_pct <= 0.6`` (S itself was tight)
  * ``c_liquid``      — 20d avg $ volume >= 500k and close >= $5

Entry on D = S+1 (only the outcome uses bars after S):
  buy-stop at ``high_S``; fill = max(open_D, high_S) if ``high_D`` reaches it;
  valid only if (fill − low_D) <= ``max_entry_adr`` × ADR$ (ADR as of S); stop =
  low_D; then +``target_pct`` within ``horizon`` bars before the stop = hit (a day
  touching both counts as stopped). Daily bars can't tell whether D's low printed
  before or after the fill — an approximation the intraday layer can tighten later.

    from agents.evaluator.momentum import consolidation_setups as cs
    panel = cs.load_panel()                 # cached every-day snapshot, 15 tickers
    setups = cs.apply_filter(panel)         # adds c_* columns + `setup`
    trades = cs.first_entry_per_episode(cs.evaluate_entries(setups[setups.setup]))
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..data import store
from .daily_snapshot import collect_daily_snapshot
from .ideal_entries import DEFAULT_TICKERS

RUNS = Path(__file__).resolve().parents[1] / "runs" / "momentum"
PANEL_PATH = RUNS / "daily_snapshot_15.parquet"

CONDITIONS = ["c_liquid", "c_weekly", "c_adr", "c_cont_base", "c_contraction",
              "c_volume", "c_tight_day"]


def load_panel(tickers=DEFAULT_TICKERS, *, start="2019-01-01", path=PANEL_PATH,
               rebuild: bool = False) -> pd.DataFrame:
    """The every-day snapshot for ``tickers``, cached to ``path`` (parquet)."""
    path = Path(path)
    if path.exists() and not rebuild:
        return pd.read_parquet(path)
    panel = pd.concat([collect_daily_snapshot(t, start=start) for t in tickers],
                      ignore_index=True)
    panel.to_parquet(path)
    return panel


def apply_filter(panel: pd.DataFrame, *, min_adr: float = 3.0, min_tight_score: float = 80.0,
                 max_base_vol_ratio: float = 1.0, max_tight_day_adr: float = 0.6,
                 min_dollar_volume: float = 500_000, min_price: float = 5.0) -> pd.DataFrame:
    """Add one boolean column per condition plus ``setup`` (all of them)."""
    p = panel.copy()
    p["c_liquid"] = (p["avg_dollar_vol_20d"] >= min_dollar_volume) & (p["close"] >= min_price)
    p["c_weekly"] = p["weekly_trend_state"].isin(["uptrend", "basing"])
    p["c_adr"] = p["adr_pct"] >= min_adr
    p["c_cont_base"] = (p["trend_state"] == "basing") & (p["prev_trend_state"] == "uptrend")
    p["c_contraction"] = (p["vcp_contracting"] == True) | (  # noqa: E712 — None-safe
        p["vcp_tight_swing_adr_long"] >= min_tight_score)
    p["c_volume"] = p["base_vol_ratio"] < max_base_vol_ratio
    p["tight_day_adr"] = p["day_before_range_pct"] / p["adr_pct"]
    p["c_tight_day"] = p["tight_day_adr"] <= max_tight_day_adr
    p["setup"] = p[CONDITIONS].fillna(False).all(axis=1)
    return p


def funnel(p: pd.DataFrame) -> pd.DataFrame:
    """Cumulative day counts per ticker as each condition is added, in order."""
    rows = {}
    m = pd.Series(True, index=p.index)
    rows["all_days"] = p.groupby("ticker").size()
    for c in CONDITIONS:
        m = m & p[c].fillna(False)
        rows[f"+{c[2:]}"] = p[m].groupby("ticker").size()
    return pd.DataFrame(rows).fillna(0).astype(int)


def evaluate_entries(setups: pd.DataFrame, *, target_pct: float = 20.0, horizon: int = 25,
                     max_entry_adr: float = 0.5) -> pd.DataFrame:
    """For each setup day S, try the S+1 entry and record what happened.

    ``status``: ``no_trigger`` (D never took out high_S) / ``too_extended`` (fill
    more than ``max_entry_adr`` ADR above D's low) / ``hit`` / ``stopped`` /
    ``timeout`` / ``no_data``."""
    out = []
    for tk, g in setups.groupby("ticker"):
        px = store.load(tk).sort_index()
        pos = {d: i for i, d in enumerate(px.index)}
        o, h, l, c = (px[k].to_numpy(float) for k in ("Open", "High", "Low", "Close"))
        for _, r in g.iterrows():
            s = pos.get(pd.Timestamp(r["date"]))
            rec = {"ticker": tk, "setup_date": pd.Timestamp(r["date"]), "status": "no_data"}
            if s is None or s + 1 >= len(px):
                out.append(rec)
                continue
            d = s + 1
            trig = h[s]
            rec.update(entry_date=px.index[d], trigger=trig)
            if h[d] < trig:
                rec["status"] = "no_trigger"
                out.append(rec)
                continue
            fill = max(o[d], trig)
            adr_dollar = r["adr_pct"] / 100 * c[s]
            rec.update(entry_price=fill, stop=l[d],
                       entry_from_low_adr=(fill - l[d]) / adr_dollar if adr_dollar > 0 else np.nan,
                       stop_dist_pct=(fill / l[d] - 1) * 100 if l[d] > 0 else np.nan)
            if rec["entry_from_low_adr"] > max_entry_adr:
                rec["status"] = "too_extended"
                out.append(rec)
                continue
            stop, target = l[d], fill * (1 + target_pct / 100)
            status, k_end, exit_px = "timeout", min(d + horizon, len(px) - 1), None
            peak = fill
            for k in range(d + 1, min(d + 1 + horizon, len(px))):
                if l[k] <= stop:
                    status, k_end, exit_px = "stopped", k, min(o[k], stop)
                    break
                peak = max(peak, h[k])
                if h[k] >= target:
                    status, k_end, exit_px = "hit", k, target
                    break
            if exit_px is None:
                exit_px = c[k_end]
            rec.update(status=status, exit_date=px.index[k_end], exit_price=exit_px,
                       return_pct=(exit_px / fill - 1) * 100, days_held=k_end - d,
                       peak_return_pct=(peak / fill - 1) * 100)
            out.append(rec)
    return pd.DataFrame(out)


def first_entry_per_episode(entries: pd.DataFrame, *, episode_gap: int = 5) -> pd.DataFrame:
    """Group setup days into episodes (> ``episode_gap`` trading days apart = new
    episode, per ticker) and keep the FIRST valid entry (hit/stopped/timeout) of
    each. Trades-shaped for ``viz.plot_ticker``. Episodes with no valid entry are
    dropped; see ``episode_summary`` for those."""
    e = _with_episodes(entries, episode_gap)
    taken = e[e["status"].isin(["hit", "stopped", "timeout"])]
    return taken.groupby(["ticker", "episode"], as_index=False).first()


def episode_summary(entries: pd.DataFrame, *, episode_gap: int = 5) -> pd.DataFrame:
    """One row per episode: span, number of setup days, statuses seen, and the
    outcome of its first valid entry (if any)."""
    e = _with_episodes(entries, episode_gap)
    rows = []
    for (tk, ep), g in e.groupby(["ticker", "episode"]):
        valid = g[g["status"].isin(["hit", "stopped", "timeout"])]
        first = valid.iloc[0] if len(valid) else None
        rows.append({
            "ticker": tk, "episode": ep,
            "first_setup": g["setup_date"].min(), "last_setup": g["setup_date"].max(),
            "setup_days": len(g),
            "statuses": ", ".join(f"{k}:{v}" for k, v in g["status"].value_counts().items()),
            "entry_date": first["entry_date"] if first is not None else pd.NaT,
            "outcome": first["status"] if first is not None else "none",
            "return_pct": round(first["return_pct"], 1) if first is not None else np.nan,
            "peak_return_pct": round(first["peak_return_pct"], 1) if first is not None else np.nan,
        })
    return pd.DataFrame(rows)


def _with_episodes(entries: pd.DataFrame, episode_gap: int) -> pd.DataFrame:
    e = entries.sort_values(["ticker", "setup_date"]).copy()
    parts = []
    for tk, g in e.groupby("ticker"):
        idx = store.load(tk).sort_index().index
        bar = pd.Series(np.arange(len(idx)), index=idx).reindex(g["setup_date"]).to_numpy()
        g = g.assign(episode=(pd.Series(bar, index=g.index).diff().fillna(episode_gap + 1)
                              > episode_gap).cumsum())
        parts.append(g)
    return pd.concat(parts) if parts else e.assign(episode=pd.Series(dtype=int))
