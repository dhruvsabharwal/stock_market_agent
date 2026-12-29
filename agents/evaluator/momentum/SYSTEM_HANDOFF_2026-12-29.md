# Momentum system: full handoff for a new chat

Written 2026-12-29. Covers all work from 2026-11-18 to 2026-12-29 on branch `ds/step_back`.

**Your first job in the new chat is to evaluate this work, not to extend it.** Read sections 1–3, then 8 (known problems), then section 13 (what to evaluate). The rest is reference.

This file replaces `HANDOFF.md` (last updated 2026-11-24) wherever the two disagree. `HANDOFF.md` still holds the detail on the scorecard's design history and the market research.

**Terms**

| Term | Meaning |
|---|---|
| S | Setup day. Everything the rules use is known at S's close |
| D | Entry day, the next session after S |
| R | One unit of risk: fill price − stop price |
| ADR | 20-day average of (high ÷ low − 1), in %. Kullamägi uses the same formula |
| ORH | Opening-range high: the high of the first 30-min bar (09:30–10:00 ET) |
| LoD | Low of the day |
| Live rules | What the daily tool uses today |
| Final rules | The December test's rule set. **Tested only; not live** |

---

## 1. Where things stand

1. **Goal.** One strategy: Kristjan Kullamägi's breakout. A stock makes a big move, tightens in a base, then breaks out. Buy the breakout with a stop at the low of the day. The user makes every trade decision.
2. **A daily tool exists and works** (`plan`, `check`, `watch`, `record`). It still runs the **live rules**, which lost money in the real-bar 2025–26 test and failed the 2024–25 holdout. Use it for paper trading only. No paper trades have been recorded.
3. **The live rules barely trade**: 54 signals in 18 months, −0.17R each.
4. **The final rules** (looser tightness, no volume gates, re-entries) gave 1,834 signals at **+0.10R** each: +0.23R in 2025, −0.03R in 2026.
5. **The 41% CAGR reported for the final rules is not reliable.** It came from an arbitrary order of same-time signals. Over 200 random orders the median is 26%. If sale money can only be spent the next day, the median is **about 18%** (5th–95th percentile 6–29%), with a drawdown near −28%. Costs, slippage and a working earnings filter would change it again (section 8).
6. **The profit rests on a few trades.** The 10 biggest signals made +262R. The other 1,824 total −86R.
7. **No feature we have picks the winners in advance.** The market's state (Nasdaq 10-day above 20-day, both rising) is the only filter that helped across most tests.
8. **The user is reviewing charts.** 6 of 60 winners are marked. The 747 taken trades have no notes yet.
9. **Nothing is committed to git.** All of `agents/evaluator/momentum/` and `agents/evaluator/market/` is untracked, and `agents/evaluator/runs/` (data and results) is git-ignored.

---

## 2. How to work with this user

- **Plan first.** Propose and wait for a go-ahead before building or changing rules.
- **The user makes every trade decision.** Live tools show what is actionable *now*. Never book a trade automatically or backfill one from earlier in the day.
- **Never slip in a threshold, cap, window or weight.** Say it is your choice and ask.
- **Don't judge by win rate.** The user: "you can never predict the market." Tightness is there for **risk-adjusted entries**. Report total R, average winner, the 5R+ tail and drawdown.
- **Judge an entry by its own R**, not by whether the stock later doubled.
- **No optimistic/pessimistic ranges** for tests on real intraday bars. One result per trade.
- **Don't reuse the 2024–25 holdout for tuning.** It has been spent.
- **Don't use our own stock cache to judge the market.** It holds only survivors.
- **No whole-universe downloads on each daily run.**
- **Review format:** Excel with a Python-drawn chart per row, a TradingView link and `my_` columns. Read the comments back.
- **Protect the user's notes.** Back up a workbook before rebuilding it. Ask the user to close Excel first (a `~$` file means it is open).
- **Nothing is committed unless the user asks.**
- Explain in plain language, and work through real cases.
- Not personalized financial advice. Never enter the user's passwords.
- Use they/them for the user.

---

## 3. The rules: live vs final

