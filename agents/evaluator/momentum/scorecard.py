"""Setup scorecard — one row per candidate setup, four scores + a final score,
plus a market-context score shown alongside (not part of the final).

A candidate = a tight day S followed by a breakout day D (the model-case hard
gates: liquidity, ADR ≥ 3, tight day, breakout, fresh). Every measure is as of
the close of S (only bars up to S); D and the forward returns are shown for
review only and are never part of a score.

Move / base split — the LAST SWING on closing prices (no windows, no EMAs):
  * swings  = a zigzag on closes: price turns only after reversing by
              ``move_k`` × ADR% (ADR as of S). Closes, so a one-day spike can't
              make a fake swing; pullbacks smaller than that stay inside the leg.
  * start   = the last confirmed swing low — except when that low is a pullback
              INSIDE the previous leg's base (it held above the previous leg's start
              and price hasn't closed above the previous top since): then the
              previous leg's start
  * top     = the highest close from the start to S (needs no pullback after it)
  * end     = the first close from the start within ``allow_adr`` × ADR$ of the top
  * base    = every day after the end, up to S

Measures (raw columns in the file; prices are closes unless noted):
  move      — move_pct (start close → top close, the WHOLE move),
              pace_pct_per_day (explosiveness: compounded %/day over the move's
                last ``RECENT_DAYS`` days — the whole move if shorter; a slow
                grind that accelerates late isn't marked down for its slow start;
                ``pace_whole_pct_per_day`` = the whole move's, a column only),
              vs_200sma_pct (S's close vs its 200-day SMA — the long-term trend),
              linearity (net close move ÷ sum of |daily moves|, 1 = straight
              line); move_adr_pct (the move's average daily high/low range) and
              move_adr_recent_pct (the same over its last ``RECENT_DAYS`` days)
              are columns only
  base      — base_depth (share of the move the base gave back at its low; lower
              is better), base_days (days from the move's end to S),
              higher_lows (Kullamägi's "higher lows"): swing lows = the move's
                start + any low that is the lowest of ``SWING_N`` days either side
                (the newest days count if they undercut the last swing low). Each
                swing low IN THE BASE is compared with the swing low before it —
                which may sit in the move — in ADRs; that step scores
                100/(1+e^−step) (equal 50, +1 ADR 73, −1 ADR 27) and the base
                averages them. No swing low in the base → no value (skipped).
                ``higher_lows_steps`` lists each step (date: ADRs).
  tightness — lower = tighter for all five:
              base_vs_move_adr (base ADR ÷ move ADR),
              last3_vs_move_adr (last 3 days' ADR ÷ move ADR),
                — "move ADR" here = the more volatile of the whole move and its
                last ``RECENT_DAYS`` days, so a quiet early grind doesn't make a
                normal base look loose (GMAB 11/2026)
              base_contraction (the base split by time into thirds — halves for a
                4–5 day base, none under 4: the last part's span (highest high ÷
                lowest low − 1) ÷ the first part's — are the swings shrinking?),
              last3_vs_base_adr (last 3 days' ADR ÷ the base's — tightening into S?),
              tight_day_vs_adr (S's high/low range ÷ 20-day ADR)
  support   — BOUNCES (Kullamägi: the pullbacks in the base find a RISING MA and hold).
              A bounce = a swing low in the base (at least the last 5 days; the lowest
              low of ``SWING_N`` days either side — the newest days use what's there)
              whose low came down to the 10 EMA, 20 EMA or 50 SMA (within
              ``BOUNCE_TOUCH_ADR`` above it, or undercut by at most ``BOUNCE_UNDER_ADR``),
              that closed back at/above it (``BOUNCE_HOLD_ADR`` leeway), with the MA
              rising that day (5-day change > ``SLOPE_FLAT_BAND_PCT``) — and the close at S
              still holds that MA (else its bounces don't count: CEG 12/2024).
              ``support_bounces`` = the swing-low days that bounced, each counted once at
              its fastest MA's weight (``BOUNCE_MA_WEIGHT``: 10/20 EMA 1, 50 SMA 0.7);
              ``bounce_days`` lists them (date:MA). Tested on the 952 entries of the
              2025-08 → 2026-11 replay: 0 bounces −0.17R, 1 −0.03R, 2 +0.32R, 3+ +0.68R.
              The old measure, still a column (``support_best``): for each of the 10 EMA,
              20 EMA and 50 SMA, every base day earns:
                held  — 1 if it closed at/above the MA or less than
                        ``CLOSE_LEEWAY_ADR[0]`` ADR under it, fading to 0 at
                        ``CLOSE_LEEWAY_ADR[1]`` ADR under
                × slope credit — the MA's 5-day % change: rising (> +band) /
                        flat (within ±band) / falling (< −band) → ``SLOPE_CREDIT``;
                        band = ``SLOPE_FLAT_BAND_PCT`` (the Kell trend model's band).
                        How steeply it rises earns nothing extra.
              averaged over the days → ``e10_rising_held`` / ``e20_rising_held`` /
              ``s50_rising_held``. ``support_best`` = the best of the three after the
              MA preference ``SUPPORT_MA_WEIGHT`` (riding the 10 > the 20 > the 50).
              Retired as the support part: ~70% of setups scored 100, so it couldn't separate.
  extension — ``ext_10ema_adr`` (close at S − 10 EMA, in ADRs) — a column only; the focus
              list's daily "ready" flag uses it (> 1 ADR above = extended).
              ``base_low`` = the lowest low of the base (at least the last 5 days).
  volume    — ``td_vol_vs_base`` (S's volume ÷ the average volume of the base days before S,
              at least 5) — a column only; the focus list's "quiet volume" ready flag uses it.
              Replay 2025-08 → 2026-11: tight days ≤ 0.5× +0.34R … > 1.2× −0.49R (952 entries).
  market    — situational awareness (Bonde / Kullamägi), as of S, a column ONLY —
              not in the final score:
              mmfi / mmtw (% of US stocks above their 50 / 20-day — Barchart's
                MMFI / MMTW from ``data/breadth``),
              qqq_10v20_adr / iwm_10v20_adr (index 10 SMA ÷ 20 SMA − 1, in the
                index's ADRs — Kullamägi's 10-over-20 filter),
              group_vs50_adr (the stock's group ETF ``group_etf`` — industry ETF,
                else sector ETF, else SPY, from ``benchmark_map`` — close vs its
                50 SMA, in the ETF's ADRs). A series ending > ``STALE_DAYS`` before
                S gives no value (skipped).

Scores — two versions, same structure (a part = the weighted average of its
measures' points with ``PARTS`` weights, a missing measure skipped; base = depth
points ÷ 100 × the average of length and higher lows — ``SCALED_BY``; final = the
average of the four parts):
  * ``*_score``     — fixed rules, ``points()``. Needs only the one stock, so it
                      runs per stock / per day:
        move size, pace — a curve with no ceiling: 50 at ``HALF_POINT``, 67 at
                      twice it, 75 at three times, never 100 (for size that is
                      the share of the top price the move added)
        vs 200 SMA  — 50 on the line; ratio R = close/SMA → 100·R³/(R³+1)
                      (20% under → 34, 50% under → 11, 50% over → 77)
        straightness — linearity × 100
        base length — ``BASE_DAYS_CURVE`` (full marks 7–42 days ≈ Kullamägi's
                      "usually 2 weeks to 2 months", none by ~3 months: his move
                      is "in the past 1–3 months")
        tightness   — 0 unless the ratio is below 1 (no credit for not tightening);
                      below 1, h = halvings (−log2 ratio) → 100·h/(h + ``TIGHT_HALF``):
                      0.84 → 50, 0.5 → 80, 0.25 → 89, never 100
        higher lows — already 0–100 (above)
        bounces     — ``BOUNCE_POINTS`` (0 → 0, 1 → 60, 2 → 85, 3+ → 100; straight lines
                      between, so one 50-SMA-only bounce = 0.7 → 42)
        market      — breadth % used as is; index and group trends 100/(1+e^−ADRs)
                      (like higher lows). market_score = thirds: breadth (MMFI,
                      MMTW), index trend (QQQ, IWM), group
        the rest    — linear from a 0-point to a 100-point (``ANCHORS``), clipped
  * ``*_score_pct`` — percentile rank of each measure's points across all
                      candidates in the file (only meaningful for a whole group).

    from agents.evaluator.momentum import scorecard
    scorecard.score_day('NVDA', '2024-01-05')     # one stock, one tight day
    scorecard.score_ticker('NVDA', start='2023-01-01')   # every day of one stock
    sc = scorecard.build()          # the review file: runs/momentum/setup_scorecard.csv

Feedback — your comment columns (and any text column you add, e.g. ``label``)
are copied into the tracked log ``momentum/feedback/setup_feedback.csv`` before every
rebuild and filled back from it (``momentum/feedback``), keyed on ticker + tight day.
Live — ``momentum/live`` scores any stocks as of the latest finished day with these
same rules (``python -m agents.evaluator.momentum.live``).
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from ..data import breadth, store
from ..strategy import benchmark_map
from . import feedback
from . import model_cases as mc

RUNS = Path(__file__).resolve().parents[1] / "runs" / "momentum"
OUT_PATH = RUNS / "setup_scorecard.csv"

# part → {measure: weight}. Move: size counts most, then pace; straightness least.
PARTS = {
    "move_score": {"move_pct": 40, "pace_pct_per_day": 30, "vs_200sma_pct": 20,
                   "linearity": 10},
    "base_score": {"base_days": 1, "higher_lows": 1},       # × depth, see SCALED_BY
    "tightness_score": {"base_vs_move_adr": 1, "last3_vs_move_adr": 1,
                        "base_contraction": 1, "last3_vs_base_adr": 1,
                        "tight_day_vs_adr": 1},
    "support_score": {"support_bounces": 1},
}

# part → the measure whose points (÷100) MULTIPLY the rest of the part: a base that gave
# the move away scores ~0 however long it lasted or however its lows behaved
SCALED_BY = {"base_score": "base_depth"}
# Market context (situational awareness) — a column only, NOT part of final_score.
# Thirds: breadth (MMFI + MMTW), index trend (QQQ + IWM), the stock's group.
CONTEXT = {"market_score": {"mmfi": 1, "mmtw": 1, "qqq_10v20_adr": 1, "iwm_10v20_adr": 1,
                            "group_vs50_adr": 2}}
INDEX_TREND = {"qqq_10v20_adr": "QQQ", "iwm_10v20_adr": "IWM"}
STALE_DAYS = 5              # a context series that ends this many days before S → no value
LOGISTIC_ADR = ("qqq_10v20_adr", "iwm_10v20_adr", "group_vs50_adr")

# pace and the tightness "move ADR" look at the move's last this-many trading days
RECENT_DAYS = 30
# value that scores 50 on the no-ceiling curve 100·x/(x+half)
HALF_POINT = {"move_pct": 100, "pace_pct_per_day": 1.5}
# base_days → points, straight lines between (days, points)
BASE_DAYS_CURVE = ([1, 7, 42, 63], [0, 100, 100, 0])
# tightness ratios: halvings below 1 that score 50 (0.25 halving = ratio 0.84)
TIGHT_HALF = 0.25
# a swing low = the lowest low of this many days on either side
SWING_N = 2

# MA 5-day % change: |change| ≤ band = flat (same band as strategy/kell.py trend_state)
SLOPE_FLAT_BAND_PCT = 1.5
SLOPE_CREDIT = {"rising": 1.0, "flat": 0.5, "falling": 0.0}
# a close this many ADRs under the MA still counts fully / counts nothing (linear between)
CLOSE_LEEWAY_ADR = (0.25, 0.5)
# riding the rising 10 EMA counts more than the 20, which counts more than the 50 (old measure)
SUPPORT_MA_WEIGHT = {"e10": 1.0, "e20": 0.85, "s50": 0.7}
# bounces: a swing low within this many ADRs above the MA / at most this far under it …
BOUNCE_TOUCH_ADR, BOUNCE_UNDER_ADR = 0.5, 1.0
# … that closed no more than this many ADRs under it (and the close at S the same)
BOUNCE_HOLD_ADR = 0.25
BOUNCE_MA_WEIGHT = {"e10": 1.0, "e20": 1.0, "s50": 0.7}
# weighted bounce count → points
BOUNCE_POINTS = ([0, 1, 2, 3], [0, 60, 85, 100])


# measure → (value that scores 0, value that scores 100); linear between, clipped.
# Rounded from where the 743 review setups fall (medians in comments).
ANCHORS = {
    "linearity": (0.0, 1.0),            # median 0.42 → straightness × 100
    "base_depth": (1.0, 0.2),           # median 0.60
    "support_best": (0.0, 1.0),
}
TIGHTNESS = ("base_vs_move_adr", "last3_vs_move_adr", "base_contraction",
             "last3_vs_base_adr", "tight_day_vs_adr")   # medians 0.93 0.83 0.86 0.96 0.77


def higher_lows(low: np.ndarray, i0: int, i_end: int, adr_d: float) -> tuple[float, int, list]:
    """Swing lows from the move's start ``i0``; each one after the move's end ``i_end``
    vs the swing low before it, in ADRs. → (points 0–100 or NaN, count, [(i, step)])."""
    n, N = len(low), SWING_N
    piv = [i0] + [j for j in range(i0 + 1, n - N)
                  if low[j] <= low[max(i0, j - N):j + N + 1].min()]
    j = n - N + int(low[-N:].argmin())            # newest days: not confirmed yet
    if j > piv[-1] and low[j] < low[piv[-1]]:
        piv.append(j)
    steps = [(b, (low[b] - low[a]) / adr_d) for a, b in zip(piv, piv[1:]) if b > i_end]
    if not steps:
        return np.nan, 0, []
    pts = float(np.mean([100 / (1 + np.exp(-s)) for _, s in steps]))
    return pts, len(steps), steps


def bounces(df: pd.DataFrame, n_base: int, adr_d: float, mas: dict[str, pd.Series]) -> tuple[float, list]:
    """Bounces off a rising MA in the base (see the module docstring). ``df`` = bars up to S,
    ``n_base`` = base days, ``mas`` = {"e10"/"e20"/"s50": MA series}. → (weighted count,
    [(date, MA)])."""
    n = max(n_base, 5)
    N = len(df)
    low, close = df.Low.to_numpy(float), df.Close.to_numpy(float)
    swing = [i for i in range(N - n, N) if low[i] <= low[max(0, i - SWING_N): i + SWING_N + 1].min()]
    found: dict[int, str] = {}
    for k in ("e10", "e20", "s50"):                       # fastest first: a day keeps its fastest MA
        m = mas[k].to_numpy(float)
        rising = ((mas[k] / mas[k].shift(5) - 1) * 100 > SLOPE_FLAT_BAND_PCT).to_numpy()
        if not (close[-1] >= m[-1] - BOUNCE_HOLD_ADR * adr_d):      # lost this MA by S
            continue
        for i in swing:
            if (i not in found and rising[i]
                    and m[i] - BOUNCE_UNDER_ADR * adr_d <= low[i] <= m[i] + BOUNCE_TOUCH_ADR * adr_d
                    and close[i] >= m[i] - BOUNCE_HOLD_ADR * adr_d):
                found[i] = k
    days = sorted(found.items())
    return float(sum(BOUNCE_MA_WEIGHT[k] for _, k in days)), [(df.index[i], k) for i, k in days]


def zigzag(close: np.ndarray, thr: float) -> list[tuple[int, str]]:
    """Confirmed swings of a zigzag on closes with reversal ``thr`` (a fraction):
    a low ('L') is confirmed once price closes ``thr`` above it, a high ('H') once
    price closes ``thr`` below it. Oldest → newest, alternating."""
    piv, mode, hi_i, lo_i = [], 0, 0, 0          # mode: 0 undecided, 1 rising, -1 falling
    for i in range(1, len(close)):
        if mode >= 0 and close[i] >= close[hi_i]:
            hi_i = i
        if mode <= 0 and close[i] <= close[lo_i]:
            lo_i = i
        if mode >= 0 and close[i] <= close[hi_i] * (1 - thr) and hi_i < i:
            piv.append((hi_i, "H"))
            mode, lo_i = -1, i
        elif mode <= 0 and close[i] >= close[lo_i] * (1 + thr) and lo_i < i:
            piv.append((lo_i, "L"))
            mode, hi_i = 1, i
    return piv


def move_start(close: np.ndarray, thr: float) -> int:
    """Index of the start of the last up-leg (see the module docstring)."""
    piv = zigzag(close, thr)
    lows = [p for p, t in piv if t == "L"]
    if not lows:
        return int(close.argmin())
    j = len(lows) - 1
    while j > 0:
        L, L_prev = lows[j], lows[j - 1]
        prev_top = L_prev + int(close[L_prev:L + 1].argmax())
        inside_prev_base = (close[L] > close[L_prev]
                            and close[L:].max() < close[prev_top])
        if not inside_prev_base:
            break
        j -= 1
    return lows[j]


def split_and_measure(df: pd.DataFrame, *, move_k: float = 3.0, allow_adr: float = 0.5,
                      adr_window: int = 20) -> dict:
    """All measures for one setup; ``df`` = daily OHLC up to and including S."""
    rng = df.High / df.Low - 1
    adr = rng.iloc[-adr_window:].mean()
    adr_d = adr * df.Close.iloc[-1]

    close = df.Close.to_numpy(float)
    i0 = move_start(close, move_k * adr)
    lo = close[i0]
    i_top = i0 + int(close[i0:].argmax())
    top = close[i_top]
    i_end = i0 + int((close[i0:i_top + 1] >= top - allow_adr * adr_d).argmax())
    L, E = df.index[i0], df.index[i_end]
    move = df.iloc[i0:i_end + 1]
    base = df.iloc[i_end + 1:]
    days = len(move) - 1

    c = move.Close
    lin = (c.iloc[-1] - c.iloc[0]) / c.diff().abs().sum() if len(c) > 2 else np.nan
    move_adr = rng.loc[move.index].mean()
    n_recent = min(RECENT_DAYS, max(days, 1))                 # the move's last n days
    recent_adr = rng.loc[move.index[-n_recent:]].mean()
    ref_adr = max(move_adr, recent_adr)                       # tightness compares with this
    base_adr = rng.loc[base.index].mean() if len(base) else np.nan

    # swing contraction across the base: last part's span ÷ first part's
    n = len(base)
    contraction = np.nan
    if n >= 4:
        parts = np.array_split(np.arange(n), 3 if n >= 6 else 2)
        span = [base.High.iloc[ix].max() / base.Low.iloc[ix].min() - 1 for ix in parts]
        contraction = span[-1] / span[0] if span[0] > 0 else np.nan

    hl_pts, hl_n, hl_steps = higher_lows(df.Low.to_numpy(float), i0, i_end, adr_d)

    # support: share of base days held above each RISING MA
    sup = df.iloc[-max(n, 5):]
    mas = {"e10": df.Close.ewm(span=10, adjust=False).mean(),
           "e20": df.Close.ewm(span=20, adjust=False).mean(),
           "s50": df.Close.rolling(50).mean()}
    n_bounce, bounce_list = bounces(df, n, adr_d, mas)
    held_rising = {}
    for k, ma in mas.items():
        chg = ((ma / ma.shift(5) - 1) * 100).loc[sup.index]
        b = SLOPE_FLAT_BAND_PCT
        credit = np.select([chg > b, chg < -b, chg.notna()],
                           [SLOPE_CREDIT["rising"], SLOPE_CREDIT["falling"], SLOPE_CREDIT["flat"]],
                           default=0.0)
        under = (1 - sup.Close / ma.loc[sup.index]) / adr          # ADRs below the MA (< 0 = above)
        full_at, zero_at = CLOSE_LEEWAY_ADR
        held = ((zero_at - under) / (zero_at - full_at)).clip(0, 1).fillna(0)
        held_rising[k] = float((held * credit).mean())

    return {
        "move_start": L.date(), "move_end": E.date(),
        "move_pct": (top / lo - 1) * 100,
        "move_days": days,
        "pace_pct_per_day": ((top / c.iloc[-1 - n_recent]) ** (1 / n_recent) - 1) * 100,
        "pace_whole_pct_per_day": ((top / lo) ** (1 / max(days, 1)) - 1) * 100,
        "vs_200sma_pct": (df.Close.iloc[-1] / df.Close.rolling(200).mean().iloc[-1] - 1) * 100,
        "linearity": lin,
        "move_adr_pct": move_adr * 100,
        "move_adr_recent_pct": recent_adr * 100,
        "base_days": len(base),
        "base_depth": (top - base.Close.min()) / (top - lo) if len(base) and top > lo else np.nan,
        "higher_lows": hl_pts,
        "base_swing_lows": hl_n,
        "higher_lows_steps": " ".join(f"{df.index[i]:%m/%d}:{s:+.1f}" for i, s in hl_steps),
        "base_vs_move_adr": base_adr / ref_adr if ref_adr else np.nan,
        "last3_vs_move_adr": rng.iloc[-3:].mean() / ref_adr if ref_adr else np.nan,
        "base_contraction": contraction,
        "last3_vs_base_adr": rng.iloc[-3:].mean() / base_adr if base_adr else np.nan,
        "tight_day_vs_adr": rng.iloc[-1] / adr if adr else np.nan,
        "e10_rising_held": held_rising["e10"],
        "e20_rising_held": held_rising["e20"],
        "s50_rising_held": held_rising["s50"],
        "support_best": max(SUPPORT_MA_WEIGHT[k] * v for k, v in held_rising.items()),
        "support_bounces": n_bounce,
        "bounce_days": " ".join(f"{d:%m/%d}:{k}" for d, k in bounce_list),
        "ext_10ema_adr": (df.Close.iloc[-1] - mas["e10"].iloc[-1]) / adr_d if adr_d else np.nan,
        "base_low": float(sup.Low.min()),
        "td_vol_vs_base": (float(df.Volume.iloc[-1] / df.Volume.iloc[-max(n, 5) - 1:-1].mean())
                           if "Volume" in df and df.Volume.iloc[-max(n, 5) - 1:-1].mean() > 0 else np.nan),
        "adr_pct": adr * 100,
    }


@lru_cache(maxsize=None)
def _px(symbol: str) -> pd.DataFrame | None:
    """Cached daily bars of an index / group ETF (None if not in the price cache)."""
    try:
        return store.load(symbol).sort_index()
    except FileNotFoundError:
        return None


@lru_cache(maxsize=None)
def _breadth() -> pd.DataFrame:
    return breadth.load_all()


def _asof(df: pd.DataFrame | None, day: pd.Timestamp) -> pd.DataFrame | None:
    """Rows up to ``day``; None when the series is missing or stops > STALE_DAYS before it."""
    if df is None:
        return None
    df = df.loc[:day]
    if not len(df) or (day - df.index[-1]).days > STALE_DAYS:
        return None
    return df


def _trend_adr(df: pd.DataFrame | None, fast: int, slow: int, adr_window: int = 20) -> float:
    """(fast SMA ÷ slow SMA − 1) in the series' own ADRs; ``fast`` = 1 means the close."""
    if df is None or len(df) < max(slow, adr_window):
        return np.nan
    c = df.Close
    adr = (df.High / df.Low - 1).iloc[-adr_window:].mean()
    return (c.iloc[-fast:].mean() / c.iloc[-slow:].mean() - 1) / adr if adr else np.nan


