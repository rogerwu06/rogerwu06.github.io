"""Elastic pipe stress screening: Lame pressure, gravity bending, restraint.
Comparable: denisgomes/psi. Not an ASME B31.3 compliance calculator.
"""
import argparse,csv,math
from pathlib import Path
import numpy as np

E=200e9; ALPHA=12e-6

def evaluate(od,wall,span,pressure,temp_change,spring,fluid_density=850):
    ro=od/2;ri=ro-wall
    if not (0<ri<ro and span>0 and spring>=0 and pressure>=0):raise ValueError("Invalid geometry/load")
    area=math.pi*(ro**2-ri**2); inertia=math.pi/4*(ro**4-ri**4)
    w=9.81*(7850*area+fluid_density*math.pi*ri**2)
    moment=w*span**2/8; deflection=5*w*span**4/(384*E*inertia)
    # A uniform heated pipe in series with an axial support spring.
    pipe_k=E*area/span
    restraint=-ALPHA*temp_change*span*pipe_k*spring/(pipe_k+spring)
    pressure_axial=pressure*ri**2/(ro**2-ri**2)
    worst=0.
    for r in (ri,ro):
        radial=pressure*ri**2/(ro**2-ri**2)*(1-ro**2/r**2)
        hoop=pressure*ri**2/(ro**2-ri**2)*(1+ro**2/r**2)
        for sign in (-1,1):
            axial=pressure_axial+restraint/area+sign*moment*r/inertia
            vm=math.sqrt(((hoop-axial)**2+(axial-radial)**2+(radial-hoop)**2)/2)
            worst=max(worst,vm)
    return dict(span_m=span,wall_mm=wall*1000,restraint_N_m=spring,pressure_MPa=pressure/1e6,
                delta_T_K=temp_change,deflection_mm=deflection*1000,axial_restraint_kN=restraint/1000,
                peak_elastic_VM_MPa=worst/1e6,illustrative_yield_ratio=worst/350e6)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("piping_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    rows=[evaluate(.3239,t,L,P,T,k) for t in (.008,.012,.016) for L in (4.,6.,8.) for P in (2e6,5e6) for T in (50.,120.) for k in (0.,1e7,1e9)]
    assert evaluate(.3239,.012,6,0,100,0)["axial_restraint_kN"]==0
    assert evaluate(.3239,.012,8,0,0,0)["deflection_mm"]>evaluate(.3239,.012,4,0,0,0)["deflection_mm"]*15.99
    with (a.out/"sensitivity.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    print("Wrote",len(rows),"elastic screening cases; no code acceptance is implied.")
