"""Base measures + scores — prior move, tightness, support during tightness.

Every value is as of the close of the day it is stamped on (the tight day S):
rolling windows end on S and a swing low only counts once it is confirmed, so
nothing uses bars after S.

Prior move
  * ``ret_1m`` / ``ret_3m`` / ``ret_6m`` — close vs 21 / 63 / 126 bars earlier, %
  * ``gain_52w_low`` — close vs the lowest low of the last 252 bars, %
  * ``linearity_63`` / ``linearity_126`` — net close move ÷ sum of absolute daily
    moves (1 = straight line, ≤ 0 = the move is gone). Column only.

Tightness — "tighter as you get closer": each window's average bar (w = 3, 5,
10, 20 days) vs the loosest of the longer windows (up to 50 days), capped at 1.
Two bar measures, either may count:
  * ``tight_hl`` (high/low range) / ``tight_body`` (|close − open|), each the
    average of its four window ratios (< 1 = tighter); per-window columns too
  * ``tight_best`` — the lower of the two
  * ``tight_span`` — the longest window whose ratio (either measure) is
    ≤ ``span_cutoff``: roughly how many days it has been tight (0 = none)
  * ``days_since_high`` — bars since the highest high of the last 126 bars
  * ``tight_window_net_adr`` / ``tight_window_range_adr`` — how far price moved
    over the tight window (last max(tight_span, 5) days): net close change and
    high–low range, in ADR units. Columns only — not in any score

Support during tightness — over the tight window = the last max(tight_span, 5) days:
  * ``ema10_support`` / ``ema20_support`` — share of closes at/above the 10- / 20-EMA
  * ``base_low`` — the lowest low since the high of the last 126 bars (the base)
  * ``swing_lows`` — the base low, then the confirmed swing lows after it (a low
    that is the lowest of ±``swing_k`` bars, counted only once ``swing_k`` bars
    have closed after it), oldest → newest
  * ``higher_low_steps`` — how many times in a row those lows rise (capped at 2;
    column only — a gradual staircase of lows forms no swing points)
  * ``low_lift_adr`` — how far the lowest low of the last 5 days sits above the
    base low, in ADR units (0 when the base low is itself within the last 5 days):
    the base's lows lifting off its bottom

Volume during tightness (columns only, no decision yet)
  * ``vol_tight_vs_before`` — average volume over the tight window ÷ average of
    the days before it back to day 50
  * ``vol_tight_day`` — the tight day's own volume ÷ its 50-day average

Scores (0–100, simple and readable; the weights are a first draft)
  * ``score_move``    — average of (a) the best of ret_1m/30, ret_3m/60,
    ret_6m/100 (100 = meets that target) and (b) gain_52w_low/100
  * ``score_tight``   — average of (a) tight_best mapped 1.0 → 0, 0.5 → 100 and
    (b) tight_span: 0 → 0, 3 → 25, 5 → 50, 10 → 75, 20 → 100
  * ``score_support`` — the best of 100 × ema10_support (strongest),
    75 × ema20_support, and higher lows: 60 + 40 × min(low_lift_adr, 1) when the
    lows have lifted at all, else 0
  * ``score_total``   — average of the three (empty when any is missing)
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ...data import store

WINDOWS = (3, 5, 10, 20)
BASE = 50
SPAN_POINTS = {0: 0, 3: 25, 5: 50, 10: 75, 20: 100}


def _tight(bar_pct: pd.Series, prefix: str) -> dict:
    """"Tighter as you get closer": each window's average bar (3/5/10/20 days) vs
    the LOOSEST of the longer windows (…/50 days), capped at 1 — so a window is
    only judged against farther-out bars, a flat tight stretch still reads tight,
    and a big move inside the 20-day window only makes the nearer ones look tighter."""
    avg = {w: bar_pct.rolling(w).mean() for w in WINDOWS + (BASE,)}
    out, ratios = {}, []
    for w in WINDOWS:
        farther = pd.concat([avg[v] for v in WINDOWS + (BASE,) if v > w], axis=1).max(axis=1)
        r = (avg[w] / farther).clip(upper=1)
        out[f"{prefix}_{w}"] = r
        ratios.append(r)
    out[prefix] = sum(ratios) / len(ratios)
    return out


def _pivot_lows(low: np.ndarray, k: int) -> np.ndarray:
    """Indices of swing lows: the lowest low of ±k bars (known from bar j + k on)."""
    return np.array([j for j in range(k, len(low) - k)
                     if low[j] == low[j - k:j + k + 1].min()], dtype=int)


def measures(px: pd.DataFrame, *, span_cutoff: float = 0.8, swing_k: int = 3) -> pd.DataFrame:
    """All measures and scores for one ticker's daily OHLCV, one row per bar."""
    px = px.sort_index()
    o, h, l, c, v = px["Open"], px["High"], px["Low"], px["Close"], px["Volume"]
    f = pd.DataFrame(index=px.index)

    # ── prior move ─────────────────────────────────────────────────────────
    for name, n in (("ret_1m", 21), ("ret_3m", 63), ("ret_6m", 126)):
        f[name] = (c / c.shift(n) - 1) * 100
    f["gain_52w_low"] = (c / l.rolling(252, min_periods=126).min() - 1) * 100
    for n in (63, 126):
        f[f"linearity_{n}"] = (c - c.shift(n)) / c.diff().abs().rolling(n).sum()

    # ── tightness ──────────────────────────────────────────────────────────
    hl = (h / l - 1) * 100
    body = (c - o).abs() / o * 100
    for k, s in {**_tight(hl, "tight_hl"), **_tight(body, "tight_body")}.items():
        f[k] = s
    f["tight_best"] = f[["tight_hl", "tight_body"]].min(axis=1)
    span = pd.Series(0, index=px.index)
    for w in WINDOWS:
        ok = (f[f"tight_hl_{w}"] <= span_cutoff) | (f[f"tight_body_{w}"] <= span_cutoff)
        span = span.where(~ok, w)
    f["tight_span"] = span
    f["days_since_high"] = h.rolling(126).apply(lambda x: len(x) - 1 - x.argmax(), raw=True)

    # ── support during tightness (window = last max(span, 5) days) ─────────
    tw = np.maximum(span.to_numpy(), 5)
    above10 = (c >= c.ewm(span=10, adjust=False).mean()).to_numpy(float)
    above20 = (c >= c.ewm(span=20, adjust=False).mean()).to_numpy(float)
    lows, highs, vols = l.to_numpy(float), h.to_numpy(float), v.to_numpy(float)
    piv = _pivot_lows(lows, swing_k)
    adr_d = (hl.rolling(20).mean() / 100 * c).to_numpy(float)
    closes = c.to_numpy(float)
    e10, e20, steps, lift, sl_txt, base_low, vt, net, rng = [], [], [], [], [], [], [], [], []
    for s in range(len(px)):
        w = int(tw[s])
        a = max(0, s - w + 1)
        e10.append(above10[a:s + 1].mean())
        e20.append(above20[a:s + 1].mean())
        # did price go anywhere during the tight window? (in ADR)
        d0 = max(0, s - w)
        net.append(abs(closes[s] - closes[d0]) / adr_d[s] if adr_d[s] > 0 else np.nan)
        rng.append((highs[a:s + 1].max() - lows[a:s + 1].min()) / adr_d[s] if adr_d[s] > 0 else np.nan)
        # the base = everything after the 126-bar high; its lowest low, then the
        # swing lows confirmed after it
        top = max(0, s - 125) + int(highs[max(0, s - 125):s + 1].argmax())
        bl = top + int(lows[top:s + 1].argmin())
        seq = [lows[bl]] + [lows[j] for j in piv if bl < j and j + swing_k <= s]
        n_up = 0
        for x, y in zip(seq, seq[1:]):
            n_up = n_up + 1 if y > x else 0
        steps.append(min(n_up, 2))
        lift.append((lows[max(0, s - 4):s + 1].min() - lows[bl]) / adr_d[s]
                    if bl < s - 4 and adr_d[s] > 0 else 0.0)
        base_low.append(lows[bl])
        sl_txt.append(" → ".join(f"{x:.2f}" for x in seq[-4:]))
        b = max(0, s - BASE + 1)
        before = vols[b:a]
        vt.append(vols[a:s + 1].mean() / before.mean() if len(before) and before.mean() > 0 else np.nan)
    f["ema10_support"], f["ema20_support"] = e10, e20
    f["tight_window_net_adr"], f["tight_window_range_adr"] = net, rng
    f["base_low"], f["swing_lows"] = base_low, sl_txt
    f["higher_low_steps"], f["low_lift_adr"] = steps, lift

    # ── volume during tightness (columns only) ─────────────────────────────
    f["vol_tight_vs_before"] = vt
    f["vol_tight_day"] = v / v.rolling(BASE).mean()

    # ── scores ─────────────────────────────────────────────────────────────
    perf = pd.concat([f["ret_1m"] / 30, f["ret_3m"] / 60, f["ret_6m"] / 100], axis=1).max(axis=1)
    f["score_move"] = 100 * (perf.clip(0, 1) + (f["gain_52w_low"] / 100).clip(0, 1)) / 2
    f["score_tight"] = (100 * ((1 - f["tight_best"]) / 0.5).clip(0, 1)
                        + span.map(SPAN_POINTS)) / 2
    hl_pts = (60 + 40 * f["low_lift_adr"].clip(upper=1)).where(f["low_lift_adr"] > 0, 0)
    f["score_support"] = pd.concat([100 * f["ema10_support"], 75 * f["ema20_support"], hl_pts],
                                   axis=1).max(axis=1)
    # no total unless all three exist (e.g. < 126 bars of history after an IPO)
    f["score_total"] = f[["score_move", "score_tight", "score_support"]].mean(axis=1, skipna=False)
    return f


def measures_at(ticker: str, dates) -> pd.DataFrame:
    """Measures for ``ticker`` on the given dates (cache-only)."""
    return measures(store.load(ticker)).reindex(pd.to_datetime(list(dates)))