def market_measures(ticker: str, day) -> dict:
    """Market context as of the close of ``day`` (the tight day S):
    breadth (% of US stocks above their 50 / 20-day — Barchart MMFI / MMTW),
    QQQ and IWM 10 vs 20 SMA, and the stock's group ETF vs its 50 SMA (in ADRs)."""
    day = pd.Timestamp(day)
    b = _asof(_breadth(), day)
    etf = benchmark_map.resolve_cached(ticker)
    rec = {"mmfi": b.mmfi.iloc[-1] if b is not None else np.nan,
           "mmtw": b.mmtw.iloc[-1] if b is not None else np.nan,
           "group_etf": etf,
           "group_vs50_adr": _trend_adr(_asof(_px(etf), day), 1, 50)}
    for k, sym in INDEX_TREND.items():
        rec[k] = _trend_adr(_asof(_px(sym), day), 10, 20)
    return rec


def points(k: str, v: pd.Series) -> pd.Series:
    """One measure's raw values → 0–100 points (fixed rules; see the module docstring)."""
    v = v.astype(float)
    if k in HALF_POINT:
        x = v.clip(lower=0)
        return 100 * x / (x + HALF_POINT[k])
    if k == "vs_200sma_pct":
        r3 = (1 + v / 100).clip(lower=0) ** 3
        return 100 * r3 / (r3 + 1)
    if k == "support_bounces":
        xs, ys = BOUNCE_POINTS
        return pd.Series(np.interp(v, xs, ys), index=v.index).where(v.notna())
    if k == "base_days":
        xs, ys = BASE_DAYS_CURVE
        return pd.Series(np.interp(v, xs, ys), index=v.index).where(v.notna())
    if k in TIGHTNESS:
        h = -np.log2(v.clip(lower=1e-6))
        h = h.clip(lower=0)
        return 100 * h / (h + TIGHT_HALF)
    if k in ("higher_lows", "mmfi", "mmtw"):          # already 0–100
        return v
    if k in LOGISTIC_ADR:                             # ADRs → 50 at 0, 73 at +1, 27 at −1
        return 100 / (1 + np.exp(-v))
    zero, full = ANCHORS[k]
    return ((v - zero) / (full - zero)).clip(0, 1) * 100


