"""Every GOOD breakout in both windows, traced through the system to say why we did or didn't trade it.

Breakout day D (any stock in the backtest universe, daily bars): D's high AND close above the range high
as of D−1 (the same adaptive 3–7-session range ≤ 1.5 ADR the scanner uses) and D closed ≥ +3%.
Proxy trade: entry E = max(range high, D's open), stop = D's low (at least ½ ADR below E — our real entries risk ~0.7 ADR), R = E − stop.
GOOD = within 20 sessions after D the high reaches E + 3 ADR (≈ 4R at our typical 0.7-ADR risk) before any
low breaks the stop (daily bars). (A pure-R target with the whole day's low as the stop called half of all
breakouts good — too lenient.)

Funnel, first failure wins (``stage``); ``failed_rules`` lists every rule it failed:
  1 not screened        not in the user's three screeners as of D−1 (or no daily data)
  2 gates               illiquid (< $500k / < $5) or ADR < 3%
  3 reject floors       move < 30, base < 20 or no base yet
  4 selectors           tightness < 60, no held bounce
  5 not ready           not a tight day, not fresh, > 1 ADR above the 10 EMA, volume ≥ 0.8× base
  6 entry               ready, but on D: no cross after 10:00 / low RVOL / too far from the low of day
  7 budget              valid, skipped by the budget
  8 taken
Also, per rule, over ALL breakouts of screened stocks (good or not): how many good vs not-good it blocked.
"""
import pickle
import numpy as np
import pandas as pd
from agents.evaluator.momentum import backtest as bt, focus as fc

BT = bt.BT_DIR
OUT = BT / "review"
WINDOWS = [("tuning 2025-26", "focus_test_2026-11-24", None, 30, "adr1.0_nobrake", "entries_adr1.0_rvol1.2.pkl"),
           ("holdout 2024-25", "holdout_2024-2025", "data_holdout", 60, "adr1.0_nobrake_60m", "entries_adr1.0_rvol1.2_60m.pkl")]


def breakouts(t, px, days):
    H, L, C, O, V = px.High, px.Low, px.Close, px.Open, px.Volume
    adr = (H / L - 1).rolling(20).mean()
    adr_d = (adr * C).shift(1)
    rh = H.rolling(3).max().shift(1)                     # fallback = 3 sessions (as the scanner)
    for k in range(3, 8):                                # the longest tight window wins
        hk, lk = H.rolling(k).max().shift(1), L.rolling(k).min().shift(1)
        rh = rh.mask((hk - lk) <= 1.5 * adr_d, hk)
    chg = C / C.shift(1) - 1
    bo = (H > rh) & (C > rh) & (chg >= 0.03) & px.index.isin(days)
    dv20 = (C * V).rolling(20).mean().shift(1)
    rows = []
    for i in np.flatnonzero(bo.to_numpy()):
        E = max(rh.iloc[i], O.iloc[i]); a = adr_d.iloc[i]
        stop = min(L.iloc[i], E - 0.5 * a); R = E - stop
        best, best_adr, stopped = 0.0, 0.0, False
        for j in range(i + 1, min(i + 21, len(px))):
            if L.iloc[j] <= stop:
                stopped = True; break
            best = max(best, (H.iloc[j] - E) / R)
            best_adr = max(best_adr, (H.iloc[j] - E) / a)
        rows.append({"ticker": t, "session": px.index[i], "range_high": rh.iloc[i], "entry_proxy": E, "stop_proxy": stop,
                     "chg_pct": chg.iloc[i] * 100, "r_before_stop": best, "adr_before_stop": best_adr, "stopped_20d": stopped,
                     "max_gain20_pct": (C.iloc[i + 1:i + 21].max() / E - 1) * 100 if i + 1 < len(px) else np.nan,
                     "adr_pct": adr.iloc[i - 1] * 100, "dollar_vol20": dv20.iloc[i]})
    return rows


