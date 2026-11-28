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

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("pump_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True);rows=run()
    with (a.out/"ranking.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
    print(json.dumps(rows[0],indent=2))