def _weighted(cols: dict[str, pd.Series], weights: dict[str, float]) -> pd.Series:
    """Weighted average across measures; a missing value drops out of that row's average."""
    df = pd.DataFrame(cols)
    w = pd.Series(weights, dtype=float)
    return (df.fillna(0) * w).sum(axis=1) / (df.notna() * w).sum(axis=1)


def _part(part: str, pts) -> pd.Series:
    """One part: weighted average of its measures' points (``pts(k)``), × the
    ``SCALED_BY`` measure's points ÷ 100 when the part has one."""
    measures = PARTS[part] if part in PARTS else CONTEXT[part]
    out = _weighted({k: pts(k) for k in measures}, measures)
    if part in SCALED_BY:
        out = out * pts(SCALED_BY[part]) / 100
    return out


def score(m: pd.DataFrame) -> pd.DataFrame:
    """Fixed scores per part + final. Row by row — works on one row."""
    m = m.copy()
    for part in PARTS:
        m[part] = _part(part, lambda k: points(k, m[k]))
    m["final_score"] = m[list(PARTS)].mean(axis=1)
    for part, measures in CONTEXT.items():            # context columns, outside the final
        if all(k in m for k in measures):
            m[part] = _part(part, lambda k: points(k, m[k]))
    return m


def score_pct(m: pd.DataFrame) -> pd.DataFrame:
    """Percentile scores (``*_pct``) — ranks against the other rows, so only for a group."""
    m = m.copy()
    for part in PARTS:
        m[f"{part}_pct"] = _part(part, lambda k: points(k, m[k]).rank(pct=True) * 100)
    m["final_score_pct"] = m[[f"{p}_pct" for p in PARTS]].mean(axis=1)
    return m


