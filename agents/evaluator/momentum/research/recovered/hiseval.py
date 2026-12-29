"""Evaluate test B (universe) and test A (sizing). Run after hisuni.py."""
import sys

import numpy as np
import pandas as pd

from agents.evaluator.momentum import longhist as lh, modelbook as mb, system as syst

pd.set_option("display.width", 260); pd.set_option("display.max_columns", 40)
S = sys.argv[1]
A = pd.read_pickle(S + "/allrules.pkl")
N = pd.read_pickle(S + "/hisuni_new.pkl")
F = pd.read_pickle(S + "/hisscan_all.pkl")[["ticker", "date", "in_scan"]].rename(columns={"date": "S"})
ALL = pd.concat([A.assign(ours=True), N.assign(ours=False)], ignore_index=True)
ALL = ALL.merge(F, on=["ticker", "S"], how="left")
ALL["his_filters"] = ALL.in_scan.notna()            # passes ADR ≥ 5, $vol ≥ $5M, price ≥ $3
ALL["in_scan"] = ALL.in_scan.fillna(False).astype(bool)
reg = lh.regime()
mbx = pd.read_excel(mb.OUT / "model_book_top30.xlsx")[["ticker", "start", "peak"]]
mbx["start"], mbx["peak"] = pd.to_datetime(mbx.start), pd.to_datetime(mbx.peak)
BASE_RISK = dict(syst.REGIME_RISK)

UNIV = {
    "OURS (our screener, ADR≥3, $vol≥0.5M)": ALL.ours,
    "OURS + his filters (ADR≥5, $vol≥5M)": ALL.ours & ALL.his_filters,
    "HIS (top 7% 1/3/6M rank, ADR≥5, $vol≥5M)": ALL.in_scan,
}
def rules(kind):
    if kind == "current":
        return (ALL.tight_day & ALL.fresh & (ALL.move >= 30) & (ALL.base >= 20) & (ALL.tightness >= 60)
                & (ALL.bounces >= 1) & (ALL.ext <= 1.0) & (ALL.tdvol < 0.8))
    if kind == "light":      # his core: on/near rising MAs (≤1 ADR over 10 EMA), held a bounce, some tightness
        return (ALL.ext <= 1.0) & (ALL.bounces >= 1) & (ALL.tightness >= 40)
    return pd.Series(True, index=ALL.index)
RULES = ("current", "light", "none")


def entries(mask):
    x = ALL[mask & (ALL.n1_ok == True)].copy()
    x = x.rename(columns={c: c[3:] for c in x.columns if c.startswith("n1_")})
    return x.sort_values(["D", "bounces", "tightness"], ascending=[True, False, False]).drop_duplicates(["ticker", "D"])


def port(x, ex, tag, risk_mult=1.0, max_open=12, cap=20.0, flat=None):
    """flat = % of equity per position (ignores stop distance); else risk-based × risk_mult."""
    df = x[["ticker", "S", "D", "entry", "stop", "bounces", "tightness"]].copy().reset_index(drop=True)
    df[f"X_{tag}_r"] = x[f"{ex}_{tag}"].to_numpy()
    df[f"X_{tag}_exits"] = [[(str(pd.Timestamp(d).date()), 1.0, e + r * (e - s), "exit")] for d, e, s, r in
                            zip(x[f"{ex}_{tag}_last"], x.entry, x.stop, x[f"{ex}_{tag}"])]
    syst.REGIME_RISK.clear()
    syst.REGIME_RISK.update({k: ((1000.0 if (flat and v[0] > 0) else v[0] * risk_mult), v[1]) for k, v in BASE_RISK.items()})
    lh.MAX_OPEN, lh.MAX_POS_PCT = max_open, (flat or cap)
    try:
        p = lh.portfolio(df, "X", tag == "pess", reg)
    finally:
        syst.REGIME_RISK.clear(); syst.REGIME_RISK.update(BASE_RISK); lh.MAX_OPEN, lh.MAX_POS_PCT = 12, 20.0
    eq = p["equity"]; yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    ann = eq.resample("YE").last(); yr = ann.pct_change(); yr.iloc[0] = ann.iloc[0] / lh.START_EQUITY - 1
    t = p["trades"]
    return {"CAGR": ((eq.iloc[-1] / lh.START_EQUITY) ** (1 / yrs) - 1) * 100, "maxDD": ((eq / eq.cummax()) - 1).min() * 100,
            "worst_yr": yr.min() * 100, "best_yr": yr.max() * 100, "taken": int(t.taken.sum()),
            "end_$k": eq.iloc[-1] / 1000}


