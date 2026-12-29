import sys, pandas as pd
pd.set_option("display.width", 250)
P = pd.read_pickle(sys.argv[1] + "/shakeouts.pkl")
P = P.sort_values("D1").drop_duplicates(["ticker", "D2"])          # one row per re-entry
G = P[(P.t1_best3 >= 50) & P.gate2].copy()
G["today_drop"] = G.t1_today - G.t2_today
print(f"unique re-entries after a fast stop-out of a tight first entry: {len(G)}")
print(f"today's score fell ≥ 15 points: {(G.today_drop >= 15).sum()}  ({100*(G.today_drop >= 15).mean():.0f}%)")
def row(x, lab):
    w = x[x.R2 > 0]
    return {"group": lab, "n": len(x), "avg R": x.R2.mean(), "total R": x.R2.sum(), "avg win": w.R2.mean(),
            "5R+ %": 100 * (x.R2 >= 5).mean(), "median stop ADR": x.stop2.median()}
big = G[G.today_drop >= 15]
rows = [row(G, "all re-entries"),
        row(big, "today's score fell ≥15 (your case)"),
        row(big[big.t2_best3 >= 50], "  …but best3 still ≥ 50"),
        row(big[big.t2_best3 < 50], "  …and best3 < 50 too"),
        row(big[(big.t2_best3 >= 50) & (big.t2_today < 60)], "  …best3 ≥ 50 and today's < 60 (rescued by best3)"),
        row(G[G.today_drop < 15], "score held (fell < 15)"),
        row(G[(G.t2_best3 >= 50) & (G.stop2 <= 0.5)], "best3 ≥ 50 and stop ≤ 0.5 ADR"),
        row(G[(G.t2_best3 >= 50) & (G.stop2 > 0.5)], "best3 ≥ 50 and stop > 0.5 ADR")]
print(pd.DataFrame(rows).round(2).to_string(index=False))
for y in (2025, 2026):
    z = G[pd.to_datetime(G.D2).dt.year == y]; zb = z[z.today_drop >= 15]
    print(y, f"all {z.R2.mean():+.2f}R (n {len(z)}) | score fell ≥15 & best3 ≥50: {zb[zb.t2_best3>=50].R2.mean():+.2f}R (n {(zb.t2_best3>=50).sum()})")
print("\nyour STRL-type cases (rescued by best3), biggest:")
r = big[(big.t2_best3 >= 50) & (big.t2_today < 60)].sort_values("R2", ascending=False)
print(r.head(10)[["ticker", "D1", "D2", "t1_today", "t2_today", "t1_best3", "t2_best3", "R2", "stop2"]].round(1).to_string(index=False))
