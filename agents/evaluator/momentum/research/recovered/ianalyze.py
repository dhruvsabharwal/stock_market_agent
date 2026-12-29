"""Analysis of isim.pkl (real 30-min entries, 2025-06 → 2026-11). Prints every test; saves ires.pkl."""
import json
import sys

import numpy as np
import pandas as pd

from agents.evaluator.momentum import longhist as lh, modelbook as mb, system as syst

pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30); pd.set_option("display.max_rows", 200)
S = sys.argv[1]
OUT = {}
X = pd.read_pickle(S + "/isim.pkl")
A = pd.read_pickle(S + "/allrules.pkl").assign(ours=True)
N = pd.read_pickle(S + "/hisuni_new.pkl").assign(ours=False)
F = pd.read_pickle(S + "/hisscan_all.pkl")
feat = pd.concat([A, N])[["ticker", "S", "ours", "tight_day", "fresh", "move", "base", "tightness", "bounces", "ext", "tdvol"]]
feat = feat.sort_values("ours", ascending=False).drop_duplicates(["ticker", "S"])
X = X.merge(feat, on=["ticker", "S"], how="left")
fs = F[["ticker", "date", "in_scan", "dv"]].rename(columns={"date": "S"})
X = X.merge(fs, on=["ticker", "S"], how="left")
X["his_filters"] = X.in_scan.notna(); X["in_scan"] = X.in_scan.fillna(False).astype(bool)
X = X[X.D >= "2025-06-02"]

# sector heat: stocks of the same industry in his scan that day
u = pd.read_csv(mb.OUT / "universe.csv")[["ticker", "sector", "industry"]]
sc_ = F[F.in_scan][["ticker", "date"]].merge(u, on="ticker", how="left")
heat_i = sc_.groupby(["date", "industry"]).size().rename("heat_ind").reset_index().rename(columns={"date": "S"})
heat_s = sc_.groupby(["date", "sector"]).size().rename("heat_sec").reset_index().rename(columns={"date": "S"})
X = X.merge(u, on="ticker", how="left").merge(heat_i, on=["S", "industry"], how="left").merge(heat_s, on=["S", "sector"], how="left")
X[["heat_ind", "heat_sec"]] = X[["heat_ind", "heat_sec"]].fillna(0)

# market: our regime and the Nasdaq 10/20 rule (QQQ SMA10 > SMA20, both higher than 5 sessions ago — my choice of "rising")
reg = lh.regime()
X["regime"] = reg.reindex(X.S, method="ffill").to_numpy()
q = pd.read_pickle(S + "/qqq_daily.pkl")
s10, s20 = q.rolling(10).mean(), q.rolling(20).mean()
nas = (s10 > s20) & (s10 > s10.shift(5)) & (s20 > s20.shift(5))
nas_loose = s10 > s20
X["nasdaq_go"] = nas.reindex(X.S, method="ffill").to_numpy()
X["nasdaq_10gt20"] = nas_loose.reindex(X.S, method="ffill").to_numpy()

# earnings (Yahoo dates)
er = json.loads((lh.FULL_BARS.parent.parent / "intraday_full" / "earnings.json").read_text())
sess = pd.DatetimeIndex(sorted(set(X.D) | set(X.S)))
allsess = pd.DatetimeIndex(sorted(pd.read_parquet(lh.FULL_BARS / "AAPL.parquet").index))
spos = {d: i for i, d in enumerate(allsess)}
def er_flags(t, D, Sd):
    ds = er.get(t)
    if ds is None:
        return (np.nan, np.nan)
    ds = pd.to_datetime(ds)
    i = spos.get(D)
    if i is None:
        return (np.nan, np.nan)
    ahead = allsess[i: i + 4]          # D … D+3 sessions
    recent = allsess[max(i - 2, 0): i]  # the two sessions before D
    return (bool(ds.isin(ahead).any()), bool(ds.isin(recent).any()))
fl = [er_flags(t, D, Sd) for t, D, Sd in zip(X.ticker, X.D, X.S)]
X["er_ahead3"] = [a for a, _ in fl]; X["er_recent2"] = [b for _, b in fl]
ahead5 = []
for t, D in zip(X.ticker, X.D):
    ds = er.get(t); i = spos.get(D)
    ahead5.append(np.nan if ds is None or i is None else bool(pd.to_datetime(ds).isin(allsess[i: i + 6]).any()))