if __name__ == "__main__":
    part = sys.argv[2] if len(sys.argv) > 2 else "B"
    if part == "B":
        rows = []
        for un, um in UNIV.items():
            for rk in RULES:
                x = entries(um & rules(rk))
                caught = mbx.merge(x[["ticker", "D"]], on="ticker")
                caught = caught[(caught.D >= caught.start) & (caught.D <= caught.peak)][["ticker", "start"]].drop_duplicates().shape[0]
                rec = {"universe": un, "rules": rk, "entries": len(x), "per_yr": len(x) / 11.9,
                       "R cur opt": x.cur_opt.mean(), "R cur pess": x.cur_pess.mean(),
                       "R e20 opt": x.e20_opt.mean(), "R e20 pess": x.e20_pess.mean(),
                       "win% pess": 100 * (x.cur_pess > 0.05).mean(), "≥5R% pess": 100 * (x.cur_pess >= 5).mean(),
                       "MB caught": caught, "R pess 15-20": x.cur_pess[x.D < "2021"].mean(), "R pess 21-26": x.cur_pess[x.D >= "2021"].mean()}
                for ex in ("cur", "e20"):
                    for tag in ("opt", "pess"):
                        r = port(x, ex, tag); rec[f"CAGR {ex} {tag}"] = r["CAGR"]; rec[f"DD {ex} {tag}"] = r["maxDD"]
                rows.append(rec); print("done", un, rk, flush=True)
        O = pd.DataFrame(rows).set_index(["universe", "rules"]); O.to_pickle(S + "/testB.pkl")
        print("\n== per trade =="); print(O.iloc[:, :11].round(2).to_string())
        print("\n== portfolio, current sizing (regime 0.25/0.15/0.10% risk, 12 open, 20% cap) ==")
        print(O[[c for c in O.columns if c.startswith(("CAGR", "DD"))]].round(1).to_string())
    else:   # A: sizing grid on selected trade sets
        SETS = [(un, rk) for un, rk in (s.split("|") for s in sys.argv[3:])]
        SIZ = {
            "S0 current: 0.25% risk, 12 open, 20% cap": dict(),
            "S1 3× risk (0.75%), 12 open, 25% cap": dict(risk_mult=3, cap=25),
            "S2 4× risk (1%), 6 open, 25% cap": dict(risk_mult=4, max_open=6, cap=25),
            "S3 2× risk (0.5%), 8 open, 25% cap": dict(risk_mult=2, max_open=8, cap=25),
            "S4 flat 20% × 5 open": dict(flat=20.0, max_open=5),
            "S5 flat 25% × 4 open": dict(flat=25.0, max_open=4),
        }
        rows = []
        for un, rk in SETS:
            x = entries(UNIV[un] & rules(rk))
            for sn, kw in SIZ.items():
                for ex in ("cur", "e20"):
                    for tag in ("opt", "pess"):
                        r = port(x, ex, tag, **kw)
                        rows.append({"set": f"{un[:4]}/{rk}", "sizing": sn, "exit": ex, "case": tag, **r})
                print("done", un, rk, sn, flush=True)
        O = pd.DataFrame(rows); O.to_pickle(S + "/testA.pkl")
        for (st, ex), g in O.groupby(["set", "exit"], sort=False):
            print(f"\n== {st} — exit {ex} ==")
            print(g.pivot_table(index="sizing", columns="case", values=["CAGR", "maxDD", "worst_yr", "taken"], sort=False).round(1).to_string())
