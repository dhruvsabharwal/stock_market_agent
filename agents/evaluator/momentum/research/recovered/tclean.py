import sys, numpy as np, pandas as pd
pd.set_option("display.width", 250)
exec(open(sys.argv[1] + "/tbest3.py").read().split('print(f"entries')[0])
bad = B[(B.e20_r < -15) | (B.e20_r > 100)]
print("dropped as likely data errors:", bad[["ticker", "D", "e20_r"]].round(1).to_string(index=False))
B = B.drop(bad.index)
def tab(col, bins, lab):
    g = B.groupby(pd.cut(B[col], bins), observed=True)
    print(f"\n{lab}"); print(g.agg(n=("e20_r", "size"), stop_adr=("lod_dist_adr", "median"), avg_R=("e20_r", "mean"), total_R=("e20_r", "sum"),
          avg_win=("e20_r", lambda s: s[s > 0].mean()), avg_loss=("e20_r", lambda s: s[s <= 0].mean()),
          ge5=("e20_r", lambda s: 100 * (s >= 5).mean()), R_2025=("e20_r", lambda s: s[B.loc[s.index, "D"].dt.year == 2025].mean()),
          R_2026=("e20_r", lambda s: s[B.loc[s.index, "D"].dt.year == 2026].mean())).round(2).to_string())
tab("best3", [-1, 33, 54, 66, 75, 100], "by best 3 of 5")
tab("lod_dist_adr", [-0.01, 0.25, 0.5, 0.75, 1.0], "by stop distance (ADR)")
