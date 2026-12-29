import sys, numpy as np, pandas as pd
exec(open(sys.argv[1] + "/tbest3.py").read().split('print(f"entries')[0])
B = B.assign(band=pd.cut(B.lod_dist_adr, [-0.01, 0.25, 0.5, 0.75, 1.0]))
L = B[B.e20_r <= 0]
print(L.groupby("band", observed=True).agg(losses=("e20_r", "size"), worse_than_1_2R=("e20_r", lambda s: 100 * (s < -1.2).mean()),
      worst=("e20_r", "min"), stopped_day0=("stopped_day0", "mean")).round(2).to_string())
print(B[B.e20_r < -3][["ticker", "D", "entry", "stop", "lod_dist_adr", "e20_r", "e20_exits"]].head(8).to_string(index=False))
x = B[(B.lod_dist_adr > 0.25) & (B.lod_dist_adr <= 0.5)]
for thr in (0, 50, 60):
    y = x[x.best3 >= thr]
    print(f"stop 0.25–0.5 ADR & best3 ≥ {thr}: n {len(y)}, avg R {y.e20_r.mean():+.2f}, total {y.e20_r.sum():+.0f}R, avg win {y[y.e20_r>0].e20_r.mean():.1f}R, ≥5R {100*(y.e20_r>=5).mean():.1f}%, winner entries {y.in_winner.sum()}; 2025 {y[y.D.dt.year==2025].e20_r.mean():+.2f} / 2026 {y[y.D.dt.year==2026].e20_r.mean():+.2f}")