all_rows = []
for label, run, data_dir, bars_min, sub, pkl in WINDOWS:
    bt.use(data_dir, bars_min)
    daily = bt.load_daily()
    days = set(pd.to_datetime(pd.read_csv(BT / run / "days.csv").session))
    rows = [r for t, px in daily.items() if t != "SPY" and len(px) > 60 for r in breakouts(t, px, days)]
    b = pd.DataFrame(rows)
    b["good"] = b.adr_before_stop >= 3          # ran ≥ 3 ADR above the entry before breaking D's low
    sc = pd.read_parquet(BT / run / "scored.parquet")
    sc["session"] = pd.to_datetime(sc.session)
    sc = fc.flags(sc[sc.screened].drop_duplicates(["session", "ticker"]))
    sc["qualifies"] = fc.select(sc)
    keep = ["session", "ticker", "c_liquid", "c_adr", "move_score", "base_score", "tightness_score", "support_bounces",
            "bounce_days", "tight_day", "fresh", "not_extended", "quiet_volume", "ext_10ema_adr", "td_vol_vs_base", "qualifies", "ready"]
    b = b.merge(sc[keep], on=["session", "ticker"], how="left")
    b["screened"] = b.qualifies.notna()
    cache = pickle.loads((BT / run / pkl).read_bytes())
    port = pd.read_csv(BT / run / sub / "daily_new_ready" / "portfolio_trades_kulla10.csv")
    port["session"] = pd.to_datetime(port.session)
    pk = {(r.session, r.ticker): r for r in port.itertuples()}
    R = fc.RULES
    stage, failed, entry_note = [], [], []
    for r in b.itertuples():
        f = []
        if not r.screened:
            stage.append("1 not screened"); failed.append(""); entry_note.append(""); continue
        if not bool(r.c_liquid): f.append("illiquid")
        if not bool(r.c_adr): f.append("ADR < 3%")
        g = len(f)
        if pd.isna(r.move_score) or r.move_score < R["min_move"]: f.append("move < 30")
        if pd.isna(r.base_score): f.append("no base yet")
        elif r.base_score < R["min_base"]: f.append("base < 20")
        fl = len(f)
        if r.tightness_score < R["min_tightness"]: f.append("tightness < 60")
        if not r.support_bounces >= R["min_bounces"]: f.append("no held bounce")
        se = len(f)
        if not r.tight_day: f.append("not a tight day")
        if not r.fresh: f.append("not fresh")
        if not r.not_extended: f.append("> 1 ADR above 10 EMA")
        if not r.quiet_volume: f.append("volume ≥ 0.8× base")
        rd = len(f)
        note = ""
        if g: s = "2 gates"
        elif fl: s = "3 reject floors"
        elif se: s = "4 selectors"
        elif rd: s = "5 not ready"
        else:
            e = cache.get((r.session, r.ticker))
            if not e:
                s, note = "6 entry", "no cross after 10:00 (or no intraday data)"
            elif not e["valid"]:
                s, note = "6 entry", e["reason"]
            else:
                p = pk.get((r.session, r.ticker))
                s, note = ("8 taken", "") if p is None or p.taken else ("7 budget", p.reason)
        stage.append(s); failed.append(", ".join(f)); entry_note.append(note)
    b["stage"], b["failed_rules"], b["entry_note"] = stage, failed, entry_note
    b["n_failed"] = [len(x.split(", ")) if x else 0 for x in failed]
    b.insert(0, "window", label)
    all_rows.append(b)

B = pd.concat(all_rows, ignore_index=True)
B.to_parquet(OUT / "_breakouts_all.parquet", index=False)
G = B[B.good].copy()
cols = ["window", "session", "ticker", "stage", "failed_rules", "n_failed", "entry_note", "adr_before_stop", "r_before_stop", "max_gain20_pct",
        "chg_pct", "range_high", "entry_proxy", "stop_proxy", "adr_pct", "dollar_vol20", "move_score", "base_score",
        "tightness_score", "support_bounces", "bounce_days", "ext_10ema_adr", "td_vol_vs_base", "tight_day", "fresh",
        "not_extended", "quiet_volume"]
G = G.sort_values(["window", "session"], ascending=[False, True])[cols]
G["my_verdict"], G["my_comments"] = "", ""
G.round(3).to_csv(OUT / "missed_breakouts.csv", index=False, encoding="utf-8-sig")
print("breakouts:", B.groupby("window").size().to_dict(), "good:", B.groupby("window").good.sum().to_dict())
