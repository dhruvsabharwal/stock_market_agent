import numpy as np, pandas as pd, sys
from agents.evaluator.momentum import longhist as lh, modelbook as mb
pd.set_option("display.width", 260); pd.set_option("display.max_columns", 40)
S = sys.argv[1]
A = pd.read_pickle(S + "/allrules.pkl"); reg = lh.regime()
mbx = pd.read_excel(mb.OUT / "model_book_top30.xlsx")[["ticker", "start", "peak"]]
mbx["start"], mbx["peak"] = pd.to_datetime(mbx.start), pd.to_datetime(mbx.peak)

def rules(tight="fixed", tmin=60, fresh=True, bounce=True, base=True, quiet=True, ext=True, move=True):
    m = pd.Series(True, index=A.index)
    if tight == "fixed": m &= A.tight_day
    elif tight == "adr": m &= A.tight_adr
    if fresh: m &= A.fresh
    if move: m &= A.move >= 30
    if base: m &= A.base >= 20
    m &= A.tightness >= tmin
    if bounce: m &= A.bounces >= 1
    if ext: m &= A.ext <= 1.0
    if quiet: m &= A.tdvol < 0.8
    return m

V = {
 "CURRENT (all rules, next-day entry)": (rules(), "n1"),
 "no tight-day rule": (rules(tight=None), "n1"),
 "tight day scaled to ADR": (rules(tight="adr"), "n1"),
 "tightness ≥ 50": (rules(tmin=50), "n1"),
 "tightness ≥ 40": (rules(tmin=40), "n1"),
 "no tightness rule": (rules(tmin=-1), "n1"),
 "no tight day + tightness ≥ 40": (rules(tight=None, tmin=40), "n1"),
 "no tight day + no tightness": (rules(tight=None, tmin=-1), "n1"),
 "no quiet-volume rule": (rules(quiet=False), "n1"),
 "no fresh rule": (rules(fresh=False), "n1"),
 "no bounce rule": (rules(bounce=False), "n1"),
 "no base floor": (rules(base=False), "n1"),
 "no extension rule": (rules(ext=False), "n1"),
 "CURRENT rules, entry within 3 days": (rules(), "w3"),
 "tight day ADR + tightness ≥ 40, within 3 days": (rules(tight="adr", tmin=40), "w3"),
 "NO focus rules (screened + liquid only)": (pd.Series(True, index=A.index), "n1"),
}

def entries(mask, e):
    x = A[mask & (A[f"{e}_ok"] == True)].copy()
    cols = {c: c[len(e) + 1:] for c in x.columns if c.startswith(e + "_")}
    x = x.rename(columns=cols)
    x = x.sort_values(["D", "bounces", "tightness"], ascending=[True, False, False]).drop_duplicates(["ticker", "D"])
    return x

def port(x, ex, tag):
    df = x[["ticker", "S", "D", "entry", "stop", "bounces", "tightness"]].copy()
    df[f"X_{tag}_r"] = x[f"{ex}_{tag}"].to_numpy()
    df[f"X_{tag}_exits"] = [[(str(pd.Timestamp(d).date()), 1.0, e + r * (e - s), "exit")] for d, e, s, r in
                            zip(x[f"{ex}_{tag}_last"], x.entry, x.stop, x[f"{ex}_{tag}"])]
    p = lh.portfolio(df.reset_index(drop=True), "X", tag == "pess", reg); eq = p["equity"]
    yrs = (eq.index[-1] - eq.index[0]).days / 365.25
    return ((eq.iloc[-1] / lh.START_EQUITY) ** (1 / yrs) - 1) * 100, ((eq / eq.cummax()) - 1).min() * 100

rows = []
for name, (mask, e) in V.items():
    x = entries(mask, e)
    caught = mbx.merge(x[["ticker", "D"]], on="ticker")
    caught = caught[(caught.D >= caught.start) & (caught.D <= caught.peak)]
    rec = {"variant": name, "entries": len(x), "per_yr": len(x) / 11.9}
    for ex in ("cur", "e20"):
        for tag in ("opt", "pess"):
            r = x[f"{ex}_{tag}"]; rec[f"{ex}_{tag}_R"] = r.mean()
    r = x.cur_pess
    rec.update({"win% cur_pess": 100 * (r > 0.05).mean(), "≥5R% cur_pess": 100 * (r >= 5).mean(),
                "cur_pess 2015-20": r[x.D < "2021"].mean(), "cur_pess 2021-26": r[x.D >= "2021"].mean(),
                "e20_pess 2015-20": x.e20_pess[x.D < "2021"].mean(), "e20_pess 2021-26": x.e20_pess[x.D >= "2021"].mean(),
                "winners caught": caught[["ticker", "start"]].drop_duplicates().shape[0]})
    for ex in ("cur", "e20"):
        for tag in ("opt", "pess"):
            cg, dd = port(x, ex, tag); rec[f"CAGR {ex}_{tag}"] = cg; rec[f"DD {ex}_{tag}"] = dd
    rows.append(rec); print("done", name, flush=True)
O = pd.DataFrame(rows).set_index("variant"); O.to_pickle(S + "/variants_out.pkl")
print("\n== per-trade (all entries, no portfolio limits) =="); print(O[["entries","per_yr","cur_opt_R","cur_pess_R","e20_opt_R","e20_pess_R","win% cur_pess","≥5R% cur_pess","winners caught"]].round(2).to_string())
print("\n== time split (pessimistic avg R) =="); print(O[["cur_pess 2015-20","cur_pess 2021-26","e20_pess 2015-20","e20_pess 2021-26"]].round(2).to_string())
print("\n== portfolio (regime budget, 12 max open, $100k) =="); print(O[[c for c in O.columns if c.startswith("CAGR") or c.startswith("DD")]].round(1).to_string())
