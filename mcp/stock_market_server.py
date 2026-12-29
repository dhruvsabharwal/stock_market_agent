import asyncio
import os
import sys
import json
from typing import List, Dict, Any
from mcp.server.fastmcp import FastMCP

# Add the project root to the path so we can import agents
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(project_root)

try:
    from agents.combined_agent.combined import analyze_stock, analyze_multiple_stocks
    from agents.fundamental_analysis_agent.fundamental_analysis import FundamentalAnalysis
    from agents.technical_analysis_agent.technical_analysis import TechnicalAnalysis
    from agents.base_breakout_strategy.advanced_base_breakout import AdvancedBaseBreakoutAnalyzer
except ImportError as e:
    print(f"Error importing agents: {e}")
    sys.exit(1)

# Initialize FastMCP server
mcp = FastMCP("StockMarketAgent")

@mcp.tool()
async def analyze_stock_full(ticker: str) -> str:
    """
    Perform a comprehensive (fundamental + technical) analysis of a single stock.
    Returns a JSON string with scores and detailed metrics.
    
    Args:
        ticker: The stock ticker symbol (e.g., 'AAPL', 'MSFT').
    """
    f_an = FundamentalAnalysis()
    t_an = TechnicalAnalysis()
    
    result = await analyze_stock(ticker, f_an, t_an)
    
    # Clean up results for JSON serialization if needed
    # (The combined analysis result is usually a dict)
    return json.dumps(result, indent=2, default=str)

@mcp.tool()
async def analyze_multiple_stocks_batch(tickers: List[str], batch_size: int = 5) -> str:
    """
    Perform comprehensive analysis for a list of stock tickers in batches.
    
    Args:
        tickers: List of stock ticker symbols.
        batch_size: Number of stocks to process concurrently (default: 5).
    """
    results = await analyze_multiple_stocks(tickers, batch_size=batch_size)
    return json.dumps(results, indent=2, default=str)

@mcp.tool()
async def get_fundamental_analysis(ticker: str) -> str:
    """
    Retrieve only the fundamental analysis and metrics for a stock.
    
    Args:
        ticker: The stock ticker symbol.
    """
    f_an = FundamentalAnalysis()
    result = await f_an.analyze_single_stock(ticker)
    return json.dumps(result, indent=2, default=str)

@mcp.tool()
async def get_technical_analysis(ticker: str) -> str:
    """
    Retrieve only the technical analysis, indicators, and signals for a stock.
    
    Args:
        ticker: The stock ticker symbol.
    """
    t_an = TechnicalAnalysis()
    df, stock = await t_an.get_stock_data(ticker)
    
    if df is None:
        return f"Error: Could not fetch technical data for {ticker}"
        
    result = await t_an.complete_technical_analysis(df)
    return json.dumps(result, indent=2, default=str)

@mcp.tool()
def get_base_breakout_analysis(ticker: str) -> str:
    """
    Perform an Advanced Base Breakout Strategy analysis for a single stock.
    Returns a detailed JSON string with scores, technicals, and fundamental metrics.
    
    Args:
        ticker: The stock ticker symbol.
    """
    analyzer = AdvancedBaseBreakoutAnalyzer()
    result = analyzer.analyze(ticker)
    return json.dumps(result, indent=2, default=str)

@mcp.tool()
def get_base_breakout_analysis_batch(tickers: List[str], max_workers: int = 5) -> str:
    """
    Perform Advanced Base Breakout Strategy analysis for multiple stocks in parallel.
    Returns a JSON string containing a list of analysis results.
    
    Args:
        tickers: List of stock ticker symbols.
        max_workers: Maximum number of parallel threads (default: 5).
    """
    analyzer = AdvancedBaseBreakoutAnalyzer(max_workers=max_workers)
    results = analyzer.analyze_batch(tickers)
    return json.dumps(results, indent=2, default=str)