def score_day(ticker: str, tight_day, px: pd.DataFrame | None = None, **kw) -> pd.Series:
    """Measures + fixed scores for one stock as of the close of ``tight_day``."""
    px = (store.load(ticker) if px is None else px).sort_index()
    S = px.loc[:pd.Timestamp(tight_day)].index[-1]
    rec = split_and_measure(px.loc[:S], **kw)
    rec.update(ticker=ticker, tight_day=S.date(), **market_measures(ticker, S))
    return score(pd.DataFrame([rec])).iloc[0]


def score_ticker(ticker: str, start=None, end=None, *, min_bars: int = 126,
                 **kw) -> pd.DataFrame:
    """Fixed scores for every day of one stock (each as of that day's close)."""
    px = store.load(ticker).sort_index()
    days = px.index[min_bars:]
    if start is not None:
        days = days[days >= pd.Timestamp(start)]
    if end is not None:
        days = days[days <= pd.Timestamp(end)]
    rows = []
    for d in days:
        rec = split_and_measure(px.loc[:d], **kw)
        rec.update(ticker=ticker, tight_day=d.date(), **market_measures(ticker, d))
        rows.append(rec)
    return score(pd.DataFrame(rows))


REVIEW_COLS = list(feedback.ALWAYS)          # comment columns the code creates for you

