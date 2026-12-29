import json, inspect, numpy as np, pandas as pd
from agents.evaluator.momentum.research import final_rules_2025_26 as f
C,_=f.entries(); m,re_=f.variants(C)["7 FINAL, stop ≤ 1 ADR"]; S=C[m].copy()
er=json.loads((f.IN/"earnings.json").read_text())
n=pd.Series({t:len(d or []) for t,d in er.items()})
w=pd.Series({t:sum("2025-06-01"<=str(x)[:10]<="2026-11-30" for x in (d or [])) for t,d in er.items()})
st=S.ticker.unique()
print("earnings file: tickers",len(er),"| signal tickers",len(st),"in file",sum(t in er for t in st),
      "| dates in test window per signal ticker:",w.reindex(st).fillna(0).value_counts().sort_index().to_dict())
print("sample", {t:er.get(t) for t in ["KTOS","MU","DELL"]})
print("signals sharing the same fill bar with another signal: %.0f%%"%(100*S.duplicated("fill_ts",keep=False).mean()), "| distinct tickers order in 1st tie:", S.sort_values("fill_ts").groupby("fill_ts").ticker.apply(list).iloc[2:6].tolist())
base,tk=f.portfolio(S,"adrtr",regime=False,reentry=True); k=tk[tk.taken]
print("as reported",{a:round(base[a],1) for a in ("CAGR %","max DD %","trades","total R")},"actual risk/trade: median %.2f mean %.2f"%(k["risk_%"].median(),k["risk_%"].mean()))
# late-cash version: today's sales can't fund today's buys
src=inspect.getsource(f.portfolio)
a='''        for pid, frac, px in due.pop(t, []):
            p = pos.get(pid)
            if p:
                cash += p["sh0"] * frac * px; p["left"] -= frac
                if p["left"] <= 0.005:
                    pos.pop(pid)
'''
assert a in src
late=src.replace(a,"").replace("        mv = 0.0\n",a+"        mv = 0.0\n")
late=late.replace("tr = tr.sort_values(\"fill_ts\").reset_index(drop=True)","tr = tr.sort_values(\"fill_ts\", kind=\"stable\").reset_index(drop=True)").replace("def portfolio","def late_p")
early=src.replace("tr = tr.sort_values(\"fill_ts\").reset_index(drop=True)","tr = tr.sort_values(\"fill_ts\", kind=\"stable\").reset_index(drop=True)").replace("def portfolio","def early_p")
exec("from __future__ import annotations\n"+late,f.__dict__); exec("from __future__ import annotations\n"+early,f.__dict__)
for nm,fn in (("same cash timing",f.early_p),("sales fund only the next day",f.late_p)):
    r=[]
    for s in range(200):
        b,_t=fn(S.sample(frac=1,random_state=s),"adrtr",regime=False,reentry=True); r.append((b["CAGR %"],b["max DD %"],b["total R"],b["trades"]))
    r=np.array(r); q=lambda j:np.percentile(r[:,j],[5,25,50,75,95]).round(1)
    print(nm,"| 200 random tie orders | CAGR p5/25/50/75/95",q(0),"min/max",r[:,0].min().round(1),r[:,0].max().round(1),"| maxDD",q(1),"| totR",q(2),"| trades",q(3),"| share ≤0: %.0f%%"%(100*(r[:,0]<=0).mean()),"| share ≥41: %.0f%%"%(100*(r[:,0]>=41).mean()))
