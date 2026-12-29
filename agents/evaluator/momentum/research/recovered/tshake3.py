import sys, pandas as pd
exec(open(sys.argv[1] + "/tbest3.py").read().split('print(f"entries')[0])
C = C[~((C.e20_r < -15) | (C.e20_r > 100)) & (C.ours == True)].copy()
C["exit_last"] = C.e20_exits.apply(lambda x: pd.Timestamp(x[-1][0]) if isinstance(x, (list, tuple)) and len(x) else pd.NaT)
C["fast"] = (C.e20_r <= -0.8) & ((C.exit_last - C.D).dt.days <= 5)
gate = (C.ext <= 1) & (C.bounces >= 1) & (C.lod_dist_adr <= 1)
for lo, hi, lab in [(0, 7, "within a week"), (8, 15, "1–2 weeks"), (16, 45, "2–6 weeks (new base)")]:
    out = []
    for t, g in C.sort_values("D").groupby("ticker"):
        for _, e1 in g[g.fast & (g.best3 >= 50)].iterrows():
            l = g[(g.D > e1.exit_last + pd.Timedelta(days=lo)) & (g.D <= e1.exit_last + pd.Timedelta(days=hi)) & gate.loc[g.index]]
            if len(l): out.append(l.iloc[0])
    X = pd.DataFrame(out).drop_duplicates(["ticker", "D"])
    for nm, x in [("all", X), ("best3 ≥ 50", X[X.best3 >= 50]), ("today ≥ 60", X[X.mean5 >= 60])]:
        w = x[x.e20_r > 0]
        print(f"{lab:22s} {nm:11s} n {len(x):4d}  avg {x.e20_r.mean():+.2f}R  total {x.e20_r.sum():+5.0f}R  avg win {w.e20_r.mean():.1f}R  5R+ {100*(x.e20_r>=5).mean():.1f}%")