| Rule | Live (`focus.py`, `breakouts.py`) | Final (tested, not live) |
|---|---|---|
| Screener | 3 TradingView screens | Rebuilt from daily bars (section 5) |
| Liquid, ADR | 20-day $ volume ≥ $500k, price ≥ $5, ADR ≥ 3% | same |
| Move score | ≥ 30 | same |
| Base score | ≥ 20 | same |
| **Tightness** | **average of 5 parts ≥ 60** | **average of the best 3 of 5 parts ≥ 50** |
| Bounces | ≥ 1 | same |
| Tight day | \|open→close\| ≤ 2% and \|close→close\| ≤ 3% | same |
| Fresh | yes (section 4) | same |
| Extension | ≤ 1 ADR above the 10 EMA | same |
| **Tight-day volume** | **< 0.8× the base average** | **dropped** |
| **RVOL at entry** | **≥ 1.2** | **dropped** |
| Earnings | none within 5 sessions | same on paper, **but it did not work** (section 8) |
| Trigger | higher of the 30-min ORH and the 3–7-day range high; nothing before 10:00 | same |
| Stop | LoD, ≤ 1 ADR from the entry | same; ≤ 0.5 ADR also tested |
| **Re-entry** | allowed if the stock qualifies again (the backtest comparison used one per stock per 30 days) | **allowed on any later day that passes every rule** |
| **Risk per trade** | **0.10–0.25% by market regime, 0 in a downtrend** | **flat 0.5%** (regime-scaled also tested) |
| **New trades a day** | **1–3 by regime** | **no limit** |
| Open positions | backtest limit 12 | **no limit**, cash only |
| Largest position | 20% of equity | 25% of equity |
| Exit | user's call; `jeff`, `kulla10` and `kulla20` are simulated beside it | "his rule by speed" (section 5) |

**The user's decisions behind the final rules (Dec 15):** drop both volume gates; keep the tight day and the range-high trigger; use best 3 of 5; no special shakeout rule ("it should get tight again"); keep the ≤ 1 ADR stop as well as 0.5; remove the position limit and keep buying while there is cash.

---

## 4. The scorecard, exactly (`scorecard.py`)

All measures use only bars up to S. Each score runs 0–100.

**Splitting move from base**
- Swings come from a zigzag on **closes** that turns after a reversal of 3 × ADR.
- Move start = the last confirmed swing low. If that low sits inside the previous base, use the previous leg's start.
- Top = the highest close since the start. Move end = the first close within ½ ADR of the top.
- Base = every day after the move end, up to S.

**Move score** (weights 40 / 30 / 20 / 10)
- Size: 100·x ÷ (x + 100%), where x is the whole move in %.
- Pace: 100·x ÷ (x + 1.5), where x is compounded % per day over the move's last 30 days.
- Close vs the 200 SMA: 100·R³ ÷ (R³ + 1), where R = close ÷ SMA.
- Straightness: net move ÷ sum of absolute daily moves, × 100.

**Base score** = depth points × average(length, higher lows) ÷ 100
- Depth: 100 points when the base gave back ≤ 20% of the move, 0 when it gave back all of it, linear between.
- Length: 0 at 1 day, 100 from 7 to 42 days, 0 at 63 days.
- Higher lows: each swing low in the base against the one before it, in ADRs, scored 100 ÷ (1 + e^−step), then averaged.

**Tightness: five ratios**

| Part | Ratio | Median across setups |
|---|---|---|
| `base_vs_move_adr` | base ADR ÷ move ADR | 0.93 |
| `last3_vs_move_adr` | last 3 days' ADR ÷ move ADR | 0.83 |
| `base_contraction` | price span of the base's last third ÷ its first third | 0.86 |
| `last3_vs_base_adr` | last 3 days' ADR ÷ base ADR | 0.96 |
| `tight_day_vs_adr` | S's high/low range ÷ 20-day ADR | 0.77 |

- "Move ADR" is the more volatile of the whole move and its last 30 days.
- A ratio ≥ 1 scores 0. Below 1: h = −log2(ratio), points = 100·h ÷ (h + 0.25). So 0.84 → 50 and 0.5 → 80.
- `mean5` = the average of all five (live). `best3` = the average of the three highest (final rules).

**Bounces** (the colored dots on charts: blue = 10 EMA, orange = 20 EMA, pink = 50 SMA)
- A swing low in the base: the lowest low of 2 days either side.
- The MA was rising: up more than 1.5% over 5 days.
- The low came within 0.5 ADR above the MA, or at most 1 ADR below it.
- The close was no more than 0.25 ADR below the MA, and S's close still holds that MA.
- Each day counts once, at its fastest MA. Weights: 10 EMA 1, 20 EMA 1, 50 SMA 0.7. **So a single 50 SMA bounce (0.7) fails "≥ 1".**

**Fresh** = the day before S was not up ≥ 4%, and S is not the third up close in a row adding up to ≥ 1 ADR.

---

## 5. The December test, exactly