X["er_ahead5"] = ahead5

C = X[X.crossed & (X.atr > 0) & (X.lod_dist_atr >= 0.05)].copy()
C["regime"] = C.regime.fillna("?")
print(f"candidate days {len(X):,}; crossed {len(C):,} ({C.ticker.nunique()} stocks); D {C.D.min().date()} → {C.D.max().date()}")


def stats(r, open_=None, best=None):
    r = r.dropna()
    if not len(r):
        return {"n": 0}
    w, l_ = r[r > 0.05], r[r <= 0.05]
    return {"n": len(r), "win%": 100 * len(w) / len(r), "avg_win": w.mean(), "avg_loss": l_.mean(), "exp_R": r.mean(),
            "median_R": r.median(), "total_R": r.sum(), "PF": w.sum() / -l_[l_ < 0].sum() if (l_ < 0).any() else np.nan,
            "≥3R": int((r >= 3).sum()), "≥5R": int((r >= 5).sum()), "max_R": r.max(),
            **({"open%": 100 * open_.mean()} if open_ is not None else {}),
            **({"best_R_med_winners": best[r > 0.05].median()} if best is not None else {})}


def T(df, ex="k10"):
    return stats(df[f"{ex}_r"], df[f"{ex}_open"], df[f"{ex}_best_r"])


UNIV = {"ours": lambda d: d.ours == True, "ours+filters": lambda d: (d.ours == True) & d.his_filters, "his": lambda d: d.in_scan}
RULES = {
    "current": lambda d: d.tight_day & d.fresh & (d.move >= 30) & (d.base >= 20) & (d.tightness >= 60) & (d.bounces >= 1) & (d.ext <= 1) & (d.tdvol < 0.8),
    "light": lambda d: (d.ext <= 1) & (d.bounces >= 1) & (d.tightness >= 40),
    "none": lambda d: pd.Series(True, index=d.index),
}
GATES = {
    "live (≤1 ADR, RVOL≥1.2, no earnings ≤5d)": lambda d: (d.lod_dist_adr <= 1) & (d.rvol >= 1.2) & (d.er_ahead5 != True),
    "≤1 ADR": lambda d: d.lod_dist_adr <= 1,
    "≤1.0 ATR": lambda d: d.lod_dist_atr <= 1.0,
    "≤0.6 ATR": lambda d: d.lod_dist_atr <= 0.6,
    "≤0.5 ATR": lambda d: d.lod_dist_atr <= 0.5,
    "≤0.3 ATR": lambda d: d.lod_dist_atr <= 0.3,
    "≤0.5 ATR + RVOL≥1.2": lambda d: (d.lod_dist_atr <= 0.5) & (d.rvol >= 1.2),
}


def pick(univ, rules, gate, d=C):
    return d[UNIV[univ](d) & RULES[rules](d) & GATES[gate](d)].sort_values("fill_ts").drop_duplicates(["ticker", "D"])


def show(title, rows):
    df = pd.DataFrame(rows).set_index(list(rows[0].keys())[:1] if not isinstance(rows[0].get("_idx"), tuple) else "_idx")
    print(f"\n== {title} =="); print(df.round(2).to_string()); OUT[title] = df


# ---------- 0 + B: universe × rules, live entry gate, k10 exit
rows = []
for un in UNIV:
    for rk in RULES:
        rows.append({"set": f"{un} / {rk}", **T(pick(un, rk, "live (≤1 ADR, RVOL≥1.2, no earnings ≤5d)"))})
show("B. universe × focus rules (live entry gate, current exit k10)", rows)

# ---------- C: entry gates
rows = []
for un in UNIV:
    for rk in ("current", "light", "none"):
        for g in GATES:
            rows.append({"set": f"{un} / {rk} / {g}", **T(pick(un, rk, g))})
show("C. entry gate (stop distance, RVOL) — k10 exit", rows)

