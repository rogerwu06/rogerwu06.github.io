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

if __name__=="__main__" and "--advanced" not in __import__("sys").argv:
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


# ---------------- Nonlinear soil spring, implicit transient and energy accounting ----------------
from dataclasses import dataclass

@dataclass(frozen=True)
class SoilSpring:
    stiffness:float
    yield_force:float
    hardening_ratio:float

    def __post_init__(self):
        if self.stiffness<=0 or self.yield_force<=0 or not 0<=self.hardening_ratio<1:
            raise ValueError("Invalid soil spring")

    def response(self,u,pold):
        # 1D associative kinematic hardening return mapping.
        k=self.stiffness;H=k*self.hardening_ratio/(1-self.hardening_ratio)
        trial=k*(u-pold); shifted=trial-H*pold
        excess=abs(shifted)-self.yield_force
        if excess<=0:return trial,k,pold
        p=pold+np.sign(shifted)*excess/(k+H)
        return k*(u-p),k*H/(k+H),p

def nonlinear_response(t,ag,masses,k_structure,soil,damping=.05):
    t=np.asarray(t,float);ag=np.asarray(ag,float);masses=np.asarray(masses,float)
    if len(t)<3 or len(t)!=len(ag) or np.any(np.diff(t)<=0) or np.any(masses<=0):
        raise ValueError("Invalid acceleration record or mass")
    if k_structure<=0 or damping<0:raise ValueError("Invalid structure")
    M=np.diag(masses); K0=np.array([[k_structure,-k_structure],[-k_structure,k_structure+soil.stiffness]])
    omega=np.sqrt(eigh(K0,M,eigvals_only=True))
    a,b=np.linalg.solve(np.column_stack((1/(2*omega),omega/2)),[damping,damping])
    C=a*M+b*K0;load=-ag[:,None]*masses
    u=np.zeros((len(t),2));v=np.zeros_like(u);acc=np.zeros_like(u)
    acc[0]=np.linalg.solve(M,load[0])
    p=np.zeros(len(t));fs=np.zeros(len(t));iters=np.zeros(len(t),int); residual=np.zeros(len(t))
    diss=np.zeros(len(t));work=np.zeros(len(t));visc=np.zeros(len(t))
    H=soil.stiffness*soil.hardening_ratio/(1-soil.hardening_ratio)
    def internal(x,old):
        f,kt,pp=soil.response(x[1],old)
        s=k_structure*(x[0]-x[1])
        return np.array([s,-s+f]),np.array([[k_structure,-k_structure],[-k_structure,k_structure+kt]]),pp,f
    for i in range(1,len(t)):
        dt=t[i]-t[i-1]; beta=.25;gamma=.5
        up=u[i-1]+dt*v[i-1]+dt**2*(.5-beta)*acc[i-1]
        vp=v[i-1]+dt*(1-gamma)*acc[i-1]
        x=up.copy()
        for it in range(30):
            aa=(x-up)/(beta*dt**2);vv=vp+gamma*dt*aa
            fi,kt,pp,soil_force=internal(x,p[i-1])
            rr=M@aa+C@vv+fi-load[i]
            if np.linalg.norm(rr,np.inf)<1e-7*max(1,np.linalg.norm(load[i],np.inf)):
                break
            jac=M/(beta*dt**2)+C*gamma/(beta*dt)+kt
            x-=np.linalg.solve(jac,rr)
        else:raise RuntimeError(f"Nonlinear convergence failed at step {i}")
        u[i],v[i],acc[i],p[i],fs[i]=x,vv,aa,pp,soil_force
        iters[i]=it+1;residual[i]=np.linalg.norm(rr,np.inf)
        du=u[i]-u[i-1]
        work[i]=work[i-1]+.5*(load[i]+load[i-1])@du
        visc[i]=visc[i-1]+.5*(C@v[i]+C@v[i-1])@du
        diss[i]=diss[i-1]+soil.yield_force*abs(p[i]-p[i-1])
    kinetic=.5*np.einsum("ij,jk,ik->i",v,M,v)
    elastic=.5*k_structure*(u[:,0]-u[:,1])**2+.5*soil.stiffness*(u[:,1]-p)**2+.5*H*p*p
    energy_residual=work-kinetic-elastic-visc-diss
    normalized=float(np.max(abs(energy_residual))/max(1,np.max(abs(work)),np.max(kinetic+elastic)))
    return ({"periods_s":(2*np.pi/omega).tolist(),
            "peak_drift_m":float(np.max(abs(u[:,0]-u[:,1]))),
            "peak_foundation_m":float(np.max(abs(u[:,1]))),
            "permanent_plastic_offset_m":float(p[-1]),"peak_soil_force_N":float(np.max(abs(fs))),
            "plastic_dissipation_J":float(diss[-1]),"energy_balance_relative":normalized,
            "max_newton_iterations":int(iters.max()),"max_residual_N":float(residual.max())},
           np.column_stack((t,ag,u,v,acc,p,fs,kinetic,elastic,visc,diss,work,energy_residual,iters)))

