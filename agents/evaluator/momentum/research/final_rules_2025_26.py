"""Final-rules test on the 2025–26 intraday entries (30-minute bars) — ONE run, thresholds fixed before
looking (agreed with the user 2026-12-15).

Entries = every crossed trigger in ``runs/system/intraday_full/icross.pkl`` (trigger = max(30-min ORH,
3–7-day range high), fill at the cross, stop = the entry day's low up to the fill; exits already simulated
per entry). Tightness parts per (ticker, S) are in ``tparts.pkl`` (recomputed with scorecard.split_and_measure;
they reproduce the stored score exactly).

Rules
  setup   our screener, tight day, fresh, move ≥ 30, base ≥ 20, ≥ 1 bounce, ≤ 1 ADR above the 10 EMA,
          no earnings within 5 sessions
  changes vs live: tightness = best 3 of 5 parts ≥ 50 (was the 5-part average ≥ 60); no tight-day-volume
          gate (was < 0.8× base); no RVOL gate (was ≥ 1.2); stop ≤ 0.5 ADR and ≤ 1 ADR both reported;
          re-entries allowed (a later day that passes every rule again)
  "re-entries off" (my definition, for the step-by-step table only): at most one entry per stock per 30
          calendar days
Exits (side by side): adrtr = ½ day 3, breakeven, trail the 10 SMA if ADR ≥ 5.5 % else the 20 SMA (his rule
  by speed, the main one) · k10 = ½ day 3, breakeven, 10 SMA · k10d5 = the same with the partial on day 5 ·
  e20 = ⅓ day 3, no breakeven, 20 EMA.
Portfolio: 0.5 % risk per trade, NO limit on open positions (user: keep buying while cash allows), no margin,
  ≤ 25 % of equity per stock, one position per stock at a time, entries in fill-time order. Run flat and with
  the live regime table scaling the risk (downtrend = 0). Mark-to-market on daily closes.
Six trades with impossible R (reverse-split price errors, e.g. MKDW −341R) are dropped.

    .venv/bin/python -m agents.evaluator.momentum.research.final_rules_2025_26
"""
from __future__ import annotations

import re

import numpy as np
import pandas as pd
from dateutil import parser as dparser

from agents.evaluator.momentum import longhist as lh, modelbook as mb, system as syst

IN = syst.SYSTEM_DIR / "intraday_full"
OUT = syst.SYSTEM_DIR / "final_rules_2025_26"
MARKS = syst.SYSTEM_DIR / "review_2025_26" / "winners_marking.xlsx"
EXITS = {"adrtr": "his rule by speed (10/20 SMA by ADR)", "k10": "½ day 3, BE, 10 SMA",
         "k10d5": "½ day 5, BE, 10 SMA", "e20": "⅓ day 3, no BE, 20 EMA"}
MAIN = "adrtr"
RISK_PCT, CAP_PCT, START = 0.5, 25.0, 100_000.0
REENTRY_OFF_DAYS = 30
TIGHT_NEW, TIGHT_OLD = 50, 60


# ---------------------------------------------------------------- entries
def entries() -> pd.DataFrame:
    C = pd.read_pickle(IN / "icross.pkl").sort_values("fill_ts").drop_duplicates(["ticker", "D"])
    T = pd.read_pickle(IN / "tparts.pkl")[["ticker", "S", "mean5", "best3"]]
    C = C.merge(T, on=["ticker", "S"], how="left")
    r = C[[f"{e}_r" for e in EXITS]]
    bad = ((r < -15) | (r > 100)).any(axis=1)
    print("dropped (price-data errors):", ", ".join(f"{a} {b:%Y-%m-%d}" for a, b in C.loc[bad, ["ticker", "D"]].values))
    C = C[~bad].copy()
    M = pd.read_parquet(mb.OUT / "moves.parquet")
    W = M[(M.start >= "2025-06-02") & (M.peak <= "2026-11-30") & (M.start_close >= 5) & (M.start_dvol_m >= 5)
          & (M.gain_pct >= 100)].reset_index(drop=True)
    C["move_id"] = -1
    for k, w in W.iterrows():
        C.loc[(C.ticker == w.ticker) & (C.D >= w.start) & (C.D < w.peak), "move_id"] = k
    return C.reset_index(drop=True), W


