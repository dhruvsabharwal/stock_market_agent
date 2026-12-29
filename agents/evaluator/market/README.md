# Market context

Where the US market is — for any strategy, today or any past session back to 2007.
Free data fetched on demand — TradingView, Pradeep Bonde's public Stockbee Market Monitor
sheet, and yfinance for group ETFs and their holdings;
**nothing is saved**. Code: `context.py`.

```bash
.venv/bin/python -m agents.evaluator.market.context             # latest finished session
.venv/bin/python -m agents.evaluator.market.context 2022-06-16  # any past session
```

From Claude: the `stock-market` MCP server's `market_context(date, include_groups)`.

## The regime

The market's state from standard practitioner rules — **nothing fitted to outcomes**:

| Layer | Rule | Source |
|---|---|---|
| Trend (per index) | **uptrend**: above a rising 50-day and 10-day > 20-day (Kullamägi) · **pullback**: above a rising 200-day · **downtrend**: below a falling 200-day · else **correction** | SPY, QQQ, IWM (TradingView); market = 2 of 3 |
| Breadth | **broad** when MMFI's 10-day average ≥ 50 (most stocks above their 50-day), else **narrow** | `INDEX:MMFI` |
| Capitulation | Bonde: < 200 stocks up 25% in a quarter, or T2108 < 20; or ≥ 86% of NYSE+Nasdaq issues declining | Bonde's Market Monitor, TradingView |
| Breadth thrust | Bonde's 10-day 4% up/down ratio ≥ 2, within 30 sessions of a low; stays on 20 sessions unless SPY closes below that low (O'Neil: a failed rally attempt) | Bonde's Market Monitor |
| Overheated | T2108 > 70 or ≥ 20 stocks up 50% in a month | Bonde's Market Monitor |

| Regime | Exposure guide |
|---|---|
| New uptrend attempt (thrust) | Build exposure — historically the best stretch for breakouts |
| Confirmed uptrend (broad) | Normal — full size |
| Uptrend (narrow) | Selective — leaders in leading groups, reduced size |
| Pullback in uptrend | Selective — wait for tight setups |
| Capitulation (rally watch) | Pilot only — strong but volatile rebounds |
| Correction | Defensive |
| Downtrend | Cash |

Trend changes need 3 sessions to confirm; capitulation and thrust apply the day they happen.

**Checked on whole-market data only** (no stock list): index/ETF forward returns, the
worst IWM dip in the next 60 sessions, and Bonde's full-universe counts ahead (his 4%
up/down ratio over the next 20 sessions; stocks up 25% in a quarter 40 sessions later).
Both 2007–2016 and 2017–2026:

| Regime | SPY next 60d | IWO next 60d | Worst IWM dip next 60d | Bonde up/down ratio next 20d |
|---|---|---|---|---|
| New uptrend attempt (thrust) | +5.4% / +5.3% | +8.0% / +7.0% | −5.0% / −5.0% | 1.5 / 1.4 |
| Confirmed uptrend (broad) | +2.3 / +2.7 | +2.6 / +0.6 | −5.3 / −6.3 | 1.3 / 1.2 |
| Pullback in uptrend | +1.9 / +4.4 | +1.2 / +2.9 | −6.3 / −5.4 | 1.2 / 1.2 |
| Uptrend (narrow) | +1.8 / +2.0 | +2.7 / +1.3 | −7.6 / −6.8 | 1.0 / 1.1 |
| Capitulation (rally watch) | +3.6 / +7.4 | +4.1 / +10.5 | −9.5 / −6.9 | 1.2 / 1.3 |
| Correction | −4.7 / −0.4 | −6.2 / −2.9 | −11.5 / −11.6 | 1.2 / 1.2 |
| Downtrend | −7.4 / +3.1 | −7.4 / +4.5 | −19.3 / −7.4 | 1.1 / 1.3 |

Sanity calendar: broad/narrow uptrend most of 2013, 2017, 2021, 2024 (narrow — the AI-led
rally); downtrend/capitulation in 2008 and 2022; capitulation at the 2008, 2009, 2011,
2015, 2018, 2020, 2022 and 2025 lows; the April–May 2026 rally = thrust → broad uptrend.
An earlier "green light" version was dropped: it was tuned on breakout trades from our
own (survivor) stock cache and missed ordinary uptrends (green on only 41% of uptrend days).

## What it returns

| Section | Contents | History |
|---|---|---|
| `summary`, `state` | regime + exposure, since when, each index's trend, breadth, events and their last dates | any date |
| `timeline` | current / previous regime stretch, last broad uptrend, last thrust and capitulation, regime mix over 60/250 sessions, monthly calendar | any date |
| `stockbee` | Bonde's Market Monitor for the day (4% up/down, 5/10-day ratios, 25%/50% counts, T2108, universe) with his readings at his thresholds | any date since 2007 |
| `breadth` | MMFI/MMTW/MMTH and changes, advancers/decliners, new highs/lows, last washout days | any date |
| `indexes` | SPY/QQQ/IWM vs 10/20/50/200-day, off 52-week high, 1-month return | any date |
| `today_tape` | screener counts: 4% movers on volume, % above 50-day, 25%-in-3-months up/down; intraday breakout attempts (traded +4% over prior close) and how many held; leader stocks near highs | latest session only |
| `groups` | sectors → industry niches → themes from TradingView's own ETF classification (no list to maintain); each group's largest ETF that traded on that date; leading/lagging by 1-month return vs SPY, with 1W/3M, above 50-day, off high; rotation quadrant (3-month vs 1-month strength vs SPY); latest session: the leading themes' and industries' top holdings (from the ETF itself) with 1M/3M performance | any date (holdings: latest only) |

## Sector / industry / theme breakdown

Every group gets its own trend state (same rules as the indexes, on its ETF) and a
long-term strength vs SPY (average of its 6- and 12-month relative return):

| Stance | Rule |
|---|---|
| Bullish | uptrend or pullback, and long-term outperformer |
| Improving | uptrend or pullback, but long-term laggard |
| Fading | correction or downtrend, but long-term leader |
| Bearish | correction or downtrend, and long-term laggard |

Checked on the group ETFs only (2007–2026, ~67 ETFs): a group's trend state alone did not
forecast its next 60 days vs SPY (uptrend groups −0.3 / −0.7 points), so the trend part is a
description. Long-term strength did carry forward: the top fifth by 12-month strength beat the
bottom fifth over the next 3 months by +1.6 points (2007–2016) and +2.8 (2017–2026); 6-month
+0.6 / +2.6; 1-month barely (+0.6 / +0.8).

## Notes

- Regimes change 10–21 times a year (about once or twice a month).
- Groups use today's ETF list, so very new themes don't exist for old dates; option-income
  and leveraged/inverse wrappers are excluded.
- Fetches are reused in memory for 10 minutes (no disk). A first call takes ~20 seconds.
- Research behind it: `momentum/HANDOFF.md` §5.
