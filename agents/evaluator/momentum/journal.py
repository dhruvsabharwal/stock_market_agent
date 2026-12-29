"""Daily system, phase 3 — exits and results.

Your decisions (``runs/system/journal/decisions.csv``) are the record. On top of them this module
SIMULATES what each exit style would have done from your actual entry — analysis only, it never
books anything:

  jeff       Jeff Sun (artifacts/Jeff_Sun_Process_Report.html §7–8): three stops, ⅓ each, at
             entry − ⅓R, entry − ⅔R and the low-of-day stop · days 0–2: if the high reaches +2R,
             sell ⅓ there · +4R before day 4: all stops to breakeven · day 3 (T+3) close: sell ⅓,
             all stops to breakeven · day 4+: exit the rest on a close below the 10-day SMA ·
             any day: a close ≥ 8× ATR% above the 50-day sells ⅓ (once).
  kulla10    Kullamägi (his setups post): stop = the low of day · day 3 close: sell ½, stop to
             breakeven · then exit the rest on a close below the 10-day SMA.
  kulla20    the same, trailing the 20-day SMA (he picks 10 or 20 by how fast the stock moves).

Within a bar, stops are checked before targets (the cautious order). The entry day uses intraday
bars after your fill time (TradingView 1-min, else 5-min); later days use daily bars. R = profit
÷ the initial risk (entry − stop); open trades are marked at the last close.

``positions_guide`` turns the simulation into today's checklist for open positions (stops now,
what is due). ``report`` = results for your trades (actual exits + each simulated style) and for
every signal the system SHOWED (``signals.csv``), simulated from the moment it was shown: ENTER NOW
→ at the shown price; BUY-STOP → only if price later traded through the trigger. That second
table is the forward test of the system itself, whether or not you took the trades.
"""
from __future__ import annotations

from datetime import time as dtime

import numpy as np
import pandas as pd

from . import breakouts as bo
from . import live
from . import system as sy

STYLES = ("jeff", "kulla10", "kulla20")
JEFF_SHAVE_R, JEFF_BE_R, JEFF_T3, JEFF_SCALE_EXT = 2.0, 4.0, 3, 8.0
KULLA_DAY, KULLA_SELL = 3, 0.5


# ---------------------------------------------------------------- data
def load_bars(tickers: list[str], sessions: list[pd.Timestamp]) -> tuple[dict, dict, dict]:
    """(daily, 1-min, 5-min) bars for ``tickers``; intraday from TradingView."""
    tickers = sorted(set(tickers))
    if not tickers:
        return {}, {}, {}
    daily = live.fetch_recent(tickers, end=pd.Timestamp.now().normalize())
    info = bo.screener_info(tickers)
    syms = {t: bo._tv_symbol(t, info) for t in tickers}
    today = pd.Timestamp.now(tz=bo.NY).normalize().tz_localize(None)
    one_min = any((today - s).days <= 14 for s in sessions)
    five, one = bo.fetch_intraday(syms, one_min)
    return daily, one, five


def _intraday_after(t: str, day: pd.Timestamp, after: pd.Timestamp, one: dict, five: dict) -> pd.DataFrame:
    for src in (one, five):
        if t in src:
            x = bo._session(src[t], day)
            if len(x):
                return x[x.index > after]
    return pd.DataFrame()