def variants(C: pd.DataFrame) -> dict[str, tuple[pd.Series, bool]]:
    base = ((C.ours == True) & C.tight_day & C.fresh & (C.move >= 30) & (C.base >= 20) & (C.bounces >= 1)
            & (C.ext <= 1) & (C.er_ahead5 != True)).fillna(False)
    old_t, new_t = C.tightness >= TIGHT_OLD, C.best3 >= TIGHT_NEW
    tdv, rv = C.tdvol < 0.8, C.rvol >= 1.2
    s1, s05 = C.lod_dist_adr <= 1, C.lod_dist_adr <= 0.5
    live = base & old_t & tdv & rv & s1
    return {
        "1 live rules today": (live, False),
        "2 live − RVOL gate": (base & old_t & tdv & s1, False),
        "3 live − tight-day volume gate": (base & old_t & rv & s1, False),
        "4 live, tightness → best 3 ≥ 50": (base & new_t & tdv & rv & s1, False),
        "5 live, stop ≤ 0.5 ADR": (base & old_t & tdv & rv & s05, False),
        "6 live + re-entries": (live, True),
        "7 FINAL, stop ≤ 1 ADR": (base & new_t & s1, True),
        "8 FINAL, stop ≤ 0.5 ADR": (base & new_t & s05, True),
    }


def one_per_window(d: pd.DataFrame, days: int) -> pd.DataFrame:
    """Re-entries off: keep at most one entry per stock per ``days`` calendar days (first come)."""
    keep, last = [], {}
    for i, r in d.sort_values("fill_ts").iterrows():
        if r.ticker in last and (r.D - last[r.ticker]).days < days:
            continue
        keep.append(i); last[r.ticker] = r.D
    return d.loc[keep]


def entry_stats(d: pd.DataFrame, ex: str) -> dict:
    r = d[f"{ex}_r"]
    return {"signals": len(d), "total R": r.sum(), "avg R": r.mean(), "avg win R": r[r > 0].mean(),
            "avg loss R": r[r <= 0].mean(), "5R+ %": 100 * (r >= 5).mean(), "10R+ %": 100 * (r >= 10).mean(),
            "avg R 2025": r[d.D.dt.year == 2025].mean(), "avg R 2026": r[d.D.dt.year == 2026].mean()}


# ---------------------------------------------------------------- portfolio (rebuilt from the 12/02 iport.py)
_CLOSE: dict[str, pd.Series] = {}


def _closes(tickers) -> dict[str, pd.Series]:
    for t in list(tickers) + ["AAPL"]:
        if t not in _CLOSE:
            try:
                _CLOSE[t] = lh._load(t, "full").Close
            except Exception:  # noqa: BLE001
                _CLOSE[t] = pd.Series(dtype=float)
    return _CLOSE