def nonlinear_benchmarks():
    soil=SoilSpring(1000.,10.,.1)
    f,kt,p=soil.response(.03,0.)
    assert np.isclose(f,12.) and np.isclose(kt,100.) and np.isclose(p,.018)
    f2,_,p2=soil.response(.029,p)
    assert p2==p and np.isclose(f2,11.)
    # No yield: match the original elastic solver under identical excitation.
    t=np.arange(0,10.0001,.01);g=.08*9.81*np.sin(2*np.pi*1.2*t)*np.sin(np.pi*t/10)**2
    r,d=nonlinear_response(t,g,[120000,40000],18e6,SoilSpring(25e6,1e12,.05))
    assert r["plastic_dissipation_J"]==0 and r["energy_balance_relative"]<.005
    z,_=nonlinear_response(t,np.zeros_like(t),[120000,40000],18e6,SoilSpring(25e6,2e5,.05))
    assert z["peak_drift_m"]==0 and z["peak_soil_force_N"]==0
    return {"return_mapping_force_N":float(f),"elastic_energy_error":r["energy_balance_relative"]}

def advanced_ssi(config,out):
    out.mkdir(parents=True,exist_ok=True);tests=nonlinear_benchmarks()
    if config.get("motion_csv"):
        record=np.genfromtxt(config["motion_csv"],delimiter=",",names=True)
        t=record["time_s"];g=record["acceleration_m_s2"]
    else:
        t=np.arange(0,20.0001,.01)
        g=.35*9.81*(.65*np.sin(2*np.pi*1.35*t)+.35*np.sin(2*np.pi*3.2*t))*np.sin(np.pi*t/20)**2
    rows=[]
    for i,c in enumerate(config["soils"]):
        soil=SoilSpring(**c)
        result,data=nonlinear_response(t,g,config["masses_kg"],config["structure_k_N_m"],soil)
        if result["energy_balance_relative"]>.05:raise RuntimeError("Energy error exceeds 5%; refine time step")
        result.update(c);rows.append(result)
        np.savetxt(out/f"history_{i}.csv",data,delimiter=",",comments="",
                   header="time_s,ground_m_s2,u_structure_m,u_foundation_m,v_structure_m_s,v_foundation_m_s,a_structure_m_s2,a_foundation_m_s2,plastic_m,soil_N,kinetic_J,elastic_J,viscous_J,plastic_J,input_work_J,energy_residual_J,newton_iterations")
    # Explicit step refinement using interpolated acceleration (same sampled record).
    t2=np.sort(np.r_[t,(t[:-1]+t[1:])/2]);g2=np.interp(t2,t,g)
    fine,_=nonlinear_response(t2,g2,config["masses_kg"],config["structure_k_N_m"],SoilSpring(**config["soils"][0]))
    err=abs(fine["peak_drift_m"]-rows[0]["peak_drift_m"])/max(1e-12,fine["peak_drift_m"])
    if err>.05:raise RuntimeError("Drift step refinement error exceeds 5%")
    (out/"summary.json").write_text(json.dumps({"benchmarks":tests,"drift_step_error":err,"cases":rows},indent=2))
    (out/"input.json").write_text(json.dumps(config,indent=2))
    print("Nonlinear SSI benchmarks passed; step error",err)

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path)
    p.add_argument("--out",type=Path,default=Path("ssi_results"))
    a,_=p.parse_known_args()
    config={"masses_kg":[120000,40000],"structure_k_N_m":18e6,
            "soils":[{"stiffness":k,"yield_force":f,"hardening_ratio":.08} for k,f in [(12e6,125000),(25e6,200000),(80e6,350000)]]}
    advanced_ssi(json.loads(a.config.read_text()) if a.config else config,a.out/"advanced")

if __name__=="__main__":advanced_cli()
