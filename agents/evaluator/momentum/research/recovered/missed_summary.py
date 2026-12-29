import numpy as np, pandas as pd
from agents.evaluator.momentum import backtest as bt
R = bt.BT_DIR / "review"
B = pd.read_parquet(R / "_breakouts_all.parquet")
B["big"] = B.adr_before_stop >= 5
pd.set_option("display.width", 220); pd.set_option("display.precision", 1)
out = []
def P(*a):
    s = " ".join(str(x) for x in a); print(s); out.append(s)

P("## Funnel — every breakout day (closed ≥3% above the 3–7-day range high), both windows")
f = B.groupby("stage").agg(breakouts=("good", "size"), ran_3ADR=("good", "sum"), ran_rate_pct=("good", lambda x: 100 * x.mean()),
                           ran_5ADR=("big", "sum"), big_rate_pct=("big", lambda x: 100 * x.mean()))
P(f.round(1).to_markdown())
P("\nby window (ran ≥3 ADR rate %):"); P(B.pivot_table(index="stage", columns="window", values="good", aggfunc="mean").mul(100).round(1).to_markdown())

S = B[B.stage != "1 not screened"].copy()
P(f"\n## Screened stocks only: {len(S)} breakouts, {int(S.good.sum())} ran ≥3 ADR ({100*S.good.mean():.1f}%)")
rules = ["illiquid", "ADR < 3%", "move < 30", "no base yet", "base < 20", "tightness < 60", "no held bounce",
         "not a tight day", "not fresh", "> 1 ADR above 10 EMA", "volume ≥ 0.8× base"]
rows = []
for r in rules:
    fail = S.failed_rules.str.contains(r, regex=False)
    only = fail & (S.n_failed == 1)
    rows.append({"rule": r, "breakouts_failing": int(fail.sum()), "ran_when_failing_%": 100 * S[fail].good.mean(),
                 "ran_when_passing_%": 100 * S[~fail].good.mean(), "runners_blocked": int(S[fail].good.sum()),
                 "only_rule_failed": int(only.sum()), "runners_only_this_rule": int(S[only].good.sum()),
                 "ran_%_only_this_rule": 100 * S[only].good.mean() if only.any() else np.nan})
T = pd.DataFrame(rows)
P("Per rule — does it block runners more than non-runners? (a useful rule: ran% when failing < when passing)")
P(T.round(1).to_markdown(index=False))

P("\n## Ready on the breakout day but not entered (stage 6) — why")
e = B[B.stage == "6 entry"]
P(e.groupby("entry_note").agg(n=("good", "size"), ran=("good", "sum"), ran_pct=("good", lambda x: 100 * x.mean())).round(1).to_markdown())

# why were runners not screened?
P("\n## Runners that weren't screened — what kept them off the screeners (as of the day before)")
rows = []
for label, data_dir in [("tuning 2025-26", None), ("holdout 2024-25", "data_holdout")]:
    bt.use(data_dir, 30)
    daily = bt.load_daily()
    u = pd.read_csv(bt.DATA / "universe.csv"); shares = dict(zip(u.ticker, u.shares))
    g = B[(B.window == label) & (B.stage == "1 not screened") & B.good]
    for t, gg in g.groupby("ticker"):
        x = daily.get(t)
        if x is None: continue
        c = x.Close
        perf = {k: bt._perf(c, n) for k, n in (("1M", 1), ("3M", 3), ("6M", 6))}
        low52 = x.Low.rolling(252, min_periods=200).min()
        vol60 = x.Volume.rolling(60).mean(); volat = ((x.High / x.Low - 1) * 100).rolling(21).mean()
        for D in gg.session:
            i = x.index.get_loc(D) - 1
            if i < 0: continue
            S_ = x.index[i]
            move = any(perf[k].iloc[i] > th and c.iloc[i] >= m * low52.iloc[i] for k, th, m in (("1M", 30, 1.5), ("3M", 70, 2), ("6M", 100, 2)))
            reasons = []
            if not move: reasons.append("no prior move (1M/3M/6M screens)")
            if shares.get(t, np.nan) * c.iloc[i] <= 300e6: reasons.append("mcap ≤ $300M")
            if vol60.iloc[i] <= 300_000: reasons.append("avg volume ≤ 300K")
            if volat.iloc[i] <= 3: reasons.append("volatility ≤ 3%")
            rows.append({"window": label, "first": reasons[0] if reasons else "other (data / exchange / type)", "all": ", ".join(reasons)})
W = pd.DataFrame(rows)
P(W.groupby("first").size().rename("runners").to_frame().assign(pct=lambda d: 100 * d.runners / d.runners.sum()).round(1).to_markdown())
P(f"of which also no prior move: {100*W['all'].str.contains('no prior move').mean():.1f}%")
(R / "missed_breakouts_summary.md").write_text("# Missed breakouts — reasons with numbers\n\n" + "\n".join(out) + "\n")
