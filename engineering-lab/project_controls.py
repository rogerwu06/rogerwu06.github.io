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

if __name__=="__main__" and "--advanced" not in __import__("sys").argv:
    p=argparse.ArgumentParser(); p.add_argument("--trials",type=int,default=5000); p.add_argument("--out",type=Path,default=Path("controls_results")); a=p.parse_args()
    if a.trials<10: p.error("At least 10 trials")
    a.out.mkdir(parents=True,exist_ok=True); report,data=run(a.trials)
    (a.out/"summary.json").write_text(json.dumps(report,indent=2))
    np.savetxt(a.out/"trials.csv",data,delimiter=",",header="duration_days,cost_kCAD",comments="")
    print(json.dumps(report,indent=2))


# ---------------- Resource-constrained project risk and decision analysis ----------------
from itertools import product
from collections import Counter

def validate_network(tasks):
    if not tasks:raise ValueError("Empty schedule")
    for k,v in tasks.items():
        if k in v["predecessors"] or not set(v["predecessors"])<=tasks.keys():
            raise ValueError("Invalid dependency at "+k)
        a,b,c=v["duration"]
        if not 0<a<=b<=c or v["cost"]<0 or v["crew"]<0:
            raise ValueError("Invalid task input "+k)
    cpm({k:(v["predecessors"],None,None) for k,v in tasks.items()},
        {k:v["duration"][1] for k,v in tasks.items()})

def resource_schedule(tasks,durations,capacity,priority=None):
    # Serial generation scheme, continuous time, constant crew demand per task.
    if capacity<=0 or any(v["crew"]>capacity for v in tasks.values()):
        raise ValueError("Resource demand exceeds available crews")
    start={}; end={}; remaining=set(tasks)
    priority=priority or dict.fromkeys(tasks,0)
    while remaining:
        ready=sorted((k for k in remaining if set(tasks[k]["predecessors"])<=end.keys()),
                     key=lambda k:(-priority.get(k,0),k))
        if not ready:raise ValueError("Cyclic dependencies")
        k=ready[0];t=max((end[p] for p in tasks[k]["predecessors"]),default=0.)
        while True:
            finish=t+durations[k]
            events=sorted({t,finish}|{x for j in start for x in (start[j],end[j]) if t<x<finish})
            blocked=None
            for left,right in zip(events,events[1:]):
                mid=(left+right)/2
                active=[j for j in start if start[j]<=mid<end[j]]
                if sum(tasks[j]["crew"] for j in active)+tasks[k]["crew"]>capacity:
                    blocked=min(end[j] for j in active);break
            if blocked is None:break
            t=blocked
        start[k]=t;end[k]=t+durations[k];remaining.remove(k)
    return max(end.values()),start,end

def controls_input():
    rows={k:{"predecessors":p,"duration":list(d),"cost":c,"crew":2 if k in ("civil","install") else 1,
             "crash_fraction":.15 if k in ("design","procure","civil","install") else 0,
             "crash_cost":.12*c} for k,(p,d,c) in TASKS.items()}
    return {"tasks":rows,"crew_capacity":3,"deadline_days":73,"budget_kCAD":900,
            "trials":1500,"seed":72,"delay_penalty_kCAD_day":8}

def sample_network(tasks, count,seed):
    rng=np.random.default_rng(seed)
    common=rng.normal(size=count)
    keys=list(tasks); durations=np.zeros((count,len(keys))); costs=np.zeros_like(durations)
    for j,k in enumerate(keys):
        a,b,c=tasks[k]["duration"]
        durations[:,j]=(rng.triangular(a,b,c,count) if a<c else np.full(count,a))*np.exp(.10*common-.005)
        # Independent and common cost drivers, with a labor-driven duration component.
        costs[:,j]=tasks[k]["cost"]*(.55+.45*durations[:,j]/b)*np.exp(.07*common+.04*rng.normal(size=count)-.00325)
    return keys,durations,costs