# Every column the code writes (anything else in a review file is the user's feedback).
SCORE_COLS = ["final_score", "move_score", "base_score", "tightness_score", "support_score",
              "market_score"]
MEASURE_COLS = (["move_start", "move_end", "move_days"]
                + [k for pt, ms in PARTS.items()
                   for k in [SCALED_BY.get(pt)] * (pt in SCALED_BY) + list(ms)]
                + ["base_swing_lows", "higher_lows_steps", "pace_whole_pct_per_day",
                   "move_adr_pct", "move_adr_recent_pct", "support_best", "bounce_days",
                   "ext_10ema_adr", "base_low", "td_vol_vs_base", "e10_rising_held",
                   "e20_rising_held", "s50_rising_held", "group_etf"]
                + list(CONTEXT["market_score"]) + ["base_days", "adr_pct"])
PCT_COLS = [f"{p}_pct" for p in ["final_score", *PARTS]]
HIST_COLS = (["ticker", "breakout_day", "tight_day"] + SCORE_COLS + REVIEW_COLS + PCT_COLS
             + MEASURE_COLS
             + ["breakout_chg_pct", "breakout_rvol", "fwd20_pct", "max20_pct"])


def _dedupe(cols):
    seen = set()
    return [c for c in cols if not (c in seen or seen.add(c))]


