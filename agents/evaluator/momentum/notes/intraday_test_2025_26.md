# Intraday test of the Qullamaggie gaps: June 2025 → November 2026, real 30-min bars

Date: 2026-12-02. This tests everything in the gap table of [qullamaggie_swing_school.md](qullamaggie_swing_school.md), sections A–F, on the only data where entries can be replayed for real.

## How it was tested

**Window.** Entry days 2025-06-02 → 2026-12-01. That is the full reach of TradingView's 30-min bars, about 18 months.

**Universe.** Every US stock and ADR listed today (5,556). Every day that passed **our screener** (1/3/6-month gain, ADR ≥ 3%, $vol ≥ $0.5M) or **his scan** (top 7% of the 1/3/6-month gain from the minimum low, ADR ≥ 5%, $vol ≥ $5M) is a candidate. That gives 113,818 candidate days, and 26,029 of them crossed intraday the next day (2,230 stocks). 30-min bars were fetched for 2,765 of 2,768 stocks.

**Entry (real 30-min bars).**
- Trigger = the higher of the first 30-min bar's high (ORH) and the 3–7-day range high.
- Fill = the first bar from 10:00 that crosses the trigger, at the trigger price or the bar's open if it gapped through.
- Stop = the low of the day at the fill, including the fill bar (the cautious choice).

**Exits.**
- The rest of the entry day is checked bar by bar.
- Later days use daily bars: a stop fills at min(open, stop), so gaps through the stop are real losses.
- Partials and MA exits happen on closes.
- **Each trade has one result; there is no optimistic or pessimistic case.**

**Data fix.** Yahoo's daily bars are dividend/split-adjusted and TradingView's intraday bars aren't. About 5% of days differed by more than 2.5%, which is larger than many stops. The daily bars were rescaled to the intraday price scale per stock and per day. Trades with a stop under 0.05 ATR or zero ATR were dropped as bad data: 107 trades.

**Limits.**
- 30-min bars, not 1–5-min.
- Survivorship: today's listed stocks only.
- **18 months is one market path.** Every "best" result below was chosen on the same data, so it is in-sample.

Exit names used throughout:
- **k10** (current): ½ on the day-3 close, breakeven, rest on the first close below the 10 SMA.
- **e20**: ⅓ on the day-3 close if in profit, no breakeven, rest on the first close below the 20 EMA.
- Others are in section D.

Scripts (scratchpad): `isim.py` (simulator), `ianalyze.py`, `iport.py` (mark-to-market portfolio), `icombo.py`. 30-min bar cache: `runs/system/intraday_full/`.

---

## Headline

1. **The live system lost money in this window.**
   - 58 trades, −0.27R per trade, PF 0.61, no trade reached +5R.
   - At today's sizing: −2.0% a year, max drawdown −5%.
   - It barely trades: about 3 a month.
2. **No combination of universe, rules, entry gate, exit or sizing has a robust edge in 2025–26.**
   - Most sets sit between −0.2R and +0.05R per trade.
   - The best set (+0.15R per trade over 2,406 trades) is negative without its top 10 trades, and negative in the second half of the window.
3. **The one effect that holds everywhere is the market.**
   - When the Nasdaq rule says go (QQQ 10-day SMA above the 20-day, both rising), trades averaged **+0.06R** (PF 1.08).
   - When it doesn't, they averaged **−0.20R** (PF 0.79).
   - Our regime labels agree:
     - thrust +0.79R;
     - broad uptrend +0.04R;
     - pullback −0.13R;
     - narrow uptrend −0.47R;
     - correction −0.49R;
     - capitulation −1.58R.
4. **Results are decided by a handful of outlier trades and by which candidates you happen to take.**
   - With 12 slots and thousands of candidates, shuffling only the order of same-day entries moved the best system's return from **2% to 55% a year**.
   - Picking which 4–5 names to own is Kullamägi's discretionary skill. No mechanical feature we have does it.
5. **Bigger sizing amplifies whatever the selection gives.** It doesn't create edge. On a slightly positive set it raises returns and drawdowns together. On a negative set it deepens the loss.
6. **Adding to leaders we already hold looks valuable but the sample is small.** In set 4, the 15 trades skipped because the stock was already held averaged **+4.2R**. These are second breakouts in names we were already in. Allowing them turned that set from −2.6% to +9.6% a year.