def portfolio(tr: pd.DataFrame, ex: str, *, regime: bool, reentry: bool) -> tuple[dict, pd.DataFrame]:
    tr = tr.sort_values("fill_ts").reset_index(drop=True)
    cl = _closes(tr.ticker.unique())
    last_exit = max(pd.Timestamp(d) for x in tr[f"{ex}_exits"] for d, _, _ in x)
    days = cl["AAPL"].index[(cl["AAPL"].index >= tr.D.min()) & (cl["AAPL"].index <= last_exit)]
    by_day = {d: g for d, g in tr.groupby("D")}
    cash, eq_prev = START, START
    pos, due, curve, taken, expo, last_entry = {}, {}, {}, [], [], {}
    for t in days:
        for pid, frac, px in due.pop(t, []):
            p = pos.get(pid)
            if p:
                cash += p["sh0"] * frac * px; p["left"] -= frac
                if p["left"] <= 0.005:
                    pos.pop(pid)
        for r in (by_day[t].itertuples() if t in by_day else []):
            rp = RISK_PCT * (syst.REGIME_RISK.get(r.regime, (0.0, 0))[0] / 0.25 if regime else 1.0)
            why = ""
            if rp <= 0:
                why = "regime"
            elif any(p["ticker"] == r.ticker for p in pos.values()):
                why = "held"
            elif not reentry and r.ticker in last_entry and (t - last_entry[r.ticker]).days < REENTRY_OFF_DAYS:
                why = "re-entry off"
            sh = 0.0
            if not why:
                sh = min(eq_prev * rp / 100 / r.R_usd, eq_prev * CAP_PCT / 100 / r.entry, cash / r.entry)
                if sh * r.entry < 100:
                    why = "no cash"
            taken.append({"D": t, "ticker": r.ticker, "taken": not why, "why": why, "r": getattr(r, f"{ex}_r"),
                          "move_id": r.move_id, "risk_%": sh * r.R_usd / eq_prev * 100 if not why else 0.0})
            if why:
                continue
            last_entry[r.ticker] = t
            pid = f"{t.date()}-{r.ticker}"
            cash -= sh * r.entry
            s = cl[r.ticker]
            ref = s.asof(r.S) if len(s) else np.nan
            scale = r.close_S / ref if pd.notna(ref) and ref > 0 else 1.0     # intraday vs daily price scale
            pos[pid] = {"ticker": r.ticker, "sh0": sh, "left": 1.0, "entry": r.entry, "scale": scale}
            for d, frac, px in getattr(r, f"{ex}_exits"):
                d = pd.Timestamp(d)
                if d == t:
                    p = pos[pid]; cash += sh * frac * px; p["left"] -= frac
                    if p["left"] <= 0.005:
                        pos.pop(pid)
                else:
                    due.setdefault(d, []).append((pid, frac, px))
        mv = 0.0
        for p in pos.values():
            c = cl[p["ticker"]].asof(t) if len(cl[p["ticker"]]) else np.nan
            mv += p["sh0"] * p["left"] * (c * p["scale"] if pd.notna(c) else p["entry"])
        eq = cash + mv
        curve[t] = eq; expo.append(mv / eq if eq > 0 else 0); eq_prev = eq
    e = pd.Series(curve)
    yrs = (e.index[-1] - e.index[0]).days / 365.25
    tk = pd.DataFrame(taken)
    k = tk[tk.taken]
    return ({"total %": (e.iloc[-1] / START - 1) * 100, "CAGR %": ((e.iloc[-1] / START) ** (1 / yrs) - 1) * 100,
             "max DD %": ((e / e.cummax()) - 1).min() * 100, "avg invested %": 100 * np.mean(expo),
             "max open": None, "trades": len(k), "total R": k.r.sum(), "avg R": k.r.mean(),
             "skipped: no cash": int((tk.why == "no cash").sum()), "winners caught": k[k.move_id >= 0].move_id.nunique()},
            tk)


# ---------------------------------------------------------------- the user's marks
def _dates(text, lo: pd.Timestamp, hi: pd.Timestamp) -> list[pd.Timestamp]:
    """Dates in a cell. Excel puts the current year (2026) on dates typed without one, so a date far
    outside the move's window gets the year that puts it nearest the window."""
    if pd.isna(text):
        return []
    if hasattr(text, "year"):
        parts = [text]
    else:   # date-looking pieces only: 2025-09-11 · 8/22/2026 · 8/22 · 30 jun 2025 · 4 aug · Sep 9
        mon = r"[A-Za-z]{3,9}"
        parts = re.findall(rf"\d{{4}}-\d{{1,2}}-\d{{1,2}}|\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?|\d{{1,2}}\s+{mon}(?:\s+\d{{4}})?"
                           rf"|{mon}\s+\d{{1,2}}(?:,?\s+\d{{4}})?", str(text))
    out = []
    for p in parts:
        try:
            d = pd.Timestamp(p) if not isinstance(p, str) else pd.Timestamp(
                dparser.parse(p, default=pd.Timestamp("2026-01-01")))
        except (ValueError, OverflowError):
            continue
        win_lo, win_hi = lo - pd.Timedelta(days=120), hi + pd.Timedelta(days=30)
        if not (win_lo <= d <= win_hi):
            cands = [d.replace(year=y) for y in range(lo.year - 1, hi.year + 1)]
            near = min(cands, key=lambda c: 0 if win_lo <= c <= win_hi else min(abs((c - win_lo).days), abs((c - win_hi).days)))
            d = near if win_lo <= near <= win_hi else None
        if d is not None:
            out.append(d.normalize())
    return out


