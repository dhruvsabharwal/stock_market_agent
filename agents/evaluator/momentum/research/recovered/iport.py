"""Mark-to-market portfolio for the intraday trades (isim/ianalyze). Entries in fill-time order each day."""
import numpy as np
import pandas as pd

from agents.evaluator.momentum import longhist as lh, system as syst

_CLOSE = {}


def closes(tickers):
    for t in tickers:
        if t not in _CLOSE:
            _CLOSE[t] = lh._load(t, "full").Close
    return _CLOSE


def run(tr: pd.DataFrame, ex: str = "k10", *, risk_pct=0.25, regime=True, max_open=12, cap=20.0, flat=None,
        max_new=None, start=100_000.0, adds=False):
    tr = tr.sort_values("fill_ts").drop_duplicates(["ticker", "D"]).reset_index(drop=True)
    cl = closes(tr.ticker.unique())
    days = pd.DatetimeIndex(sorted(set(cl["AAPL"].index if "AAPL" in cl else []) | set(tr.D)))
    if not len(days) or "AAPL" not in cl:
        days = pd.DatetimeIndex(sorted(lh._load("AAPL", "full").index))
    days = days[(days >= tr.D.min()) & (days <= max(pd.Timestamp(d) for x in tr[f"{ex}_exits"] for d, _, _ in x))]
    by_day = {d: g for d, g in tr.groupby("D")}
    cash, eq_prev = start, start
    pos, due, curve, taken, expo = {}, {}, {}, [], []
    base_risk = {k: v for k, v in syst.REGIME_RISK.items()}
    for t in days:
        for pid, frac, px in due.pop(t, []):
            p = pos.get(pid)
            if p:
                sh = p["sh0"] * frac; cash += sh * px; p["left"] -= frac
                if p["left"] <= 0.005: pos.pop(pid)
        g = by_day.get(t)
        if g is not None:
            n_new = 0
            for r in g.itertuples():
                if regime:
                    rk, mn = base_risk.get(r.regime, (0.0, 0))
                    rp = rk / 0.25 * risk_pct          # scale the regime table to this risk level
                else:
                    rp, mn = risk_pct, 99
                if max_new is not None:
                    mn = min(mn, max_new) if regime else max_new
                why = ""
                if rp <= 0: why = "regime"
                elif n_new >= mn: why = "max new"
                elif len(pos) >= max_open: why = "max open"
                elif not adds and any(p["ticker"] == r.ticker for p in pos.values()): why = "held"
                sh = 0.0
                if not why:
                    if flat:
                        sh = min(eq_prev * flat / 100 / r.entry, cash / r.entry)
                    else:
                        sh = min(eq_prev * rp / 100 / r.R_usd, eq_prev * cap / 100 / r.entry, cash / r.entry)
                    if sh * r.entry < 100: why = "cash"
                taken.append({"D": t, "ticker": r.ticker, "taken": not why, "why": why, "r": getattr(r, f"{ex}_r"),
                              "risk_pct_of_eq": sh * r.R_usd / eq_prev * 100 if not why else 0.0})
                if why: continue
                n_new += 1
                pid = f"{t.date()}-{r.ticker}"
                cash -= sh * r.entry
                pos[pid] = {"ticker": r.ticker, "sh0": sh, "left": 1.0, "entry": r.entry}
                for d, frac, px in getattr(r, f"{ex}_exits"):
                    d = pd.Timestamp(d)
                    if d == t:
                        p = pos[pid]; cash += sh * frac * px; p["left"] -= frac
                        if p["left"] <= 0.005: pos.pop(pid)
                    else:
                        due.setdefault(d, []).append((pid, frac, px))
        mv = 0.0
        for p in pos.values():
            s = cl[p["ticker"]]
            c = s.asof(t) if len(s) else p["entry"]
            mv += p["sh0"] * p["left"] * (c if pd.notna(c) else p["entry"])
        eq = cash + mv
        curve[t] = eq; expo.append(mv / eq if eq > 0 else 0); eq_prev = eq
    e = pd.Series(curve)
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    tk = pd.DataFrame(taken)
    run.last_taken = tk
    return {"total_%": (e.iloc[-1] / start - 1) * 100, "CAGR_%": ((e.iloc[-1] / start) ** (1 / yrs) - 1) * 100,
            "maxDD_%": ((e / e.cummax()) - 1).min() * 100, "avg_invested_%": 100 * np.mean(expo),
            "taken": int(tk.taken.sum()) if len(tk) else 0, "skipped": int((~tk.taken).sum()) if len(tk) else 0,
            "avg_risk_%": tk[tk.taken].risk_pct_of_eq.mean() if len(tk) else np.nan, "curve": e}