def optimize_crashing(config):
    tasks=config["tasks"];validate_network(tasks);capacity=config["crew_capacity"]
    n=int(config["trials"])
    if not 30<=n<=20000:raise ValueError("Trial count must be 30–20000")
    keys,durations,costs=sample_network(tasks,n,int(config.get("seed",72)))
    nominal={k:tasks[k]["duration"][1] for k in keys}
    _,_,_,float_days=cpm({k:(v["predecessors"],None,None) for k,v in tasks.items()},nominal)
    priority={k:-v for k,v in float_days.items()}
    base=resource_schedule(tasks,nominal,capacity,priority)
    options=[k for k in keys if tasks[k].get("crash_fraction",0)>0]
    if len(options)>10:raise ValueError("Limit enumerated crashable tasks to ten")
    # Screen on a shared sample, then re-evaluate finalists on all scenarios.
    def evaluate(chosen,limit,keep=False):
        factors=np.array([1-tasks[k].get("crash_fraction",0) if k in chosen else 1 for k in keys])
        premium=sum(tasks[k].get("crash_cost",0) for k in chosen)
        data=np.empty((limit,3))
        for i in range(limit):
            ds=dict(zip(keys,durations[i]*factors))
            finish,_,_=resource_schedule(tasks,ds,capacity,priority)
            cost=costs[i].sum()+premium
            penalty=max(0,finish-config["deadline_days"])*config["delay_penalty_kCAD_day"]
            data[i]=finish,cost,cost+penalty
        p=np.mean((data[:,0]<=config["deadline_days"])&(data[:,1]<=config["budget_kCAD"]))
        q=np.percentile(data,90,axis=0)
        tail=data[data[:,2]>=q[2],2]
        rec={"crashed":list(chosen),"P50_days":float(np.median(data[:,0])),"P90_days":float(q[0]),
             "P90_cost_kCAD":float(q[1]),"joint_success":float(p),
             "expected_penalized_cost_kCAD":float(data[:,2].mean()),"CVaR90_penalized_kCAD":float(tail.mean())}
        return (rec,data) if keep else rec
    subsets=[tuple(k for k,flag in zip(options,flags) if flag) for flags in product((False,True),repeat=len(options))]
    screening=[evaluate(s,min(n,150)) for s in subsets]
    screening.sort(key=lambda r:(r["expected_penalized_cost_kCAD"],-r["joint_success"]))
    finalists={tuple(r["crashed"]) for r in screening[:5]}|{()}
    detailed=[evaluate(s,n,True) for s in sorted(finalists)]
    detailed.sort(key=lambda pair:(pair[0]["expected_penalized_cost_kCAD"],-pair[0]["joint_success"]))
    best,data=detailed[0];baseline=next(r for r,_ in detailed if not r["crashed"])
    return {"resource_baseline_days":base[0],"baseline_schedule":{k:[base[1][k],base[2][k]] for k in keys},
            "screened_alternatives":len(subsets),"baseline_risk":baseline,"recommended":best,
            "finalists":[r for r,_ in detailed]},data

def controls_benchmarks():
    t={"A":{"predecessors":[],"crew":2},"B":{"predecessors":[],"crew":2},
       "C":{"predecessors":["A","B"],"crew":1}}
    d={"A":4,"B":6,"C":2}
    assert resource_schedule(t,d,2)[0]==12
    assert resource_schedule(t,d,4)[0]==8
    assert resource_schedule(t,d,2)[0]>=resource_schedule(t,d,4)[0]
    # Check priority and feasibility, including coincident events.
    _,s,e=resource_schedule(t,d,2,{"B":5})
    assert s["B"]==0 and e["B"]<=s["A"] and s["C"]>=max(e["A"],e["B"])
    return {"unlimited_days":8,"two_crew_days":12}

def advanced_controls(config,out):
    out.mkdir(parents=True,exist_ok=True); tests=controls_benchmarks()
    report,data=optimize_crashing(config)
    report["benchmarks"]=tests
    (out/"analysis.json").write_text(json.dumps(report,indent=2))
    (out/"input.json").write_text(json.dumps(config,indent=2))
    np.savetxt(out/"recommended_trials.csv",data,delimiter=",",header="days,cost_kCAD,penalized_cost_kCAD",comments="")
    print("Resource-constrained controls:",json.dumps(report["recommended"]))

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path)
    p.add_argument("--out",type=Path,default=Path("controls_results"))
    a,_=p.parse_known_args()
    advanced_controls(json.loads(a.config.read_text()) if a.config else controls_input(),a.out/"advanced")

if __name__=="__main__":advanced_cli()