# ---------------------------------------------------------------- simulation
def simulate(t: str, entry: float, stop: float, day: pd.Timestamp, fill: pd.Timestamp, style: str,
             daily: dict, one: dict, five: dict) -> dict:
    """One exit style from one entry. Returns realized / open R, exits and the live state."""
    R = entry - stop
    if not R > 0 or t not in daily:
        return {"error": "no risk or no data"}
    px = daily[t].loc[:live.last_finished_day()]          # finished daily bars only
    c = px.Close
    sma10, sma20, sma50 = c.rolling(10).mean(), c.rolling(20).mean(), c.rolling(50).mean()
    pc = c.shift(1)
    tr = np.maximum(px.High - px.Low, np.maximum((px.High - pc).abs(), (px.Low - pc).abs()))
    atr_pct = tr.rolling(14).mean() / c * 100

    if style == "jeff":
        tranches = [[entry - R / 3, 1 / 3], [entry - 2 * R / 3, 1 / 3], [stop, 1 / 3]]
    else:
        tranches = [[stop, 1.0]]
    st = {"open": 1.0, "pnl": 0.0, "exits": [], "shaved": False, "be": False, "t3": False,
          "scaled": False, "partial": False}

    def sell(frac, price, when, why):
        frac = min(frac, st["open"])
        if frac <= 1e-9:
            return
        for tr_ in tranches:                       # reduce every tranche proportionally
            tr_[1] *= (st["open"] - frac) / st["open"] if st["open"] > 0 else 0
        st["pnl"] += frac * (price - entry)
        st["open"] -= frac
        st["exits"].append({"date": str(when), "why": why, "price": round(float(price), 4),
                            "frac": round(frac, 9)})

    def stops_hit(o, lo, when):
        for tr_ in sorted(tranches, key=lambda z: -z[0]):
            lvl, frac = tr_
            if frac > 1e-9 and lo <= lvl:
                price = min(o, lvl)                # a gap below the stop fills at the open
                st["pnl"] += frac * (price - entry)
                st["open"] -= frac
                st["exits"].append({"date": str(when), "why": "stop", "price": round(float(price), 4),
                                    "frac": round(frac, 9)})
                tr_[1] = 0.0

    def to_breakeven():
        for tr_ in tranches:
            tr_[0] = max(tr_[0], entry)
        st["be"] = True

    # day 0: intraday bars after the fill
    x = _intraday_after(t, day, fill, one, five)
    for ts, b in x.iterrows():
        stops_hit(b.Open, b.Low, ts.strftime("%Y-%m-%d %H:%M"))
        if st["open"] <= 1e-9:
            break
        if style == "jeff" and not st["shaved"] and b.High >= entry + JEFF_SHAVE_R * R:
            sell(st["open"] / 3, entry + JEFF_SHAVE_R * R, ts.strftime("%Y-%m-%d %H:%M"), "+2R shave")
            st["shaved"] = True
        if style == "jeff" and not st["be"] and b.High >= entry + JEFF_BE_R * R:
            to_breakeven()
    # days 1+: daily bars
    later = px[px.index > day]
    k = 0
    for d, b in later.iterrows():
        if st["open"] <= 1e-9:
            break
        k += 1
        stops_hit(b.Open, b.Low, d.date())
        if st["open"] <= 1e-9:
            break
        if style == "jeff":
            if k <= 2 and not st["shaved"] and b.High >= entry + JEFF_SHAVE_R * R:
                sell(st["open"] / 3, entry + JEFF_SHAVE_R * R, d.date(), "+2R shave")
                st["shaved"] = True
            if k < 4 and not st["be"] and b.High >= entry + JEFF_BE_R * R:
                to_breakeven()
            ext = (b.Close / sma50.loc[d] - 1) * 100 / atr_pct.loc[d] if pd.notna(sma50.loc[d]) else 0
            if not st["scaled"] and ext >= JEFF_SCALE_EXT:
                sell(st["open"] / 3, b.Close, d.date(), f"{JEFF_SCALE_EXT:g}× ATR% above 50-day")
                st["scaled"] = True
            if k == JEFF_T3:
                sell(st["open"] / 3, b.Close, d.date(), "T+3 shave")
                to_breakeven()
                st["t3"] = True
            elif k > JEFF_T3 and b.Close < sma10.loc[d]:
                sell(st["open"], b.Close, d.date(), "close below 10-day")
        else:
            ma = sma10 if style == "kulla10" else sma20
            if k == KULLA_DAY:
                sell(st["open"] * KULLA_SELL, b.Close, d.date(), f"day-{KULLA_DAY} partial")
                to_breakeven()
                st["partial"] = True
            elif k > KULLA_DAY and b.Close < ma.loc[d]:
                sell(st["open"], b.Close, d.date(), f"close below {'10' if style == 'kulla10' else '20'}-day")
    last = float(later.Close.iloc[-1]) if len(later) else float(x.Close.iloc[-1]) if len(x) else entry
    open_r = st["open"] * (last - entry) / R
    nxt = None
    if st["open"] > 1e-9:
        if style == "jeff":
            nxt = (f"T+3 shave at the close on day {JEFF_T3} (now day {k})" if k < JEFF_T3
                   else f"exit on a close below the 10-day ({sma10.iloc[-1]:.2f})")
        else:
            ma = sma10 if style == "kulla10" else sma20
            nxt = (f"sell ½ at the close on day {KULLA_DAY} (now day {k})" if k < KULLA_DAY
                   else f"exit on a close below the {'10' if style == 'kulla10' else '20'}-day ({ma.iloc[-1]:.2f})")
    return {"realized_r": st["pnl"] / R, "open_frac": st["open"], "open_r": open_r,
            "total_r": st["pnl"] / R + open_r, "days": k, "status": "open" if st["open"] > 1e-9 else "closed",
            "stops_now": [round(z[0], 2) for z in tranches if z[1] > 1e-9], "next": nxt,
            "exits": st["exits"], "last_close": last}


