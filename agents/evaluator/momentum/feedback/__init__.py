"""Feedback log — every comment / label the user writes on a setup, kept forever.

The review files (``runs/momentum/setup_scorecard.csv``, ``runs/momentum/live/*.csv``) are rebuilt
by code and git-ignored. The user's words are not: they are copied into an
append-only log, ``agents/evaluator/momentum/feedback/setup_feedback.csv`` (tracked in git),
before any rebuild, and filled back into the new file from the log.

Column-proof — the log is "long": one row per (setup, field, value) change, so it
doesn't care what the review file's columns are or how they're ordered:

    logged_at, source, ticker, tight_day, breakout_day, field, value

  * a setup = (ticker, tight_day). Live cases have no breakout_day yet; when the
    same tight day later shows up in the historical file, its feedback follows.
  * a field = any column of a review file that the code didn't generate:
    ``ALWAYS`` (the comment columns the code creates empty for you) plus any
    column you add yourself (a ``label`` column, ``notes2``, ...) that holds text.
    Columns the code writes (scores, measures) and Excel's ``Unnamed: n`` are
    never read as feedback.
  * a change = a value that differs from the field's latest logged value. Editing
    a comment adds a row; nothing is ever overwritten or deleted, so the full
    history stays. Clearing a cell is logged as an empty value (the latest wins).

    from agents.evaluator.momentum import feedback
    feedback.harvest('runs/momentum/setup_scorecard.csv', generated=..., source='review')
    feedback.current()            # latest value per (ticker, tight_day, field)
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pandas as pd

FEEDBACK_DIR = Path(__file__).resolve().parent
LOG_PATH = FEEDBACK_DIR / "setup_feedback.csv"

KEY = ["ticker", "tight_day"]
LOG_COLS = ["logged_at", "source", "ticker", "tight_day", "breakout_day", "field", "value"]
ALWAYS = ("user_example", "my_comments")       # comment columns the code creates for you


def _date(s: pd.Series) -> pd.Series:
    """Any date spelling (ISO from code, m/d/yy from Excel) → 'YYYY-MM-DD'."""
    return pd.to_datetime(s, format="mixed").dt.strftime("%Y-%m-%d")


def _text(v) -> str:
    return "" if pd.isna(v) else str(v).strip()


def read_file(path) -> pd.DataFrame:
    """A review file as saved by this code (UTF-8) or by Excel (Mac Roman). All text."""
    for enc in ("utf-8-sig", "mac_roman"):
        try:
            return pd.read_csv(path, encoding=enc, dtype=str, keep_default_na=False)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Can't read {path}")


def load_log() -> pd.DataFrame:
    if not LOG_PATH.exists():
        return pd.DataFrame(columns=LOG_COLS)
    return pd.read_csv(LOG_PATH, dtype=str, keep_default_na=False)


def current(*, keep_cleared: bool = False) -> pd.DataFrame:
    """Latest value per (ticker, tight_day, field) — one row per setup, one column
    per field (+ breakout_day when known). A field whose latest value is a cleared
    cell is left out unless ``keep_cleared`` (then it's "")."""
    log = load_log()
    if log.empty:
        return pd.DataFrame(columns=KEY + ["breakout_day"])
    last = log.groupby(KEY + ["field"], sort=False).tail(1)
    if not keep_cleared:
        last = last[last.value != ""]
    wide = last.pivot(index=KEY, columns="field", values="value")
    bday = log[log.breakout_day != ""].groupby(KEY).breakout_day.last()
    return wide.join(bday).reset_index()


def feedback_fields(df: pd.DataFrame, generated) -> list[str]:
    """The columns of a review file that hold the user's feedback."""
    gen = set(generated)
    out = []
    for c in df.columns:
        if c in KEY or c == "breakout_day" or str(c).startswith("Unnamed"):
            continue
        if c in ALWAYS:
            out.append(c)
        elif c not in gen and _is_text(df[c]):
            out.append(c)
    return out


def _is_text(col: pd.Series) -> bool:
    """Has a non-empty value that isn't a number (an old score column isn't feedback)."""
    vals = col.astype(str).str.strip()
    vals = vals[vals != ""]
    return bool(len(vals)) and pd.to_numeric(vals, errors="coerce").isna().any()


def harvest(path, *, generated, source: str) -> int:
    """Copy new/changed feedback from a review file into the log. Returns rows added."""
    path = Path(path)
    if not path.exists():
        return 0
    df = read_file(path)
    if not set(KEY) <= set(df.columns):
        raise ValueError(f"{path} has no {KEY} columns — can't key its feedback.")
    fields = feedback_fields(df, generated)
    if not fields:
        return 0
    df["tight_day"] = _date(df["tight_day"])
    bday = (_date(df["breakout_day"].where(df["breakout_day"].str.strip() != ""))
            if "breakout_day" in df else None)

    log = load_log()
    latest = (log.groupby(KEY + ["field"]).value.last().to_dict() if len(log) else {})
    now = datetime.now().isoformat(timespec="seconds")
    new = []
    for i, r in df.iterrows():
        for f in fields:
            v = _text(r[f])
            prev = latest.get((r.ticker, r.tight_day, f))
            if v == (prev or ""):
                continue                          # unchanged, or empty and never logged
            new.append({"logged_at": now, "source": source, "ticker": r.ticker,
                        "tight_day": r.tight_day,
                        "breakout_day": "" if bday is None or pd.isna(bday[i]) else bday[i],
                        "field": f, "value": v})
    if new:
        FEEDBACK_DIR.mkdir(parents=True, exist_ok=True)
        out = pd.concat([log, pd.DataFrame(new, columns=LOG_COLS)], ignore_index=True)
        out.to_csv(LOG_PATH, index=False, encoding="utf-8")
    return len(new)


def attach(m: pd.DataFrame, *, after: str = "my_comments") -> tuple[pd.DataFrame, list[str], int]:
    """Fill the user's feedback onto a freshly built frame ``m`` (keyed on
    ticker + tight_day). The log wins wherever it has a value. Returns the frame,
    the feedback fields (``ALWAYS`` first, then extras in log order) and the number
    of logged setups that aren't in ``m`` (kept in the log, just not shown)."""
    cur = current(keep_cleared=True)              # a cell you cleared stays cleared
    m = m.copy()
    key = list(zip(m.ticker, pd.to_datetime(m.tight_day).dt.strftime("%Y-%m-%d")))
    fields = list(ALWAYS) + [c for c in cur.columns
                             if c not in KEY + ["breakout_day"] + list(ALWAYS)]
    cur = cur.set_index(KEY)
    for f in fields:
        logged = cur[f].to_dict() if f in cur else {}
        base = m[f] if f in m else pd.Series([""] * len(m), index=m.index)
        m[f] = [logged.get(k) if isinstance(logged.get(k), str) else _text(b)
                for k, b in zip(key, base)]
    orphans = len(set(cur.index) - set(key))
    return m, fields, orphans
