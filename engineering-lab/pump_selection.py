"""Pump duty, hydraulic losses, variable speed and uncertainty screening.
Comparable: aks498-cmyk/pumpsizer. All pump curves are fictional.
"""
import argparse,csv,json,math
from pathlib import Path
import numpy as np
from scipy.optimize import brentq

G=9.81
PUMPS={"A":(80.,3700.,.79,.060,2.8),"B":(95.,4800.,.83,.075,3.6),"C":(68.,2500.,.76,.055,2.4)}
# shutoff head m, coefficient H/Q², peak efficiency, BEP m³/s, NPSHr at BEP m
def loss(q,d,length,k,rho,mu):
    if q<=0:return 0.
    vel=q/(math.pi*d*d/4); re=rho*vel*d/mu
    f=64/re if re<2300 else .25/math.log10(4.5e-5/(3.7*d)+5.74/re**.9)**2
    return (f*length/d+k)*vel**2/(2*G)

def duty(p,s,static=25.,rho=850.,mu=.004):
    h0,c,eta0,bep,npsh0=p
    system=lambda q:static+loss(q,.2,450,12,rho,mu)
    head=lambda q:h0*s*s-c*q*q
    if head(0)<=static:return None
    q=brentq(lambda q:head(q)-system(q),0,math.sqrt(h0/c)*s)
    eta=eta0*max(.15,1-.75*(q/(bep*s)-1)**2)
    npsha=(101325-18000)/(rho*G)+2-loss(q,.25,25,4,rho,mu)
    npshr=npsh0*s*s*(.55+.45*(q/(bep*s))**2)
    power=rho*G*q*system(q)/eta/1000
    assert abs(head(q)-system(q))<1e-7
    return q,system(q),eta,npsha-npshr,power

def run():
    rng=np.random.default_rng(29); rows=[]
    scenarios=list(zip(rng.uniform(22,29,400),rng.uniform(790,910,400),rng.uniform(.002,.008,400)))
    for name,p in PUMPS.items():
        for speed in np.linspace(.75,1.10,15):
            r=duty(p,speed)
            if r is None:continue
            q,h,e,margin,kw=r
            trials=[duty(p,speed,*x) for x in scenarios]
            reliability=np.mean([x is not None and .055<=x[0]<=.085 and x[3]>=1. for x in trials])
            rows.append(dict(pump=name,speed=float(speed),flow_m3_s=q,head_m=h,efficiency=e,
                             npsh_margin_m=margin,shaft_kW=kw,annual_energy_kWh=kw*6500,
                             scenario_pass_fraction=float(reliability)))
    rows.sort(key=lambda x:(-x["scenario_pass_fraction"],x["annual_energy_kWh"]))
    assert loss(.08,.2,450,12,850,.004)>loss(.04,.2,450,12,850,.004)
    return rows