def _fill_ts(session: str, hhmm) -> pd.Timestamp:
    hhmm = hhmm if isinstance(hhmm, str) and ":" in hhmm else "16:00"
    return pd.Timestamp(f"{session} {hhmm}").tz_localize(bo.NY)


# ---------------------------------------------------------------- your trades
def trades_table(daily=None, one=None, five=None) -> pd.DataFrame:
    """Each taken trade: actual result (from your exits) and the three simulated styles."""
    d = sy._read(sy.DECISIONS)
    if not len(d) or "take" not in set(d.action):
        return pd.DataFrame()
    takes = d[d.action == "take"]
    if daily is None:
        daily, one, five = load_bars(takes.ticker.tolist(), [pd.Timestamp(s) for s in takes.session])
    exits = d[d.action == "exit"] if "exit" in set(d.action) else pd.DataFrame(columns=["trade_id"])
    rows = []
    for r in takes.itertuples():
        R = r.price - r.stop
        ex = exits[exits.trade_id == r.trade_id]
        sold = ex.shares.sum() if len(ex) else 0
        last = float(daily[r.ticker].Close.iloc[-1]) if r.ticker in daily else np.nan
        pnl = ((ex.price - r.price) * ex.shares).sum() + (r.shares - sold) * (last - r.price)
        row = {"trade_id": r.trade_id, "ticker": r.ticker, "session": r.session, "entry": r.price,
               "stop": r.stop, "shares": r.shares, "regime": r.signal_regime, "flags": r.signal_flags,
               "rvol": r.signal_rvol, "entry_score": r.signal_entry_score, "final_score": r.signal_final_score,
               "actual_r": pnl / (R * r.shares) if R > 0 and r.shares else np.nan,
               "actual_status": "open" if r.shares - sold > 0 else "closed", "last_close": last}
        for s in STYLES:
            sim = simulate(r.ticker, r.price, r.stop, pd.Timestamp(r.session), _fill_ts(r.session, r.fill_time),
                           s, daily, one, five)
            row.update({f"{s}_r": sim.get("total_r"), f"{s}_status": sim.get("status"),
                        f"{s}_next": sim.get("next"), f"{s}_stops": sim.get("stops_now"), f"{s}_exits": sim.get("exits")})
        rows.append(row)
    return pd.DataFrame(rows)


def positions_guide() -> list[dict]:
    """Open positions with each style's stops now and what is due — for checks and the plan."""
    t = trades_table()
    if not len(t):
        return []
    pos = sy.open_positions()
    t = t[t.trade_id.isin(pos.trade_id)]
    out = []
    for r in t.itertuples():
        out.append({"ticker": r.ticker, "entry": r.entry, "stop": r.stop, "last_close": r.last_close,
                    "actual_r_open": round(r.actual_r, 2) if pd.notna(r.actual_r) else None,
                    **{s: {"status": getattr(r, f"{s}_status"), "r": round(getattr(r, f"{s}_r") or 0, 2),
                           "stops_now": getattr(r, f"{s}_stops"), "next": getattr(r, f"{s}_next")}
                       for s in STYLES}})
    return out


