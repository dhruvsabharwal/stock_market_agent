# Momentum setups — handoff for a new chat

> **Newer document: [SYSTEM_HANDOFF_2026-12-29.md](SYSTEM_HANDOFF_2026-12-29.md). Start there.** It covers
> everything since 2026-11-24 and wins where the two disagree. This file stays as the design history.

Read this first, then `README.md` (files, how to run) and the `scorecard.py` docstring
(exact rules). Last updated 2026-11-19 (recent pace).

## 1. What this is and where it stands

Goal: score every candidate setup — **explosive move → base → tight day → breakout** —
on Move, Base, Tightness, Support and a final score, per stock, as of the tight day.
The user reviews the scores in a CSV, writes comments, and the rules get refined from
that feedback. This is a scoring/review tool, not yet a trading rule (no entry, stop
or exit).

Built and working:
- `scorecard.build()` → `runs/momentum/setup_scorecard.csv`: 743 historical candidates
  from 19 study tickers, all scores, the user's 52 comments.
- `live.py`: score any tickers as of the latest finished day or any past day.
- MCP tool `score_momentum_setup` (section 6): the same from a Claude chat.
- Feedback log `feedback/setup_feedback.csv`: every comment, kept forever.
- `market_score`: situational awareness, shown but NOT in the final score.

## 2. How to work with this user

- **Plan first, ask before building.** Propose, pressure-test, wait for a go-ahead.
- **Never slip in a threshold, cap, window or weight of your own.** If you need one,
  say it's your choice and ask. The user has caught invented numbers before.
- **No hard caps / blanket scales.** Proportional curves; 100 may be unreachable.
- **Ignore earnings** for now.
- **Never lose review work.** Comments go through the feedback log; back up the review
  file before rebuilding (`runs/momentum/setup_scorecard_round*.csv` are past backups).
- **Explain a rule's behaviour on real cases before changing it.** Keep it simple — an
  earlier phase drifted into tangents and was reset.
- Use they/them for the user.

## 3. How a score is made

1. **Candidates** (`model_cases.py`): every-day feature panel for the 19 tickers
   (`runs/momentum/daily_snapshot_19.parquet`), gates: liquid ($500k 20-day volume,
   $5+), ADR ≥ 3%, tight day (body ≤ 2%, change ≤ 3%), breakout next day (≥ 3%, volume
   ≥ 1.1× 10-day avg), fresh (not a continuation). The live run uses all gates except
   the breakout, as flag columns only — every stock passed gets scored.
2. **Move / base split** (`scorecard.split_and_measure`): zigzag on CLOSES with reversal
   3 × ADR; move start = last confirmed swing low (or the previous leg's start when that
   low sits inside the previous base); top = highest close since; move end = first
   close within ½ ADR of the top; base = every day after, up to the tight day.
