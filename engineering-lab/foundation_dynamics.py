"""Linear two-mass soil-structure interaction with Newmark integration.
Comparable: Dr-Wahab/Bridge-Pier-with-Soil-Structure-Interaction-OpenSeesPy-.
Synthetic motion, not a site-specific seismic design.
"""
import argparse,json
from pathlib import Path
import numpy as np
from scipy.linalg import eigh

def simulate(soil_k, dt=.01, seconds=20):
    m=np.diag([120000.,40000.]); ks=18e6
    k=np.array([[ks,-ks],[-ks,ks+soil_k]])
    lam,phi=eigh(k,m); omega=np.sqrt(lam)
    # Rayleigh damping giving 5% in both modes.
    a,b=np.linalg.solve(np.column_stack((1/(2*omega),omega/2)),[.05,.05])
    c=a*m+b*k
    t=np.arange(0,seconds+dt/2,dt)
    ag=.28*9.81*np.sin(2*np.pi*1.9*t)*np.sin(np.pi*t/seconds)**2
    force=-ag[:,None]*(m@np.ones(2))
    u=np.zeros_like(force); v=np.zeros_like(force); acc=np.zeros_like(force)
    acc[0]=np.linalg.solve(m,force[0])
    # Average acceleration Newmark, beta=1/4, gamma=1/2.
    eff=m+.5*dt*c+.25*dt**2*k
    for i in range(1,len(t)):
        up=u[i-1]+dt*v[i-1]+.25*dt**2*acc[i-1]
        vp=v[i-1]+.5*dt*acc[i-1]
        acc[i]=np.linalg.solve(eff,force[i]-c@vp-k@up)
        u[i]=up+.25*dt**2*acc[i]; v[i]=vp+.5*dt*acc[i]
    residual=(acc@m.T+v@c.T+u@k.T-force)
    assert np.max(abs(residual))<1e-5
    shear=soil_k*u[:,1]; overturn=ks*(u[:,0]-u[:,1])*7
    # Rigid rectangular footing screening; no tensile soil allowed.
    B,L=5.,6.; W=2.4e6; moment=np.max(abs(overturn)); ecc=moment/W
    qmax=W/(B*L)*(1+6*ecc/B); qmin=W/(B*L)*(1-6*ecc/B)
    result={"soil_k_N_m":soil_k,"periods_s":(2*np.pi/omega).tolist(),
            "peak_drift_m":float(np.max(abs(u[:,0]-u[:,1]))),
            "foundation_displacement_m":float(np.max(abs(u[:,1]))),
            "peak_base_shear_N":float(np.max(abs(shear))),
            "elastic_bearing_max_kPa":qmax/1000,"elastic_bearing_min_kPa":qmin/1000,
            "full_contact":bool(qmin>=0),"screening_sliding_ratio":float(np.max(abs(shear))/(.45*W))}
    return result,np.column_stack((t,ag,u,shear))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("ssi_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True); rows=[]
    for k in (8e6,25e6,80e6,250e6):
        r,data=simulate(k); rows.append(r)
        np.savetxt(a.out/f"motion_{int(k)}.csv",data,delimiter=",",header="time_s,ground_acc_m_s2,structure_m,foundation_m,shear_N",comments="")
    fine,_=simulate(25e6,dt=.005)
    error=abs(fine["peak_drift_m"]-rows[1]["peak_drift_m"])/fine["peak_drift_m"]
    assert error<.03
    assert rows[0]["periods_s"][0]>rows[-1]["periods_s"][0]
    (a.out/"summary.json").write_text(json.dumps({"time_step_drift_error":error,"cases":rows},indent=2))
