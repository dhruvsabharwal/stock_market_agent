import numpy as np, pandas as pd, sys
from agents.evaluator.momentum import longhist as lh, modelbook as mb
pd.set_option("display.width", 250)
S = sys.argv[1]
U = pd.read_pickle(S + "/full_vs_old.pkl"); full = U["full 5,556"]; reg = lh.regime()
x = pd.read_excel(mb.OUT / "model_book_top30.xlsx")[["ticker", "year", "start", "peak", "gain_pct", "sessions", "in_our_universe"]]
x["start"], x["peak"] = pd.to_datetime(x.start), pd.to_datetime(x.peak)
taken = {}
for tag in ("opt", "pess"):
    t = lh.portfolio(full, "E20", tag == "pess", reg)["trades"]; taken[tag] = t[t.taken]
rows = []
for r in x.itertuples():
    px = lh._load(r.ticker, "full")[["Open","High","Low","Close","Volume"]].dropna()
    C, H, L, V = px.Close, px.High, px.Low, px.Volume
    adr = (H / L - 1).rolling(20).mean() * 100; dv20 = (C * V).rolling(20).mean(); low52 = L.rolling(252, min_periods=200).min()
    perf = {n: (C / C.shift(n) - 1) * 100 for n in (21, 63, 126)}
    scr = (((perf[21] > 30) & (C >= 1.5*low52)) | ((perf[63] > 70) & (C >= 2*low52)) | ((perf[126] > 100) & (C >= 2*low52)))
    liq = (C >= 5) & (dv20 >= 500_000) & (adr >= 3)
    w = (px.index >= r.start) & (px.index <= r.peak)
    sw = (scr & liq)[w]
    first_scr = sw[sw].index.min() if sw.any() else pd.NaT
    c = full[(full.ticker == r.ticker) & (full.D >= r.start) & (full.D <= r.peak)]
    tk = taken["pess"][(taken["pess"].ticker == r.ticker) & (taken["pess"].D >= r.start) & (taken["pess"].D <= r.peak)]
    i0, i1 = px.index.get_loc(r.start), px.index.get_loc(r.peak)
    pos = lambda d: (px.index.get_loc(d) - i0) / max(1, i1 - i0) * 100 if pd.notna(d) else np.nan
    rows.append({**r._asdict(), "screened": bool(sw.any()), "first_screen_pct_into_move": pos(first_scr),
                 "liquid_at_start": bool(liq.iloc[i0]), "focus_breakouts": len(c),
                 "first_entry_pct_into_move": pos(c.D.min()) if len(c) else np.nan,
                 "taken_pess": len(tk), "R_taken_pess": tk.r.sum() if len(tk) else np.nan,
                 "R_best_candidate_E20_pess": c.E20_pess_r.max() if len(c) else np.nan})
Z = pd.DataFrame(rows).drop(columns="Index"); Z.to_pickle(S + "/mb_catch.pkl")
print(f"model-book winners: {len(Z)}")
print(f"  liquid by our screen rules at the move's start (≥$5, $500k/day, ADR≥3%): {Z.liquid_at_start.sum()}")
print(f"  passed the momentum screener at some point during the move: {Z.screened.sum()}  (median first pass {Z.first_screen_pct_into_move.median():.0f}% of the way into the move)")
print(f"  had ≥1 focus-list breakout entry during the move: {(Z.focus_breakouts>0).sum()}  (median first entry {Z.first_entry_pct_into_move.median():.0f}% into the move)")
print(f"  a trade actually taken (portfolio, ⅓+20 EMA, pessimistic): {(Z.taken_pess>0).sum()}; their R sum {Z.R_taken_pess.sum():.1f}, median {Z.R_taken_pess.median():.2f}")
print(Z.groupby("year").agg(n=("ticker","size"), screened=("screened","sum"), focus_entry=("focus_breakouts", lambda s:(s>0).sum()),
      taken=("taken_pess", lambda s:(s>0).sum())).T.to_string())