SETUP_SCORE_KEYS = [
    "ticker", "tight_day", "stale", "close_source", "final_score", "move_score", "base_score", "tightness_score",
    "support_score", "market_score", "all_gates", "c_liquid", "c_adr", "c_tight_day",
    "c_fresh", "user_example", "my_comments", "close", "adr_pct", "avg_dollar_vol_20d",
    "s_body_pct", "s_chg_pct", "move_start", "move_end", "move_pct", "move_days",
    "pace_pct_per_day", "vs_200sma_pct", "base_days", "base_depth", "higher_lows",
    "mmfi", "mmtw", "qqq_10v20_adr", "iwm_10v20_adr", "group_etf", "group_vs50_adr", "error",
]


@mcp.tool()
async def score_momentum_setup(tickers: List[str], date: str = "", offline: bool = False) -> str:
    """
    Score stocks with the setup scorecard (explosive move → base → tight day), as of
    a day treated as the TIGHT DAY: every score uses only bars up to and including
    that day, so a breakout the next day is never counted.

    Scores are 0-100: move, base (× how little of the move it gave back), tightness,
    support, final = average of those four; market = breadth / index trend / group
    context, shown separately and NOT part of final. Every stock gets scores; the
    model-case gates are flags only: c_liquid ($500k+ 20-day volume, $5+), c_adr
    (ADR >= 3%), c_tight_day (body <= 2%, change <= 3%), c_fresh (no breakout already
    under way), all_gates = all four. user_example / my_comments are the user's own
    notes from the feedback log, if any.

    Also writes/updates runs/momentum/live/live_scores_<date>.csv for review in Excel.

    Args:
        tickers: Stock tickers, e.g. ["NVDA", "PLTR"].
        date: The tight day, YYYY-MM-DD. Empty = the latest finished trading day
              (a later date is pulled back to it; a holiday/weekend uses the session before).
        offline: True = read prices from the local cache only (no download).
    """
    import contextlib
    import io

    log = io.StringIO()

    def work():
        # stdout is the MCP channel — keep the run's prints off it. In a worker
        # thread because the breadth refresh runs its own asyncio loop.
        with contextlib.redirect_stdout(log):
            from agents.evaluator.momentum import live
            return live.run(tickers, asof=date or None, offline=offline)

    try:
        df = await asyncio.to_thread(work)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}", "log": log.getvalue()[-2000:]})
    cols = [c for c in SETUP_SCORE_KEYS if c in df.columns]
    rows = df[cols].round(2).astype(object).where(df[cols].notna(), None)
    return json.dumps({
        "as_of": str(df["tight_day"].dropna().max()) if df["tight_day"].notna().any() else None,
        "note": log.getvalue().strip().splitlines()[-1] if log.getvalue().strip() else "",
        "rows": rows.to_dict(orient="records"),
    }, indent=1, default=str)


BREAKOUT_KEYS = [
    "rank", "ticker", "status", "flags", "entry_score", "es_tightness", "es_rvol", "es_setup",
    "price", "price_source", "chg_pct", "orh", "range_days", "range_high", "trigger", "re_orh",
    "high_7d", "base_high", "room_to_7d_high_adr", "room_to_base_high_adr", "lod",
    "lod_dist_atr", "lod_dist_adr", "rvol", "rvol_10d", "rvol_tv_screener", "rvol_source",
    "pct_of_avg_day", "final_score", "tightness_score", "vars_1m", "vars_3m",
    "ext_50ma_atr", "days_to_earnings", "industry", "entry", "entry_basis", "stop", "stop_pct",
    "shares", "position_usd", "position_pct", "risk_usd", "sized_by", "stop_1", "stop_2", "stop_3",
    "shares_per_tranche", "kulla_stop_within_adr", "bonde_4pct_on_volume", "last_bar", "bar_age_min",
]


