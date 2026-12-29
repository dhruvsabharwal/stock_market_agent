"""Daily system — one strategy: Kullamägi momentum (move → tightness → entry).

Phase 1 = the END-OF-DAY PLAN (run after the close, 16:30 New York):

  Move        the user's three TradingView screeners, run through the screener API and
              combined (``SCREENS``): 1M > 30% (≥ 50% above the 52-week low), 3M > 70% and
              6M > 100% (both ≥ 100% above the low); all with market cap > $300M, 60-day avg
              volume > 300K, 1-month volatility > 3%, volume > 100K, NASDAQ/NYSE. Each day's
              combined list is saved (``watchlist.csv``) — the screener only knows today.
  Tightness   the momentum scorecard as of the session (``live.run`` → the live review file,
              feedback included), re-checked every evening (``focus.py``):
                qualifies = liquid, ADR ≥ 3%, move ≥ 30, base ≥ 20 (rejects), tightness ≥ 60 and
                            ≥ 1 held bounce on a rising 10/20/50 MA (selectors)
                ready     = tight day, fresh, ≤ 1 ADR above the 10 EMA, tight-day volume < 0.8×
                            the base's average
              Tomorrow's FOCUS list = qualifies AND ready (the only names the intraday check
              scans), ranked by bounces then tightness; qualifying-but-not-ready names are shown
              with what's missing. (Until 11/2026 focus = the model-case gates by final score.)
  Tomorrow    per stock: the range high (3–7-day, ≤ 1.5 ADR; tomorrow's trigger is the higher
              of it and tomorrow's 30-min ORH), distance to it in ADR, Jeff Sun's flags (> 4×
              ATR% above the 50-day, into a falling 200-day, earnings ≤ 5 sessions), VARS.
  Market      the regime (market monitor) → tomorrow's risk per trade and max new trades
              (``REGIME_RISK``). Jeff Sun's SPY extension (> 4× ATR% above the 50-day) and
              Kullamägi's index filter (10-day above a rising 20-day) are shown as information
              only — the user dropped the brake (11/2026: brake days weren't worse).
  Fundamentals  information only, no effect on anything: EPS / revenue growth, free cash flow,
              earnings dates (TradingView screener) and SSGR (``fundamental_analysis_agent``,
              focus list only). Valuation is left out.

Writes ``runs/system/<date>/``: ``watchlist.csv`` (the screener pull), ``plan.csv`` (every
stock, ranked), ``plan.md`` (one-page summary) and ``budget.json`` (tomorrow's risk budget).

Phase 2 = INTRADAY CHECKS, live only — the system shows, the user decides. ``check`` scans the
previous session's focus list RIGHT NOW with the day's budget and gives each stock an action
(ENTER NOW · BUY-STOP at the trigger · wait (low RVOL) · don't take (budget / earnings) ·
already taken). Every actionable row is logged to ``runs/system/journal/signals.csv`` exactly as
shown, with the time; nothing is booked. ``watch`` repeats the check every 30 minutes from 10:00
to 15:30 New York time and pops a macOS notification when something becomes actionable.
``record`` writes the user's decision (take / skip, real fill price, shares, stop) to
``decisions.csv`` next to the signal it answered. Exits = phase 3.

    .venv/bin/python -m agents.evaluator.momentum.system plan --equity 100000      # after 16:30
    .venv/bin/python -m agents.evaluator.momentum.system watch --equity 100000     # 10:00–15:30
    .venv/bin/python -m agents.evaluator.momentum.system record VCEL take --price 61 --shares 72 --stop 59.24
    from agents.evaluator.momentum import system; df = system.plan(equity=100_000)
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, time as dtime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from . import breakouts as bo
from . import focus as fc
from . import live
from . import scorecard as sc

NY = ZoneInfo("America/New_York")
SYSTEM_DIR = sc.RUNS.parent / "system"

# ---- the user's screeners (TradingView, 11/24/26) ----
SCREEN_BASE = [
    {"left": "type", "operation": "equal", "right": "stock"},
    {"left": "exchange", "operation": "in_range", "right": ["NASDAQ", "NYSE"]},
    {"left": "market_cap_basic", "operation": "greater", "right": 300e6},
    {"left": "average_volume_60d_calc", "operation": "greater", "right": 300_000},
    {"left": "Volatility.M", "operation": "greater", "right": 3},
    {"left": "volume", "operation": "greater", "right": 100_000},
]
SCREENS = {  # name: (performance field, min %, min multiple of the 52-week low)
    "1M": ("Perf.1M", 30, 1.5),
    "3M": ("Perf.3M", 70, 2.0),
    "6M": ("Perf.6M", 100, 2.0),
}
FUND_COLS = {  # TradingView field → plan column (information only)
    "earnings_per_share_diluted_yoy_growth_fq": "eps_growth_q_pct",
    "earnings_per_share_diluted_yoy_growth_ttm": "eps_growth_ttm_pct",
    "total_revenue_yoy_growth_fq": "rev_growth_q_pct",
    "total_revenue_yoy_growth_ttm": "rev_growth_ttm_pct",
    "free_cash_flow_ttm": "fcf_ttm",
    "free_cash_flow_margin_ttm": "fcf_margin_pct",
    "earnings_release_date": "last_earnings",
    "earnings_release_next_date": "next_earnings",
}

# ---- regime → tomorrow's risk budget. Combined from Jeff Sun (0.15–0.25% risk, max 3 new a day,
# press off oversold breadth, lighter as the market extends), Kell (QQQ below its 20 EMA: raise
# cash, be selective), Kullamägi (avoid downtrends) and Bonde (cut size when breadth weakens).
# None of them publishes these exact steps — they are the agreed starting table (11/24/26).
REGIME_RISK = {  # regime: (risk % of equity per trade, max new trades a day)
    "New uptrend attempt (thrust)": (0.25, 3),
    "Confirmed uptrend (broad)": (0.25, 3),
    "Uptrend (narrow)": (0.15, 2),
    "Pullback in uptrend": (0.15, 2),
    "Capitulation (rally watch)": (0.10, 1),
    "Correction": (0.10, 1),
    "Downtrend": (0.0, 0),
}


# ---------------------------------------------------------------- move: the screeners
def screen_watchlist() -> pd.DataFrame:
    """The user's three screeners, combined: one row per stock with the lists it is on,
    its performance and the fundamentals columns. Today only (the screener has no history)."""
    from ..market import context as mkt

    cols = (["name", "description", "exchange", "sector", "industry", "close", "price_52_week_low",
             "Perf.1M", "Perf.3M", "Perf.6M", "market_cap_basic", "Volatility.M",
             "average_volume_60d_calc"] + list(FUND_COLS))
    parts = []
    for name, (field, pct, low_x) in SCREENS.items():
        _, d = mkt._scan(SCREEN_BASE + [{"left": field, "operation": "greater", "right": pct}], cols, 2000)
        d = d[d.close >= low_x * d.price_52_week_low]
        parts.append(d.assign(list=name))
    d = pd.concat(parts, ignore_index=True)
    lists = d.groupby("name")["list"].agg(lambda s: "+".join(sorted(set(s))))
    d = d.drop_duplicates("name").drop(columns="list").set_index("name").join(lists.rename("lists"))
    d = d.rename(columns={**FUND_COLS, "Perf.1M": "perf_1m", "Perf.3M": "perf_3m", "Perf.6M": "perf_6m",
                          "market_cap_basic": "mcap", "Volatility.M": "volatility_1m"})
    for c in ("last_earnings", "next_earnings"):
        d[c] = pd.to_datetime(d[c], unit="s", errors="coerce").dt.date
    d.index = d.index.str.replace(".", "-", regex=False)
    d.index.name = "ticker"
    return d.reset_index()


# ---------------------------------------------------------------- market: tomorrow's budget
def _ma_filter(c: pd.Series) -> dict:
    """Kullamägi's index filter: 10-day SMA above the 20-day and both rising (vs 5 sessions ago)."""
    s10, s20 = c.rolling(10).mean(), c.rolling(20).mean()
    ok = bool(s10.iloc[-1] > s20.iloc[-1] and s10.iloc[-1] > s10.iloc[-6] and s20.iloc[-1] > s20.iloc[-6])
    return {"10_above_20": bool(s10.iloc[-1] > s20.iloc[-1]), "both_rising": bool(s10.iloc[-1] > s10.iloc[-6]
            and s20.iloc[-1] > s20.iloc[-6]), "pass": ok}


