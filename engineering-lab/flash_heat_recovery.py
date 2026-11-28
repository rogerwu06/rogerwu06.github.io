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
if __name__=="__main__" and "--advanced" not in __import__("sys").argv:
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("process_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    rows=[case(float(t),float(p)) for t in np.linspace(290,380,19) for p in np.linspace(.8,4,17)]
    assert flash(320,1)[0]>=flash(320,4)[0]
    assert flash(360,2)[0]>=flash(300,2)[0]
    with (a.out/"study.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    print(json.dumps(case(330.,2.),indent=2))


# ---------------- Peng–Robinson EOS flash and two-stage separator study ----------------
from dataclasses import dataclass
R_GAS=8.314462618
BIJ=np.zeros((5,5))

def pr_phase(T,P,z,phase,kij=BIJ):
    # P in MPa externally; EOS a,b in SI.
    z=np.asarray(z,float);Ppa=P*1e6
    if T<=0 or P<=0 or len(z)!=5 or np.any(z<0) or not np.isclose(z.sum(),1):raise ValueError("Invalid EOS state")
    kappa=.37464+1.54226*OMEGA-.26992*OMEGA**2
    alpha=(1+kappa*(1-np.sqrt(T/TC)))**2
    ai=.45724*R_GAS**2*TC**2/(PC*1e6)*alpha
    bi=.07780*R_GAS*TC/(PC*1e6)
    cross=np.sqrt(np.outer(ai,ai))*(1-kij)
    am=float(z@cross@z);bm=float(z@bi);A=am*Ppa/(R_GAS*T)**2;B=bm*Ppa/(R_GAS*T)
    roots=np.roots([1,-(1-B),A-3*B*B-2*B,-(A*B-B*B-B**3)])
    valid=sorted(float(v.real) for v in roots if abs(v.imag)<1e-8 and v.real>B+1e-10)
    if not valid:raise RuntimeError("No physical compressibility root")
    Z=valid[0] if phase=="liquid" else valid[-1]
    term=np.log((Z+(1+np.sqrt(2))*B)/(Z+(1-np.sqrt(2))*B))
    lnphi=bi/bm*(Z-1)-np.log(Z-B)-A/(2*np.sqrt(2)*B)*(2*(cross@z)/am-bi/bm)*term
    return lnphi,Z

def rr_split(z,K):
    def rr(v):return float(np.sum(z*(K-1)/(1+v*(K-1))))
    if rr(0)<=0:v=0.
    elif rr(1)>=0:v=1.
    else:v=brentq(rr,0,1,xtol=1e-13)
    x=z/(1+v*(K-1));y=K*x
    return v,x/x.sum(),y/y.sum()

def pr_flash(T,P,z=Z):
    z=np.asarray(z,float)
    if np.any(z<=0):raise ValueError("Use strictly positive mole fractions for this five-component EOS")
    z=z/z.sum()
    logK=np.log(PC/P)+5.373*(1+OMEGA)*(1-TC/T)
    for i in range(250):
        K=np.exp(np.clip(logK,-20,20))
        v,x,y=rr_split(z,K)
        lp,zl=pr_phase(T,P,x,"liquid");vp,zv=pr_phase(T,P,y,"vapor")
        new=lp-vp;err=float(np.max(abs(new-logK)))
        if err<1e-8:break
        logK=.45*logK+.55*new
    else:raise RuntimeError(f"Flash fugacity iteration did not converge at {T} K {P} MPa")
    mass_err=float(np.max(abs((1-v)*x+v*y-z)))
    if mass_err>1e-7:raise RuntimeError("Flash material balance")
    # Single-phase classification is a screening approximation; no full TPD search.
    eq=float(np.max(abs(np.log(x)+lp-np.log(y)-vp))) if 1e-8<v<1-1e-8 else None
    if eq is not None and eq>1e-6:raise RuntimeError("Fugacity mismatch")
    return {"vapor_fraction":float(v),"x":x,"y":y,"Z_liquid":zl,"Z_vapor":zv,
            "fugacity_log_error":eq,"iterations":i+1,"material_error":mass_err}

# Constant ideal-gas Cp and illustrative component latent heats for thermal screening.
CP=np.array([36.,52.,74.,98.,122.]) # kJ/kmol K
LATENT=np.array([8200.,14700.,19000.,22000.,25000.]) # kJ/kmol
def stream_enthalpy(T,F,x,phase):
    return F*float(x@(CP*(T-298.15)-(LATENT if phase=="liquid" else 0)))

def separator(T,P,feed,z,feed_temperature,feed_phase="vapor"):
    r=pr_flash(T,P,z);v=r["vapor_fraction"];L=feed*(1-v);V=feed*v
    hin=stream_enthalpy(feed_temperature,feed,z,feed_phase)
    hout=stream_enthalpy(T,V,r["y"],"vapor")+stream_enthalpy(T,L,r["x"],"liquid")
    duty=(hout-hin)/3600
    # Actual gas volume using PR compressibility; liquid volume not predicted.
    volumetric=V*R_GAS*T*r["Z_vapor"]/(P*1000)/3600
    return {"liquid_kmol_h":L,"vapor_kmol_h":V,"x":r["x"],"y":r["y"],
            "duty_kW_approx":duty,"gas_volume_m3_s":volumetric,"fugacity_log_error":r["fugacity_log_error"],
            "material_error":r["material_error"],"iterations":r["iterations"]}

def two_stage(cfg,pressure2,T2):
    z=np.asarray(cfg["feed_mole_fraction"],float);F=cfg["feed_kmol_h"]
    a=separator(cfg["T1_K"],cfg["P1_MPa"],F,z,cfg["feed_T_K"],cfg.get("feed_phase","vapor"))
    if a["liquid_kmol_h"]<1e-8:raise ValueError("No first-stage liquid")
    b=separator(T2,pressure2,a["liquid_kmol_h"],a["x"],cfg["T1_K"],"liquid")
    gas=a["vapor_kmol_h"]*a["y"]+b["vapor_kmol_h"]*b["y"]
    liquid=b["liquid_kmol_h"]*b["x"]
    err=float(np.max(abs(gas+liquid-F*z)))
    if err>1e-5:raise RuntimeError("Overall component imbalance")
    # Simplified heat exchange: enforce both available heating/cooling duties
    # and a minimum temperature approach (screening, not exchanger design).
    heating=max(0,a["duty_kW_approx"])+max(0,b["duty_kW_approx"])
    cooling=max(0,-a["duty_kW_approx"])+max(0,-b["duty_kW_approx"])
    delta=cfg["feed_T_K"]-T2-cfg["minimum_approach_K"]
    sensible=max(0,delta)*F*float(z@CP)/3600
    recovered=cfg["effectiveness"]*min(heating,cooling,sensible)
    return {"stage2_P_MPa":pressure2,"stage2_T_K":T2,"liquid_kg_h":float(liquid@MW),
            "C3plus_recovery":float(liquid[2:].sum()/(F*z[2:].sum())),
            "methane_in_liquid_mol_fraction":float(b["x"][0]),
            "total_gas_kg_h":float(gas@MW),"heating_kW_approx":heating,
            "cooling_kW_approx":cooling,"recovered_kW_upper_screen":recovered,
            "external_thermal_kW":heating+cooling-2*recovered,
            "balance_max_kmol_h":err,"gas_hold_up_m3_30s":30*(a["gas_volume_m3_s"]+b["gas_volume_m3_s"])}

def pr_benchmarks():
    # At very low pressure PR approaches the ideal gas limit.
    phi,Zv=pr_phase(400.,.0001,Z,"vapor")
    assert abs(Zv-1)<1e-3 and np.max(abs(phi))<1e-3
    r=pr_flash(330.,2.,Z)
    assert r["material_error"]<1e-8
    assert 0<r["vapor_fraction"]<1 and r["fugacity_log_error"]<1e-6
    # Rachford-Rice textbook two-component case, K=(2, 0.5), equal feed.
    v,x,y=rr_split(np.array([.5,.5]),np.array([2.,.5]))
    assert abs(v-.5)<1e-12
    return {"low_pressure_Z":Zv,"RR_vapor_fraction":v,"PR_flash_vapor_fraction":r["vapor_fraction"],
            "PR_fugacity_log_error":r["fugacity_log_error"]}

def process_study(cfg,out):
    out.mkdir(parents=True,exist_ok=True);tests=pr_benchmarks()
    rows=[]
    for p in cfg["stage2_pressures_MPa"]:
        for t in cfg["stage2_temperatures_K"]:
            rows.append(two_stage(cfg,p,t))
    feasible=[r for r in rows if r["methane_in_liquid_mol_fraction"]<=cfg["max_methane_mol_fraction"]]
    # Pareto frontier: maximize recovery and minimize external thermal duty.
    pareto=[r for r in feasible if not any(s["C3plus_recovery"]>=r["C3plus_recovery"] and
              s["external_thermal_kW"]<=r["external_thermal_kW"] and
              (s["C3plus_recovery"]>r["C3plus_recovery"] or s["external_thermal_kW"]<r["external_thermal_kW"]) for s in feasible)]
    with (out/"separator_sensitivity.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    (out/"pareto.json").write_text(json.dumps({"benchmarks":tests,"feasible_cases":len(feasible),"pareto":pareto},indent=2))
    (out/"input.json").write_text(json.dumps(cfg,indent=2))
    print("PR fugacity and mass balance benchmarks passed; separator cases:",len(rows))

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path)
    p.add_argument("--out",type=Path,default=Path("process_results"))
    a,_=p.parse_known_args()
    cfg={"feed_mole_fraction":Z.tolist(),"feed_kmol_h":100.,"feed_T_K":370.,
         "T1_K":315.,"P1_MPa":3.0,"stage2_pressures_MPa":[.8,1.,1.2,1.5],
         "stage2_temperatures_K":[280.,290.,300.,310.],"max_methane_mol_fraction":.15,
         "minimum_approach_K":10.,"effectiveness":.65}
    process_study(json.loads(a.config.read_text()) if a.config else cfg,a.out/"advanced")

if __name__=="__main__":advanced_cli()
