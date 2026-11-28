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

if __name__=="__main__" and "--advanced" not in __import__("sys").argv:
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("piping_results"));a=p.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    rows=[evaluate(.3239,t,L,P,T,k) for t in (.008,.012,.016) for L in (4.,6.,8.) for P in (2e6,5e6) for T in (50.,120.) for k in (0.,1e7,1e9)]
    assert evaluate(.3239,.012,6,0,100,0)["axial_restraint_kN"]==0
    assert evaluate(.3239,.012,8,0,0,0)["deflection_mm"]>evaluate(.3239,.012,4,0,0,0)["deflection_mm"]*15.99
    with (a.out/"sensitivity.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
    print("Wrote",len(rows),"elastic screening cases; no code acceptance is implied.")


# ---------------- Planar piping flexibility and thermal load combinations ----------------
import json
from dataclasses import dataclass

@dataclass(frozen=True)
class PipeSection:
    od_m:float
    thickness_m:float
    E_Pa:float=200e9
    alpha_per_K:float=12e-6
    steel_density:float=7850.
    fluid_density:float=850.

    @property
    def ri(self):return self.od_m/2-self.thickness_m
    @property
    def ro(self):return self.od_m/2
    @property
    def area(self):return math.pi*(self.ro**2-self.ri**2)
    @property
    def inertia(self):return math.pi/4*(self.ro**4-self.ri**4)
    @property
    def line_weight(self):return 9.81*(self.steel_density*self.area+self.fluid_density*math.pi*self.ri**2)
    def __post_init__(self):
        if not 0<self.ri<self.ro or self.E_Pa<=0:raise ValueError("Invalid pipe section")

def local_pipe(p,q,section):
    dx,dy=np.subtract(q,p);L=float(np.hypot(dx,dy))
    if L<=1e-9:raise ValueError("Zero length pipe")
    c,s=dx/L,dy/L
    tr=np.array([[c,s,0,0,0,0],[-s,c,0,0,0,0],[0,0,1,0,0,0],
                 [0,0,0,c,s,0],[0,0,0,-s,c,0],[0,0,0,0,0,1]])
    ea=section.E_Pa*section.area/L;ei=section.E_Pa*section.inertia
    A=12*ei/L**3;B=6*ei/L**2;C=4*ei/L;D=2*ei/L
    k=np.array([[ea,0,0,-ea,0,0],[0,A,B,0,-A,B],[0,B,C,0,-B,D],
                [-ea,0,0,ea,0,0],[0,-A,-B,0,A,-B],[0,B,D,0,-B,C]])
    return L,tr,k

def flexibility(model,case):
    nodes={k:np.asarray(v,float) for k,v in model["nodes"].items()}
    ids=list(nodes);ix={n:i for i,n in enumerate(ids)};n=3*len(ids)
    K=np.zeros((n,n));F=np.zeros(n);meta={};springs={}
    for name,e in model["pipes"].items():
        a,b=e["ends"];sec=PipeSection(**model["sections"][e["section"]])
        L,tr,k=local_pipe(nodes[a],nodes[b],sec)
        idx=np.r_[np.arange(3)+3*ix[a],np.arange(3)+3*ix[b]]
        w=sec.line_weight*case.get("gravity_factor",0)
        qx,qy=tr[:2,:2]@np.array([0.,-w])
        f=np.array([qx*L/2,qy*L/2,qy*L**2/12,qx*L/2,qy*L/2,-qy*L**2/12])
        dT=case.get("delta_T_K",0)
        # Equivalent fixed-end thermal expansion load.
        thermal=sec.E_Pa*sec.area*sec.alpha_per_K*dT
        f+=np.array([-thermal,0,0,thermal,0,0])
        K[np.ix_(idx,idx)]+=tr.T@k@tr;F[idx]+=tr.T@f
        meta[name]=(L,tr,k,f,idx,sec,qx,qy)
    fixed=set();prescribed={}
    for name,support in model["supports"].items():
        for dof,val in support.get("fixed",{}).items():
            i=3*ix[name]+int(dof);fixed.add(i);prescribed[i]=float(val)
        for dof,val in support.get("spring_N_m",{}).items():
            i=3*ix[name]+int(dof)
            if val<0:raise ValueError("Negative support stiffness")
            K[i,i]+=val;springs[i]=val
    for name,force in case.get("nodal_N_Nm",{}).items():F[3*ix[name]:3*ix[name]+3]+=force
    free=sorted(set(range(n))-fixed);fix=sorted(fixed);U=np.zeros(n)
    for i,val in prescribed.items():U[i]=val
    if free:
        kff=K[np.ix_(free,free)]
        if np.linalg.eigvalsh(kff)[0]<=1e-12*np.linalg.norm(kff,2):raise ValueError("Mechanism")
        U[free]=np.linalg.solve(kff,F[free]-K[np.ix_(free,fix)]@U[fix])
    R=K@U-F
    if np.linalg.norm(R[free])>1e-7*max(1,np.linalg.norm(F)):raise RuntimeError("Unbalanced pipe network")
    # Separate physical spring forces from ideal support reactions.
    for i,ks in springs.items():R[i]-=ks*U[i]
    results={};pressure=case.get("pressure_Pa",0.)
    if pressure<0:raise ValueError("Negative internal pressure not supported")
    for name,(L,tr,k,f,idx,sec,qx,qy) in meta.items():
        eforce=k@tr@U[idx]-f
        xs=np.linspace(0,L,61);N=-eforce[0]-qx*xs
        V=-eforce[1]-qy*xs;M=-eforce[2]+eforce[1]*xs+qy*xs*xs/2
        axial_p=pressure*sec.ri**2/(sec.ro**2-sec.ri**2)
        worst=0.
        for rad in (sec.ri,sec.ro):
            radial=axial_p*(1-sec.ro**2/rad**2); hoop=axial_p*(1+sec.ro**2/rad**2)
            for sign in (-1,1):
                axial=axial_p+N/sec.area+sign*M*rad/sec.inertia
                vm=np.sqrt(((axial-hoop)**2+(hoop-radial)**2+(radial-axial)**2)/2)
                worst=max(worst,float(vm.max()))
        results[name]={"end_forces_N_Nm":eforce.tolist(),"max_axial_N":float(np.max(abs(N))),
                       "max_bending_Nm":float(np.max(abs(M))),"max_shear_N":float(np.max(abs(V))),
                       "elastic_normal_VM_MPa":worst/1e6,
                       "stations":np.column_stack((xs,N,V,M)).tolist()}
    return {"node_displacements_m_rad":dict(zip(ids,U.reshape(-1,3).tolist())),
            "support_reactions_N_Nm":dict(zip(ids,R.reshape(-1,3).tolist())),
            "member_results":results}

def pipe_benchmarks():
    sec=PipeSection(.3239,.012)
    m={"nodes":{"A":[0,0],"B":[10,0]},"sections":{"std":{"od_m":sec.od_m,"thickness_m":sec.thickness_m}},
       "pipes":{"P":{"ends":["A","B"],"section":"std"}},"supports":{"A":{"fixed":{"0":0,"1":0,"2":0}}}}
    case={"delta_T_K":100}
    free=flexibility(m,case)
    exact=sec.alpha_per_K*100*10
    assert np.isclose(free["node_displacements_m_rad"]["B"][0],exact)
    assert free["member_results"]["P"]["max_axial_N"]<1e-6
    m["supports"]["B"]={"fixed":{"0":0}}
    fixed=flexibility(m,case)
    force=sec.E_Pa*sec.area*sec.alpha_per_K*100
    assert np.isclose(fixed["member_results"]["P"]["max_axial_N"],force)
    assert np.isclose(fixed["member_results"]["P"]["elastic_normal_VM_MPa"],240)
    return {"free_expansion_m":exact,"fully_restrained_axial_N":force,"restrained_stress_MPa":240.}

def loop_model(offset):
    # Offset from a direct line creates a flexible routed spool.
    return {"nodes":{"A":[0,0],"B":[4,0],"C":[4,offset],"D":[8,offset],"E":[8,0],"F":[12,0]},
            "sections":{"std":{"od_m":.3239,"thickness_m":.012}},
            "pipes":{f"P{i+1}":{"ends":[a,b],"section":"std"} for i,(a,b) in enumerate(zip("ABCDE","BCDEF"))},
            "supports":{"A":{"fixed":{"0":0,"1":0,"2":0}},"F":{"fixed":{"0":0,"1":0,"2":0}},
                        "D":{"spring_N_m":{"1":1e5}}},
            "cases":{"sustained":{"gravity_factor":1,"pressure_Pa":4e6},
                     "thermal":{"delta_T_K":110},"operating":{"gravity_factor":1,"pressure_Pa":4e6,"delta_T_K":110}}}

def piping_study(config,out):
    out.mkdir(parents=True,exist_ok=True);tests=pipe_benchmarks()
    models=[("input_network",config)] if "nodes" in config else [(f"offset_{v}",loop_model(v)) for v in config["offsets_m"]]
    comparison=[]
    for name,model in models:
        results={k:flexibility(model,v) for k,v in model["cases"].items()}
        (out/(name+".json")).write_text(json.dumps({"input":model,"results":results},indent=2))
        for case,r in results.items():
            governing=max(r["member_results"],key=lambda k:r["member_results"][k]["elastic_normal_VM_MPa"])
            comparison.append({"model":name,"case":case,"governing_pipe":governing,
                "peak_VM_MPa":r["member_results"][governing]["elastic_normal_VM_MPa"],
                "max_anchor_force_kN":max(np.linalg.norm(v[:2])/1000 for n,v in r["support_reactions_N_Nm"].items() if n in model["supports"])})
    with (out/"network_comparison.csv").open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=comparison[0]);w.writeheader();w.writerows(comparison)
    (out/"verification.json").write_text(json.dumps(tests,indent=2))
    print("Piping flexibility benchmarks passed; networks:",len(models))

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path)
    p.add_argument("--out",type=Path,default=Path("piping_results"))
    a,_=p.parse_known_args()
    piping_study(json.loads(a.config.read_text()) if a.config else {"offsets_m":[.8,1.5,2.5,4.]},a.out/"advanced")

if __name__=="__main__":advanced_cli()
