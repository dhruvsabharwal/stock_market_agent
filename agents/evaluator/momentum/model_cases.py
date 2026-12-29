"""Model cases — prior performance → tightness → a tight day → a breakout day.

The pattern we want to be able to FIND before deciding how to trade it. No
pivot, no entry rule, no stop: just "was this the shape?". All context comes
from the every-day snapshot (``momentum/daily_snapshot.py``) as of the close of
the tight day S; the breakout day D = S+1 is read from prices (it is the
pattern's completion, so it is allowed to be "future" relative to S — this is a
labeler, not a trading rule).

  * ``c_liquid``    — 20d avg $ volume ≥ 500k, close ≥ $5
  * ``c_adr``       — ``adr_pct`` ≥ 3
  * ``c_perf``      — ret_1m ≥ 20 OR ret_3m ≥ 30 OR ret_6m ≥ 50
  * ``c_tight``     — ``vcp_contracting`` (Minervini legs) OR an ADR tightness
                      score ≥ 80 — swing (high/low) or closing spread, on the long
                      (15d/200d) or short (5d/50d) horizon. Closing counts because a
                      recent shakeout can keep the 15d high/low spread wide while
                      the closes have gone quiet (OKTA Jun-2026: swing 75, closing 83/96).
  * ``c_tight_day`` — S itself: |open→close body| ≤ 2% AND |close-to-close| ≤ 3%
                      (a small down day of ~2.5% still counts if its body is small —
                      APP 2024-08-28: body −1.0%, change −2.5%; MRNA 2019-12-02 with a
                      −2.7% body and a full-ADR range is not tight)
  * ``c_breakout``  — D: close-to-close ≥ 3% AND volume ≥ 1.1× its 10-day average
                      (≈ the base itself: "did volume expand vs the quiet base?".
                      Longer averages stay inflated for weeks after a high-volume
                      run — MRNA 2021-01-21 was 0.77× 50d, 1.02× 20d, 1.35× 10d)
                      (the opening-bar RVOL will be the real volume test later)
  * ``c_fresh``     — the breakout is the FIRST push out of the tight area, not a
                      continuation of one already under way: no ≥4% up day in the
                      ``prior_breakout_days`` bars just before S, AND S is not the
                      3rd straight up close adding up to ≥ ``streak_min_adr`` ADR
                      (APP 2023-12-15/12-19 were day-after continuations of the
                      12-13 / 12-15 breakouts; OKTA 2026-06-26's three tiny up days,
                      +1.9/+0.4/+0.6% = 0.46 ADR, are a drift, not a run — kept)

    from agents.evaluator.momentum import model_cases as mc
    p = mc.apply_rules(mc.load_panel())
    cases = mc.cases(p)
    viz.plot_ticker('CVLT', mc.as_trades(cases), start='2026-01-01')
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..data import store
from .consolidation_setups import load_panel as _load_panel
from .ideal_entries import DEFAULT_TICKERS

RUNS = Path(__file__).resolve().parents[1] / "runs" / "momentum"
EXAMPLE_TICKERS = ["MRNA", "OKTA", "CVLT", "P"]          # the user's own 2026 examples
TICKERS = DEFAULT_TICKERS + EXAMPLE_TICKERS
PANEL_PATH = RUNS / "daily_snapshot_19.parquet"

# The user's own reviewed cases, by BREAKOUT day.
GOOD_EXAMPLES = [
    ("MRNA", "2026-09-17"), ("OKTA", "2026-06-26"), ("CVLT", "2026-09-14"),
    ("P", "2026-09-17"), ("APP", "2024-08-29"), ("APP", "2024-09-11"),
    ("MRNA", "2021-01-21"), ("NVDA", "2024-01-08"), ("CVNA", "2019-04-02"),
    ("TSLA", "2020-01-30"), ("TSLA", "2020-08-12"),
    ("APP", "2021-11-09"), ("TSLA", "2020-05-29"), ("CVNA", "2024-10-22"),
    ("TSLA", "2020-11-17"), ("CVNA", "2019-04-26"), ("CELH", "2026-01-20"),
]
# The user's own words on a case, shown next to it in the review file.
EXAMPLE_NOTES = {
    ("APP", "2021-11-09"): "good, but earnings was next day",
    ("TSLA", "2020-11-17"): "very good, classic vcp - maybe qualifies for extra marks",
    ("CVNA", "2019-04-26"): "also good but very close to earnings; setup was good",
    ("CELH", "2026-01-20"): "nothing objectively wrong with the setup, but no momentum in the next 3 days",
}
WEAK_EXAMPLES = [
    ("OKTA", "2019-11-18"),   # rebound after a 34% drop, not a base
    ("MSTR", "2023-02-01"),   # bear-market bounce
    ("MRNA", "2020-11-25"),   # no base: one quiet day inside a run
    ("APP", "2023-12-15"),    # breakout already happened the day before
    ("APP", "2023-12-19"),
    ("MRNA", "2019-12-03"),   # day before was not tight
    ("MSTR", "2025-05-08"),   # calm rally, not a sideways base
]
CONDITIONS = ["c_liquid", "c_adr", "c_perf", "c_tight", "c_tight_day", "c_breakout", "c_fresh"]


def load_panel(*, rebuild: bool = False) -> pd.DataFrame:
    """Every-day snapshot for the 15 study tickers + the 4 example tickers."""
    return _load_panel(TICKERS, path=PANEL_PATH, rebuild=rebuild)


def add_price_fields(panel: pd.DataFrame, fwd: int = 20, rvol_window: int = 10) -> pd.DataFrame:
    """S's signed body / day change, D's day change / RVOL, and — for display
    only — what happened over the ``fwd`` bars after D's close."""
    parts = []
    for tk, g in panel.groupby("ticker"):
        px = store.load(tk).sort_index()
        c, v = px["Close"], px["Volume"]
        f = pd.DataFrame({
            "s_body_pct": (c - px["Open"]) / px["Open"] * 100,
            "s_chg_pct": c.pct_change() * 100,
            **{f"s_chg_lag{k}_pct": c.pct_change().shift(k) * 100 for k in (1, 2, 3, 4, 5)},
            "d_date": pd.Series(px.index, index=px.index).shift(-1),
            "d_chg_pct": (c.shift(-1) / c - 1) * 100,
            "d_rvol": v.shift(-1) / v.rolling(rvol_window).mean(),   # avg ends at S
            "d_close": c.shift(-1),
            "fwd_date": pd.Series(px.index, index=px.index).shift(-1 - fwd),
            f"fwd{fwd}_pct": (c.shift(-1 - fwd) / c.shift(-1) - 1) * 100,
            f"max{fwd}_pct": (px["High"][::-1].rolling(fwd, min_periods=1).max()[::-1]
                              .shift(-2) / c.shift(-1) - 1) * 100,
        }, index=px.index)
        parts.append(g.join(f, on="date"))
    return pd.concat(parts, ignore_index=True)