---

## B — universe × focus rules

Live entry gate (stop ≤ 1 ADR, RVOL ≥ 1.2, no earnings within 5 sessions), k10 exit.

| Universe / rules | n | win % | avg win | avg loss | exp R | total R | PF | ≥5R |
|---|---|---|---|---|---|---|---|---|
| ours / current (= live) | 58 | 25.9 | 1.64 | −0.93 | −0.27 | −15 | 0.61 | 0 |
| ours / light | 703 | 31.7 | 2.29 | −1.00 | **+0.05** | +32 | 1.07 | 33 |
| ours / none | 5,486 | 29.0 | 2.23 | −1.00 | −0.06 | −332 | 0.91 | 178 |
| ours + his filters / light | 450 | 30.4 | 2.31 | −0.98 | +0.02 | +8 | 1.03 | 21 |
| his / current | 20 | 35.0 | 1.18 | −0.82 | −0.12 | −2 | 0.77 | 0 |
| his / light | 217 | 33.2 | 1.95 | −0.98 | −0.01 | −2 | 0.99 | 9 |
| his / none | 1,533 | 28.4 | 1.99 | −0.97 | −0.13 | −194 | 0.82 | 33 |

"light" = close ≤ 1 ADR above the 10 EMA, ≥ 1 support bounce, tightness ≥ 40.

- **Our current focus rules are too strict.** They pass about 3 trades a month and those lost money. Light rules pass about 12× more trades, at about breakeven.
- **His universe did not beat ours in 2025–26.** On daily bars over 2015–26 it did. On real intraday entries here, the more liquid, higher-ADR names were slightly worse.

## C — the entry gate

All crosses with a stop ≤ 1 ATR, all universes, no focus rules, k10 exit:

| Bucket | n | win % | exp R | PF | median best R of winners |
|---|---|---|---|---|---|
| stop 0–0.25 ATR | 736 | 16.4 | −0.11 | 0.88 | 8.8 |
| stop 0.25–0.5 ATR | 6,499 | 23.6 | −0.06 | 0.93 | 6.1 |
| stop 0.5–0.75 ATR | 8,383 | 30.4 | +0.02 | 1.02 | 4.2 |
| stop 0.75–1.0 ATR | 5,000 | 33.9 | −0.14 | 0.79 | 3.1 |
| RVOL < 0.8 | 11,110 | 28.1 | −0.09 | 0.89 | |
| RVOL 0.8–1.2 | 4,028 | 30.0 | +0.03 | 1.04 | |
| RVOL 1.2–2 | 3,226 | 29.0 | −0.01 | 0.98 | |
| RVOL 2–4 | 1,589 | 27.6 | −0.12 | 0.84 | |
| RVOL > 4 | 428 | 29.4 | −0.03 | 0.95 | |
| fill 10:00–10:30 | 9,444 | 27.3 | −0.03 | 0.96 | |
| fill 10:30–11:30 | 4,813 | 27.3 | −0.10 | 0.86 | |
| fill 11:30–13:00 | 2,935 | 29.6 | −0.13 | 0.83 | |
| fill 13:00–16:00 | 3,426 | 33.2 | +0.04 | 1.06 | |

**A tighter stop doesn't raise expectancy on its own.**
- A tight stop gives bigger winners in R: median best R 8.8 vs 3.1.
- It also gives far more stop-outs: 16% vs 34% win rate.
- The two cancel out.

Within the light-rule sets, ≤ 0.3 ATR was positive, but on small samples:
- his/light: +0.59R, n 79;
- ours/current: +1.34R, n 34.

**RVOL doesn't separate outcomes.** This matches his not using it and our earlier result. The RVOL ≥ 1.2 gate mainly cuts trade count: ours/light falls from 4,477 to 703 trades.

## D — exits

