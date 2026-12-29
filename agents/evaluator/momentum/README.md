# Momentum setups

**New chat? Start with [HANDOFF.md](HANDOFF.md)** — goal, working agreement, decisions,
validation, open items.

Explosive move → base (good depth, length, higher lows, support) → tight day → breakout.
Each candidate is scored **as of the tight day** (only bars up to it). The breakout and
forward returns are shown for review only and are never part of a score.

## Scores (0–100)

| Score | What it measures |
|---|---|
| `move_score` | move size, pace, close vs 200-day SMA, straightness |
| `base_score` | depth (how little of the move it gave back) × average of length and higher lows |
| `tightness_score` | five range ratios: base vs move, last 3 days, contraction, tight day |
| `support_score` | days held at rising 10 EMA / 20 EMA / 50 SMA |
| `final_score` | average of the four above |
| `market_score` | breadth (MMFI, MMTW), QQQ/IWM 10-vs-20, group ETF vs 50-day. **Not in the final** |

Exact rules and constants are in the `scorecard.py` docstring.

## Files

| File | Role |
|---|---|
| `scorecard.py` | measures, scores, historical review file (`build()`) |
| `live.py` | score any stocks as of the latest finished day (or `--asof`) |
| `breakouts.py` | intraday breakout scanner: ORH + range-high trigger, RVOL, LoD tightness, checklist, position size |
| `system.py` | the daily system (one strategy, Kullamägi momentum): phase 1 = end-of-day plan |
| `feedback/` | feedback log code + `setup_feedback.csv` (the log, tracked in git) |
| `model_cases.py` | candidate gates (liquid, ADR, tight day, breakout, fresh) + your examples |
| `consolidation_setups.py` | builds the every-day feature panel |
| `daily_snapshot.py` | every-day snapshot of the `StageRangeStrategy` features |
| `ideal_entries.py` | study tickers + hindsight "ideal entry" answer key |
| `watchlist.txt` | default tickers for the live run |
| `notes/` | review notes |
| `research/` | earlier move/base and scoring experiments, replaced by `scorecard.py` |

Shared code stays outside this folder: `data/` (price, breadth and sector caches),
`strategy/` (feature providers, `benchmark_map`), `engine/`, `eval/viz.py`.

## How to run (repo root)

```bash
# Historical review file → runs/momentum/setup_scorecard.csv
.venv/bin/python -c "from agents.evaluator.momentum import scorecard; scorecard.build()"

# Live: watchlist, given tickers, a past day, or the whole universe → runs/momentum/live/
.venv/bin/python -m agents.evaluator.momentum.live
.venv/bin/python -m agents.evaluator.momentum.live NVDA PLTR HOOD
.venv/bin/python -m agents.evaluator.momentum.live NVDA --asof 2024-01-05
.venv/bin/python -m agents.evaluator.momentum.live --universe

# Intraday breakouts (any time in the session; or replay a past session at a clock time)
.venv/bin/python -m agents.evaluator.momentum.breakouts --equity 100000
.venv/bin/python -m agents.evaluator.momentum.breakouts NVDA PLTR --equity 100000 --risk 0.25 --rvol 1.2
.venv/bin/python -m agents.evaluator.momentum.breakouts XERS --equity 100000 --date 2026-11-12 --at 10:40 --range-days 5

# Refresh data (prices, breadth)
.venv/bin/python -m agents.evaluator.data.ingest --breadth-only
```

## Daily system (`system.py`) — Kullamägi momentum: move → tightness → entry

Built in phases; phases 1–4 (end-of-day plan, live intraday checks, exits + results, historical replay) are done.

```bash
# after 16:30 New York time — refuses to run mid-session
.venv/bin/python -m agents.evaluator.momentum.system plan --equity 100000
```