This is the logic behind the 747 trades in `taken_trades_2025.xlsx` and `taken_trades_2026.xlsx`.

**Data**
- Entry days 2025-06-02 → 2026-12-01.
- Universe: 5,556 US stocks and ADRs **listed today**. Daily bars from Yahoo, 30-min bars from TradingView (2,765 of 2,768 stocks fetched).
- Daily bars are rescaled to the intraday price level per stock and day.

**Screener rebuilt from daily bars** (any one)
- 21-day gain > 30% and close ≥ 1.5× the 52-week low;
- 63-day gain > 70% and close ≥ 2× the low;
- 126-day gain > 100% and close ≥ 2× the low.
- Plus close ≥ $5, 20-day $ volume ≥ $500k, ADR ≥ 3%.
- **Not included:** the live screens' market cap > $300M, 60-day volume > 300k, monthly volatility > 3% and day's volume > 100k.

**Entry on D**
- Range high = the high of the longest 3–7-day window whose span is ≤ 1.5 ADR; otherwise 3 days.
- Trigger = max(ORH, range high).
- From 10:00, the first 30-min bar that crosses it. Fill = the trigger, or that bar's open if it opened above.
- If the previous bar had already closed above the trigger, fill = the current bar's close, provided it is still above.
- Stop = the lowest low of the day so far, **including the whole fill bar**.
- Skip if fill − stop > 1 ADR. The setup is only valid for D; it has to pass again to be tried on a later day.

**Exit, "his rule by speed" (`adrtr`)**
1. Rest of D: the stop is checked bar by bar after the fill bar.
2. Later days use daily bars. A stop fills at min(open, stop).
3. Day-3 close: sell ½ whether or not it is in profit, and move the stop to breakeven.
4. From day 4: sell the rest at the first close below the 10 SMA (ADR ≥ 5.5%) or the 20 SMA (slower stocks).
5. Trades still open at the end are marked at the last close (8 signals).

**Portfolio**
- Start $100k. Shares = the smallest of 0.5% risk, 25% of equity, and the cash left.
- One position per stock, no margin, entries in fill-time order.
- Of 1,834 signals: 747 taken, 992 skipped for lack of cash, 95 skipped because the stock was already held.
- Actual risk per trade: median 0.50%, mean 0.40%.
- **No commissions or slippage are modelled.**

---

## 6. What was built and changed, in order

| Dates (2026) | Work | Result |
|---|---|---|
| Nov 18–19 | Scorecard: move / base / tightness / support, tuned over several rounds of user comments on 743 setups from 19 stocks; feedback log; live scorer; MCP tool | Scores matched the user's view of quality, but did not predict returns |
| Nov 20–21 | Market regime module (`agents/evaluator/market/`). An earlier "green light" was dropped because it missed ordinary uptrends | 7 regimes from standard published rules, with nothing fitted |
| Nov 23 | Intraday breakout scanner (`breakouts.py`): ORH + adaptive 3–7-day range high, RVOL, distance from the LoD | Live |
| Nov 24 | Daily system phases 1–4 (`system.py`, `journal.py`, `backtest.py`). The first phase 2 booked trades by replaying the day; the user rejected it and it was rebuilt as live-only | First replay: about −0.11 to −0.16R per trade |
| Nov 24–25 | Focus list redesigned (`focus.py`): tightness and bounces select; move and base only reject; entry limit changed from 0.6 ATR to 1 ADR; list re-checked every evening; quiet-volume flag added; the "SPY extended" brake became information only | +0.99R on 61 trades in the tuning window |
| Nov 25 | Holdout, run once: 2024-04 → 2025-08, 60-min bars | **Failed:** 30 trades, −0.28R to −0.39R |
| Nov 26 – Dec 1 | Review workbooks (near misses, trades taken 2022–24), missed-breakout analysis, long-history daily proxy (`longhist.py`) | `kulla10`: about +17% to +90% total over 11 years, depending on how the entry day is treated |
| Dec 1–2 | Model book: each year's 30 biggest winners from the whole market (`modelbook.py`); proxy rerun on all 5,556 stocks | 72% of winners had been missing from the old 1,261-stock cache |
| Dec 2 | Notes from Kullamägi's 7 "Swing Trading School" streams; tests of his universe and sizing; then all gaps tested on real 30-min bars | No mechanical version had a robust edge; the market filter helped most |
| Dec 3–4 | Did the screener have the winners? Winners workbook, blind-entry workbook and scoring (`review_2025_26.py`) | The screener saw 90% of the 100%+ moves; the live rules passed 1% |
| Dec 5–7 | Blind review and tightness discussion (STRL, KTOS, GFS) | Led to best 3 of 5 |
| Dec 15 | Read qullamaggie.com's text pages; tested best 3, stop distance and shakeouts; ran the final-rules test once; breakdown workbook; 747 trade charts | Section 7 |
| Dec 29 | Re-checked the test's assumptions | Section 8 |