if __name__=="__main__" and "--advanced" not in __import__("sys").argv:
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("pump_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True);rows=run()
    with (a.out/"ranking.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    print(json.dumps(rows[0],indent=2))


# ---------------- Multi-pump station, hydraulic network and robust dispatch ----------------
from dataclasses import dataclass
from itertools import product

@dataclass(frozen=True)
class PumpCurve:
    name:str
    flow:list
    head:list
    efficiency:list
    npshr:list
    motor_kW:float

    def __post_init__(self):
        arrays=[np.asarray(x,float) for x in (self.flow,self.head,self.efficiency,self.npshr)]
        if len(set(map(len,arrays)))!=1 or len(arrays[0])<3 or not np.all(np.isfinite(arrays)):
            raise ValueError("Curve arrays must have the same length and finite values")
        if arrays[0][0]!=0 or np.any(np.diff(arrays[0])<=0) or np.any(np.diff(arrays[1])>=0):
            raise ValueError("Curve needs zero flow and strictly decreasing head")
        if np.min(arrays[1])<0 or np.min(arrays[2])<0 or np.max(arrays[2])>1 or np.min(arrays[3])<0 or self.motor_kW<=0:
            raise ValueError("Invalid pump data")

    def point(self,q,s):
        qb=q/s
        if qb<0 or qb>self.flow[-1]+1e-10:raise ValueError("Outside curve")
        return (s*s*np.interp(qb,self.flow,self.head),
                np.interp(qb,self.flow,self.efficiency),
                s*s*np.interp(qb,self.flow,self.npshr))

    def flow_at_head(self,h,s):
        heads=np.array(self.head)*s*s
        if h>=heads[0]:return 0.
        if h<heads[-1]:return None  # no extrapolation
        return float(s*np.interp(h,heads[::-1],self.flow[::-1]))

def pipe_loss(q,diam,L,minor,eps,rho,mu):
    if min(diam,rho,mu)<=0 or min(L,minor,eps)<0:raise ValueError("Invalid pipe")
    if q==0:return 0.
    v=abs(q)/(math.pi*diam**2/4); re=rho*v*diam/mu
    if re<=2300:f=64/re
    else:
        # Colebrook–White implicit friction factor; interpolate transitional range.
        ft=brentq(lambda f:1/math.sqrt(f)+2*math.log10(eps/(3.7*diam)+2.51/(re*math.sqrt(f))),.005,.2)
        f=ft if re>=4000 else (1-(re-2300)/1700)*64/re+(re-2300)/1700*ft
    return math.copysign((f*L/diam+minor)*v*v/(2*G),q)

def network_loss(q,segments,rho,mu):
    # Series segments; optional parallel branches with common endpoint heads.
    total=0.
    for s in segments:
        if "parallel" not in s:
            total+=pipe_loss(q,s["diameter_m"],s["length_m"],s.get("K",0),s.get("roughness_m",4.5e-5),rho,mu)
        else:
            branches=s["parallel"]
            def one_loss(x,b):return pipe_loss(x,b["diameter_m"],b["length_m"],b.get("K",0),b.get("roughness_m",4.5e-5),rho,mu)
            if abs(q)<1e-14:continue
            qabs=abs(q); upper=max(one_loss(qabs,b) for b in branches)
            def branch_flow(h,b):
                if h<=0:return 0.
                if h>=one_loss(qabs,b):return qabs
                return brentq(lambda x:one_loss(x,b)-h,0,qabs)
            h=brentq(lambda h:sum(branch_flow(h,b) for b in branches)-qabs,0,upper)
            total+=math.copysign(h,q)
    return total

def parallel_station(pumps,speeds,system,rho,mu,static):
    active=[(p,s) for p,s in zip(pumps,speeds) if s>0]
    if not active:return None
    low=max(p.head[-1]*s*s for p,s in active)
    high=max(p.head[0]*s*s for p,s in active)
    if high<=static:return None
    def flows(h):return [p.flow_at_head(h,s) for p,s in active]
    def mismatch(h):
        qs=flows(h)
        if any(q is None for q in qs):return None
        return h-static-network_loss(sum(qs),system["discharge"],rho,mu)
    lo=max(low,static)
    if lo>=high or mismatch(lo) is None or mismatch(lo)>0:return None
    H=brentq(mismatch,lo,high,xtol=1e-8);qs=flows(H);Q=sum(qs)
    if Q<=0:return None
    shared=network_loss(Q,system["suction"],rho,mu)
    avail=(system["suction_abs_Pa"]-system["vapor_Pa"])/(rho*G)+system["suction_elevation_m"]-shared
    powers=[];margins=[]
    for (p,s),q in zip(active,qs):
        if q<=0:return None  # avoid deadheading an active pump
        _,eta,nr=p.point(q,s)
        if eta<=.1:return None
        power=rho*G*q*H/eta/1000
        if power>p.motor_kW:return None
        powers.append(power);margins.append(avail-nr)
    return {"flow_m3_s":Q,"head_m":H,"shaft_kW":sum(powers),"min_NPSH_margin_m":min(margins),
            "individual_flows":qs,"individual_kW":powers}

def station_input():
    return {"pumps":[{"name":"P1","flow":[0,.025,.05,.075,.10,.125],"head":[80,78,70,56,39,12],
                      "efficiency":[0,.51,.76,.83,.72,.43],"npshr":[1.8,2,2.8,3.8,5.8,9],"motor_kW":75},
                     {"name":"P2","flow":[0,.025,.05,.075,.10,.125],"head":[78,76,69,55,38,11],
                      "efficiency":[0,.49,.75,.82,.70,.42],"npshr":[1.8,2,2.8,3.8,5.8,9],"motor_kW":75}],
            "system":{"discharge":[{"diameter_m":.25,"length_m":350,"K":8},
                                    {"parallel":[{"diameter_m":.20,"length_m":150,"K":5},{"diameter_m":.20,"length_m":150,"K":5}]}],
                      "suction":[{"diameter_m":.30,"length_m":18,"K":3}],
                      "suction_abs_Pa":105000,"vapor_Pa":18000,"suction_elevation_m":2},
            "duty":[{"name":"low","required_m3_s":.045,"hours":2000},{"name":"normal","required_m3_s":.085,"hours":3800},
                    {"name":"peak","required_m3_s":.12,"hours":700}],
            "rho_kg_m3":850,"mu_Pa_s":.004,"static_m":24,"margin_m":1.5,"energy_price_CAD_kWh":.12}

def station_benchmarks():
    b={"diameter_m":.2,"length_m":100,"K":2}
    assert np.isclose(network_loss(.08,[{"parallel":[b,b]}],850,.004),network_loss(.04,[b],850,.004),rtol=1e-8)
    c=PumpCurve("test",[0,.1,.2],[80,60,20],[0,.8,.6],[1,3,6],100)
    assert np.isclose(c.point(.08,.8)[0],60*.8**2)
    assert np.isclose(c.flow_at_head(60*.8**2,.8),.08)
    # Closed-form laminar pressure drop, Darcy–Weisbach vs Hagen–Poiseuille.
    q=.00001;d=.1;L=12;rho=1000;mu=.1
    exact=128*mu*L*q/(math.pi*d**4*rho*G)
    assert np.isclose(pipe_loss(q,d,L,0,0,rho,mu),exact)
    return {"parallel_equal_branch_check":True,"affinity_check":True,"laminar_head_m":exact}

def station_study(cfg,out):
    out.mkdir(parents=True,exist_ok=True); tests=station_benchmarks()
    pumps=[PumpCurve(**p) for p in cfg["pumps"]]
    if not 1<=len(pumps)<=3:raise ValueError("Supports one to three pumps")
    sys=cfg["system"];rho=cfg["rho_kg_m3"];mu=cfg["mu_Pa_s"];static=cfg["static_m"]
    speeds=[0]+list(np.round(np.arange(.65,1.101,.05),2))
    candidates=[]
    for sp in product(speeds,repeat=len(pumps)):
        if not any(sp):continue
        r=parallel_station(pumps,sp,sys,rho,mu,static)
        if r and r["min_NPSH_margin_m"]>=cfg["margin_m"]:candidates.append((sp,r))
    rng=np.random.default_rng(421);scenarios=list(zip(rng.uniform(.92,1.08,24),rng.uniform(.65,1.6,24),rng.uniform(-2,2,24)))
    chosen=[];all_rows=[]
    for duty in cfg["duty"]:
        target=duty["required_m3_s"]
        # Limit oversupply to 20%; estimate robust feasibility on shortlisted
        # controls, then rank by chance of meeting demand and operating cost.
        eligible=[(sp,r) for sp,r in candidates if target<=r["flow_m3_s"]<=1.2*target]
        eligible.sort(key=lambda pair:pair[1]["shaft_kW"])
        rows=[]
        for sp,r in eligible[:12]:
            passes=0
            for dr,dm,ds in scenarios:
                x=parallel_station(pumps,sp,sys,rho*dr,mu*dm,static+ds)
                passes+=bool(x and x["flow_m3_s"]>=target and x["min_NPSH_margin_m"]>=cfg["margin_m"])
            row={"duty":duty["name"],"speeds":list(sp),"nominal_flow_m3_s":r["flow_m3_s"],
                 "head_m":r["head_m"],"shaft_kW":r["shaft_kW"],"NPSH_margin_m":r["min_NPSH_margin_m"],
                 "scenario_pass_fraction":passes/len(scenarios),"annual_energy_kWh":r["shaft_kW"]*duty["hours"]}
            rows.append(row)
        rows.sort(key=lambda r:(-r["scenario_pass_fraction"],r["annual_energy_kWh"]))
        all_rows.extend(rows)
        if not rows:raise RuntimeError("No feasible nominal dispatch for "+duty["name"])
        chosen.append(rows[0])
    report={"benchmarks":tests,"nominal_configurations":len(candidates),"dispatch":chosen,
            "annual_energy_kWh":sum(r["annual_energy_kWh"] for r in chosen)}
    report["annual_energy_cost_CAD"]=report["annual_energy_kWh"]*cfg["energy_price_CAD_kWh"]
    (out/"station_dispatch.json").write_text(json.dumps(report,indent=2))
    (out/"input.json").write_text(json.dumps(cfg,indent=2))
    with (out/"dispatch_candidates.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=all_rows[0]);w.writeheader();w.writerows(all_rows)
    print("Station hydraulic and affinity benchmarks passed; duties:",len(chosen))

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path)
    p.add_argument("--out",type=Path,default=Path("pump_results"))
    a,_=p.parse_known_args()
    station_study(json.loads(a.config.read_text()) if a.config else station_input(),a.out/"advanced")

if __name__=="__main__":advanced_cli()