def apply_rules(panel: pd.DataFrame, *, min_adr: float = 3.0, min_tight_score: float = 80.0,
                tight_day_max_body_pct: float = 2.0, tight_day_max_chg_pct: float = 3.0,
                min_breakout_pct: float = 3.0,
                min_rvol: float = 1.1, prior_breakout_pct: float = 4.0,
                prior_breakout_days: int = 1, streak_days: int = 3,
                streak_min_adr: float = 1.0,
                min_dollar_volume: float = 500_000, min_price: float = 5.0) -> pd.DataFrame:
    """Add one boolean column per condition plus ``case`` (all of them)."""
    p = add_price_fields(panel) if "d_chg_pct" not in panel.columns else panel.copy()
    p["c_liquid"] = (p["avg_dollar_vol_20d"] >= min_dollar_volume) & (p["close"] >= min_price)
    p["c_adr"] = p["adr_pct"] >= min_adr
    p["c_perf"] = (p["ret_1m"] >= 20) | (p["ret_3m"] >= 30) | (p["ret_6m"] >= 50)
    via_vcp = p["vcp_contracting"] == True                       # noqa: E712 — None-safe
    via_long = ((p["vcp_tight_swing_adr_long"] >= min_tight_score)
                | (p["vcp_tight_closing_adr_long"] >= min_tight_score))
    via_short = ((p["vcp_tight_swing_adr"] >= min_tight_score)
                 | (p["vcp_tight_closing_adr"] >= min_tight_score))
    p["c_tight"] = via_vcp | via_long | via_short
    p["tight_via"] = [",".join(n for n, f in (("vcp", a), ("adr_long", b), ("adr_short", c)) if f)
                      for a, b, c in zip(via_vcp, via_long, via_short)]
    p["c_tight_day"] = (p["s_body_pct"].abs() <= tight_day_max_body_pct) & \
                       (p["s_chg_pct"].abs() <= tight_day_max_chg_pct)
    p["c_breakout"] = (p["d_chg_pct"] >= min_breakout_pct) & (p["d_rvol"] >= min_rvol)
    lags = [f"s_chg_lag{k}_pct" for k in range(1, prior_breakout_days + 1)]
    no_prior = (p[lags].max(axis=1) < prior_breakout_pct) if lags else True
    streak = ["s_chg_pct"] + [f"s_chg_lag{k}_pct" for k in range(1, streak_days)]
    up_streak = ((p[streak] > 0).all(axis=1)         # S and the days before it all closed up
                 & (p[streak].sum(axis=1) >= streak_min_adr * p["adr_pct"]))
    p["c_fresh"] = no_prior & ~up_streak
    p["case"] = p[CONDITIONS].fillna(False).all(axis=1)
    return p