@mcp.tool()
async def scan_breakouts(equity: float, tickers: List[str] = [], risk_pct: float = 0.25,
                         max_position_pct: float = 20.0, rvol_min: float = 1.2,
                         date: str = "", at: str = "", range_days: int = 0) -> str:
    """
    Intraday breakout scanner: which of these stocks are breaking out right now, ranked by
    entry quality, with a position size. Run it any time during the session.

    Trigger = price above the 30-minute opening-range high (09:30–10:00) AND the recent range
    high: the highest high of the longest 3–7-session window (through yesterday) whose span is
    within 1.5 ADR — the top of the tight area (range_days fixes the window). The whole base's
    high is NOT required; it and the 7-day high are shown as overhead (room in ADR). Entry must be within
    1 ADR of the low of day (Kullamägi; was Jeff Sun's 0.6 ATR until 11/2026); rvol = volume so far vs normal by this clock time
    over 50 sessions (the gate, at rvol_min, and the score); rvol_10d = the same over 10
    sessions; rvol_tv_screener (live only) = TradingView's own 10-day RVOL, 15 min delayed.
    entry_score = average of es_tightness (100 at the low of day → 0 at 1 ADR above it),
    es_rvol (0 at 1× → 100 at 3×+) and es_setup (yesterday's final score). Setup scores are as of YESTERDAY. Checklist flags
    (Jeff Sun): extended > 4× ATR% above the 50-day, into a falling 200-day, earnings within
    5 sessions, biotech; Kullamägi stop ≤ 1 ADR; Bonde 4% on volume. Also the market regime
    and SPY's extension above its 50-day (information only).

    status: BREAKOUT · BREAKOUT – low RVOL · Watch – buy-stop valid (not triggered, but a
    buy-stop at the trigger would still be tight) · Pass – too far from LoD · Watch – trigger
    too far from LoD · Opening range forming (before 10:00) · No data.
    Ranked by status, then flags, then entry_score (equal-weight tightness, RVOL, setup score;
    not fitted). Trade: entry = price now (or the trigger as a buy-stop), stop = low of day,
    shares = equity × risk_pct% ÷ (entry − stop), capped at max_position_pct% of equity;
    stop_1/2/3 = Jeff Sun's 3-stop tranches. It never places orders.

    Data: TradingView intraday bars + Yahoo's live quote (free); live rows show bar_age_min.
    Also writes runs/momentum/live/breakouts_<date>_<HHMM>.csv.

    Args:
        equity: account size in $ (required for sizing).
        tickers: stocks to scan; empty = the momentum watchlist.
        risk_pct: % of equity risked per trade (Jeff Sun: 0.15–0.25).
        max_position_pct: cap on one position, % of equity.
        rvol_min: RVOL needed to confirm.
        date: YYYY-MM-DD to replay a past session (~65 sessions back); empty = today/latest.
        at: HH:MM New York clock time for a replay; empty = now (live) or the close.
        range_days: 3–7 to fix the range-high window; 0 = adaptive.
    """
    import contextlib
    import io

    log = io.StringIO()

    def work():
        with contextlib.redirect_stdout(log):             # stdout is the MCP channel
            from agents.evaluator.momentum import breakouts
            return breakouts.scan(tickers or None, equity=equity, risk_pct=risk_pct,
                                  max_position_pct=max_position_pct, rvol_min=rvol_min,
                                  date=date or None, at=at or None, range_days=range_days or None)

    try:
        df = await asyncio.to_thread(work)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}", "log": log.getvalue()[-2000:]})
    cols = [c for c in BREAKOUT_KEYS if c in df.columns]
    rows = df[cols].round(3).astype(object).where(df[cols].notna(), None)
    return json.dumps({**{k: v for k, v in df.attrs.items()}, "rows": rows.to_dict(orient="records")},
                      indent=1, default=str)


PLAN_KEYS = [
    "rank", "ticker", "focus", "qualifies", "ready", "missing", "lists", "support_bounces", "bounce_days",
    "tightness_score", "move_score", "base_score", "final_score", "tight_day", "fresh", "not_extended",
    "quiet_volume", "ext_10ema_adr", "td_vol_vs_base", "close", "range_days", "range_high", "dist_to_range_high_adr", "max_stop_usd",
    "shares_at_max_stop", "position_at_max_stop", "flags", "days_to_earnings", "vars_1m", "vars_3m",
    "industry", "eps_growth_q_pct", "rev_growth_q_pct", "fcf_margin_pct", "ssgr_pct",
]