def marks() -> pd.DataFrame:
    X = pd.read_excel(MARKS)
    rows = []
    for r in X.itertuples(index=False):
        cells = [getattr(r, c) for c in ("my_entry_1_date", "my_entry_1_setup", "my_entry_2_date", "my_entry_2_setup")]
        ds = sorted({d for c in cells for d in _dates(c, pd.Timestamp(r.start), pd.Timestamp(r.peak))})
        rows += [{"ticker": r.ticker, "D": d} for d in ds]
    return pd.DataFrame(rows, columns=["ticker", "D"])


# ---------------------------------------------------------------- main
def main() -> None:
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40)
    OUT.mkdir(parents=True, exist_ok=True)
    C, W = entries()
    V = variants(C)
    print(f"crossed entries {len(C)}; 100%+ winner moves {len(W)}")

    E, P, taken = [], [], {}
    for name, (m, reentry) in V.items():
        d = C[m]
        if not reentry:
            d = one_per_window(d, REENTRY_OFF_DAYS)
        E.append({"rules": name, **entry_stats(d, MAIN), "winners with a signal": d[d.move_id >= 0].move_id.nunique()})
        for reg in (False, True):
            s, tk = portfolio(C[m], MAIN, regime=reg, reentry=reentry)
            P.append({"rules": name, "risk": "regime-scaled" if reg else "flat 0.5%", **s})
            taken[(name, reg)] = tk
    E, P = pd.DataFrame(E), pd.DataFrame(P).drop(columns="max open")
    print(f"\n=== per signal, exit {MAIN} ({EXITS[MAIN]}); re-entries off = one per stock per {REENTRY_OFF_DAYS} days")
    print(E.round(2).to_string(index=False))
    print("\n=== portfolio, exit", MAIN)
    print(P.round(1).to_string(index=False))

    X = []
    for name in ("7 FINAL, stop ≤ 1 ADR", "8 FINAL, stop ≤ 0.5 ADR"):
        m, reentry = V[name]
        for ex, lab in EXITS.items():
            s, _ = portfolio(C[m], ex, regime=False, reentry=reentry)
            X.append({"rules": name, "exit": lab, **entry_stats(C[m], ex), "CAGR %": s["CAGR %"], "max DD %": s["max DD %"],
                      "portfolio trades": s["trades"]})
    X = pd.DataFrame(X)
    print("\n=== final rules × exits (portfolio flat 0.5%)")
    print(X.round(2).to_string(index=False))

    K = marks()
    if len(K):
        K = K.merge(C[["ticker", "D", f"{MAIN}_r", "e20_r", "tightness", "best3", "lod_dist_adr", "tight_day", "rvol", "tdvol"]],
                    on=["ticker", "D"], how="left")
        K["crossed"] = K[f"{MAIN}_r"].notna()
        for name, (m, _) in V.items():
            sig = set(map(tuple, C.loc[m, ["ticker", "D"]].values))
            tk = taken[(name, False)]
            took = set(map(tuple, tk[tk.taken][["ticker", "D"]].values))
            K[name[:1]] = [("T" if (t, d) in took else "s" if (t, d) in sig else "·") for t, d in K[["ticker", "D"]].values]
        print(f"\n=== your marked entries ({len(K)}; T = taken by the flat portfolio, s = signal but no room, · = rejected)")
        print(K.round(2).to_string(index=False))
        K.to_csv(OUT / "marks_check.csv", index=False)
    E.to_csv(OUT / "per_signal.csv", index=False); P.to_csv(OUT / "portfolio.csv", index=False)
    X.to_csv(OUT / "final_by_exit.csv", index=False)
    print("\nsaved →", OUT)


if __name__ == "__main__":
    main()