**Changes outside the momentum folder:** `mcp/stock_market_server.py` (new tools), `agents/evaluator/data/ingest.py` and `data/breadth.py` (breadth data), `pyproject.toml` / `uv.lock` (dependencies), `.gitignore`.

---

## 7. Results

### 7.1 Final-rules test (30-min bars, Jun 2025 – Nov 2026)

Exit = his rule by speed, flat 0.5% risk. **Each CAGR and drawdown is from one arbitrary order of same-time signals and has the cash problem in section 8, so don't rank rule sets by them. "Avg R per signal" does not depend on either.**

| Rules | Signals | Avg R per signal | 5R+ | CAGR (unreliable) | Max drawdown | 100%+ winners caught |
|---|---|---|---|---|---|---|
| 1 Live | 54 | −0.17 | 1.9% | −3.4% | −10.9% | 7 |
| 2 Live without the RVOL gate | 418 | +0.03 | 5.3% | +5.4% | −12.8% | 42 |
| 3 Live without the tight-day volume gate | 79 | −0.21 | 2.5% | −5.9% | −13.3% | 8 |
| 4 Live with best 3 ≥ 50 | 185 | +0.02 | 3.2% | +0.6% | −17.5% | 31 |
| 5 Live with a ≤ 0.5 ADR stop | 14 | −0.19 | 7.1% | −1.4% | −4.0% | 2 |
| 6 Live with re-entries | 58 | −0.19 | 1.7% | −4.0% | −11.4% | 7 |
| **7 Final, ≤ 1 ADR stop** | **1,834** | **+0.10** | 4.2% | +41.2% | −24.5% | 84 of 502 |
| 8 Final, ≤ 0.5 ADR stop | 602 | +0.02 | 5.3% | −3.3% | −23.1% | 42 |

Rows 1–5 allow one entry per stock per 30 days. With regime-scaled risk, row 7 gave 31.0% CAGR and −29.4% drawdown.

**Rule set 7 by exit**

| Exit | Avg R | Avg winner | 10R+ | CAGR (unreliable) |
|---|---|---|---|---|
| His rule by speed | +0.10 | 2.3R | 0.8% | 41% |
| ½ day 5, breakeven, 10 SMA | +0.04 | 2.8R | 0.9% | 27% |
| ½ day 3, breakeven, 10 SMA | +0.03 | 2.1R | 0.7% | 23% |
| e20: ⅓ day 3 if in profit, no breakeven, 20 EMA | +0.09 | 3.9R | 1.7% | 17% |

**Corrected portfolio range for rule set 7** (200 random orders of same-time signals)

| Cash rule | CAGR median | 5th–95th percentile | Lowest – highest | Drawdown median | Total R median |
|---|---|---|---|---|---|
| Sales fund same-day buys (as reported) | 26% | 11–39% | 4–55% | −25% | 98 |
| **Sales fund only the next day** | **18%** | **6–29%** | −1 to 33% | −28% | 72 |

**By quarter (signals)**

| | 2025 Q2 (June) | 2025 Q3 | 2025 Q4 | 2026 Q1 | 2026 Q2 | 2026 Q3 | 2026 Q4 (to Dec 1) |
|---|---|---|---|---|---|---|---|
| Signals | 99 | 395 | 398 | 224 | 293 | 326 | 99 |
| Avg R | +0.93 | +0.13 | +0.16 | −0.15 | +0.21 | −0.13 | −0.18 |

June 2025 alone made +92R of the +175R total.

**Nasdaq filter (QQQ 10-day SMA above the 20-day, both higher than 5 sessions ago):** 988 "go" signals averaged +0.19R (+188R). 846 "not go" signals averaged −0.01R (−12R). This was looked at after the run, so it is a hypothesis, not a tested rule.

### 7.2 Where the R came from (the 747 taken trades, +119R)