def risk_budget(day: pd.Timestamp, idx: dict[str, pd.DataFrame]) -> dict:
    """The regime as of ``day`` → risk % and max new trades for the next session, with the
    brakes and filters that sit on top of it."""
    from ..market import context as mkt

    try:
        ctx = mkt.market_context(str(day.date()), include_groups=False)
        regime, exposure, summary = ctx["regime"], ctx["exposure"], ctx["summary"]
        mmtw = ctx["breadth"].get("mmtw_pct_above_20d")
    except Exception as e:  # noqa: BLE001
        regime, exposure, summary, mmtw = None, None, f"market context failed: {type(e).__name__}: {e}", None
    risk, max_new = REGIME_RISK.get(regime, (0.0, 0))
    out = {"regime": regime, "exposure": exposure, "risk_pct": risk, "max_new_trades": max_new,
           "summary": summary, "mmtw_pct_above_20d": mmtw, "brakes": [], "notes": []}
    if "SPY" in idx:
        m = bo.daily_measures(idx["SPY"])
        ext = (m["prev_close"] / m["sma50"] - 1) * 100 / m["atr_pct"]
        out["spy_ext_50ma_atr"] = round(float(ext), 2)
        if ext > bo.EXT_MAX_ATR:                    # information only — no longer cuts risk
            out["notes"].append(f"SPY {ext:.1f}× ATR% above its 50-day (> {bo.EXT_MAX_ATR:g}; Jeff Sun's "
                                "brake level — information only)")
    out["kullamagi_index_filter"] = {k: _ma_filter(df.Close) for k, df in idx.items() if len(df) > 30}
    out["brakes"].append("drawdown-month rule (halve risk after a losing month) — applies once the journal exists")
    return out


# ---------------------------------------------------------------- fundamentals (info only)
def ssgr(tickers: list[str]) -> dict[str, float]:
    """SSGR from the existing fundamental agent (yfinance statements), in parallel."""
    import asyncio
    import contextlib
    import io
    from concurrent.futures import ThreadPoolExecutor

    from agents.fundamental_analysis_agent.fundamental_analysis import FundamentalAnalysis

    def one(t):
        try:
            m = asyncio.run(FundamentalAnalysis().analyze_single_stock(t))
            v = m.get("SSGR") if isinstance(m, dict) else None
            return t, (float(v) if v is not None and np.isfinite(v) else np.nan)
        except Exception:  # noqa: BLE001
            return t, np.nan
    # one redirect around the whole pool — redirect_stdout inside threads swaps sys.stdout
    # globally and can leave it pointing at a dead buffer
    with contextlib.redirect_stdout(io.StringIO()), ThreadPoolExecutor(6) as ex:
        return dict(ex.map(one, tickers))


