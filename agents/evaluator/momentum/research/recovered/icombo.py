import sys, numpy as np, pandas as pd
sys.argv = [sys.argv[0], sys.argv[1]]
S = sys.argv[1]; sys.path.insert(0, S)
import iport
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
C = pd.read_pickle(S + "/icross.pkl")
# rebuild flags ianalyze added (saved C has them)
cur = lambda d: d.tight_day & d.fresh & (d.move >= 30) & (d.base >= 20) & (d.tightness >= 60) & (d.bounces >= 1) & (d.ext <= 1) & (d.tdvol < 0.8)
light = lambda d: (d.ext <= 1) & (d.bounces >= 1) & (d.tightness >= 40)
live_gate = lambda d: (d.lod_dist_adr <= 1) & (d.rvol >= 1.2) & (d.er_ahead5 != True)
SETS = {
 "1 LIVE today: ours/current, ≤1 ADR + RVOL≥1.2 + no earnings, k10, regime budget": (C[(C.ours == True) & cur(C) & live_gate(C)], "k10", True),
 "2 ours/light, live gate, e20, Nasdaq go": (C[(C.ours == True) & light(C) & live_gate(C) & (C.nasdaq_go == True)], "e20", False),
 "3 ours/light, ≤1 ADR (no RVOL), e20, Nasdaq go": (C[(C.ours == True) & light(C) & (C.lod_dist_adr <= 1) & (C.nasdaq_go == True)], "e20", False),
 "4 his/light, ≤0.5 ATR, e20, Nasdaq go": (C[C.in_scan & light(C) & (C.lod_dist_atr <= 0.5) & (C.nasdaq_go == True)], "e20", False),
 "5 his/light, ≤1 ADR, e20, Nasdaq go": (C[C.in_scan & light(C) & (C.lod_dist_adr <= 1) & (C.nasdaq_go == True)], "e20", False),
 "6 ours+filters/none, ≤1 ADR, e20, Nasdaq go": (C[(C.ours == True) & C.his_filters & (C.lod_dist_adr <= 1) & (C.nasdaq_go == True)], "e20", False),
}
def st(r):
    w, l = r[r > 0.05], r[r <= 0.05]
    return {"n": len(r), "win%": 100 * len(w) / len(r), "avg_win": w.mean(), "avg_loss": l.mean(), "exp_R": r.mean(), "total_R": r.sum(),
            "PF": w.sum() / -l[l < 0].sum(), "≥5R": int((r >= 5).sum()), "max_R": r.max()}
rows, prow = [], []
for name, (d, ex, reg) in SETS.items():
    d = d.sort_values("fill_ts").drop_duplicates(["ticker", "D"])
    rows.append({"set": name, **st(d[f"{ex}_r"]), "same, k10 exit": d.k10_r.mean()})
    for sn, kw in {"0.25% risk, 12 open (today)": dict(risk_pct=0.25, max_open=12, cap=20),
                   "0.5% risk, 8 open": dict(risk_pct=0.5, max_open=8, cap=25),
                   "1% risk, 6 open": dict(risk_pct=1.0, max_open=6, cap=25),
                   "flat 20% × 5": dict(flat=20, max_open=5),
                   "flat 25% × 4": dict(flat=25, max_open=4)}.items():
        r = iport.run(d, ex, regime=reg, **kw)
        r.pop("curve")
        prow.append({"set": name[:2], "sizing": sn, **r})
    print("done", name, flush=True)
R = pd.DataFrame(rows).set_index("set"); P = pd.DataFrame(prow)
print(R.round(2).to_string()); print(P.round(1).to_string(index=False))
pd.to_pickle({"sets": R, "port": P}, S + "/icombo.pkl")
