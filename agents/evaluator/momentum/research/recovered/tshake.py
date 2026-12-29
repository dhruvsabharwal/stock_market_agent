"""Shakeouts: a crossed entry E1 that is stopped out within 3 sessions, then a later crossed entry E2 in the same
stock within 15 calendar days of E1's stop-out. Compare tightness at E1 vs E2 and E2's R under each score."""
import sys, numpy as np, pandas as pd
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
exec(open(sys.argv[1] + "/tbest3.py").read().split('print(f"entries')[0])
C = C[~((C.e20_r < -15) | (C.e20_r > 100))].copy()          # the 6 bad-data trades
C = C[C.ours == True]
C["exit_last"] = C.e20_exits.apply(lambda x: pd.Timestamp(x[-1][0]) if isinstance(x, (list, tuple)) and len(x) else pd.NaT)
C["stopped_fast"] = (C.e20_r <= -0.8) & ((C.exit_last - C.D).dt.days <= 5)
gate = lambda d: (d.ext <= 1) & (d.bounces >= 1) & (d.lod_dist_adr <= 1)
pairs = []
for t, g in C.sort_values("D").groupby("ticker"):
    g = g.reset_index(drop=True)
    for i, e1 in g[g.stopped_fast].iterrows():
        later = g[(g.D > e1.exit_last) & (g.D <= e1.exit_last + pd.Timedelta(days=15))]
        if len(later):
            e2 = later.iloc[0]
            pairs.append({"ticker": t, "D1": e1.D.date(), "D2": e2.D.date(), "gap_days": (e2.D - e1.D).days,
                          "t1_today": e1.mean5, "t1_best3": e1.best3, "t2_today": e2.mean5, "t2_best3": e2.best3,
                          **{"drop_" + p[2:]: e2[p] - e1[p] for p in C if p.startswith("p_")},
                          "R2": e2.e20_r, "stop2": e2.lod_dist_adr, "gate2": bool(gate(e2)), "winner2": e2.in_winner})
P = pd.DataFrame(pairs)
print(f"fast stop-outs: {C.stopped_fast.sum()}, followed by a re-cross within 15 days: {len(P)}")
G = P[(P.t1_best3 >= 50)]
print(f"…where the first entry was tight (best3 ≥ 50): {len(G)}  (passes the other light rules at E2: {G.gate2.sum()})")
G = G[G.gate2]
print("\nmedian tightness  first entry → re-entry:")
print(f"  today's score  {G.t1_today.median():.0f} → {G.t2_today.median():.0f}")
print(f"  best 3 of 5    {G.t1_best3.median():.0f} → {G.t2_best3.median():.0f}")
print("median change per part (points):", {k[5:]: round(G[k].median(), 1) for k in G if k.startswith("drop_")})
def row(x, lab):
    w = x[x.R2 > 0]
    return {"re-entries": lab, "n": len(x), "avg R": x.R2.mean(), "total R": x.R2.sum(), "avg win": w.R2.mean(),
            "5R+ %": 100 * (x.R2 >= 5).mean(), "in 100%+ winners": int(x.winner2.sum())}
rows = [row(G, "all (tight first entry)"),
        row(G[G.t2_today >= 60], "  today's ≥ 60"), row(G[G.t2_today < 60], "  today's < 60 (rejected)"),
        row(G[G.t2_best3 >= 50], "  best3 ≥ 50"), row(G[G.t2_best3 < 50], "  best3 < 50 (rejected)"),
        row(G[G.t2_best3 >= 60], "  best3 ≥ 60")]
B2 = B[~((B.e20_r < -15) | (B.e20_r > 100))]
rows.append(row(B2.rename(columns={"e20_r": "R2", "in_winner": "winner2"}), "compare: every entry (light rules)"))
print(); print(pd.DataFrame(rows).round(2).to_string(index=False))
print("\nexamples (biggest re-entries):")
print(G.sort_values("R2", ascending=False).head(12)[["ticker", "D1", "D2", "t1_today", "t1_best3", "t2_today", "t2_best3", "R2", "stop2"]].round(1).to_string(index=False))
P.to_pickle(sys.argv[1] + "/shakeouts.pkl")