# ---------------------------------------------------------------- the plan
PLAN_COLS = [
    "rank", "ticker", "focus", "qualifies", "ready", "missing", "lists", "support_bounces", "bounce_days",
    "tightness_score", "move_score", "base_score", "support_score", "final_score",
    "tight_day", "fresh", "not_extended", "quiet_volume", "ext_10ema_adr", "td_vol_vs_base",
    "c_liquid", "c_adr", "c_tight_day", "c_fresh", "all_gates",
    "close", "adr_pct", "atr_pct", "range_days", "range_high", "dist_to_range_high_adr",
    "max_stop_usd", "shares_at_max_stop", "position_at_max_stop", "flags", "days_to_earnings",
    "ext_50ma_atr", "vars_1m", "vars_3m", "perf_1m", "perf_3m", "perf_6m", "group_etf",
    "group_vs50_adr", "sector", "industry", "mcap", "eps_growth_q_pct", "eps_growth_ttm_pct",
    "rev_growth_q_pct", "rev_growth_ttm_pct", "fcf_ttm", "fcf_margin_pct", "ssgr_pct",
    "last_earnings", "next_earnings", "move_start", "move_end", "base_days", "base_depth",
    "user_example", "my_comments", "error",
]


def plan(date: str | None = None, *, equity: float | None = None, extra=None,
         with_ssgr: bool = True) -> pd.DataFrame:
    """Build the end-of-day plan for the next session (see the module docstring)."""
    S = live.last_finished_day() if date is None else min(pd.Timestamp(date), live.last_finished_day())
    saved = sorted(SYSTEM_DIR.glob(f"{S:%Y-%m-%d}/watchlist.csv"))
    if date is not None and saved:
        wl = pd.read_csv(saved[-1])
    elif date is not None and S < live.last_finished_day():
        raise ValueError(f"No saved watchlist for {S.date()} — the screener only gives today's list "
                         "(historical replays are phase 4)")
    else:
        now = datetime.now(NY)
        if (now.weekday() < 5 and now.time() >= bo.OPEN and now.time() < live.MARKET_CLOSE_NY
                and _trading_today(now)):
            raise ValueError(f"It's {now:%H:%M} New York time — the session isn't finished. Run the plan "
                             f"after {live.MARKET_CLOSE_NY:%H:%M} (the screener would mix today's partial "
                             "session into yesterday's plan).")
        wl = screen_watchlist()
    wl["snapshot"] = datetime.now(NY).strftime("%Y-%m-%d %H:%M")
    tickers = list(dict.fromkeys(wl.ticker.tolist() + [t.upper() for t in (extra or [])]))

    # tightness: the scorecard (live review file + feedback) as of S
    scores = live.run(tickers, asof=S)
    day = pd.to_datetime(scores.tight_day).max()
    day = S if pd.isna(day) else day
    daily = live.fetch_recent(tickers + ["SPY", "QQQ", "IWM"], end=day)
    daily = {t: df.loc[:day] for t, df in daily.items() if len(df.loc[:day])}
    budget = risk_budget(day, {k: daily[k] for k in ("SPY", "QQQ", "IWM") if k in daily})

    spy_m = bo.daily_measures(daily["SPY"]) if "SPY" in daily else {}
    rows = []
    for t in tickers:
        r = {"ticker": t}
        px = daily.get(t)
        if px is None or len(px) < 60:
            rows.append({**r, "error": "no daily data"})
            continue
        m = bo.daily_measures(px)
        adr_d = m["adr_pct_20"] / 100 * m["prev_close"]
        rd, rh = bo.range_high(px, adr_d)
        r.update({
            "close": m["prev_close"], "adr_pct": m["adr_pct_20"], "atr_pct": m["atr_pct"],
            "range_days": rd, "range_high": rh, "dist_to_range_high_adr": (rh - m["prev_close"]) / adr_d,
            "ext_50ma_atr": (m["prev_close"] / m["sma50"] - 1) * 100 / m["atr_pct"],
            "into_falling_200": bool(m["sma200_falling"] and (m["prev_close"] - m["sma200"]) / adr_d
                                     < bo.SMA200_CLEAR_ADR),
            "vars_1m": m["ret_1m"] / m["atr_pct"] - (spy_m["ret_1m"] / spy_m["atr_pct"] if spy_m else np.nan),
            "vars_3m": m["ret_3m"] / m["atr_pct"] - (spy_m["ret_3m"] / spy_m["atr_pct"] if spy_m else np.nan),
            "max_stop_usd": bo.LOD_MAX_ADR * adr_d,
        })
        if equity and budget["risk_pct"]:
            sh = int(min(equity * budget["risk_pct"] / 100 // r["max_stop_usd"],
                         equity * bo.MAX_POSITION_PCT / 100 // rh))
            r.update({"shares_at_max_stop": sh, "position_at_max_stop": sh * rh})
        rows.append(r)
    p = pd.DataFrame(rows)
    keep = [c for c in scores.columns if c in PLAN_COLS and c not in p.columns] + ["ticker"]
    p = p.merge(scores[keep], on="ticker", how="left").merge(wl.drop(columns=["snapshot"], errors="ignore"),
                                                             on="ticker", how="left", suffixes=("", "_scr"))
    ne = pd.to_datetime(p.next_earnings, errors="coerce")
    p["days_to_earnings"] = [int(np.busday_count(day.date(), d.date())) if pd.notna(d) and d >= day else None
                             for d in ne]
    flags = []
    for r in p.itertuples():
        f = []
        if pd.notna(r.ext_50ma_atr) and r.ext_50ma_atr >= bo.EXT_MAX_ATR:
            f.append("extended")
        if getattr(r, "into_falling_200", False) is True:
            f.append("into_falling_200")
        if r.days_to_earnings is not None and pd.notna(r.days_to_earnings) and r.days_to_earnings <= bo.EARNINGS_SESSIONS:
            f.append("earnings_5d")
        if "biotech" in str(r.industry).lower():
            f.append("biotech")
        flags.append(", ".join(f))
    p["flags"] = flags
    for c in ("c_liquid", "c_adr", "c_tight_day", "c_fresh", "move_score", "base_score", "tightness_score",
              "support_bounces", "ext_10ema_adr", "td_vol_vs_base"):
        if c not in p:
            p[c] = np.nan
    p = fc.flags(p)
    p["qualifies"] = fc.select(p)
    p["focus"] = p.qualifies & p.ready                      # tomorrow's tradable list
    p["missing"] = [_missing(r) for _, r in p.iterrows()]
    p = p.sort_values(["focus", "qualifies", "support_bounces", "tightness_score"],
                      ascending=False, na_position="last").reset_index(drop=True)
    p["rank"] = range(1, len(p) + 1)
    p["ssgr_pct"] = np.nan
    if with_ssgr and p.qualifies.any():
        s = ssgr(p.loc[p.qualifies, "ticker"].tolist())
        p["ssgr_pct"] = p.ticker.map(s)

    out = p[[c for c in PLAN_COLS if c in p.columns]]
    folder = SYSTEM_DIR / f"{day:%Y-%m-%d}"
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / "watchlist.csv").exists() or date is None:
        wl.to_csv(folder / "watchlist.csv", index=False)
    out.round(3).to_csv(folder / "plan.csv", index=False, encoding="utf-8-sig")
    (folder / "plan.md").write_text(_summary(out, budget, day, wl, equity))
    (folder / "budget.json").write_text(json.dumps({"session": str(day.date()), **budget}, indent=1, default=str))
    out.attrs.update({"session": str(day.date()), "budget": budget, "folder": str(folder),
                      "screened": len(wl), "focus": int(out.focus.sum()), "qualifies": int(out.qualifies.sum())})
    return out


def _trading_today(now: datetime) -> bool:
    """Is the market trading today? (False on exchange holidays such as Thanksgiving: SPY has no
    intraday bar dated today.) Errs on True if the check fails, so the mid-session guard stays on."""
    try:
        import yfinance as yf
        h = yf.Ticker("SPY").history(period="5d", interval="5m")
        return bool(len(h) and (h.index.tz_convert(NY).date == now.date()).any())
    except Exception:  # noqa: BLE001
        return True


def _missing(r) -> str:
    """What keeps a row off tomorrow's focus list, in words ('' = on it)."""
    R = fc.RULES
    def bad(c):
        return not (bool(r.get(c)) if pd.notna(r.get(c)) else False)
    out = [n for c, n in (("c_liquid", "liquidity"), ("c_adr", "ADR < 3%")) if bad(c)]
    for c, k, n in (("move_score", "min_move", "move"), ("base_score", "min_base", "base"),
                    ("tightness_score", "min_tightness", "tightness")):
        v = r.get(c)
        if pd.isna(v) or v < R[k]:
            out.append(f"{n} {v:.0f} < {R[k]}" if pd.notna(v) else ("no base yet" if n == "base" else f"{n} n/a"))
    if pd.isna(r.get("support_bounces")) or r.get("support_bounces") < R["min_bounces"]:
        out.append("no held bounce")
    for f, n in (("tight_day", "not a tight day"), ("fresh", "not fresh"),
                 ("not_extended", f"> {R['max_ext_adr']:g} ADR above 10 EMA"),
                 ("quiet_volume", f"volume ≥ {R['max_td_vol']:g}× base")):
        if not bool(r.get(f)):
            out.append(n)
    return ", ".join(out)


def _summary(p: pd.DataFrame, b: dict, day: pd.Timestamp, wl: pd.DataFrame, equity) -> str:
    kf = b.get("kullamagi_index_filter", {})
    lines = [
        f"# Plan for the session after {day.date()}",
        "",
        f"**Regime:** {b['regime']} — {b['exposure']}",
        f"**Tomorrow's budget:** {b['risk_pct']:g}% risk per trade, max {b['max_new_trades']} new trades"
        + (f" (equity ${equity:,.0f} → ${equity * b['risk_pct'] / 100:,.0f} per trade)" if equity else ""),
        f"**SPY vs 50-day:** {b.get('spy_ext_50ma_atr')}× ATR%   **MMTW:** {b.get('mmtw_pct_above_20d')}%",
        "**Kullamägi index filter (10-day above a rising 20-day):** "
        + ", ".join(f"{k} {'pass' if v['pass'] else 'fail'}" for k, v in kf.items()),
        "**Brakes:** " + ("; ".join(b["brakes"]) if b["brakes"] else "none"),
        "**Notes:** " + ("; ".join(b.get("notes", [])) or "none"),
        "",
        b["summary"] or "",
        "",
        f"Screened {len(wl)} stocks ({', '.join(f'{k}: {wl.lists.str.contains(k).sum()}' for k in SCREENS)}); "
        f"{int(p.qualifies.sum())} qualify (tightness + bounce support), {int(p.focus.sum())} of them ready → "
        "tomorrow's focus list.",
        "",
        "Rules (``focus.py``): qualifies = liquid, ADR ≥ 3%, move ≥ 30, base ≥ 20, tightness ≥ 60, ≥ 1 held "
        "bounce on a rising 10/20/50 MA · ready = tight day, fresh, ≤ 1 ADR above the 10 EMA, tight-day "
        "volume < 0.8× base. Paper trading — the 2024–25 holdout did NOT confirm these rules.",
        "",
        "## Tomorrow's focus list (qualifies + ready) — ranked by bounces, then tightness",
        "",
        "Trigger = the higher of the range high and the 30-min ORH (no entries before 10:00); stop = low of day, "
        f"entry at most {bo.LOD_MAX_ADR:g} ADR above it.",
        "",
    ]
    show = ["rank", "ticker", "lists", "support_bounces", "bounce_days", "tightness_score", "td_vol_vs_base",
            "close", "range_high", "dist_to_range_high_adr", "max_stop_usd", "shares_at_max_stop", "flags",
            "days_to_earnings"]
    f = p[p.focus][[c for c in show if c in p]].round(2)
    lines.append(f.to_markdown(index=False) if len(f) else "_none today_")
    lines += ["", "## Qualifies but not ready (what's missing)", ""]
    q = p[p.qualifies & ~p.focus]
    lines.append(q[[c for c in ["rank", "ticker", "support_bounces", "tightness_score", "missing", "range_high",
                                "dist_to_range_high_adr", "flags"] if c in q]].round(2).to_markdown(index=False)
                 if len(q) else "_none_")
    lines += ["", "## Near misses (top 10 by tightness that don't qualify)", ""]
    w = p[~p.qualifies].sort_values("tightness_score", ascending=False).head(10)
    lines.append(w[[c for c in ["rank", "ticker", "lists", "support_bounces", "tightness_score", "missing",
                                "range_high", "dist_to_range_high_adr", "flags"] if c in w]]
                 .round(2).to_markdown(index=False))
    try:
        guide = positions_now(live_prices=False)
    except Exception as e:  # noqa: BLE001
        guide, lines = [], lines + ["", f"(open positions unavailable: {type(e).__name__}: {e})"]
    if guide:
        lines += ["", "## Open positions — what each exit style says for the next session", ""]
        for g in guide:
            lines.append(f"- **{g['ticker']}** entry {g['entry']:.2f}, stop {g['stop']:.2f}, last close "
                         f"{g['last_close']:.2f} ({g['r_now']}R)")
            for k in ("jeff", "kulla10", "kulla20"):
                lines.append(f"  - {k}: {g[k]['status']}, {g[k]['r']}R, stops {g[k]['stops_now']}, next: {g[k]['next']}")
    lines += ["", "Fundamentals (growth, cash flow, SSGR) are in plan.csv for information only."]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------- phase 2: intraday checks (live)
JOURNAL_DIR = SYSTEM_DIR / "journal"
SIGNALS = "signals.csv"       # what each check SHOWED (actionable rows), at the time it ran
CHECKS = "checks.csv"         # one row per check run
DECISIONS = "decisions.csv"   # what the USER did: take / skip (exits come in phase 3)
ACTIONABLE = ("BREAKOUT", "BREAKOUT – low RVOL", "Watch – buy-stop valid")
BLOCKING_FLAGS = ("earnings_5d",)   # shown as "don't take" in the check
SIGNAL_COLS = ["status", "flags", "price", "trigger", "orh", "range_high", "lod", "lod_dist_atr", "rvol",
               "rvol_10d", "entry_score", "final_score", "entry", "entry_basis", "stop", "stop_pct",
               "shares", "position_usd", "risk_usd", "last_bar", "bar_age_min"]


def _plan_for(day: pd.Timestamp) -> tuple[Path, pd.DataFrame, dict]:
    """The plan made after the last session before ``day`` (its folder, rows, budget)."""
    folders = sorted(p for p in SYSTEM_DIR.glob("20??-??-??") if p.is_dir() and pd.Timestamp(p.name) < day
                     and (p / "plan.csv").exists())
    if not folders:
        raise FileNotFoundError(f"No plan before {day.date()} in {SYSTEM_DIR} — run `system plan` after the close")
    f = folders[-1]
    budget = json.loads((f / "budget.json").read_text()) if (f / "budget.json").exists() else {}
    return f, pd.read_csv(f / "plan.csv"), budget


def _read(name: str) -> pd.DataFrame:
    p = JOURNAL_DIR / name
    return pd.read_csv(p, encoding="utf-8-sig") if p.exists() else pd.DataFrame()


def _append(name: str, rows: list[dict]) -> None:
    if not rows:
        return
    JOURNAL_DIR.mkdir(parents=True, exist_ok=True)
    old = _read(name)
    new = pd.DataFrame(rows)
    (pd.concat([old, new], ignore_index=True) if len(old) else new).to_csv(
        JOURNAL_DIR / name, index=False, encoding="utf-8-sig")


def taken_today(day: pd.Timestamp) -> list[str]:
    d = _read(DECISIONS)
    if not len(d):
        return []
    return d[(d.session == str(day.date())) & (d.action == "take")].ticker.tolist()


def check(equity: float, *, date: str | None = None, at: str | None = None,
          rvol_min: float = bo.RVOL_MIN) -> pd.DataFrame:
    """Phase 2 — what is actionable RIGHT NOW (or at ``date``/``at`` for a test replay of one
    moment). Scans the focus list of the plan made after the previous session with the day's risk
    budget, logs the actionable rows to ``signals.csv`` exactly as shown, and books nothing: the
    user decides and records with ``record``. Each row gets ``action``: what the rules say now."""
    now = pd.Timestamp.now(tz=bo.NY)
    day = pd.Timestamp(date).normalize() if date else now.normalize().tz_localize(None)
    folder, p, budget = _plan_for(day)
    focus = p[p.focus.astype(bool)]
    risk = float(budget.get("risk_pct", 0.0))
    max_new = int(budget.get("max_new_trades", 0))
    if not len(focus):
        s = pd.DataFrame(columns=["ticker", "status", "action"])
        s.attrs.update({"session": str(day.date()), "as_of": now.strftime("%Y-%m-%d %H:%M"), "live": False})
    else:
        s = bo.scan(focus.ticker.tolist(), equity=equity, risk_pct=risk or bo.RISK_PCT,
                    date=date, at=at, rvol_min=rvol_min)
    day = pd.Timestamp(s.attrs["session"])
    taken = taken_today(day)
    left = max(max_new - len(taken), 0)
    actions = []
    for r in s.itertuples():
        st = r.status
        blocked = [f for f in BLOCKING_FLAGS if f in str(getattr(r, "flags", ""))]
        if r.ticker in taken:
            a = "already taken today"
        elif st not in ACTIONABLE:
            a = ""
        elif blocked:
            a = f"don't take ({blocked[0]})"
        elif risk <= 0:
            a = "don't take (regime: no new risk)"
        elif left <= 0:
            a = "don't take (max new trades reached)"
        elif st == "BREAKOUT":
            a = "ENTER NOW"
        elif st == "Watch – buy-stop valid":
            a = f"BUY-STOP at {r.trigger:.2f}"
        else:
            a = "wait (low RVOL)"
        actions.append(a)
    s["action"] = actions
    s.attrs.update({"plan_date": folder.name, "budget": budget, "taken_today": taken,
                    "trades_left": left, "journal": str(JOURNAL_DIR),
                    "positions": positions_now(live_prices=bool(s.attrs.get("live")))})
    stamp = now.strftime("%Y-%m-%d %H:%M")
    as_of = s.attrs["as_of"]
    _append(SIGNALS, [{"checked_at": stamp, "as_of": as_of, "session": str(day.date()), "live": s.attrs.get("live"),
                       "ticker": r["ticker"], "action": r["action"], "regime": budget.get("regime"),
                       "risk_pct": risk, **{c: r.get(c) for c in SIGNAL_COLS}}
                      for _, r in s.iterrows() if r["status"] in ACTIONABLE])
    _append(CHECKS, [{"checked_at": stamp, "as_of": as_of, "session": str(day.date()), "plan_date": folder.name,
                      "regime": budget.get("regime"), "risk_pct": risk, "max_new": max_new,
                      "taken_today": len(taken), "focus": len(focus),
                      **{f"n_{k}": v for k, v in s.status.value_counts().items()}}])
    return s


def record(ticker: str, action: str, *, price: float | None = None, shares: int | None = None,
           stop: float | None = None, note: str = "", when: str | None = None,
           time: str | None = None) -> dict:
    """The user's decision → ``decisions.csv``. ``action`` = take / skip / exit.

    take / skip: price, stop and shares default to the latest signal shown for the stock today
    (pass your real fill); the row keeps the signal's context (status, trigger, RVOL, regime,
    score) next to what you did. exit: price required; shares default to everything still open
    (pass fewer for a partial). ``when`` = the session date, ``time`` = HH:MM New York of the fill
    (default: now)."""
    action = action.lower()
    if action not in ("take", "skip", "exit"):
        raise ValueError("action must be 'take', 'skip' or 'exit'")
    t = ticker.upper().replace(".", "-")
    now = pd.Timestamp.now(tz=bo.NY)
    session = (pd.Timestamp(when).normalize() if when else now.normalize().tz_localize(None))
    fill_time = time or (now.strftime("%H:%M") if not when else None)
    if action == "exit":
        pos = open_positions()
        pos = pos[pos.ticker == t] if len(pos) else pos
        if not len(pos):
            raise ValueError(f"No open position in {t}")
        if not price:
            raise ValueError("pass the exit price")
        left = int(pos.shares_open.iloc[0])
        shares = min(int(shares), left) if shares else left
        row = {"recorded_at": now.strftime("%Y-%m-%d %H:%M"), "session": str(session.date()),
               "fill_time": fill_time, "ticker": t, "action": "exit", "price": price, "shares": shares,
               "trade_id": pos.trade_id.iloc[0], "note": note}
        _append(DECISIONS, [row])
        return row
    sig = _read(SIGNALS)
    sig = sig[(sig.ticker == t) & (sig.session == str(session.date()))] if len(sig) else sig
    last = sig.iloc[-1] if len(sig) else pd.Series(dtype=object)
    price = price if price else last.get("price")
    stop = stop if stop else last.get("lod")
    if action == "take" and (price is None or stop is None or pd.isna(price) or pd.isna(stop)):
        raise ValueError(f"No signal for {t} today — pass price and stop")
    if action == "take" and not shares:
        shares = int(last.get("shares")) if pd.notna(last.get("shares", np.nan)) else None
    row = {"recorded_at": now.strftime("%Y-%m-%d %H:%M"), "session": str(session.date()),
           "fill_time": fill_time, "ticker": t, "action": action, "price": price, "stop": stop, "shares": shares,
           "trade_id": f"{session:%Y-%m-%d}-{t}" if action == "take" else None,
           "risk_per_share": (price - stop) if action == "take" else None,
           "risk_usd": (price - stop) * shares if action == "take" and shares else None, "note": note,
           **{f"signal_{c}": last.get(c) for c in ("checked_at", "status", "action", "trigger", "lod_dist_atr",
                                                   "rvol", "rvol_10d", "entry_score", "final_score", "flags",
                                                   "regime", "risk_pct")}}
    _append(DECISIONS, [row])
    return row


def open_positions() -> pd.DataFrame:
    """Your taken trades with shares still open (takes minus recorded exits)."""
    d = _read(DECISIONS)
    if not len(d) or "take" not in set(d.action):
        return pd.DataFrame(columns=["trade_id", "ticker", "shares_open"])
    takes = d[d.action == "take"].copy()
    ex = d[d.action == "exit"].groupby("trade_id").shares.sum() if "exit" in set(d.action) else pd.Series(dtype=float)
    takes["shares_open"] = takes.shares - takes.trade_id.map(ex).fillna(0)
    return takes[takes.shares_open > 0]


def positions_now(live_prices: bool = True) -> list[dict]:
    """Open positions: each exit style's stops and next action (phase 3 simulation from your
    entry), the price now (Yahoo quote when live, else the last close) and alerts when the price
    is at or below a style's stop."""
    if not len(open_positions()):
        return []
    from . import journal
    guide = journal.positions_guide()
    q = bo.live_quotes([g["ticker"] for g in guide]) if live_prices and guide else {}
    for g in guide:
        px = q.get(g["ticker"], {}).get("price", g["last_close"])
        g["price_now"] = px
        g["r_now"] = round((px - g["entry"]) / (g["entry"] - g["stop"]), 2) if g["entry"] > g["stop"] else None
        g["alerts"] = [f"{s}: price {px:.2f} ≤ stop {max(g[s]['stops_now']):.2f}" for s in journal.STYLES
                       if g[s]["status"] == "open" and g[s]["stops_now"] and px <= max(g[s]["stops_now"])]
    return guide


def _notify(title: str, text: str) -> None:
    """A macOS notification (no-op elsewhere)."""
    import subprocess
    safe = lambda s: s.replace('"', "'")
    try:
        subprocess.run(["osascript", "-e", f'display notification "{safe(text)}" with title "{safe(title)}" '
                        'sound name "Glass"'], check=False, timeout=10)
    except Exception:  # noqa: BLE001
        pass


def watch(equity: float, *, every: int = 30, start: str = "10:00", last: str = "15:30") -> None:
    """Run ``check`` every ``every`` minutes from ``start`` to ``last`` (New York time) and pop a
    macOS notification when a stock newly becomes actionable (ENTER NOW / BUY-STOP) or its
    action changes. Runs in your terminal; stop it with Ctrl-C. Books nothing."""
    import time as _time

    hh, mm = (int(v) for v in start.split(":"))
    lh, lm = (int(v) for v in last.split(":"))
    shown: dict[str, str] = {}
    while True:
        now = pd.Timestamp.now(tz=bo.NY)
        first = now.normalize() + pd.Timedelta(hours=hh, minutes=mm)
        end = now.normalize() + pd.Timedelta(hours=lh, minutes=lm)
        if now.weekday() >= 5 or now > end + pd.Timedelta(minutes=1):
            print(f"{now:%H:%M} — market day over (last check {last}). Stopping.")
            return
        if now < first:
            wait = (first - now).total_seconds()
            print(f"{now:%H:%M} — waiting until {start} New York time ({wait / 60:.0f} min)")
            _time.sleep(wait)
            continue
        try:
            s = check(equity)
            _print_check(s)
            hot = s[s.action.str.startswith(("ENTER", "BUY-STOP"))]
            new = [f"{r.ticker}: {r.action}" for r in hot.itertuples() if shown.get(r.ticker) != r.action]
            shown.update({r.ticker: r.action for r in hot.itertuples()})
            if new:
                _notify(f"Momentum: {len(new)} actionable", " · ".join(new)[:200])
            alerts = [f"{g['ticker']} {al}" for g in s.attrs.get("positions", []) for al in g["alerts"]]
            fresh = [al for al in alerts if al not in shown]
            shown.update({al: al for al in fresh})
            if fresh:
                _notify("Momentum: position at a stop", " · ".join(fresh)[:200])
        except Exception as e:  # noqa: BLE001 — keep watching
            print(f"{now:%H:%M} check failed: {type(e).__name__}: {e}")
        nxt = now.normalize() + pd.Timedelta(hours=hh, minutes=mm)
        while nxt <= pd.Timestamp.now(tz=bo.NY):
            nxt += pd.Timedelta(minutes=every)
        if nxt > end + pd.Timedelta(minutes=1):
            print(f"Last check done ({last}). Stopping.")
            return
        _time.sleep((nxt - pd.Timestamp.now(tz=bo.NY)).total_seconds())


def _print_check(s: pd.DataFrame) -> None:
    a, b = s.attrs, s.attrs["budget"]
    print(f"\n=== {a.get('as_of')}{' (live)' if a.get('live') else ''} · plan {a['plan_date']} · "
          f"{b.get('regime')}: {b.get('risk_pct')}% risk, {a['trades_left']} of {b.get('max_new_trades')} "
          f"new trades left · taken today: {', '.join(a['taken_today']) or 'none'}")
    cols = ["ticker", "action", "status", "flags", "price", "trigger", "lod", "lod_dist_atr", "rvol",
            "rvol_10d", "entry", "stop", "shares", "risk_usd", "last_bar"]
    with pd.option_context("display.width", 250, "display.max_columns", 30, "display.max_rows", 100):
        print(s[[c for c in cols if c in s]].round(2).to_string(index=False) if len(s) else "no focus stocks")
    for g in a.get("positions", []):
        print(f"  position {g['ticker']}: entry {g['entry']:.2f} stop {g['stop']:.2f} now {g['price_now']:.2f} "
              f"({g['r_now']}R) · " + " · ".join(f"{k}: {g[k]['status']} {g[k]['r']}R, stops {g[k]['stops_now']}, "
                                                 f"next: {g[k]['next']}" for k in ('jeff', 'kulla10', 'kulla20')))
        for al in g["alerts"]:
            print(f"  ⚠ {g['ticker']} {al}")


# ---------------------------------------------------------------- phase 4 helpers (historical replay only)
def _avg_cum_curve(five: pd.DataFrame, day: pd.Timestamp, n: int) -> dict | None:
    """Average cumulative volume by minute of day (570 = 09:30 … 960 = 16:00) over the last ``n``
    full sessions before ``day`` — the same feed as today's bars — linear within each 5-min bar."""
    x = five[five.index.normalize().tz_localize(None) < day]
    x = x[(x.index.time >= bo.OPEN) & (x.index.time < bo.CLOSE)]
    if not len(x):
        return None
    d = x.index.normalize()
    last = pd.Series(x.index.time, index=x.index).groupby(d).max()
    full = last[last >= dtime(15, 55)].index[-n:]
    x = x[x.index.normalize().isin(full)]
    if len(full) < min(bo.MIN_RVOL_SESSIONS, n):
        return None
    end = x.index.hour * 60 + x.index.minute + 5
    grid = pd.DataFrame({"d": x.index.normalize(), "m": end, "v": x.Volume.values})
    cum = grid.pivot_table(index="m", columns="d", values="v", aggfunc="sum").fillna(0).cumsum()
    avg = cum.mean(axis=1)
    avg.loc[570] = 0.0
    avg = avg.sort_index().reindex(range(570, 961)).interpolate()
    return avg.to_dict()


def _entries(t: str, one: pd.DataFrame, five: pd.DataFrame, row: pd.Series, day: pd.Timestamp,
             T: pd.Timestamp, rvol_min: float) -> dict | None:
    """Minute-by-minute (10:00 → T) on the session's 1-minute bars: the first minute the stock is
    a valid BREAKOUT — close above the trigger (higher of the 30-min ORH and the plan's range
    high), entry ≤ 0.6 ATR above the low of day, RVOL ≥ ``rvol_min`` (TradingView volume vs its
    own same-time average). Fill = the trigger if price crossed it in that minute (a resting
    buy-stop), else that minute's close. If it never becomes valid but did trade above the
    trigger, the first such minute is returned with the reason it wasn't valid."""
    x = bo._session(one, day)
    x = x[x.index + pd.Timedelta(minutes=1) <= T]
    if not len(x) or x.index[-1].time() < bo.OR_END:
        return None
    orh = float(x[x.index.time < bo.OR_END].High.max())
    rh = float(row.range_high)
    trigger = max(orh, rh)
    atr = row.atr_pct / 100 * row.close
    after = x[x.index.time >= bo.OR_END]
    lod = x.Low.cummin()
    prev_close = x.Close.shift(1)
    curve50 = _avg_cum_curve(five, day, bo.RVOL_SESSIONS) if five is not None else None
    curve10 = _avg_cum_curve(five, day, 10) if five is not None else None
    first_fail = None
    for ts, b in after.iterrows():
        if b.Close <= trigger and b.High <= trigger:
            continue
        crossed = prev_close.loc[ts] <= trigger
        fill = max(trigger, b.Open) if crossed else b.Close
        if b.Close <= trigger and not crossed:
            continue
        mins = ts.hour * 60 + ts.minute + 1                  # minute of day at the bar's end
        cum = x.Volume.loc[:ts].sum()
        rvol = cum / curve50.get(mins, np.nan) if curve50 is not None else np.nan
        rvol10 = cum / curve10.get(mins, np.nan) if curve10 is not None else np.nan
        lod_now = float(lod.loc[ts])
        dist = (fill - lod_now) / atr
        rec = {"ticker": t, "fill_time": ts.strftime("%H:%M"), "entry": round(float(fill), 4),
               "entry_type": "buy-stop" if crossed else "market", "stop": lod_now,
               "risk_per_share": fill - lod_now, "lod_dist_atr": dist, "rvol": rvol, "rvol_10d": rvol10,
               "orh": orh, "range_high": rh, "trigger": trigger}
        if dist <= bo.LOD_MAX_ATR and pd.notna(rvol) and rvol >= rvol_min and fill > lod_now:
            return {**rec, "valid": True, "reason": ""}
        if first_fail is None:
            why = "too far from LoD" if dist > bo.LOD_MAX_ATR else "low RVOL"
            first_fail = {**rec, "valid": False, "reason": why}
    return first_fail




# ---------------------------------------------------------------- CLI
USAGE = """usage: python -m agents.evaluator.momentum.system <command>
  plan   [--equity N] [--date YYYY-MM-DD]          end-of-day plan (after 16:30 New York)
  check  --equity N [--date D --at HH:MM]          what's actionable now (books nothing)
  watch  --equity N [--every 30]                   check every 30 min 10:00–15:30 + Mac alerts
  record TICKER take|skip|exit [--price P --shares N --stop S --time HH:MM --date D --note TEXT]
  positions                                       open positions: stops + next action per exit style
  report                                          results: your trades + every signal shown"""


def main(argv: list[str]) -> None:
    def opt(name, cast=str):
        if name in argv:
            i = argv.index(name)
            v = argv[i + 1]
            del argv[i:i + 2]
            return cast(v)
        return None
    if not argv or argv[0] not in ("plan", "check", "watch", "record", "positions", "report"):
        sys.exit(USAGE)
    cmd = argv.pop(0)
    if cmd == "plan":
        p = plan(opt("--date"), equity=opt("--equity", float), with_ssgr="--no-ssgr" not in argv)
        print(Path(p.attrs["folder"], "plan.md").read_text())
    elif cmd == "record":
        kw = dict(price=opt("--price", float), shares=opt("--shares", int), stop=opt("--stop", float),
                  note=opt("--note") or "", time=opt("--time"), when=opt("--date"))
        if len(argv) < 2:
            sys.exit(USAGE)
        print(record(argv[0], argv[1], **kw))
    elif cmd == "positions":
        for g in positions_now():
            print(json.dumps(g, indent=1, default=str))
    elif cmd == "report":
        from . import journal
        rep = journal.report()
        tt, st = rep.pop("tables")
        print(json.dumps(rep, indent=1, default=str))
    else:
        equity = opt("--equity", float)
        if not equity:
            sys.exit("--equity is required")
        if cmd == "check":
            _print_check(check(equity, date=opt("--date"), at=opt("--at")))
        else:
            watch(equity, every=opt("--every", int) or 30)


if __name__ == "__main__":
    main(sys.argv[1:])