3. **Scores** (0–100):
   - Move = size 40 / pace 30 / close vs 200 SMA 20 / straightness 10. Size = the whole
     move; pace = compounded %/day over the move's last 30 days (whole move if shorter).
     Size and pace on 100·x/(x+half) (half: +100%, 1.5%/day); 200 SMA via R³/(R³+1).
   - Base = depth points × average(length, higher lows) / 100 — neither length nor higher
     lows can rescue a base that gave the move back. Length: 0 at 1 day, full 7–42, 0 at
     63 (Kullamägi: "usually 2 weeks to 2 months"; 7 was the user's choice). Higher lows:
     each swing low in the base vs the swing low before it (may sit in the move), in
     ADRs, logistic 100/(1+e^−x), averaged.
   - Tightness = five ratios (base vs move ADR, last 3 days vs move, contraction across
     the base, last 3 vs base, tight day vs ADR). "Move ADR" = the more volatile of the
     whole move and its last 30 days. Ratio ≥ 1 scores 0 (no credit for loosening);
     below 1, halvings h → 100·h/(h+0.25) (0.84 → 50, 0.5 → 80).
   - Support = days held at the 10 EMA / 20 EMA / 50 SMA × slope credit (rising 1 /
     flat 0.5 / falling 0; steeper rise earns nothing extra); best MA after preference
     10 > 20 > 50 (weights 1 / 0.85 / 0.7 are placeholders).
   - Final = average of the four.
   - Market (column only) = thirds: breadth (MMFI, MMTW as points), QQQ + IWM 10-vs-20
     SMA in ADRs, the stock's group ETF vs its 50 SMA in ADRs (logistic).

## 4. Decisions the user made (don't undo without asking)

- Move = the LAST LEG only, found on closes, window-free ("the truth doesn't change
  because one day drops out"). TSLA 5/29/20's move starting 4/2 is accepted; longer
  pullback-tolerant legs may get a separate engine later.
- Scores must run per stock (fixed rules). Percentile-only scoring was rejected; the
  `*_pct` columns are kept for comparison only.
- Size matters most, then pace; straightness weight low.
- The move START stays on the leg logic (the user reviewed alternatives — restarting
  after a base inside the leg, or picking the most accelerated window — and rejected
  both: "the move was actually correct in most of the cases"). Instead, growth = the
  whole move, explosiveness = its last 30 days, and tightness compares the base with
  the more volatile of the whole move / its last 30 days (GMAB 11/18/26: a quiet
  June–Sept grind made a normal base look loose; tightness 54.8 → 72.2).
- Long-term trend belongs in the move score (bad cases sat 35–62% under the 200 SMA),
  but good setups below the 200 SMA exist (CRWD 4/13/20, TSLA 7/10/19, NVDA 11/30/22).
- Base depth stays its own measure and multiplies the base score (MRNA 1/30/19 gave
  back 73% — base fell 63 → 26).
- Higher lows compare each base swing low with the previous swing low, even if that low
  is in the move (comparing base thirds was rejected).
- Market context stays OUT of the final until there's evidence (section 5).

## 5. Validation — and its weak spot

Metric: **separation** = share of (good, bad/weak) pairs where the good setup scores
higher (0.5 = coin flip). A shuffle test shows what luck can reach.

| | Separation | Luck reaches it |
|---|---|---|
| final_score | 0.96 | never (0 of 5,000 shuffles) |
| group ETF vs 50 SMA | 0.67 | 6% |
| market_score | 0.59 | 22% |

No score predicts the 20-day return across all 743 setups (rank correlation ≈ 0) — the
labels judge setup quality, and the sample is 19 hand-picked winners.

**Weak spot: the good/bad/weak labels were inferred by Claude from the user's comments
and the GOOD/WEAK lists in `model_cases.py`. The user never confirmed them, and they
were never saved in the project (they lived in a temporary scratchpad).** Before quoting
separation numbers again, get labels from the user — the plan discussed was a `label`
column in the review file (good / weak / bad), which the feedback log picks up
automatically, plus a `check()` that computes separation from it.

**Universe test (2026-11-20), market context vs short-term follow-through.** 17,002
tight-range 4%+ breakouts across the cached universe, 2007–2026 (gates as the scorecard,
"tight range" = last 3 days' range < 20-day ADR). Base rate: +0.16% after 5 days, 49% up,
30% close back below the breakout-day low within 5 days. Day-of context (MMFI, MMTW, QQQ
trend, SPY 200, "breakouts working" over 20/60/120 days) shifts 5-day returns by about ±1%
at most, U-shaped in breadth (washed-out < 30 and strong > 70 both best). Whole years
differ more (2008/2022: −1.2/−1.5%, 41–46% up). Tight-day wick: lower-wick-dominant days
beat upper-wick ones, mainly on wide days and leaders (+0.8 vs −0.2% at 5 days); range
width itself doesn't matter; undercuts slightly worse. On the user's labels none of these
separate. Scripts were scratch only (events.py / context.py) — rebuild if needed.

**Score × market phase (2026-11-20).** The scorecard run on all 17,250 universe 4%+
breakouts: final, tightness (high/low or closes), move, base and support scores have ~zero
rank correlation with 5- and 10-day follow-through (|r| < 0.03), also in ADR units, also
for leaders, and in every market phase. Top-scoring setups did NOT do better in good
quarters (+0.18 ADR at 5 days for top final+tightness vs +0.37 for the bottom quarter);
the quarter's phase moved every tier together (bad ≈ −0.25 ADR, good ≈ +0.2…+0.6 ADR).
So for 1–2 week follow-through, market phase matters more than setup score. Untested:
longer holds (Kullamägi trails the 10/20-day for weeks–months).

**Good setups × Nasdaq trend (2026-11-20).** Within top-25% final-score breakouts, a
Nasdaq uptrend (QQQ 10 > 20 SMA, 20 rising) does not change the odds of working (~50% up
after 5 days, ~30% fail either way), but adds to how far they run: good leader setups
+2.1% (±1.3) more at 10 days, positive in 15 of 21 years; +0.7% (±0.4) for all breakouts;
5-day gaps are within noise. QQQ above its 50/200-day or up over a month show no such gap.

**What we were missing — market context, round 2 (2026-11-20).** 65,838 breakout ATTEMPTS
(tight setup, next day trades +4% intraday; only 50% hold +4% at the close — testing only
closed-+4% breakouts hid half the failures), traded Kullamägi-style (stop = tight-day low,
exit first close < 10-day SMA after day 3). The market effect is real and large at the
regime level: profit factor by year 0.57 (2008), 0.66 (2011), 0.69 (2022) vs 1.94 (2013),
1.66 (2020); +20% winners 1.7% of trades in 2008 vs 6.7% in 2013. Day-of gauges mostly
miss it (QQQ 10>20, Bonde 10-day 4% ratio, 25%-quarter primary: ~flat), except extremes —
as Bonde himself says ("rest of the time breadth is not much useful"): extreme selling day
in last 5 days PF 1.26, MMFI ≥ 70 PF 1.29, recent breakout trades strong (60-day PF top
quartile) PF 1.25, vs ~1.0. Combined "green" (any of the three): PF 1.19 vs 1.01, green on
77–89% of 2009/2010/2013 trades vs 10–23% of 2008/2018/2022, but noisy within a year.
Thresholds were picked on this data — needs an out-of-sample check. Biggest data gap:
universe is today's survivors (delisted failures missing). Scratch: bonde.py, trail.py.

**Out-of-sample + portfolio (2026-11-20).** Green rule fitted on 2007–2016 only (MMFI ≥ 75,
OR an extreme 4%-down day in the last 5 days = ≥ 22.6% of stocks (train 98th pct), OR the
last 60 days' closed breakout trades PF ≥ 1.37), frozen, tested on 2017–2026: green PF
1.32 vs 1.03 (each part also held: 1.71 / 1.52 / 1.40 vs ~1.05; QQQ 10>20 did not, 1.08 vs
1.15). Within single years green won only 4 of 10 — the edge is regime-level. Portfolio
(≤ 5 random new trades/day, 2% of equity each): test period, all stocks: always −2.2%/yr,
max DD −58%; green only +2.0%/yr, DD −31%. Leaders: always −0.1%/yr, DD −43%; green only
+3.8%/yr, DD −24%; not-green −4.3%/yr. Base rule is crude (all universe, no quality
filter), so absolute returns are small — the relative gap is the finding. A fixed-slot
portfolio is biased (losers free slots fast) — avoid that model. Scratch: oos.py,
portfolio2.py.

**Group strength + cheap proxies (2026-11-20).** Group ETF above its 50-day: small and
consistent (train 1.06 vs 0.95, test 1.12 vs 1.09); group RS vs SPY 3m: nothing in train,
1.26 vs 0.99 in test; group 10>20: nothing. On top of a green market: green+strong group
1.38 vs green+weak 1.25 — a small extra. Momentum ETFs (FFTY, MTUM, SPHB, ARKK, IWO, IPO,
QQQ) correlate with recent breakout results (60d return ρ 0.4–0.6) but do NOT predict the
next trades (on/off flips between train and test) — no shortcut for "breakouts working".
tvkit's TradingView screener returns the whole US market (~4,900 stocks: OHLC, change,
volume, 10d avg volume, type, Perf.3M, SMA20/50) in one request → today's Bonde counts.

**Ready-made sources, no per-stock pulls (2026-11-20).** User rule: no universe-wide stock
pulls, no hand-maintained theme lists. Found: (1) TradingView screener server-side COUNTS
(filter + range [0,1] → totalCount; one tiny request per count; raw POST to
scanner.tradingview.com/america/scan — tvkit's model has no filter field). (2) TradingView
ETF classification (category/focus/niche .tr fields): ~340 liquid non-leveraged equity
sector/theme ETFs — 11 sectors with industry niches + ~20 themes (Robotics and AI, Nuclear,
Cybersecurity, Space, Digital economy, Renewable…), maintained by TradingView. (3) 20-year
TradingView internals: USI:ADVN.NY/DECL.NY/ADVQ/DECLQ, USI:UVOL/DVOL(Q), INDEX:MAHN/MALN/
MAHQ/MALQ. Extreme selling stand-in: NYSE+Nasdaq declines ≥ 86% of issues (train 98th pct)
in the last 5 days — test PF 3.10 vs 1.08. Down-volume share drifted after 2016 — unusable.
Breakouts working has no aggregated source: momentum ETFs and a "share of recent 4%
breakouts still holding" gauge both failed. Green with ready-made only (MMFI ≥ 75 OR
declines extreme): test PF 1.91 on 9% of trades vs 1.03; adding breakouts working: 1.39 on
22% vs 1.03.

**Breakouts-working from small screens (2026-11-20).** A = intraday hold rate (liquid,
rel vol ≥ 1, high ≥ prev close +4%: share closing ≥ +4%) — inconsistent, info only.
B = average 10-session return of 4%+ breakouts (liquid, rel vol ≥ 1) over the last 60
sessions; green when ≥ +1.48% (train 75th pct): train 1.23 vs 0.93, test 1.18 vs 1.07,
ρ 0.71 with the trade-simulation PF60. Green = MMFI ≥ 75 OR declines extreme OR B ≥ 1.48:
train 1.19 vs 0.89 (38% of trades), test 1.21 vs 1.04 (37%); green share 4–10% of trades
in 2007/2008/2022, 65–70% in 2009/2020. Live inputs: screen 1 (liquid, rel vol ≥ 1, day
range ≥ 4%: ~100–1,000 rows) + screen 2 (gap ≥ 4%) → today's breakouts saved; 10 sessions
later one request for those ~50–150 names → B. Backfill: scratch ab.py.

**Green light from TradingView history only — no stock data, no saved state (2026-11-20).**
User rule: must run on demand for today or any past date. "Breakouts working" stand-in =
MMFI's 60-day average (top quarter ≥ 62.0, fitted 2007–2016): train 1.23 vs 0.92, test
1.40 vs 1.05, ρ 0.68 with breakout follow-through. GREEN = MMFI ≥ 75 OR NYSE+Nasdaq
declines ≥ 86% of issues on any of the last 5 days OR MMFI 60-day avg ≥ 62.0:
train 1.20 vs 0.89 (37% of trades), TEST 1.44 vs 1.02 (22%) — better than the
trade-simulation version (1.39). Green share: 2–9% of trades in 2007/08/14/15/18/22/23,
62–81% in 2009/10/13/20. Inputs: INDEX:MMFI, USI:ADVN.NY, USI:DECL.NY, USI:ADVQ,
USI:DECLQ (20 yr history via tvkit). NH−NL 20d avg adds coverage but dilutes (1.28 test).

**BUILT (2026-11-20): `agents/evaluator/market/` + MCP `market_context(date, include_groups)`.**
On-demand, nothing saved, any date since 2007; light matches the backtest on all 4,941
days. See `market/README.md`. The scorecard's own `market_score` column (thirds of MMFI/
MMTW levels, QQQ/IWM 10v20, group ETF) is now superseded by this light — not yet removed.

**Generic check + MMTW/MMTH (2026-11-20).** Whole-market outcomes (no stock list): when
green, forward 10/20/60-day returns of SPY, IWM, RSP, IWO, SPHB, ARKK were higher in both
periods (test 60d: SPY +4.9 vs +3.2, IWM +4.1 vs +2.2, IWO +4.3 vs +2.3). Longer holds:
light on breakout trades with a 50-day-SMA exit 1.33/0.90 train, 1.64/1.10 test; 60-day
return +9.1% vs +2.3% test. MMTW 60d avg (≥ 59.1) and MMTH top quarter (≥ 72.1) also work
at all horizons; MMTH washed-out flips sign between periods (unusable). Adding them to the
light changes nothing (they overlap with MMFI 60d avg) — keep as information.

**Stockbee Market Monitor — free, public, current (2026-11-20).** stockbee.blogspot.com/p/mm.html
embeds a published Google Sheet (key 0Am_cU8NLIU20dEhiQnVHN3Nnc3B1S3J6eGhKZFo0N3c), one
tab per year 2007→today, readable as CSV (`spreadsheet/pub?key=…&single=true&gid=<tab>&output=csv`).
Bonde's full ~6,500-stock universe recorded live (survivorship-free): 4% up/down counts,
5/10-day ratios, 25%Q/25%M/50%M up/down, 13%/34d, T2108, universe, S&P. Kullamägi's own
filter = index 10/20 SMA; he names this Market Monitor as the other tool. Bonde's rules on
his data (his thresholds): extreme bearish works both periods (25%Q up < 200: PF 1.42/1.00,
3.99/1.10; T2108 < 20: 1.29/0.99, 1.86/1.06); 10d ratio ≥ 2 modest (better on long holds);
primary 25%Q, 1000+ days, 50%-month flip between periods. Our light stays most consistent;
adding his extremes catches April 2025 but dilutes 2007–2016 (1.08 vs 1.23).

**REBUILT (2026-11-20): market regime replaces the green light.** User: the light missed
basic uptrends (green on 41% of SPY-uptrend days; 29% of 2017, 21% of 2024) — it was tuned
on breakout trades from our survivor cache, which rewards bottom-buying. New model =
standard rules, nothing fitted (index trends 2-of-3, MMFI breadth, Bonde capitulation and
thrust, O'Neil failed-attempt rule) → 7 regimes + exposure guide; validated only on
whole-market data (index/ETF forward returns and dips, Bonde's full-universe counts). See
market/README.md. Our cache is NOT a yardstick for market tests from now on.

## 6. MCP tool `score_momentum_setup`

- **Where:** `mcp/stock_market_server.py` (repo root), on the existing `stock-market`
  server. It calls `live.run()`.
- **Registered:** Claude Desktop config
  `~/Library/Application Support/Claude/claude_desktop_config.json`, entry
  `stock-market`: `uv run --directory <repo> python mcp/stock_market_server.py`.
  The Claude desktop app's Code tab sees the same server. After changing the server
  code, quit and reopen the app (or start a new session) to load the new version.
- **Arguments:** `tickers` (list), `date` (YYYY-MM-DD tight day; empty = latest finished
  day), `offline` (true = cache only). Returns JSON rows: all scores, gate flags, key
  measures, the user's logged comments. Also writes `runs/momentum/live/live_scores_<date>.csv`.
- **How to call:** in a Claude chat, ask e.g. "use score_momentum_setup on NVDA, PLTR, HOOD as of
  2024-01-05". In Claude Code the tool appears as `mcp__stock-market__score_momentum_setup`.
- **Gotchas:** stdout is the MCP channel — the tool redirects prints. It runs in a
  worker thread because the breadth refresh uses its own asyncio loop.

### 6d. Focus-list redesign → paper trading (11/24–25/26)

**Live rules now (``focus.py``, used by ``system.plan``; ``check`` scans only the focus list):**
qualifies = liquid, ADR ≥ 3%, move ≥ 30 and base ≥ 20 (rejects), tightness ≥ 60 and ≥ 1 held
bounce on a rising 10 EMA / 20 EMA / 50 SMA (selectors; scorecard ``support_bounces`` replaced the
old support measure as ``support_score``); ready = tight day, fresh, ≤ 1 ADR above the 10 EMA,
tight-day volume < 0.8× base average (``td_vol_vs_base``). Focus = qualifies + ready, re-checked
every evening, ranked by bounces then tightness. Entry gate = ≤ 1 ADR above the low of day
(``bo.LOD_MAX_ADR``). SPY's extension (old Jeff Sun brake) = information only. Narrow-uptrend
budget unchanged (0.15%·2).

**Evidence.** Tuned on 2025-08 → 2026-11 (``backtest focus-test``, runs/system/backtest/
focus_test_2026-11-24/): ready list 61 trades, kulla10 +0.99R / jeff +0.66R vs old list −0.03R.
Frozen weekly list lost the edge; Jeff-style re-entry ≈ 0R without two outliers; trailing MA by
bounce MA or speed didn't beat the fixed 10. **Holdout 2024-04 → 2025-08 (60-min bars, run once):
FAILED** — 30 trades, −0.28…−0.39R in all styles, no winner > +2.5R; old list −0.06…−0.11R.
Calibration (tuning window on 60-min) matched 30-min per trade, so it's not the bar size.
19-year daily proxy (1,261 cached stocks, 9,301 trades): new rules +0.50R vs old gates +0.44R;
narrow uptrend weaker (new −0.15R, n=70; 22 spells 12+/10−). The user chose to paper-trade the
new rules forward and backtest again later (next: re-tune on a long history with a time split).
The holdout is used up — don't tune on it.

### 6c. Daily system `system.py` / MCP `daily_plan` (phase 1 built 11/24/26)

User's goal: one strategy (Kullamägi momentum), run end-of-day + intraday, paper-test over many
days. Decisions: regime scales risk (`REGIME_RISK`, a combination — no trader publishes exact
steps); candidates = the user's 3 TradingView screeners (rules in `SCREENS`, from screenshots);
exits = track Jeff Sun AND Kullamägi side by side (phase 3); fundamentals = info only (growth,
FCF, SSGR; no valuation); no trades in the first 30 min; no EPs (one strategy). The plan refuses
to run 09:30–16:30 ET so a mid-session screener isn't saved under the prior session. Phases left:
2 intraday checks + paper trades, 3 journal/exits/metrics, 4 replay (30-min TradingView bars ≈
1.5 years; needs a one-time wide daily-price download — ask the user first).

Phase 2 (11/24): first built as a minute-by-minute replay that booked the first valid entry —
**the user rejected it**: a trade found by looking back in time isn't a real trade; every decision
must be theirs. Rebuilt live-only: `check` shows actions for NOW and logs them (signals.csv),
`watch` repeats every 30 min 10:00–15:30 with macOS notifications (user's choice), `record`
(CLI + MCP `record_decision`) logs the user's take/skip with the real fill (decisions.csv). The
replay helpers (`_entries`, `_avg_cum_curve`) stay for phase 4 only. Flags are now named by
what's wrong (extended, into_falling_200, earnings_5d, biotech).

Phase 3 (11/24): `journal.py` — `record … exit` (partials), `open_positions`, `simulate` (jeff /
kulla10 / kulla20 from the user's actual entry; entry day on 1-min bars after the fill, then daily;
stops before targets), `positions_now` in every check / watch alert / plan.md, `report` (your
trades actual vs styles; every signal shown simulated from when it was shown). Simulation is
analysis only — consistent with the user's rule that live decisions are theirs. Kullamägi day-3
½ and 10/20-day are my reading of his ranges.

Phase 4 (11/24): `backtest.py` (download → `runs/system/backtest/data`: 3,208 stocks × 3y daily,
30-min TradingView bars for 957 focus stocks, Yahoo earnings dates). First full run
`run_full_2026-11-24`: 331 sessions (2025-08-04 → 2026-11-24), ~202 screened / ~50 focus a day,
324 valid entries, 3,112 rejected crosses (2,105 too far from LoD, 1,007 low RVOL). Every valid
entry: win 26–28%, avg win 1.5R (jeff) / 2.2R (kulla), avg loss −0.69 / −1.05R, **expectancy
−0.11 (jeff) / −0.16 (kulla10) / −0.15R (kulla20)**; median hold 1 day; fat tail exists (ECHO
+25R, BE +22R) but too thin. Portfolio (regime budget): jeff −4.3% (DD −7.7%), kulla10 −6.8%,
kulla20 −3.1%. Broad uptrend −0.06…−0.09R; narrow / correction worst. **Rejected crosses simulated
anyway ≈ 0R (+0.01/+0.02) — better than the accepted ones**: the 0.6-ATR and RVOL gates did not
add value here. Directional (small n): ext ≤ 2× ATR% above the 50-day +0.24/+0.39R; RVOL 1.5–2
+0.14/+0.23R, > 3 worst; 11:00–12:00 fills best. Earnings blocking NOT applied in practice —
Yahoo's earnings history ends mid-2025. Bugs fixed: month-end calendar offsets; exit fractions
rounded to 0.333 left jeff positions open forever.

### 6b. Intraday scanner `breakouts.py` / MCP `scan_breakouts` (built 11/23/26)

- Trigger = 30-min ORH **and** base high (max high from `move_end` through yesterday);
  LoD ≤ 0.6 ATR (Jeff Sun's doc says ATR; the user first said ADR — both shown); RVOL ≥ 1.2×
  (the user's "1.2x" is the RVOL level, not leverage); risk 0.25% of equity, 20% position cap,
  stop = LoD, 3-stop tranches. Scores as of yesterday. Rules and numbers from
  `artifacts/Jeff_Sun_Process_Report.html` (§0 gates table, §5 trigger, §6 sizing).
- Data choice (tested 11/23): anonymous TradingView screener = 15-min delayed; the user's
  TradingView MCP has a daily call quota (unusable for scans). Yahoo intraday bar volumes
  have bogus spikes (NVDA 11/23 5-min sum = 14.6× daily; BILL 2.1×) → not used. TradingView
  anonymous intraday volume = one venue, 6–8% of consolidated, p10–p90 ≈ ±30% → RVOL compares
  it only with itself (replays). Live RVOL = Yahoo quote's consolidated day volume ÷ (ADV50 ×
  median share of the day done by this clock time). TradingView vs Yahoo prices agreed to
  cents on 11/23. Verified live 11/24 (below).
- `entry_score` weights (tightness / RVOL / setup, equal) are a starting choice, not fitted.
- 11/24: trigger changed from the base high to the adaptive range high (3–7 sessions, span ≤ 1.5
  ADR — matched the user's CDNA read of $76.90). On 743 past breakout days: base high cleared by
  37%, 3-day high 84%, adaptive 1.5 ADR 84%, 7-day 68% (coverage only — follow-through by trigger
  not tested). RVOL shown as `rvol` (50-day, the gate + score), `rvol_10d`, and live
  `rvol_tv_screener` (TradingView's 10-day, 15-min delayed). Kullamägi names no RVOL period (his
  post: EPs trade a day's average volume in the first 15–30 min); Jeff Sun = 50-day.
- 11/24 11:33 ET live run: anonymous TradingView 1-minute bars were current to the minute (not
  delayed); thin names fall back to Yahoo's quote when the last bar is > 3 min old.

## 7. Data and gotchas

- Run Python from the repo root with `.venv/bin/python` and import
  `agents.evaluator.momentum.<module>`. Don't put `agents/evaluator` on `sys.path` — its
  `inspect.py` shadows the standard library and breaks numpy/pandas imports.
- Prices: yfinance, cached in `data/cache/` (`data/ingest.py` is the only fetch step).
  Live runs download the last 3 years in memory (3 years = identical scores to full
  history on all 743 setups) and never write to the price cache (split adjustments).
- Breadth: Barchart MMTW / MMFI / MMTH via `tvkit` (unofficial TradingView client, no
  login) → `data/breadth_cache/`; refreshed on every ingest run. Yahoo has no breadth.
- Group ETF: yfinance sector/industry (`data/sectors.py`, today's classification, not
  point-in-time) → `strategy/benchmark_map.py` (industry → ETF, else sector ETF, else
  SPY; crypto miners → BTC-USD).
- Live "finished day": a bar dated today counts after 4:30pm New York time. The scorecard
  itself scores complete days only; intraday breakouts are `breakouts.py` (section 6b).
- Yahoo sometimes publishes a finished day's bar with no close for hours (its end-of-day
  job runs late; 56 of 80 stocks on 11/19/26). `live.fill_closes` takes that close from
  the day's last 5-minute bar only if it is the session's last bar (SPY's: 15:55, or
  earlier on a half day), else Yahoo's official close from its quote data (stamped at the
  bell) — `close_source` = "5m bars" / "Yahoo close"; with neither, the bar is dropped
  and `stale` flags the stock.
- Excel re-saves the CSVs as Mac Roman with m/d/yy dates; the readers handle both.
- `uv sync` is safe (the environment matches the lockfile). tvkit is declared with a
  Python ≥ 3.11 marker because the project still allows 3.10.

## 8. Open items

- User-owned labels + `check()` (section 5).
- Whether a fully given-back move should pull down the whole final, not just the base.
- 1-day gap moves get very high pace (CVLT 11/5/24).
- Volume contraction in the base (not measured yet).
- Launchpad / longer setups (APP 7/31/25); closing-price tightness (OKTA 6/26/26,
  TSLA 1/30/20).
- Support MA weights 1 / 0.85 / 0.7 are placeholders.
- Stale weak tags in `model_cases.py` (MSTR 2/1/23 and 5/8/25 are good per the user).
- OKTA 5/4/20 fails the breakout volume gate (RVOL 0.54).
- Market context: done as a separate regime light (`market/`), validated out of sample;
  `market_score` in the scorecard should be replaced by it (open).
- Industry ETFs are rough theme proxies (MSTR → software, not bitcoin).
- Nothing in `momentum/` is committed yet — commit to protect the feedback log.