# ---------------------------------------------------------------- signals the system showed
def signals_table(daily=None, one=None, five=None) -> pd.DataFrame:
    """Every stock-day the system showed as ENTER NOW / BUY-STOP (or blocked / low RVOL), simulated
    from the moment it was shown — the forward test of the system, taken or not."""
    s = sy._read(sy.SIGNALS)
    if not len(s):
        return pd.DataFrame()
    s = s[s.status.isin(sy.ACTIONABLE)].copy()
    s["shown_at"] = pd.to_datetime(s.as_of.str.rsplit(" ", n=1).str[0]).dt.tz_localize(bo.NY)
    s = s.sort_values("shown_at")
    if daily is None:
        daily, one, five = load_bars(s.ticker.tolist(), [pd.Timestamp(x) for x in s.session])
    rows = []
    for (session, t), g in s.groupby(["session", "ticker"]):
        day = pd.Timestamp(session)
        first = g.iloc[0]
        kind = first.status
        if kind == "Watch – buy-stop valid":           # fills only if price trades through later
            x = _intraday_after(t, day, first.shown_at, one, five)
            hit = x[x.High > first.trigger] if len(x) else x
            if not len(hit):
                rows.append({"session": session, "ticker": t, "shown": first.action, "status": kind,
                             "filled": False})
                continue
            ts = hit.index[0]
            whole = _intraday_after(t, day, pd.Timestamp(f"{session} 09:29").tz_localize(bo.NY), one, five)
            lod = float(whole[whole.index <= ts].Low.min())
            entry, stop, fill = max(first.trigger, float(hit.Open.iloc[0])), lod, ts
        else:
            entry, stop, fill = first.price, first.lod, first.shown_at
        row = {"session": session, "ticker": t, "shown": first.action, "status": kind, "filled": True,
               "shown_at": first.shown_at.strftime("%H:%M"), "fill_at": fill.strftime("%H:%M"),
               "entry": entry, "stop": stop, "regime": first.regime, "rvol": first.rvol,
               "entry_score": first.entry_score, "final_score": first.final_score, "flags": first.flags}
        for st_ in STYLES:
            sim = simulate(t, entry, stop, day, fill, st_, daily, one, five)
            row.update({f"{st_}_r": sim.get("total_r"), f"{st_}_status": sim.get("status")})
        rows.append(row)
    return pd.DataFrame(rows)


def _stats(df: pd.DataFrame, col: str) -> dict:
    r = df[col].dropna()
    if not len(r):
        return {"n": 0}
    w, l = r[r > 0], r[r <= 0]
    return {"n": len(r), "win_rate_pct": round(len(w) / len(r) * 100, 1),
            "avg_win_r": round(w.mean(), 2) if len(w) else None, "avg_loss_r": round(l.mean(), 2) if len(l) else None,
            "expectancy_r": round(r.mean(), 2), "total_r": round(r.sum(), 2)}


def report() -> dict:
    """Results: your trades (actual + simulated styles) and every signal shown (simulated)."""
    d = sy._read(sy.DECISIONS)
    s = sy._read(sy.SIGNALS)
    tick = (d.ticker.tolist() if len(d) else []) + (s.ticker.tolist() if len(s) else [])
    sess = [pd.Timestamp(x) for x in ((d.session.tolist() if len(d) else []) + (s.session.tolist() if len(s) else []))]
    daily, one, five = load_bars(tick, sess) if tick else ({}, {}, {})
    tt = trades_table(daily, one, five) if len(d) else pd.DataFrame()
    st = signals_table(daily, one, five) if len(s) else pd.DataFrame()
    out = {"your_trades": {}, "signals_shown": {}, "by_regime": {}, "by_shown_action": {}}
    if len(tt):
        out["your_trades"] = {"actual": _stats(tt, "actual_r"), **{s_: _stats(tt, f"{s_}_r") for s_ in STYLES}}
    if len(st):
        f = st[st.filled]
        out["signals_shown"] = {"stock_days": len(st), "filled": int(st.filled.sum()),
                                **{s_: _stats(f, f"{s_}_r") for s_ in STYLES}}
        out["by_regime"] = {k: _stats(g, "kulla10_r") | {"jeff": _stats(g, "jeff_r")["expectancy_r"] if len(g) else None}
                            for k, g in f.groupby("regime")}
        f = f.assign(shown_kind=f.shown.str.extract(r"^(ENTER NOW|BUY-STOP|wait|don't take[^)]*\)|already)")[0])
        out["by_shown_action"] = {k: _stats(g, "kulla10_r") for k, g in f.groupby("shown_kind")}
    folder = sy.JOURNAL_DIR
    folder.mkdir(parents=True, exist_ok=True)
    if len(tt):
        tt.drop(columns=[c for c in tt if c.endswith("_exits")]).round(3).to_csv(folder / "trades_report.csv", index=False)
    if len(st):
        st.round(3).to_csv(folder / "signals_report.csv", index=False)
    out["files"] = {"trades": str(folder / "trades_report.csv"), "signals": str(folder / "signals_report.csv")}
    out["tables"] = (tt, st)
    return out
