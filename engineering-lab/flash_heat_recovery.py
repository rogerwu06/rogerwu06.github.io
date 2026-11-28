"""Hydrocarbon screening flash and heat-recovery sensitivity.
Comparable: DanWBR/dwsim-case-library. Wilson K values, ideal mixing and
constant heat capacities; not a DWSIM flowsheet or rigorous property package.
"""
import argparse,csv,json
from pathlib import Path
import numpy as np
from scipy.optimize import brentq

# methane, ethane, propane, n-butane, n-pentane
TC=np.array([190.56,305.32,369.83,425.12,469.7])
PC=np.array([4.599,4.872,4.248,3.796,3.37]) # MPa
OMEGA=np.array([.011,.099,.152,.2,.251])
MW=np.array([16.04,30.07,44.10,58.12,72.15])
Z=np.array([.35,.15,.2,.17,.13])

def flash(T,P,z=Z):
    if T<=0 or P<=0 or np.any(z<0) or not np.isclose(z.sum(),1):raise ValueError("Invalid feed")
    K=PC/P*np.exp(5.373*(1+OMEGA)*(1-TC/T))
    rr=lambda v:np.sum(z*(K-1)/(1+v*(K-1)))
    if rr(0)<=0: v=0.
    elif rr(1)>=0:v=1.
    else:v=brentq(rr,0,1)
    x=z/(1+v*(K-1));y=K*x
    # Normalize only absent phases; material balance uses the present phase.
    if v==0:y/=y.sum()
    elif v==1:x/=x.sum()
    assert np.allclose((1-v)*x+v*y,z,atol=1e-9)
    return v,x,y

def case(T,P,feed=100.):
    v,x,y=flash(T,P)
    # Sensible heat only: 100 kmol/h, 85 kJ/(kmol K), 65% effectiveness.
    cp=85.; hot=390.; cold=295.; effectiveness=.65
    recovered=effectiveness*feed*cp*min(max(T-cold,0),hot-cold)/3600
    sensible=feed*cp*max(T-cold,0)/3600
    gas_kg_h=feed*v*float(y@MW); liq_kg_h=feed*(1-v)*float(x@MW)
    assert abs(gas_kg_h+liq_kg_h-feed*float(Z@MW))<1e-6
    # Illustrative vapor residence volume using ideal gas.
    gas_m3_s=feed*v*8.314*T/(P*1000)/3600
    return dict(T_K=T,P_MPa=P,vapor_fraction=v,gas_kg_h=gas_kg_h,liquid_kg_h=liq_kg_h,
                sensible_duty_kW=sensible,recovered_kW=recovered,external_sensible_kW=sensible-recovered,
                vapor_hold_up_m3=gas_m3_s*30)
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("process_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    rows=[case(float(t),float(p)) for t in np.linspace(290,380,19) for p in np.linspace(.8,4,17)]
    assert flash(320,1)[0]>=flash(320,4)[0]
    assert flash(360,2)[0]>=flash(300,2)[0]
    with (a.out/"study.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    print(json.dumps(case(330.,2.),indent=2))
