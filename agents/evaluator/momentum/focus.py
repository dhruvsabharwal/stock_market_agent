"""Focus list — re-checked every evening from the screener, from the scorecard's parts.

Kullamägi's setup is "a move → tightness → entry". The parts play different roles:

  * Gates (pass/fail):     c_liquid (20-day $ volume ≥ 500k, close ≥ $5) and c_adr (ADR ≥ 3%).
  * Reject (must not be bad): move_score ≥ ``RULES["min_move"]`` and base_score ≥ ``RULES["min_base"]``
                           (a base that gave the move back, or barely exists, is out).
  * Select (the reason to be on the list):
                           tightness_score ≥ ``RULES["min_tightness"]`` AND
                           support_bounces ≥ ``RULES["min_bounces"]`` — at least one swing low in the
                           base held at a rising 10 EMA, 20 EMA or 50 SMA (scorecard ``bounces``).
  * Rank:                  support_bounces, then tightness_score. Move and base don't rank.

Re-checked EVERY evening on the latest close: names that still pass stay, names whose tightness or
bounce support is gone drop off, new names that pass join. The weekend build is the same check (a
list to study). A list frozen for the week was tested and lost the edge (2025-08 → 2026-11: weekly
−0.12R vs daily +0.29R; most weekly-list losses were names whose tightness had faded by the time they
triggered). ``broken`` (base low / 50 SMA) is only used by that frozen-weekly comparison.

Daily "ready" flags — tomorrow's focus = qualifying names that are ready:
  * tight_day   the last day's open→close ≤ 2% and close→close ≤ 3% (model-case gate)
  * fresh       no ≥ 4% up day just before it, and not the 3rd straight up close adding to ≥ 1 ADR
                (the next push would be the FIRST one out of the tight area, not day 2 or 3 of one)
  * not_extended  the close is ≤ ``RULES["max_ext_adr"]`` ADR above the 10 EMA
  * quiet_volume  the last day's volume < ``RULES["max_td_vol"]`` × the base's average volume
                (a tight day on heavy volume isn't resting: ≤ 0.5× +0.34R … > 1.2× −0.49R)
  ready = all four.

Evidence (the 2025-08 → 2026-11 replay, 952 entries at a 1-ADR stop limit; tuned on that window —
confirm on another): tightness bottom fifth −0.30R vs top +0.18R; base score ≤ 17 −0.31R in both
halves; 0 held bounces −0.17R, 2 +0.32R, 3+ +0.68R; > 1 ADR above the 10 EMA loses at every
tightness level; tight-day volume < 0.8× the base average +0.87R vs −0.09R on the ready list.
"""
from __future__ import annotations

import pandas as pd

RULES = {"min_move": 30, "min_base": 20, "min_tightness": 60, "min_bounces": 1, "max_ext_adr": 1.0,
         "max_td_vol": 0.8}
FLAGS = ["tight_day", "fresh", "not_extended", "quiet_volume"]


def _b(s: pd.Series) -> pd.Series:
    return s.map(lambda v: bool(v) if pd.notna(v) else False)


def select(df: pd.DataFrame, rules: dict = RULES) -> pd.Series:
    """True for rows that qualify for the focus list (gates + reject floors + selectors)."""
    return (_b(df.c_liquid) & _b(df.c_adr)
            & (df.move_score >= rules["min_move"]) & (df.base_score >= rules["min_base"])
            & (df.tightness_score >= rules["min_tightness"])
            & (df.support_bounces >= rules["min_bounces"])).fillna(False)


def rank(df: pd.DataFrame) -> pd.DataFrame:
    return df.sort_values(["support_bounces", "tightness_score"], ascending=False)


def flags(df: pd.DataFrame, rules: dict = RULES) -> pd.DataFrame:
    """Adds the daily ready flags and ``ready`` (all of them)."""
    df = df.copy()
    df["tight_day"] = _b(df.c_tight_day)
    df["fresh"] = _b(df.c_fresh)
    df["not_extended"] = (df.ext_10ema_adr <= rules["max_ext_adr"]).fillna(False)
    df["quiet_volume"] = (df.td_vol_vs_base < rules["max_td_vol"]).fillna(False)
    df["ready"] = df[FLAGS].all(axis=1)
    df["ready_no_vol"] = df[[f for f in FLAGS if f != "quiet_volume"]].all(axis=1)   # for comparison
    return df


def broken(close: float, base_low: float, below_50: bool) -> str:
    """Why a listed name's base broke ('' if it hasn't): a close under the week's base low, or under the 50 SMA."""
    if pd.notna(base_low) and close < base_low:
        return "closed below the base low"
    if below_50:
        return "closed below the 50 SMA"
    return ""