| Set | k10 (current) | no breakeven | ½ on day 5 | ⅓ day 3 + ⅓ day 5 | **e20** | 10/20 by ADR | 10/20 by ADR, no breakeven | 10 SMA only, no partial |
|---|---|---|---|---|---|---|---|---|
| live (n 58) | −0.27 | −0.27 | −0.17 | −0.17 | **−0.03** | −0.19 | −0.07 | −0.39 |
| his/light ≤ 0.5 ATR (n 391) | +0.03 | +0.01 | +0.01 | −0.01 | **+0.17** | +0.03 | 0.00 | +0.14 |
| his/none ≤ 0.5 ATR (n 1,519) | −0.19 | −0.20 | −0.23 | −0.18 | −0.22 | −0.19 | −0.20 | −0.27 |
| ours/light ≤ 0.5 ATR (n 1,566) | −0.14 | −0.15 | −0.18 | −0.14 | **−0.11** | −0.11 | −0.12 | −0.20 |
| ours/none ≤ 0.5 ATR (n 6,882) | −0.06 | −0.06 | −0.09 | −0.06 | **−0.02** | −0.04 | −0.03 | −0.13 |

- **e20 is best or tied-best in 4 of 5 sets.** It sells ⅓ on day 3 only if in profit, uses no breakeven, and trails the 20 EMA.
- Breakeven made little difference here.
- A pure 10-SMA runner with no partial is the worst on broad sets but second-best on his/light, because it rides the few huge winners.
- Winners peak at a median 3.3–7.7R while held but book less. Some of the gap is unavoidable, but it is where any "let it run" improvement lives.

## E — leader-quality features

Pool: all crosses ≤ 0.5 ATR, n 7,235, k10. Each feature is split into quintiles of exp R.

