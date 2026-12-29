import sys, pandas as pd
from agents.evaluator.momentum import backtest as bt
S = sys.argv[1]
bt.use(bt.BT_DIR.parent / "intraday_full", 30)
A = pd.read_pickle(S + "/allrules.pkl"); N = pd.read_pickle(S + "/hisuni_new.pkl")
x = pd.concat([A, N]); x = x[x.S >= "2025-05-13"]
e = bt.earnings_dates(sorted(set(x.ticker)))
print("earnings for", len(e), "stocks;", sum(1 for v in e.values() if v), "non-empty")
