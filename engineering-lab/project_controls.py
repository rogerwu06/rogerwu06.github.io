"""CPM, correlated schedule/cost risk and earned-value forecasting.
Comparable: arikanatakan/pmcontrols. Synthetic infrastructure demonstration.
"""
import argparse, csv, json
from pathlib import Path
import numpy as np

# predecessor IDs, low/mode/high duration (days), budget (CAD thousands)
TASKS={"design":([], (8,12,18),90),"permits":(["design"],(5,10,22),25),
       "procure":(["design"],(12,20,38),240),"civil":(["permits"],(14,20,30),170),
       "install":(["civil","procure"],(10,15,24),200),"commission":(["install"],(4,7,12),55)}

def cpm(tasks,durations):
    remaining=set(tasks); start={}; finish={}; order=[]
    while remaining:
        ready=sorted(n for n in remaining if set(tasks[n][0])<=finish.keys())
        if not ready: raise ValueError("Missing predecessor or cyclic network")
        for n in ready:
            start[n]=max((finish[p] for p in tasks[n][0]),default=0.)
            finish[n]=start[n]+durations[n]; order.append(n); remaining.remove(n)
    end=max(finish.values()); late={}
    for n in reversed(order):
        late[n]=min((late[s]-durations[s] for s in tasks if n in tasks[s][0]),default=end)
    slack={n:late[n]-finish[n] for n in tasks}
    return end,start,finish,slack

def run(n=5000,seed=19):
    rng=np.random.default_rng(seed); keys=list(TASKS)
    nominal={k:TASKS[k][1][1] for k in keys}
    base,_,_,slack=cpm(TASKS,nominal)
    totals=np.zeros((n,2)); crit=dict.fromkeys(keys,0)
    for i in range(n):
        common=rng.normal()
        d={k:rng.triangular(*TASKS[k][1])*np.exp(.08*common-.5*.08**2) for k in keys}
        end,_,_,s=cpm(TASKS,d)
        cost=sum(TASKS[k][2]*(.65+.35*d[k]/nominal[k])*np.exp(.06*common-.5*.06**2) for k in keys)
        totals[i]=(end,cost)
        for k in keys: crit[k]+=abs(s[k])<1e-8
    quant=np.percentile(totals,[10,50,80,90],axis=0)
    bac=sum(v[2] for v in TASKS.values()); pv=.52*bac; ev=.46*bac; ac=.50*bac
    report={"baseline_days":base,"budget_kCAD":bac,"total_float_days":slack,
        "criticality":{k:crit[k]/n for k in keys},"CPI":ev/ac,"SPI":ev/pv,
        "EAC_kCAD":bac/(ev/ac),"P80_days":quant[2,0],"P80_cost_kCAD":quant[2,1],
        "joint_on_time_budget_probability":float(np.mean((totals[:,0]<=base)&(totals[:,1]<=bac)))}
    assert base==64 and abs(slack["procure"]-10)<1e-10
    assert np.all(np.diff(quant,axis=0)>=0)
    return report,totals

if __name__=="__main__":
    p=argparse.ArgumentParser(); p.add_argument("--trials",type=int,default=5000); p.add_argument("--out",type=Path,default=Path("controls_results")); a=p.parse_args()
    if a.trials<10: p.error("At least 10 trials")
    a.out.mkdir(parents=True,exist_ok=True); report,data=run(a.trials)
    (a.out/"summary.json").write_text(json.dumps(report,indent=2))
    np.savetxt(a.out/"trials.csv",data,delimiter=",",header="duration_days,cost_kCAD",comments="")
    print(json.dumps(report,indent=2))