def place_feedback(cols: list[str], fields: list[str], after: str = "my_comments") -> list[str]:
    """Column order with the user's extra feedback fields right after ``after``."""
    extra = [f for f in fields if f not in cols]
    i = cols.index(after) + 1
    return cols[:i] + extra + cols[i:]


def read_review(path=OUT_PATH) -> pd.DataFrame:
    """The review file as last saved — by this code (UTF-8) or by Excel (Mac Roman,
    m/d/yy dates). ``breakout_day`` comes back as a date."""
    for enc in ("utf-8-sig", "mac_roman"):
        try:
            r = pd.read_csv(path, encoding=enc, dtype={c: str for c in REVIEW_COLS})
            break
        except UnicodeDecodeError:
            continue
    r["breakout_day"] = pd.to_datetime(r["breakout_day"], format="mixed").dt.date
    return r


def build(path=OUT_PATH, **kw) -> pd.DataFrame:
    """Rebuild the historical review file. First copies any new/changed feedback
    in the existing file into the feedback log (``momentum/feedback``), then fills the
    rebuilt file's feedback columns from the log — so a rebuild never loses a
    review round, whatever the file's columns were."""
    added = feedback.harvest(path, generated=_dedupe(HIST_COLS), source="review")
    p = mc.apply_rules(mc.load_panel())
    g = p[p[mc.SCORE_GATES].fillna(False).all(axis=1)]
    rows = []
    for tk, grp in g.groupby("ticker"):
        px = store.load(tk).sort_index()
        for _, r in grp.iterrows():
            rec = split_and_measure(px.loc[:r["date"]], **kw)
            rec.update(ticker=tk, tight_day=r["date"].date(), breakout_day=r["d_date"].date(),
                       breakout_chg_pct=r["d_chg_pct"], breakout_rvol=r["d_rvol"],
                       fwd20_pct=r["fwd20_pct"], max20_pct=r["max20_pct"],
                       **market_measures(tk, r["date"]))
            rows.append(rec)
    m = score_pct(score(pd.DataFrame(rows)))

    tag = {(t, pd.Timestamp(d).date()): "good" for t, d in mc.GOOD_EXAMPLES}
    tag.update({(t, pd.Timestamp(d).date()): "weak" for t, d in mc.WEAK_EXAMPLES})
    m["user_example"] = [tag.get(k, "") for k in zip(m.ticker, m.breakout_day)]
    m["my_comments"] = ""
    m, fields, orphans = feedback.attach(m)

    cols = place_feedback(_dedupe(HIST_COLS), fields)
    out = m[cols].sort_values("final_score", ascending=False).reset_index(drop=True)
    out.round(2).to_csv(path, index=False, encoding="utf-8-sig")   # BOM so Excel reads UTF-8
    print(f"feedback: {added} new/changed values logged; "
          f"{orphans} logged setups not in this build (kept in the log)")
    return out