- **By outcome:** 499 losers −501R; 0–2R +126R; 2–5R +192R; 31 trades of 5R+ made +302R.
- **Top 10 trades: +171R; the other 737: −52R.** The biggest: ECHO +45, FLEX +26, NESR +21, DELL +17, COGT +11, MU +11, PAYS +11.
- **By days held:** ≤ 2 days −428R; 5+ days +571R; 27 trades of 20+ days made +223R.
- **By fill time:** 413 trades filled 10:00–10:30 and made 72% of the R.
- **By RVOL at the fill:** 0.5–1 +145R; above 1.5 negative.
- **By stop distance:** ≤ 0.25 ADR +40R; 0.25–0.5 −98R; 0.5–0.75 +166R; 0.75–1 +11R. No clean pattern.
- **Losses worse than −1R:** 54 trades, averaging −1.7R (gaps through the stop).

These splits have many bins on one 18-month sample. **Treat them as hypotheses, not rules.** All 21 are in `final_rules_breakdown.xlsx`.

### 7.3 Tightness, stops and shakeouts (Dec 15)

Pool: about 8,443 entries passing the light rules (≤ 1 ADR above the 10 EMA, ≥ 1 bounce, stop ≤ 1 ADR), e20 exit.

| Best 3 of 5 | Median stop | Avg winner | 5R+ | Avg R |
|---|---|---|---|---|
| 0–33 | 0.59 ADR | 3.0R | 3.0% | −0.17 |
| 33–54 | 0.57 | 3.6R | 4.4% | −0.06 |
| 54–66 | 0.56 | 3.4R | 4.0% | −0.04 |
| 66–75 | 0.56 | 4.4R | 4.7% | +0.13 |
| 75–100 | 0.52 | 3.7R | 5.5% | +0.02 |