@mcp.tool()
async def daily_plan(equity: float = 0, date: str = "", top: int = 40) -> str:
    """
    End-of-day plan for the next session — the daily system for ONE strategy: Kullamägi momentum
    (move → tightness → entry). Run after 16:30 New York time.

    Move = the user's three TradingView screeners (1M > 30%, 3M > 70%, 6M > 100%, with market
    cap > $300M, 60-day avg volume > 300K, 1-month volatility > 3%, volume > 100K, far above the
    52-week low), combined and saved for the day. Tightness = the momentum scorecard as of the
    session, re-checked every evening. qualifies = liquid, ADR ≥ 3%, move ≥ 30, base ≥ 20,
    tightness ≥ 60 and ≥ 1 held bounce on a rising 10/20/50 MA; ready = tight day, fresh, ≤ 1 ADR
    above the 10 EMA, tight-day volume < 0.8× the base average. Tomorrow's focus list = qualifies
    AND ready, ranked by bounces then tightness ('missing' says what keeps a name off). These rules
    are being PAPER-TRADED: the 2024–25 holdout did not confirm them. For each stock: the range
    high (tomorrow's trigger is the higher of it and the 30-min ORH), distance in ADR, the max
    stop (1 ADR) and shares at that stop, Jeff Sun's flags
    (extended, into a falling 200-day, earnings ≤ 5 sessions, biotech), VARS, and fundamentals for
    information only (EPS/revenue growth, FCF, SSGR). Market = the regime → tomorrow's risk % per
    trade and max new trades (thrust/broad 0.25%·3, narrow/pullback 0.15%·2,
    capitulation/correction 0.10%·1, downtrend 0); SPY's extension (Jeff Sun's brake level) and
    Kullamägi's index filter are information only.

    Writes runs/system/<date>/watchlist.csv, plan.csv, plan.md.

    Args:
        equity: account size in $ for the sizing preview (0 = skip).
        date: YYYY-MM-DD to rebuild a past plan from its saved watchlist; empty = today.
        top: number of rows to return (focus list first).
    """
    import contextlib
    import io
    from pathlib import Path

    log = io.StringIO()

    def work():
        with contextlib.redirect_stdout(log):             # stdout is the MCP channel
            from agents.evaluator.momentum import system
            return system.plan(date or None, equity=equity or None)

    try:
        p = await asyncio.to_thread(work)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}", "log": log.getvalue()[-2000:]})
    cols = [c for c in PLAN_KEYS if c in p.columns]
    rows = p[cols].head(top).round(2).astype(object).where(p[cols].head(top).notna(), None)
    b = p.attrs["budget"]
    return json.dumps({
        "session": p.attrs["session"], "screened": p.attrs["screened"], "focus_count": p.attrs["focus"],
        "qualifies_count": p.attrs.get("qualifies"),
        "regime": b["regime"], "exposure": b["exposure"], "risk_pct_per_trade": b["risk_pct"],
        "max_new_trades": b["max_new_trades"], "spy_ext_50ma_atr": b.get("spy_ext_50ma_atr"),
        "mmtw_pct_above_20d": b.get("mmtw_pct_above_20d"),
        "kullamagi_index_filter": b.get("kullamagi_index_filter"), "brakes": b["brakes"],
        "notes": b.get("notes", []),
        "market_summary": b["summary"], "files": str(Path(p.attrs["folder"])),
        "rows": rows.to_dict(orient="records"),
    }, indent=1, default=str)