def funnel(p: pd.DataFrame) -> pd.DataFrame:
    """Cumulative day counts per ticker as each condition is added, in order."""
    rows = {"all_days": p.groupby("ticker").size()}
    m = pd.Series(True, index=p.index)
    for c in CONDITIONS:
        m = m & p[c].fillna(False)
        rows[f"+{c[2:]}"] = p[m].groupby("ticker").size()
    return pd.DataFrame(rows).fillna(0).astype(int)


def cases(p: pd.DataFrame) -> pd.DataFrame:
    """The matching (S, D) pairs with the columns worth reading."""
    cols = ["ticker", "date", "d_date", "d_chg_pct", "d_rvol", "s_body_pct", "s_chg_pct",
            "tight_via", "vcp_tight_swing_adr_long", "vcp_tight_closing_adr_long",
            "vcp_tight_swing_adr", "vcp_tight_closing_adr", "vcp_contracting_run",
            "adr_pct", "ret_1m", "ret_3m", "ret_6m", "ret_12m", "pct_from_252d_high",
            "weekly_trend_state", "trend_state", "stuck_below_resistance",
            "fwd20_pct", "max20_pct", "d_close", "fwd_date"]
    return (p.loc[p["case"], cols].rename(columns={"date": "tight_day", "d_date": "breakout_day"})
            .sort_values(["ticker", "tight_day"]).reset_index(drop=True))


def as_trades(c: pd.DataFrame) -> pd.DataFrame:
    """Cases shaped for ``viz.plot_ticker``: ▲ = breakout-day close, ▼ = 20 bars
    later (display only — how the shape played out, not a trade rule)."""
    t = c.dropna(subset=["breakout_day"]).copy()
    t["entry_date"], t["entry_price"] = t["breakout_day"], t["d_close"]
    t["exit_date"] = t["fwd_date"].fillna(t["breakout_day"])
    t["return_pct"] = t["fwd20_pct"].fillna(0.0)
    t["exit_price"] = t["entry_price"] * (1 + t["return_pct"] / 100)
    t["peak_return_pct"] = t["max20_pct"]
    t["days_held"] = np.where(t["fwd20_pct"].notna(), 20, 0)
    return t


SCORED_PATH = RUNS / "model_cases_scored.csv"
SCORE_GATES = ["c_liquid", "c_adr", "c_tight_day", "c_breakout", "c_fresh"]


def scored(p: pd.DataFrame, path=SCORED_PATH) -> pd.DataFrame:
    """Every tight-day → breakout pair that passes the hard gates (liquidity, ADR,
    tight day, breakout, fresh) — WITHOUT the performance and tightness rules —
    with all base measures and the three scores (``momentum/research/base_measures.py``),
    sorted by ``score_total``. ``in_current_list`` marks the pairs the current
    rules keep. ``fwd20_pct`` / ``max20_pct`` are what happened after the
    breakout: shown last, never part of a score."""
    from .research.base_measures import measures

    g = p[p[SCORE_GATES].fillna(False).all(axis=1)]
    parts = []
    for tk, rows in g.groupby("ticker"):
        m = measures(store.load(tk))
        parts.append(rows[["ticker", "date", "d_date", "d_chg_pct", "d_rvol", "case",
                           "fwd20_pct", "max20_pct"]].join(m, on="date"))
    out = pd.concat(parts).rename(columns={"date": "tight_day", "d_date": "breakout_day",
                                           "case": "in_current_list"})
    lead = ["ticker", "breakout_day", "tight_day", "score_total", "score_move",
            "score_tight", "score_support", "in_current_list"]
    tail = ["fwd20_pct", "max20_pct"]
    out = out[lead + [c for c in out.columns if c not in lead + tail] + tail]
    out = out.sort_values("score_total", ascending=False, na_position="last").reset_index(drop=True)
    tag = {(t, pd.Timestamp(d)): "good" for t, d in GOOD_EXAMPLES}
    tag.update({(t, pd.Timestamp(d)): "weak" for t, d in WEAK_EXAMPLES})
    out.insert(3, "user_example", [tag.get((t, pd.Timestamp(d)), "")
                                   for t, d in zip(out["ticker"], out["breakout_day"])])
    out["breakout_day"] = out["breakout_day"].dt.date
    out["tight_day"] = out["tight_day"].dt.date
    out.round(3).to_csv(path, index=False)
    return out