- Tighter setups had somewhat bigger winners, but tightness barely changes the actual stop, which depends on the entry morning.
- In this pool, stops of 0.75–1 ADR lost 256R in total. The final-rules trades didn't repeat that.
- **Re-entries whose average score fell ≥ 15 while best 3 stayed ≥ 50** (the user's shakeout case): 167 trades, −0.27R.
- **Re-entries with the full average ≥ 60:** +0.16R within a week (371 trades), +0.37R at 1–2 weeks (258). The user chose no special rule.

### 7.4 The wider intraday test (Dec 2: 113,818 candidate days, 26,029 crossed)

- Live rules with the k10 exit: 58 trades, −0.27R.
- **RVOL did not separate good trades from bad** at any level.
- **Nasdaq go +0.06R; not go −0.20R** (pool with stops ≤ 0.5 ATR, k10 exit).
- Slope, relative strength, sector heat, ADR, move score and tightness did not rank trades. The most extreme fifth was usually the worst.
- The best set (our screener, light rules, ≤ 1 ADR, no RVOL, e20, Nasdaq go) averaged +0.15R, but was −0.04R without its 10 best trades. Its largest trade was NEGG, +121R (see problem 6 in section 8).
- Bigger position sizes amplified results; they did not create an edge.
- Full tables: `notes/intraday_test_2025_26.md`.

### 7.5 Did the screener have the winners?

510 moves of 100%+ within 63 sessions, starting at ≥ $5 and ≥ $5M a day:

| Step | Share of winners |
|---|---|
| On our screener at some point | 90% |
| Trigger crossed at least once | 92% (our screener or his scan) |
| Passed the live rules | 1% |
| Passed light rules + Nasdaq go | 32% |

- The screener first showed the stock with a median 28% of the move done.
- Entries inside these moves averaged +0.91R; all others −0.41R. This uses hindsight.
- The first entry was stopped or flat in 266 of 470 winners. Each winner offered a median of 9 entry days.

### 7.6 Older history

- **Holdout (Apr 2024 – Aug 2025, 60-min bars): failed.** Live focus list −0.28R (jeff), −0.35R (kulla10), −0.39R (kulla20), 30 trades. The old list lost less, −0.06R to −0.11R.
- **Daily proxy, 2015–2026, live rules, old 1,261-stock cache, pessimistic entry day:** best years 2020 +12%, 2025 +8%, 2019 +7%; worst 2024 −6%, 2023 −3%. $100k became about $117k (kulla10) or $135k (kulla20).
- **Daily proxy on all 5,556 stocks, live rules:** 8–19% a year depending on how the entry day is treated.
- **Missed-breakout analysis:** 32% of screened breakouts ran ≥ 3 ADR, and none of our setup rules separated the runners from the rest.
- **The final rules have never been run on data before June 2025.**

---

## 8. Known problems (read before trusting any number)

| # | Problem | Effect |
|---|---|---|
| 1 | **Same-time signals are taken in arbitrary order.** 58% of signals share their 30-min bar with another | CAGR anywhere from 4% to 55% on the same rules. The 41% beat 97% of random orders |
| 2 | **A day's sales fund that morning's buys**, even when the sale is at the close | Flatters the result. Fixing it takes the median from 26% to 18% |
| 3 | **The earnings filter did almost nothing.** `earnings.json` mostly ends in mid-2025; 572 of 834 signal stocks have no earnings date in the window | Some trades were probably bought right before earnings |
| 4 | **The stop includes the whole fill bar's low**, some of it after the fill, and the ≤ 1 ADR limit uses it too | A small look-ahead: a trade can't be stopped in its fill bar. Not measured |
| 5 | **No commissions or slippage.** 30-min bars assume a fill exactly at the trigger | Overstates results. Not measured |
| 6 | **"Bad price" trades are dropped by their outcome** (any exit below −15R or above +100R; about 100 of 26,029). The code comment says six | One dropped trade passes the final rules (MTRI, −138R). The filter also drops **winners that look real**: NEGG Jun 4–5, 2025 (+269R and +121R with e20). Its stored fills climb steadily from $6 in June to $122 in August. The Dec 2 test kept the +121R one as its best trade. NEGG's dropped trades don't pass the final rules |
| 7 | **The thresholds were not chosen blind.** Best 3 ≥ 50, dropping the RVOL gate and the exit were picked after seeing results on the same 18 months | The final-rules result is in-sample |
| 8 | **Survivorship.** Only stocks listed today | Flatters results |
| 9 | **One market path**, 18 months; 2026 lost money | Can't separate skill from the period |
| 10 | **Small stocks.** The volume floor is $500k a day, and a 25% position of $100k is $25k | Up to 5% of a day's volume in the thinnest names |
| 11 | **The rebuilt screener isn't the live one** (section 5) | The test may trade names the live tool wouldn't show |
| 12 | **`notes/intraday_test_2025_26.md` still says 41%** and lists the earnings rule as active. Its blind-review section still shows 40% accuracy | Out of date; use this file |
| 13 | **`notes/qullamaggie_swing_school.md` says positions of 20–25%** (from the streams). His site says mostly 10–15%, never more than 30% overnight | Correction promised, not made |

Problems 1–3 were measured on 2026-12-29 with `research/recovered/chk.py`. None has been fixed in `final_rules_2025_26.py`.

---

## 9. The user's feedback so far

**Entries marked in `winners_marking.xlsx`** (6 of 60 rows). Excel stored some dates typed without a year as 2026; `marks()` corrects them.

| Stock | Marked | Outcome in our data |
|---|---|---|
| BE | Aug 12, 2025 | Passes the final rules; +11.3R (e20 +24.8R). No cash in the reported run |
| KTOS | Sep 11, 2025 | Passes the final rules; +9.6R (e20 +10.3R). No cash in the reported run |
| KTOS | Aug 4, 2025 | Crossed, +1.0R (e20 +2.3R). Fails: not a tight day |
| RGTI | Oct 2, 2025 | Crossed, +6.2R (e20 +4.3R). Fails: not a tight day |
| KTOS | Aug 8, 2025 | Never crossed: not on our screener the day before |
| RGTI | Jun 30, Jul 2, Jul 16, Sep 9, 2025 | Same. The first two are before its move began |
| ECHO | Jul 23, Aug 22, 2025 | Same. ECHO was off our list Jul 16 – Aug 26 while it built its base. **Cause not investigated** |
| DYN | Jan 25 and Feb 8, 2024 | Outside the test window; the year needs confirming |
| IXHL | none | "not interested in this type of stocks" |

**Blind review** (`blind_entries.xlsx`, 60 entries, 43 with comments; sorted into calls by Claude, e20 exit)
- Take: 14 calls, −0.74R average, 1 profitable. Maybe: 3, +4.86R. Skip: 26, +0.87R.
- Judged by each entry's own R: 17 of 26 skips and 1 of 14 takes were right.
- In 6 of the 8 "already ran" skips that had an earlier crossed entry within about 2 weeks, that earlier entry did better (KTOS Sep 11 +10.3R vs Sep 18 +3.2R). The earlier entry was picked with hindsight.

**What the user looks for, from all their comments**
- Tight base riding a rising 10 or 20 EMA, then a range breakout.
- The 10/20 EMAs have caught up; not far above the 10 EMA.
- Not already up 2–3 days in a row, and no 4% day just before.
- A linear prior move, enough base, and price above the 200 SMA.
- A supportive market.
- Range breakouts *inside* the base count; the base high isn't required (CDNA).
- A shakeout followed by a fresh tightening is a valid second entry.
- Volume gates reject good setups (OSCR, CADL, ZIM, UPST, TSLA in `near_misses.xlsx`).
- Exits: let winners run, and trail the average the stock respects (PDS on the 20, LIVE on the 10).
- For very volatile stocks, a "tight day" could be measured against ADR (REPL at 11% ADR).

**The user's tightness ideas (Dec 5), after STRL's Sep 10, 2025 entry was rejected at a score of 31**

| Idea | Status |
|---|---|
| Not a plain average: best 3, or a maximum | Best 3 built and tested; maximum not tested |
| A median instead of a mean for the last-3-days parts | **Not tested** |
| Body or close-to-close range for the last 3 days | **Not tested** |

**Review files waiting for notes:** `taken_trades_2025.xlsx` (286) and `taken_trades_2026.xlsx` (461), both empty; the rest of `winners_marking.xlsx`; `model_book_top30.xlsx` (360 rows, none marked).

---

## 10. Kullamägi's method vs ours

| | Kullamägi | Ours |
|---|---|---|
| Scan | Top 1–2% (site) or about 7% (streams) by 1/3/6-month gain | Fixed cut-offs |
| ADR | ≥ 5–6% for small accounts | ≥ 3% |
| Liquidity | About $5M+ a day for a $100k account | $500k |
| Entry | High of the first 1-, 5- or 60-min candle | 30-min ORH **and** the range high, from 10:00 |
| Stop | LoD, usually about ½ ATR, at most 1 | LoD, ≤ 1 ADR |
| Volume | Judged by eye; no RVOL gate for breakouts | Live gate at 1.2; dropped in the final rules |
| Partial | ⅓–½ after 3–5 days, then breakeven | ½ on day 3; day 5 also tested |
| Trail | 10-day, or 20-day for slower stocks | Same idea, split at 5.5% ADR (our number) |
| Market | Nasdaq 10-day above 20-day, both rising | 7-regime budget live; none in the main final test |
| Risk | 0.25–1% per trade, positions mostly 10–15% | 0.10–0.25% live; 0.5% in the test |
| Setups | Breakouts, episodic pivots, parabolic shorts | Breakouts only (user's choice) |
| Win rate | About 25–30% | Similar |

**Not testable yet:** 1- and 5-minute entries, because free history that short doesn't reach back far enough. So we have not shown that his method fails, only that our 30-min mechanical version is weak.

**Sources read:** the 7 streams (all the teaching segments, most of the live trading) and five text pages of qullamaggie.com. **Not covered:** the videos linked from his site (scan clips, "Methodology", the ChatWithTraders interview, the breakout video he calls mandatory).

---

## 11. Files

Paths are from the repo root. `M/` = `agents/evaluator/momentum/`, `RUN/` = `agents/evaluator/runs/system/`.

**Code**

| File | Role |
|---|---|
| `M/scorecard.py` | Scores and measures (section 4) |
| `M/focus.py` | Live focus-list rules |
| `M/breakouts.py` | Intraday scanner, range high, ORH, RVOL |
| `M/system.py` | Daily tool: `plan`, `check`, `watch`, `record`, `positions`, `report` |
| `M/journal.py` | The user's decisions and exit simulations |
| `M/live.py` | Scores any stock on any day |
| `M/backtest.py` | Replay on intraday bars; focus and holdout tests |
| `M/longhist.py` | Daily proxy, 2015 → today |
| `M/modelbook.py` | Biggest winners per year |
| `M/review_charts.py`, `M/review_2025_26.py` | Charts, winners workbook, blind workbook |
| `M/research/final_rules_2025_26.py` | **The December test** |
| `M/research/final_rules_breakdown.py` | The 21 splits |
| `M/research/taken_trades_review.py` | The 747-trade workbooks |
| `M/research/recovered/` | 11 scripts recovered from the chat log on Dec 29 (below). 21 one-off analyses were removed; they are in git at `cd6abb6` |
| `agents/evaluator/market/context.py` | Market regime |
| `mcp/stock_market_server.py` | MCP tools: `daily_plan`, `intraday_check`, `record_decision`, `journal_report`, `scan_breakouts`, `score_momentum_setup`, `market_context`, `backtest_summary` |

**Recovered scripts.** The originals were in a temporary folder that has been cleared.
- `isim.py` is the simulator that produced every entry, stop and exit. Re-run on 60+ stocks, it matched the stored entry, stop and R values exactly.
- `ianalyze.py` adds the features and writes `icross.pkl`. `iport.py` is the Dec 2 portfolio.
- `allrules.py` and `hisuni.py` build the candidate lists. `tparts.py` builds the tightness parts. `chk.py` is the Dec 29 check.
- `fetch30.py` downloads the 30-min bars. `coverage.py`, `taken_sets.py` and `missed_breakouts.py` build inputs for the review workbooks. **Only `isim.py`, `tparts.py` (40 setups, exact match) and `chk.py` have been re-run since recovery.** Most of the others expect a folder argument and input files that no longer exist (`allrules.pkl`, `hisuni_new.pkl`, `hisscan_all.pkl`, `isim.pkl`), so rebuild those first.

**Data and results** (git-ignored: they exist only on this Mac)

| Path | What |
|---|---|
| `RUN/intraday_full/icross.pkl` | 26,029 crossed entries with features and 8 exits each |
| `RUN/intraday_full/tparts.pkl` | The five tightness parts, `mean5`, `best3` |
| `RUN/intraday_full/bars30/` | 30-min bars per stock |
| `RUN/intraday_full/earnings.json` | Earnings dates, **mostly ending mid-2025** |
| `RUN/intraday_full/screener_days.parquet` | Every stock-day on the rebuilt screener |
| `RUN/modelbook/` | Daily bars for 5,556 stocks, `moves.parquet`, `universe.csv`, `model_book_top30.xlsx` |
| `RUN/final_rules_2025_26/` | Result tables, `final_rules_breakdown.xlsx`, `review/` workbooks |
| `RUN/review_2025_26/` | `winners_marking.xlsx`, `blind_entries.xlsx`, `blind_scored.csv` |
| `RUN/backtest/` | Earlier replays, holdout, `review/near_misses.xlsx` |
| `RUN/<date>/` | Daily plans; the latest is `2026-12-04` |

**Notes:** `M/HANDOFF.md`, `M/README.md`, `M/notes/intraday_test_2025_26.md`, `M/notes/qullamaggie_swing_school.md`, `M/notes/qullamaggie_raw_notes.md`, `agents/evaluator/market/README.md`.

---

## 12. Commands

Run from the repo root. Don't run Python from inside `agents/evaluator`: its `inspect.py` breaks numpy.

Evening plan, after 16:30 ET (it refuses to run during the session):

```bash
.venv/bin/python -m agents.evaluator.momentum.system plan --equity 100000
```

Alerts every 30 minutes, 10:00–15:30 ET. Leave it open:

```bash
.venv/bin/python -m agents.evaluator.momentum.system watch --equity 100000
```

The December test:

```bash
.venv/bin/python -m agents.evaluator.momentum.research.final_rules_2025_26
```

The order and cash check:

```bash
.venv/bin/python -W ignore agents/evaluator/momentum/research/recovered/chk.py
```

Nothing is scheduled. Automatic daily runs were offered (macOS launchd) and not taken up.

---

## 13. What to evaluate next

Suggested order. **Nothing here is approved yet.** Agree the plan with the user first.

1. **Check the logic.** Compare sections 3–5 with `final_rules_2025_26.py` and `recovered/isim.py`. Look for problems missing from section 8.
2. **Make the test honest.** Fix cash timing, replace arbitrary ordering with either a stated ranking or a reported range, get real earnings dates, move the stop look-ahead out, add costs, and find bad prices from the price data rather than from the result. Then re-run every rule set, because the current comparison isn't reliable.
3. **Test outside the window.** Run the final rules on the 2008–2026 daily data. This was agreed on Dec 15 and never done. Daily bars can't reproduce the 30-min fill or the stop exactly. TradingView's 60-min bars reach back to about January 2024, but that overlaps the spent holdout.
4. **Decide whether there is an edge** once the 10 best trades are removed, costs are included and 2026 is weighed.
5. **Read the user's notes** on the taken trades and winners, and look for patterns our features don't capture.

**Open questions for the user**
- Which signal should get the cash when several fire together? This may matter more than any entry rule.
- Should the Nasdaq filter be a hard switch?
- Should "tight day" scale with ADR? It rejected KTOS Aug 4 and RGTI Oct 2.
- Why do stocks like ECHO leave the screener while they build a base, and should they stay on a list?
- Should the live tool move to the final rules, or wait for step 2?
- Should the work be committed? It exists only on this Mac.

---

## 14. Message to start the new chat

> Read `agents/evaluator/momentum/SYSTEM_HANDOFF_2026-12-29.md` in full. Then evaluate the momentum system: check that the rules in sections 3–5 match the code, and look for problems missing from section 8. Tell me what you find and propose a plan. Don't change any code until I say so.
