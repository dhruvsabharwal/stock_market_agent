import sys, pandas as pd
from agents.evaluator.momentum import backtest as bt, modelbook as mb
S = sys.argv[1]
bt.use(bt.BT_DIR.parent / "intraday_full", 30)
A = pd.read_pickle(S + "/allrules.pkl"); N = pd.read_pickle(S + "/hisuni_new.pkl")
x = pd.concat([A, N]); x = x[x.S >= "2025-05-13"]
u = pd.read_csv(mb.OUT / "universe.csv")
ex = dict(zip(u.ticker, u.exchange))
tick = sorted(set(x.ticker)) + ["QQQ", "SPY"]
sym = {t: f"{ex.get(t, 'NASDAQ')}:{t.replace('-', '.')}" for t in tick}
sym["QQQ"], sym["SPY"] = "NASDAQ:QQQ", "AMEX:SPY"
b = bt.fetch_bars(sym)
print("have", len(b), "of", len(sym))