| Step | What | Code |
|---|---|---|
| Move | the user's 3 TradingView screeners via the screener API: 1M > 30% (≥ 50% above the 52-week low), 3M > 70% and 6M > 100% (≥ 100% above the low); all with mcap > $300M, 60-day avg vol > 300K, 1-month volatility > 3%, volume > 100K, NASDAQ/NYSE; combined, saved per day | `system.screen_watchlist` |
| Tightness | scorecard as of the session (live review file + feedback), re-checked every evening. **qualifies** = liquid, ADR ≥ 3%, move ≥ 30, base ≥ 20 (rejects), tightness ≥ 60 and ≥ 1 held bounce on a rising 10/20/50 MA (selectors). **ready** = tight day, fresh, ≤ 1 ADR above the 10 EMA, tight-day volume < 0.8× the base average. **Focus list** (the only names `check` scans) = qualifies + ready, ranked by bounces then tightness; `missing` says what keeps a name off. Paper-trading these rules — the 2024–25 holdout did not confirm them | `focus.py`, `live.run` |
| Tomorrow | range high (trigger floor), distance in ADR, max stop (1 ADR) and shares at it, Jeff Sun's flags, VARS | `breakouts` helpers |
| Market | regime → risk per trade / max new trades: thrust & broad 0.25%·3, narrow & pullback 0.15%·2, capitulation & correction 0.10%·1, downtrend 0. SPY > 4× ATR% above its 50-day (Jeff Sun's brake level) and Kullamägi's index filter (10-day above a rising 20-day) are **information only** | `system.REGIME_RISK` |
| Fundamentals | info only: EPS / revenue growth, FCF, earnings dates (screener), SSGR (focus list, `fundamental_analysis_agent`); no valuation | |

Output `runs/system/<date>/`: `watchlist.csv`, `plan.csv`, `plan.md`, `budget.json`. MCP: `daily_plan(equity, date)`.

**Phase 2 — intraday checks, live only: the system shows, you decide.**

```bash
.venv/bin/python -m agents.evaluator.momentum.system watch --equity 100000   # every 30 min 10:00–15:30 + Mac alerts
.venv/bin/python -m agents.evaluator.momentum.system check --equity 100000   # one check now
.venv/bin/python -m agents.evaluator.momentum.system record VCEL take --price 61 --shares 72 --stop 59.24
.venv/bin/python -m agents.evaluator.momentum.system record LMRI skip --note "didn't like the tape"
```

`check` scans the previous session's focus list **now** with the day's budget and gives each
stock an action: ENTER NOW · BUY-STOP at the trigger · wait (low RVOL) · don't take (earnings
≤ 5 sessions / regime no risk / max trades reached) · already taken today. Nothing is booked and
nothing looks back in time. Actionable rows go to `runs/system/journal/signals.csv` as shown,
each run to `checks.csv`. `watch` repeats the check every 30 minutes and pops a macOS
notification when a stock becomes actionable. `record` writes your decision (real fill, shares,
stop; defaults from the latest signal) to `decisions.csv`, next to the signal it answered.
MCP: `intraday_check(equity)`, `record_decision(ticker, action, price, shares, stop, note)`.

**Phase 3 — exits and results** (`journal.py`; `system positions`, `system report`, MCP
`journal_report`). Your exits: `system record VCEL exit --price 64 [--shares 24] [--time 15:55]`.
On top of your record it *simulates* (analysis only, never booked) three exit styles from your
actual entry:

| Style | Rules |
|---|---|
| `jeff` | 3 stops ⅓ each at −⅓R, −⅔R, the low of day · +2R in days 0–2: sell ⅓ · +4R before day 4: stops to breakeven · T+3 close: sell ⅓, stops to breakeven · day 4+: exit on a close below the 10-day · close ≥ 8× ATR% above the 50-day: sell ⅓ |
| `kulla10` / `kulla20` | stop = low of day · day 3 close: sell ½, stop to breakeven · exit the rest on a close below the 10- / 20-day |

Stops are checked before targets within a bar; the entry day uses 1-min bars after your fill.
Every `check` (and `watch`, with a Mac alert) shows open positions with each style's stops, next
action and an alert at a stop; the evening `plan.md` lists them too. `report` gives win rate,
average win / loss R, expectancy and total R for **your trades** (actual vs each style) and for
**every signal the system showed** (simulated from the moment shown: ENTER NOW at the shown price,
BUY-STOP only if later traded through), split by regime and by the action shown — the forward
test of the system, taken or not. Files: `journal/trades_report.csv`, `signals_report.csv`.
The day-3 sell fraction (½) and the 10/20-day choice are my reading of Kullamägi's "1/3–1/2 after
3–5 days" and "10 or 20 depending on speed" — set in `journal.py`.
The risk table is a combination of Jeff Sun / Kell / Kullamägi / Bonde guidance — none of them
publishes these exact steps. Next: phase 4 (replay ~1.5 years on
TradingView 30-min bars; needs a one-time wider daily-price download — our cache had only 20 of the
91 screener stocks on 11/24).

**Phase 4 — historical replay** (`backtest.py`; MCP `backtest_summary`). A backtest on purpose:
it replays past sessions and never touches the live journal.

```bash
.venv/bin/python -m agents.evaluator.momentum.backtest download   # one-time: universe + 3y daily bars
.venv/bin/python -m agents.evaluator.momentum.backtest run        # replay + report (several minutes)
.venv/bin/python -m agents.evaluator.momentum.backtest portfolio --label run_full_2026-11-24   # rebuild exits/portfolio only (seconds)
```

