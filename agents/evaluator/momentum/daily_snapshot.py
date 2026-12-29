"""Every-day feature snapshot — the same columns as the setup file, on EVERY bar.

``StageRangeStrategy`` updates all its providers on every bar but only records
them on a box-breakout day, so the setup file can't answer "what did NVDA look
like on every day it was a tight continuation base?". This subclass changes
nothing about how any feature is computed — it just snapshots the identical
feature dict at the close of every bar instead of only at a breakout.

Snapshot semantics (as of the CLOSE of bar S — the candidate "setup day"; a
trade on it would be entered on S+1, so nothing here can leak):
  * every provider (`_extra_features`) has been fed bar S;
  * the box is the maximal box ENDING AT S (S included);
  * ``day_before_range_pct`` / ``day_before_body_pct`` are bar S's own range /
    body — i.e. "the day before" a potential S+1 entry, the same meaning the
    column has on a breakout row;
  * ``base_vol_ratio`` / ``base_vol_dryup`` use the box ending at S and the
    trailing volume average including S.
The breakout-specific columns (``expansion_*``, ``breakout_vol_ratio``,
``up_days_in_a_row``) are not emitted — there is no breakout bar.

One deliberate difference from the setup file: ``VCPTightnessScore`` is also fed
on warm-up bars (see ``_warm_tightness``). The provider only grows its trailing
percentile baseline when its ``features()`` is called, so on the breakout-only
setup file the "trailing 50-day history" is really the last 50 BREAKOUT days.

    from agents.evaluator.momentum.daily_snapshot import collect_daily_snapshot
    panel = collect_daily_snapshot('NVDA', start='2019-01-01')
"""
from __future__ import annotations

import pandas as pd

from ..data import store
from ..engine.broker import Broker
from ..engine.feed import BarFeed
from ..engine.records import Bar
from ..strategy.base import StrategyContext
from ..strategy.stage_range_strategy import StageRangeStrategy


class DailySnapshotStrategy(StageRangeStrategy):
    """``StageRangeStrategy`` with entries switched off and a feature snapshot
    recorded at the close of every enabled bar (``self.snapshots``)."""

    name = "daily_snapshot"

    def __init__(self, **kw):
        kw["expansion_pct"] = float("inf")       # never enters; state still advances
        super().__init__(**kw)
        self.snapshots: list[dict] = []

    def on_bar(self, bar: Bar, ctx: StrategyContext) -> None:
        super().on_bar(bar, ctx)                  # providers + box now include bar S
        if not ctx.enabled:
            self._warm_tightness(bar)
            return
        box_len = len(self._win_upper)
        box_high, box_low = max(self._win_upper), min(self._win_lower)
        self._box_len = box_len
        self._last_criteria = self._tt.criteria()
        feats = {
            "date": bar.date,
            "open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close,
            "volume": bar.volume,
            "range_length_days": box_len,
            "range_height_pct": round((box_high - box_low) / box_low * 100, 2) if box_low else None,
            "range_height_hl_pct": self._box_height(self._win_high, self._win_low),
            "range_height_oc_pct": self._box_height(self._win_ocup, self._win_oclo),
            "range_max_up_day_pct": round(max(self._win_daychg), 2) if self._win_daychg else None,
            "range_max_down_day_pct": round(min(self._win_daychg), 2) if self._win_daychg else None,
            "day_before_range_pct": self._last_range_pct,
            "day_before_body_pct": self._last_body_pct,
            "range_down_days_gt4": sum(1 for dc in self._win_daychg if dc < -4.0),
            **self._linearity_features(box_len),
            **self._recent_range_features(),
            **self._tight_features(box_len),
            "box_high": round(box_high, 4),
            "box_low": round(box_low, 4),
            f"avg_dollar_vol_{self.dollar_volume_window}d": self.avg_dollar_volume(),
        }
        vol = self._volume_features(bar)
        vol.pop("breakout_vol_ratio", None)
        feats.update(vol)
        feats.update(self._extra_features(bar))
        self.snapshots.append(feats)

    def _warm_tightness(self, bar: Bar) -> None:
        """``VCPTightnessScore`` grows its percentile baseline only inside
        ``features()``, so feed it on warm-up bars too — otherwise the first
        50 (short) / 200 (long) recorded days rank against a too-short history.
        Same inputs ``_extra_features`` passes it; outputs are discarded."""
        v = self._vol.features(bar)
        self._tight_score.features(bar, adr_pct=v.get("adr_pct"), atr_pct=v.get("atr_pct"))
        vl = self._vol_long.features(bar)
        self._tight_score_long.features(bar, adr_pct=vl.get("adr_pct"), atr_pct=vl.get("atr_pct"))


# Same shape as the intraday build (`build_intraday.py`) except the weekly trend,
# which uses Kell's weekly 10-EMA / 3-week slope (validated in HANDOFF §5e) — the
# same horizon `viz.plot_ticker` shades its background with.
DEFAULT_CFG = dict(box_pct=5.0, price_mode="open_close", min_days=3,
                   weekly_ext_ref_ema=10, weekly_trend_slope_window=3,
                   weekly_trend_pivot_window=5)


def collect_daily_snapshot(ticker: str, *, start=None, end=None, df=None,
                           **cfg) -> pd.DataFrame:
    """One row per bar in [start, end] for ``ticker``. Full history before
    ``start`` is fed as warm-up (providers primed, nothing recorded)."""
    df = (store.load(ticker) if df is None else df).sort_index()
    if end is not None:
        df = df[df.index <= pd.Timestamp(end)]
    strat = DailySnapshotStrategy(**{**DEFAULT_CFG, **cfg})
    strat._scan = True
    strat.scan_signals = []
    ctx = StrategyContext(Broker(ticker), ticker)
    t0 = pd.Timestamp(start) if start is not None else None
    for bar in BarFeed(df, ticker=ticker):
        strat._ingest(bar)
        ctx.bar = bar
        ctx.enabled = t0 is None or bar.date >= t0
        strat.on_bar(bar, ctx)
    out = pd.DataFrame(strat.snapshots)
    if len(out):
        out.insert(0, "ticker", ticker)
    return out