@mcp.tool()
async def intraday_check(equity: float, date: str = "", at: str = "") -> str:
    """
    Daily system, phase 2 — what is actionable RIGHT NOW. Live only: it never books a trade and
    never looks back in time; the user decides and records with record_decision.

    Uses the plan made after the previous session (daily_plan): scans its focus list (qualifies +
    ready) now with the
    day's risk budget (regime risk % per trade, max new trades) and gives each stock an action:
    ENTER NOW (close above the trigger = higher of 30-min ORH and range high, ≤ 1 ADR above the
    low of day, RVOL ≥ 1.2) · BUY-STOP at <trigger> (not triggered, but an order there would still
    be tight) · wait (low RVOL) · don't take (earnings ≤ 5 sessions / regime no risk / max trades
    reached) · already taken today. Rows carry entry, stop (low of day), suggested shares and $ risk.
    Actionable rows are logged to runs/system/journal/signals.csv as shown. open_positions = your
    open trades with each exit style's stops and next action (simulated from your entry: jeff =
    3 stops / T+3 shave / 10-day; kulla10 / kulla20 = low-of-day stop, sell ½ on day 3, trail the
    10- / 20-day) and alerts when the price is at a style's stop.

    Args:
        equity: account size in $ (for the suggested size).
        date / at: replay one past moment (YYYY-MM-DD, HH:MM New York) for testing; empty = now.
    """
    import contextlib
    import io

    log = io.StringIO()

    def work():
        with contextlib.redirect_stdout(log):             # stdout is the MCP channel
            from agents.evaluator.momentum import system
            return system.check(equity, date=date or None, at=at or None)

    try:
        s = await asyncio.to_thread(work)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}", "log": log.getvalue()[-2000:]})
    cols = ["action"] + [c for c in BREAKOUT_KEYS if c in s.columns]
    rows = s[cols].round(3).astype(object).where(s[cols].notna(), None) if len(s) else None
    a = s.attrs
    return json.dumps({
        "session": a.get("session"), "as_of": a.get("as_of"), "live": a.get("live"),
        "plan_date": a.get("plan_date"), "regime": a["budget"].get("regime"),
        "risk_pct_per_trade": a["budget"].get("risk_pct"), "max_new_trades": a["budget"].get("max_new_trades"),
        "taken_today": a.get("taken_today"), "trades_left": a.get("trades_left"),
        "open_positions": a.get("positions"),
        "rows": rows.to_dict(orient="records") if rows is not None else [],
    }, indent=1, default=str)


@mcp.tool()
async def record_decision(ticker: str, action: str, price: float = 0, shares: int = 0,
                          stop: float = 0, note: str = "", time: str = "", date: str = "") -> str:
    """
    Record the user's own decision in the daily-system journal (runs/system/journal/decisions.csv).
    action = "take", "skip" or "exit". take: pass the real fill price, shares and stop; anything
    left at 0 defaults to the latest signal shown for the stock today (price now, stop = low of
    day, suggested shares); the row keeps that signal's context (status, trigger, RVOL, regime,
    scores). exit: price required; shares default to everything still open (fewer = partial).
    time = HH:MM New York of the fill (default now); date = YYYY-MM-DD if not today. Use only when
    the user says they took, skipped or sold a trade.
    """
    import contextlib
    import io

    try:
        with contextlib.redirect_stdout(io.StringIO()):
            from agents.evaluator.momentum import system
            row = system.record(ticker, action, price=price or None, shares=shares or None,
                                stop=stop or None, note=note, time=time or None, when=date or None)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
    return json.dumps(row, indent=1, default=str)


@mcp.tool()
async def journal_report() -> str:
    """
    Daily system, phase 3 — results so far. your_trades: R per trade from the user's own recorded
    exits ("actual", open trades marked at the last close) next to three SIMULATED exit styles
    from the same entries (jeff: three stops at −⅓R / −⅔R / low of day, +2R shave, T+3 shave and
    breakeven, exit on a close below the 10-day; kulla10 / kulla20: low-of-day stop, sell ½ on day
    3 and breakeven, trail the 10- / 20-day). signals_shown: every stock-day the system showed as
    actionable (signals.csv), simulated from the moment it was shown (ENTER NOW at the shown price;
    BUY-STOP only if price later traded through the trigger) — the forward test of the system
    whether or not the user traded it; split by regime and by the action shown. Stats: n, win
    rate, average win / loss in R, expectancy, total R. Writes trades_report.csv and
    signals_report.csv next to the journal.
    """
    import contextlib
    import io

    def work():
        with contextlib.redirect_stdout(io.StringIO()):
            from agents.evaluator.momentum import journal
            rep = journal.report()
            rep.pop("tables", None)
            return rep

    try:
        rep = await asyncio.to_thread(work)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
    return json.dumps(rep, indent=1, default=str)