Per session: the 3 screeners rebuilt from daily bars (calendar-month performance, 52-week low,
60-day volume, 1-month volatility = average daily high/low range, market cap = today's share
count × that day's price) → scorecard focus list as of the session before → regime budget →
entries on TradingView 30-minute bars (exact 30-min ORH; RVOL known before the bar; ambiguous
bars take the wider stop) → earnings ≤ 5 sessions blocks → exits simulated (jeff / kulla10 /
kulla20). Results for every valid entry (no budget) and for a $100k portfolio per style under
the regime budget (≤ 12 open, 20% cap, no margin). `portfolio_trades_<style>.csv` has per trade: shares, position $, risk $, status, exit date,
average exit price, every exit (date, reason, fraction @ price), P&L $ (open trades marked at the
last close), R, and equity at entry. Output `runs/system/backtest/run_*/`.
Biases: survivorship (today's listings only), today's share count, 30-min resolution,
single-venue RVOL — the forward journal is the clean test.

## Intraday breakout scanner (`breakouts.py`)

| Piece | Rule | Source |
|---|---|---|
| Trigger | price above the 30-min opening-range high (09:30–10:00) **and** the recent range high: highest high of the longest 3–7-session window whose span is ≤ 1.5 ADR (`range_days` / `--range-days` fixes it). The base high is not required — shown as overhead with `room_to_base_high_adr` (negative = trigger already above it) | user; Jeff Sun's M30 re-ORH |
| Tightness | entry ≤ 0.6 × ATR above the low of day (ADR version shown too) | Jeff Sun |
| RVOL | volume so far ÷ normal volume by this clock time: `rvol` over 50 sessions (gate at 1.2×, and the score) and `rvol_10d` over 10; live also `rvol_tv_screener` (TradingView's 10-day, 15-min delayed) | Jeff Sun = 50-day; Kullamägi names no period |
| Setup | scorecard as of **yesterday** (the tight day) + VARS 1M/3M | this folder |
| Flags | > 4× ATR% above the 50-day · into a falling 200-day (< 3 ADR clear) · earnings ≤ 5 sessions · biotech | Jeff Sun |
| Entry | entry ≤ 1 ADR above the low of day (the gate; was 0.6 ATR until 11/2026) · 4% on volume above yesterday's (Bonde) · regime · SPY > 4× ATR% above 50-day shown, information only | Kullamägi |
| Size | shares = equity × 0.25% ÷ (entry − LoD), capped at 20% of equity; 3-stop tranches at entry − ⅓R / − ⅔R / LoD | Jeff Sun |

Statuses, best first: BREAKOUT · BREAKOUT – low RVOL · Watch – buy-stop valid (not triggered;
a buy-stop at the trigger would still be tight) · Pass – too far from LoD · Watch – trigger too
far from LoD · Opening range forming. Within a status: fewer flags first, then `entry_score`
= average of `es_tightness` (100 at the low of day → 0 at 1 ADR above it), `es_rvol`
(0 at 1× → 100 at 3×+, 50-day RVOL) and `es_setup` (yesterday's final score) — equal weights,
a starting choice, not fitted.

Data, all free: TradingView intraday bars (tvkit; 1-min for the session, 5-min ~65 sessions
for RVOL) and, live, Yahoo's quote for the last price and the day's consolidated volume.
TradingView's anonymous intraday volume is one venue (~6–8% of the total, steady), so it's only
compared with itself; Yahoo's intraday bars aren't used (bogus volume spikes). Live rows show
`bar_age_min`. Writes `runs/momentum/live/breakouts_<date>_<HHMM>.csv`. Never places orders.

## From Claude (MCP)

`score_momentum_setup(tickers, date, offline)` lives in `mcp/stock_market_server.py` on the
`stock-market` MCP server (registered in Claude Desktop's config, started with
`uv run --directory <repo> python mcp/stock_market_server.py`). Ask in a chat, e.g.
"use score_momentum_setup on NVDA, PLTR, HOOD as of 2024-01-05". Empty date = latest finished
day. After changing the server code, restart the Claude app to load it.

`scan_breakouts(equity, tickers, risk_pct, max_position_pct, rvol_min, date, at)` on the same
server runs the intraday scanner, e.g. "scan breakouts on XERS, VCEL, BILL with equity 100000".

## Feedback

Write comments in the review files (`user_example`, `my_comments`, or any text column
you add, e.g. `label`). Every rebuild / live run first copies new or changed values
into `feedback/setup_feedback.csv` — append-only, one row per change, keyed on ticker +
tight day — then fills the new file from it. Column changes in Excel don't matter; edits
keep their history; nothing is lost if a row drops out of a rebuild. Commit the log to
keep it safe.
