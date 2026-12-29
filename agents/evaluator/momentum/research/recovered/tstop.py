import sys, numpy as np, pandas as pd
pd.set_option("display.width", 250); pd.set_option("display.max_columns", 30)
exec(open(sys.argv[1] + "/tbest3.py").read().split('print(f"entries')[0])
B = B.copy()
B["stop_pct"] = (B.entry - B.stop) / B.entry * 100
B["fill_vs_trig_adr"] = (B.entry - B.trigger) / (B.adr_pct / 100 * B.close_S)
def tab(col, bins, lab):
    g = B.groupby(pd.cut(B[col], bins), observed=True)
    out = g.agg(n=("e20_r", "size"), stop_pct=("stop_pct", "median"), stop_adr=("lod_dist_adr", "median"),
                adr=("adr_pct", "median"),
                avg_R=("e20_r", "mean"), total_R=("e20_r", "sum"),
                avg_win_R=("e20_r", lambda s: s[s > 0].mean()), avg_loss_R=("e20_r", lambda s: s[s <= 0].mean()),
                ge5=("e20_r", lambda s: 100 * (s >= 5).mean()), ge10=("e20_r", lambda s: 100 * (s >= 10).mean()),
                move_pct=("e20_best_r", lambda s: np.nan))
    out = out.drop(columns="move_pct")
    print(f"\n{lab}"); print(out.round(2).to_string())
tab("best3", [-1, 33, 54, 66, 75, 100], "by best-3-of-5 tightness")
tab("mean5", [-1, 20, 35, 47, 60, 100], "by today's tightness")
tab("lod_dist_adr", [-0.01, 0.25, 0.5, 0.75, 1.0], "by actual stop distance (fill − low of day, in ADR)")
print("\ncorrelation (Spearman) of tightness with stop distance in ADR:",
      round(B.best3.corr(B.lod_dist_adr, method="spearman"), 3), "(best3)", round(B.mean5.corr(B.lod_dist_adr, method="spearman"), 3), "(today)")
print("tight_day_vs_adr part vs stop:", round(B.p_tight_day_vs_adr.corr(B.lod_dist_adr, method="spearman"), 3))