@mcp.tool()
def backtest_summary(run: str = "") -> str:
    """
    Daily system, phase 4 — the latest historical replay's results (or a named run folder). The
    replay rebuilds the user's three screeners from daily bars, the scorecard focus list, the
    regime budget, entries on TradingView 30-minute bars (30-min ORH + 3–7-day range high, ≤ 0.6
    ATR from the low of day, RVOL ≥ 1.2, earnings ≤ 5 sessions blocks) and simulated exits (jeff /
    kulla10 / kulla20), over ~1.5 years. Returns: every valid entry's stats per exit style (also
    by regime and month), and a $100k portfolio per style under the regime budget (return, max
    drawdown, trades). Biases: survivorship (today's listings), today's share count for market cap,
    30-min resolution, single-venue RVOL. Runs are made from the terminal:
    `python -m agents.evaluator.momentum.backtest run` (takes several minutes).
    """
    from pathlib import Path
    root = Path(project_root) / "agents/evaluator/runs/system/backtest"
    runs = sorted(p for p in root.glob("run*") if (p / "summary.json").exists()) if root.exists() else []
    if run:
        runs = [p for p in runs if p.name == run]
    if not runs:
        return json.dumps({"error": "no backtest run found — run `python -m agents.evaluator.momentum.backtest run`"})
    return json.dumps({"run": runs[-1].name, **json.loads((runs[-1] / "summary.json").read_text())}, indent=1)


@mcp.tool()
async def market_context(date: str = "", include_groups: bool = True) -> str:
    """
    Where the US market is, for momentum / breakout trading — today or any past date
    (back to 2007). Built from free TradingView data on demand; nothing is stored.

    Returns:
      regime     the market's state from standard practitioner rules (nothing fitted):
                 New uptrend attempt (thrust) · Confirmed uptrend (broad) · Uptrend
                 (narrow) · Pullback in uptrend · Capitulation (rally watch) · Correction ·
                 Downtrend — plus an exposure guide. Built from SPY/QQQ/IWM 10/20/50/200-day
                 trends (2 of 3), MMFI breadth, and Bonde's capitulation / breadth-thrust
                 readings; a thrust attempt fails if SPY undercuts its low. Checked on
                 whole-market data only (2007–2016 and 2017–2026): thrust stretches had the
                 best forward returns and momentum breadth, corrections/downtrends the
                 deepest dips.
      state      each index's trend, market trend, broad/narrow, events (capitulation,
                 thrust, overheated) and their last dates.
      stockbee   Pradeep Bonde's Market Monitor (his public sheet) for the day: 4% up/down
                 counts, 5/10-day ratios, 25%/50% counts, T2108 — with his readings.
      summary    one paragraph: regime, since when, previous regime, index trends,
                 breadth, last capitulation/thrust, leading/lagging themes.
      timeline   current and previous regime stretch, last broad uptrend, last thrust and
                 capitulation days, regime mix over 60/250 sessions, monthly calendar.
      breadth    MMFI/MMTW/MMTH and their changes, advancers/decliners, new highs/lows.
      indexes    SPY/QQQ/IWM vs 10/20/50/200-day averages, off 52-week high.
      today_tape (latest session only) 4% movers on volume, intraday breakout attempts and
                 how many held +4% at the close, leader stocks near highs.
      groups     sectors, industry niches and themes (TradingView's ETF classification —
                 nothing to maintain), leading and lagging by 1-month return vs SPY, with
                 1W/3M, above 50-day, rotation (Leading/Improving/Weakening/Lagging); for the
                 latest session the leading themes/industries list their ETF's top holdings
                 with 1M/3M performance. "breakdown" puts every sector / industry / theme in
                 Bullish (uptrend or pullback + long-term outperformer), Improving (trending
                 up, long-term laggard), Fading (long-term leader breaking down) or Bearish
                 (breaking down + long-term laggard); long-term = avg of 6- and 12-month
                 return vs SPY, which carried forward on group ETFs 2007–2026.

    Args:
        date: YYYY-MM-DD for a past session; empty = the latest finished session.
        include_groups: False skips the sector/industry/theme ranking (faster).
    """
    import contextlib
    import io

    log = io.StringIO()

    def work():
        with contextlib.redirect_stdout(log):             # stdout is the MCP channel
            from agents.evaluator.market import context as mc
            return mc.market_context(date or None, include_groups=include_groups)

    try:
        ctx = await asyncio.to_thread(work)
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}"})
    return json.dumps(ctx, indent=1, default=str)


if __name__ == "__main__":
    # Run the server using stdio transport
    mcp.run(transport='stdio')