# RVOL alone, and entry time
P = C[(C.lod_dist_atr <= 1.0)]
rows = []
for lo, hi in ((0, 0.8), (0.8, 1.2), (1.2, 2), (2, 4), (4, 1e9)):
    rows.append({"bucket": f"RVOL {lo}–{hi}", **T(P[(P.rvol >= lo) & (P.rvol < hi)])})
rows.append({"bucket": "RVOL n/a", **T(P[P.rvol.isna()])})
for lo, hi in ((600, 630), (630, 690), (690, 780), (780, 960)):
    rows.append({"bucket": f"fill {lo // 60}:{lo % 60:02d}–{hi // 60}:{hi % 60:02d}", **T(P[(P.fill_slot >= lo) & (P.fill_slot < hi)])})
for lo, hi in ((0, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 1.0)):
    rows.append({"bucket": f"stop {lo}–{hi} ATR", **T(P[(P.lod_dist_atr > lo) & (P.lod_dist_atr <= hi)])})
show("C2. all crosses ≤1 ATR (all universes, no rules) by RVOL / fill time / stop distance — k10", rows)

# ---------- D: exits on a few sets
rows = []
for un, rk, g in (("ours", "current", "live (≤1 ADR, RVOL≥1.2, no earnings ≤5d)"), ("his", "light", "≤0.5 ATR"), ("his", "none", "≤0.5 ATR"),
                  ("ours", "light", "≤0.5 ATR"), ("ours", "none", "≤0.5 ATR")):
    d = pick(un, rk, g)
    for ex in ("k10", "k10nobe", "k10d5", "thirds", "e20", "adrtr", "adrnobe", "sma10"):
        rows.append({"set": f"{un}/{rk}/{g} | {ex}", **T(d, ex)})
show("D. exits", rows)

# ---------- E: leader-quality features (pool: all universes, no rules, ≤0.5 ATR) — quintiles
P = C[(C.lod_dist_atr <= 0.5)].sort_values("fill_ts").drop_duplicates(["ticker", "D"])
rows = []
for f_, lab in (("slope20", "20-SMA slope % (10d)"), ("slope50", "50-SMA slope % (10d)"), ("red20", "red days share (20d)"),
                ("rs20", "RS vs QQQ 20d (pp)"), ("dist_hi_adr", "close vs 20d high (ADRs)"), ("heat_ind", "industry heat (# in his scan)"),
                ("heat_sec", "sector heat"), ("adr_pct", "ADR %"), ("tightness", "tightness score"), ("bounces", "support bounces"),
                ("move", "move score"), ("gap_pct", "gap at open %"), ("dv", "20d $ volume")):
    s = P[f_]
    try:
        qs = pd.qcut(s.rank(method="first"), 5, labels=False)
    except Exception:  # noqa: BLE001
        continue
    for k in range(5):
        g = P[qs == k]
        rows.append({"feature": lab, "quintile": k + 1, "range": f"{g[f_].min():.2f}…{g[f_].max():.2f}", **T(g)})
E = pd.DataFrame(rows); OUT["E. features"] = E
print("\n== E. feature quintiles (pool: all crosses ≤0.5 ATR, k10) ==")
print(E[["feature", "quintile", "range", "n", "win%", "exp_R", "total_R", "PF", "≥5R"]].round(2).to_string(index=False))

# ---------- F: filters on the same pool
rows = []
for lab, m in (("all", pd.Series(True, index=P.index)), ("earnings within D…D+3", P.er_ahead3 == True), ("no earnings within D…D+3", P.er_ahead3 == False),
               ("earnings in the 2 sessions before D", P.er_recent2 == True), ("earnings ≤5 sessions ahead", P.er_ahead5 == True),
               ("Nasdaq go (10>20, both rising)", P.nasdaq_go == True), ("Nasdaq not go", P.nasdaq_go == False),
               ("Nasdaq 10>20 only", P.nasdaq_10gt20 == True), ("Nasdaq 10<20", P.nasdaq_10gt20 == False)):
    rows.append({"filter": lab, **T(P[m])})
for rg, g in P.groupby("regime"):
    rows.append({"filter": f"regime: {rg}", **T(g)})
show("F. filters (pool: all crosses ≤0.5 ATR, k10)", rows)

C.to_pickle(S + "/icross.pkl")
pd.to_pickle(OUT, S + "/ires.pkl")