| Feature | Q1 | Q2 | Q3 | Q4 | Q5 |
|---|---|---|---|---|---|
| 20-SMA slope (10-day %) | −0.06 | −0.21 | +0.08 | +0.03 | **−0.18** |
| 50-SMA slope | +0.03 | −0.11 | +0.04 | −0.11 | **−0.19** |
| red-day share (20d), linearity | −0.05 | +0.07 | −0.24 | −0.04 | −0.08 |
| RS vs QQQ, 20d | −0.06 | −0.08 | +0.15 | −0.05 | **−0.29** |
| close vs 20d high | −0.12 | −0.22 | +0.08 | −0.05 | −0.03 |
| industry heat (# in his scan) | −0.16 | −0.07 | +0.08 | +0.07 | **−0.26** |
| sector heat | −0.04 | −0.05 | −0.14 | +0.14 | **−0.25** |
| ADR % | +0.02 | −0.16 | −0.02 | +0.05 | **−0.24** |
| move score | −0.13 | +0.14 | −0.11 | +0.03 | **−0.27** |
| tightness score | −0.11 | +0.02 | −0.08 | −0.05 | −0.13 |
| support bounces | −0.05 | −0.17 | +0.14 | −0.24 | −0.03 |

- **No feature ranks trades monotonically.**
- The consistent pattern is that **the most extreme quintile is the worst** on slope, RS, heat, ADR and move. These are the most stretched, hottest names.
- The 45° angle and hot-sector ideas don't work as "more is better". At most they work as "avoid the extreme".
- Tightness and linearity show nothing.

## F — filters

Same pool, k10.

| Filter | n | exp R | PF |
|---|---|---|---|
| **Nasdaq go** (QQQ 10 > 20 SMA, both higher than 5 sessions ago) | 3,567 | **+0.06** | 1.08 |
| Nasdaq not go | 3,668 | **−0.20** | 0.79 |
| Nasdaq 10 > 20 only | 4,782 | +0.02 | 1.03 |
| Nasdaq 10 < 20 | 2,453 | −0.25 | 0.75 |
| regime: thrust | 248 | +0.79 | 2.13 |
| regime: broad uptrend | 4,016 | +0.04 | 1.04 |
| regime: pullback | 2,192 | −0.13 | 0.85 |
| regime: narrow uptrend | 468 | −0.47 | 0.48 |
| regime: correction | 142 | −0.49 | 0.40 |
| regime: capitulation | 169 | −1.58 | 0.45 |
| earnings ≤ 5 sessions ahead | 32 | −0.38 | 0.55 |
| earnings in the 2 sessions before D | 11 | +0.64 | 1.90 |

- **The market gate is the only robust filter.** It held in every set tested.
- "Both rising vs 5 sessions ago" is my definition of "rising". He doesn't give a number.
- Earnings cases are too few to judge. Yahoo has dates for 2,225 of 2,772 stocks.

## A — sizing (mark-to-market, $100k, fill-time order)

| Set | 0.25% risk / 12 open (today) | 0.5% / 8 | 1% / 6 | flat 20% × 5 | flat 25% × 4 |
|---|---|---|---|---|---|
| 1 live system (regime budget, k10) | −2.0% CAGR (DD −5%) | −4.1 (−10) | −9.7 (−18) | −13.0 (−23) | −16.1 (−28) |
| 2 ours/light, live gate, e20, Nasdaq go | 1.1 (−19) | 16.5 (−20) | 32.8 (−23) | 26.3 (−34) | −5.1 (−34) |
| **3 ours/light, ≤ 1 ADR, no RVOL, e20, Nasdaq go** | **20.0 (−25)** | **55.8 (−31)** | **72.8 (−48)** | 36.8 (−56) | 31.5 (−65) |
| 4 his/light, ≤ 0.5 ATR, e20, Nasdaq go | −2.6 (−19) | −3.7 (−32) | −9.0 (−50) | −6.8 (−57) | −9.4 (−62) |
| 5 his/light, ≤ 1 ADR, e20, Nasdaq go | −11.1 (−31) | −13.8 (−45) | −18.4 (−65) | −30.9 (−77) | −14.6 (−77) |
| 6 ours + his filters / no rules, ≤ 1 ADR, e20, Nasdaq go | −12.0 (−26) | −19.4 (−34) | −20.3 (−43) | −40.4 (−57) | −24.8 (−48) |

Per-trade exp R for sets 1–6: −0.27, −0.06, +0.15, +0.43, −0.01, +0.08.

**Allowing adds in held names:**

| Set | 0.25% risk | 0.5% risk | 1% risk |
|---|---|---|---|
| Set 3 | 20.0 → 21.5% | 55.8 → 58.6% | 72.8 → 79.6% |
| Set 4 | −2.6 → **+9.6%** | −3.7 → +8.5% | −9.0 → +9.5% |

Other sets changed little.

**Why per-trade R and portfolio results disagree:**
- **Set 4** averages +0.43R per trade yet loses money: the trades it couldn't take (already held) were its big winners.
- **Set 6** averages +0.08R per trade, but the ~530 trades the portfolio actually took averaged −0.12R. The first trades to fill each day were not the best ones.

### How robust is set 3?

- **It depends on the tail.**
  - +0.154R over 2,406 trades.
  - Without the top 10 trades: −0.04R.
  - Without the top 1%: −0.16R.
  - Its biggest trade (NEGG) made +121R.
- **The halves disagree.**
  - Jun 2025–Feb 2026: +0.29R per trade.
  - Mar–Nov 2026: −0.09R per trade.
  - Run as separate portfolios at 1% risk: H1 +38%, H2 −15%.
- **The months swing.** Monthly exp R ranges from −0.79 to +1.86.
- **The order of same-day entries matters enormously.** In 20 runs with that order shuffled, at 0.5% risk / 8 open, CAGR ranged p10 2.4% / p50 29.5% / p90 54.7%. Max drawdown ranged −41% / −33% / −20%.
- **Without the Nasdaq gate** the same set is −0.02R per trade (n 4,477). In not-go periods it is −0.22R.

---

## What this means vs Kullamägi

1. **His rules on scanning, entry, stop and exit are not where his edge is**, at least not as we can replicate them mechanically on 30-min bars. Every mechanical version is near 0R before the market filter.
2. **What we can't replicate is selection.** Out of 20–30 setups he owns the 4–5 that become the 20–100R trades, and he adds to them. Our test shows that whether a portfolio catches the 5–10 monster trades decides the entire result. Our features (score, tightness, slope, RS, heat) cannot pick them. The most extreme names are actually the worst.
3. **The market gate is real**, and it is his rule: Nasdaq 10 > 20, both rising. It was the only thing positive across every slice.
4. **Sizing is not the lever yet.** Higher risk only helps once selection gives positive expectancy. With today's mix it deepens losses.

## Decisions for you (nothing changed in the code)

Ordered by evidence strength:

| # | Proposal | Evidence |
|---|---|---|
| 1 | Add the Nasdaq go/no-go gate (QQQ 10 > 20, both rising) as a hard switch on new longs | Strongest and consistent |
| 2 | Switch the exit to e20 (⅓ on day 3 if in profit, no breakeven, trail the 20 EMA) | Best or tied in 4 of 5 sets; consistent with the 2015–26 daily test |
| 3 | Drop the RVOL ≥ 1.2 gate | No separation in 20k trades. It mostly cuts count |
| 4 | Loosen the focus rules toward "light" (≤ 1 ADR above the 10 EMA, ≥ 1 bounce, tightness ≥ 40) | Current rules pass ~3 trades a month, and those lost |
| 5 | Allow adds on a new breakout in a stock already held | Large effect, small sample |
| 6 | Keep risk at 0.25–0.5% until selection is solved | Section A |
| 7 | Work on selection | The model-book entry marks you're doing are the right next step: they show which setup you would have picked among the candidates that day |

**Data idea.** TradingView's 60-min bars reach ~3 years back (to late 2023). That would double this sample and add 2024, with first-hour ORH instead of 30-min. It would be a better check of points 1–5 than 18 months.

## Did the screener have the winners? (added 2026-12-03)

Winners = whole-market model-book moves (moves.parquet) starting 2025-06-02 or later, peaking by 2026-11-30, gain ≥ 100% close-to-close within 63 sessions, start close ≥ $5 and ≥ $5M/day (the $5 / $5M cut is my choice). There are 510 moves in 460 stocks. Script: scratchpad `coverage.py` → `coverage.pkl`.

| step (during start → peak) | ≥100% moves | 50–100% moves |
|---|---|---|
| in our screener | 459 (90%) | 748 (66%) |
| in his 1/3/6M scan | 336 (66%) | 191 (17%) |
| in either | 489 (96%) | 786 (70%) |
| intraday trigger crossed at least once | 470 (92%) | 644 (57%) |
| passed today's live rules + gate (set 1) | 7 (1%) | 11 (1%) |
| passed light rules, ≤1 ADR, Nasdaq go (set 3) | 163 (32%) | 96 (8%) |
| taken by the set-3 portfolio (0.5% risk, 8 open) | 27 (5%) | 18 (2%) |

- For the ≥100% moves, our screener first flagged the stock when a median 28% of the move was done (his scan: 44%). The first intraday entry came at 31%.
- The first entry in a ≥100% winner was stopped out or flat in 266 of 470 cases (median −0.52R). Each winner offered a median of 9 entry days. At least one of them made ≥ 5R with the e20 exit in 169 of 470 winners.
- With the same stop, holding the first entry to the peak would have made a median 12.6R. That uses hindsight and can't be traded. It is shown only to size what exits leave behind.
- Of all 26,029 crossed entries, 18% were inside a ≥100% move. Those averaged **+0.91R with a 32% win rate**. The other 82% averaged **−0.41R**. The split uses hindsight and flatters the winners (it stops at the peak), so it is a ceiling, not a strategy. It does show where the problem is: the entry and exit mechanics work in the right stocks, and the losses come from the stocks we pick.

## Blind review, round 1 (user's calls, scored 2026-12-04)

The user wrote one comment per entry in `blind_entries.xlsx`. I sorted each comment into take, maybe, skip or blank; the scored file is `runs/system/review_2025_26/blind_scored.csv`. All R figures use the e20 exit on the real 30-min entries.

| call | n | from ≥100% winners | profitable | avg R | total R |
|---|---|---|---|---|---|
| take | 14 | 4 | 1 | −0.74 | −10.4 |
| maybe | 3 | 2 | 3 | +4.86 | +14.6 |
| skip | 26 | 14 | 9 | +0.87 | +22.7 |
| no comment | 17 | 10 | 6 | +0.14 | +2.4 |

- Take/skip accuracy against winner / not winner was 40% (16 of 40). Only 1 of the 14 takes made money; the base rate was 32%, so getting 1 or fewer by chance has a probability of about 4%.
- Every take gave the same reason: a clean range breakout from a tight base on the 10 EMA. Those 14 averaged −0.74R.
- The 11 skips for "extended / already ran / too little base" averaged +1.20R, and 6 of them came from winners: IREN +7.6, FIVN +4.7, KTOS +3.2, GFS +2.4.
- This is one round of 40 calls and the classification is mine, so it suggests a pattern but doesn't prove it. It does agree with Kullamägi's point that the strongest stocks look extended.

## Final-rules test, one run (2026-12-15)

Script: `research/final_rules_2025_26.py`; outputs in `runs/system/final_rules_2025_26/`. Thresholds were fixed with the user before the run. The entries are the 2025–26 crossed triggers on 30-min bars. Trades with impossible R (reverse-split price errors) are dropped: about 100 overall, but only 1 that passes the final rules (MTRI −138R).

**The final rules:**
- Setup: our screener, tight day, fresh, move ≥ 30, base ≥ 20, ≥ 1 bounce, ≤ 1 ADR above the 10 EMA, no earnings within 5 sessions.
- Tightness = **best 3 of 5 ≥ 50**.
- **No RVOL gate and no tight-day-volume gate.**
- Re-entries are allowed: a later day that passes every rule again.
- Stop ≤ 1 ADR or ≤ 0.5 ADR, both reported.

**The portfolio:**
- 0.5% risk per trade, **no limit on open positions** (cash only, no margin);
- ≤ 25% of equity per stock; one position per stock at a time;
- first come, first served by fill time.

**Step by step** (main exit = his rule by speed: ½ on day 3, breakeven, then the 10 SMA if ADR ≥ 5.5%, else the 20 SMA; flat 0.5% risk):

| Rules | Signals | Avg R | 5R+ % | CAGR | Max DD | 100%+ winners caught |
|---|---|---|---|---|---|---|
| 1 Live rules today | 54 | −0.17 | 1.9 | −3.4% | −10.9% | 7 |
| 2 Live − RVOL gate | 418 | +0.03 | 5.3 | +5.4% | −12.8% | 42 |
| 3 Live − tight-day volume gate | 79 | −0.21 | 2.5 | −5.9% | −13.3% | 8 |
| 4 Live, tightness → best 3 ≥ 50 | 185 | +0.02 | 3.2 | +0.6% | −17.5% | 31 |
| 5 Live, stop ≤ 0.5 ADR | 14 | −0.19 | 7.1 | −1.4% | −4.0% | 2 |
| 6 Live + re-entries | 58 | −0.19 | 1.7 | −4.0% | −11.4% | 7 |
| **7 FINAL, stop ≤ 1 ADR** | **1,834** | **+0.10** | 4.2 | **+41.2%** | **−24.5%** | **84** |
| 8 FINAL, stop ≤ 0.5 ADR | 602 | +0.02 | 5.3 | −3.3% | −23.1% | 42 |

Rows 1–6 use "re-entries off", my definition: at most one entry per stock per 30 days. Rows 7 and 8 allow re-entries.

**Findings:**
- **The live rules barely trade:** 54 signals in 18 months. Dropping the RVOL gate is the biggest single change (54 → 418 signals, 7 → 42 winners).
- **The changes work together, not one by one.** The final set with a 1 ADR stop:
  - 1,834 signals at +0.10R (2025: +0.23, 2026: −0.03);
  - the portfolio is 88% invested on average and still skipped 992 signals for lack of cash;
  - +67.6% total over about 18 months, **41% CAGR** with a −24.5% max drawdown.
- **The 0.5 ADR stop did not help** once the other rules applied. Signals fell by two-thirds and the avg R fell. The user's call to keep the 1 ADR stop held up.
- **Exits** (final, stop ≤ 1 ADR):

  | Exit | CAGR | Max DD | Note |
  |---|---|---|---|
  | His rule by speed | 41% | −25% | |
  | ½ on day 5 | 27% | −26% | |
  | ½ on day 3 + 10 SMA | 23% | −29% | |
  | e20 | 17% | −24% | Biggest tail per trade (avg win 3.9R, 10R+ 1.7%), but long holds tie up cash |

- **Regime-scaled risk** cut the final 1 ADR result from 41% to 31% CAGR, and the drawdown got worse (−29%).
- **The user's marks** (11, 4 of them crossed):
  - BE Aug 12 and KTOS Sep 11 pass the final rules but went untaken because there was no cash. That makes the order in which signals get the cash the next lever.
  - KTOS Aug 4 and RGTI Oct 2 fail only on "not a tight day".
  - The other 7 were never crossed: the stock wasn't on our screener the day before. That's a screener gap, outside this test.
- **Caveats:**
  - 18 months, with 2025 strong and 2026 weak.
  - The cut-offs are my picks.
  - Not yet checked on the 2008–2026 daily data. The holdout is untouched.
