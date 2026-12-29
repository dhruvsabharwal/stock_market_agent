import sys, pandas as pd
S = sys.argv[1]; sys.path.insert(0, S)
import iport
from agents.evaluator.momentum import longhist as lh
C = pd.read_pickle(S + "/icross.pkl")
cur = lambda d: d.tight_day & d.fresh & (d.move >= 30) & (d.base >= 20) & (d.tightness >= 60) & (d.bounces >= 1) & (d.ext <= 1) & (d.tdvol < 0.8)
light = lambda d: (d.ext <= 1) & (d.bounces >= 1) & (d.tightness >= 40)
live_gate = lambda d: (d.lod_dist_adr <= 1) & (d.rvol >= 1.2) & (d.er_ahead5 != True)
C = C[(C.atr > 0) & (C.lod_dist_atr >= 0.05)]
s1 = C[((C.ours == True) & cur(C) & live_gate(C)).fillna(False)].sort_values("fill_ts").drop_duplicates(["ticker", "D"])
s3 = C[((C.ours == True) & light(C) & (C.lod_dist_adr <= 1) & (C.nasdaq_go == True)).fillna(False)].sort_values("fill_ts").drop_duplicates(["ticker", "D"])
out = []
for name, d, ex, kw in (("live", s1, "k10", dict(regime=True, risk_pct=0.25, max_open=12, cap=20)),
                        ("set3", s3, "e20", dict(regime=False, risk_pct=0.5, max_open=8, cap=25))):
    iport.run(d, ex, **kw); t = iport.run.last_taken.assign(system=name); out.append(t)
T = pd.concat(out); T["D"] = pd.to_datetime(T.D)
T.to_parquet(lh.FULL_BARS.parent.parent / "intraday_full" / "system_taken.parquet", index=False)
print(T.groupby(["system", "taken"]).size())
