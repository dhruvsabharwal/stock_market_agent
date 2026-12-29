import sys, pandas as pd
exec(open(sys.argv[1] + "/tbest3.py").read().split('print(f"entries')[0])
B = B.assign(no_move=B[["p_base_contraction", "p_last3_vs_base_adr", "p_tight_day_vs_adr"]].mean(axis=1))
print("how often each part is 0 — winner entries vs others:")
for p in [c for c in B if c.startswith("p_")]:
    print(f"  {p[2:]:20s} winners {100*(B[B.in_winner][p]==0).mean():4.0f}%   others {100*(B[~B.in_winner][p]==0).mean():4.0f}%")
for thr in (40, 50, 60):
    x = B[B.no_move >= thr]
    print(f"drop the 2 'vs move' parts, ≥{thr}: n {len(x)} ({100*len(x)/len(B):.0f}%), e20 {x.e20_r.mean():+.2f}R, win {100*(x.e20_r>0).mean():.0f}%, winner entries {100*x.in_winner.sum()/B.in_winner.sum():.0f}%")
for y in ("2025", "2026"):
    z = B[B.D.dt.year == int(y)]
    print(y, "best3 by band:", z.groupby(pd.cut(z.best3, [-1, 33, 54, 66, 75, 100])).e20_r.agg(["size", "mean"]).round(2).to_dict("index"))
