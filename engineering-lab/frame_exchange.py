"""Frame model interchange and independent truss verification.
Reference concepts: BHoM/SAP2000_Toolkit and DannCarlo/openbuilding.
Not a native SAP/RISA writer; only an explicitly restricted STAAD subset.
"""
import argparse, csv, json, re
from pathlib import Path
import numpy as np

SAMPLE = """UNIT METER KN
JOINT COORDINATES
1 0 0 0; 2 4 0 0; 3 2 3 0
MEMBER INCIDENCES
1 1 3; 2 2 3; 3 1 2
MEMBER PROPERTY
1 TO 3 PRIS AX 0.003
SUPPORTS
1 FIXED; 2 FIXED BUT FX
PARAMETER 1
CODE CANADIAN
FYLD 350000 ALL
FINISH
"""

def parse(text):
    model = dict(nodes={}, members={}, areas={}, supports={}, audit=[], units=None)
    section = None
    for line in text.splitlines():
        line = line.strip().upper()
        if not line or line.startswith("*"):
            continue
        if line.startswith("UNIT "):
            model["units"] = line
            continue
        if line in ("JOINT COORDINATES","MEMBER INCIDENCES","MEMBER PROPERTY","SUPPORTS"):
            section = line
            continue
        if line.startswith(("PARAMETER","FINISH","LOAD","PERFORM","CONSTANTS")):
            section = None
        for item in line.split(";"):
            t = item.split()
            if not t: continue
            try:
                if section == "JOINT COORDINATES" and len(t)==4:
                    key=int(t[0]); assert key not in model["nodes"]
                    model["nodes"][key]=list(map(float,t[1:]))
                elif section == "MEMBER INCIDENCES" and len(t)==3:
                    key=int(t[0]); assert key not in model["members"]
                    model["members"][key]=list(map(int,t[1:]))
                elif section == "MEMBER PROPERTY" and "PRIS" in t and "AX" in t:
                    i=t.index("PRIS"); ids=t[:i]
                    if len(ids)==3 and ids[1]=="TO":
                        ids=range(int(ids[0]),int(ids[2])+1)
                    for key in ids: model["areas"][int(key)]=float(t[t.index("AX")+1])
                elif section=="SUPPORTS" and t[1:]==["FIXED"]:
                    model["supports"][int(t[0])]=[0,1,2]
                elif section=="SUPPORTS" and t[1:]==["FIXED","BUT","FX"]:
                    model["supports"][int(t[0])]=[1,2]
                else: model["audit"].append(item.strip())
            except (ValueError,IndexError,AssertionError):
                raise ValueError("Invalid record: "+item)
    if model["units"]!="UNIT METER KN":
        raise ValueError("Only UNIT METER KN is supported.")
    for m,(a,b) in model["members"].items():
        if a not in model["nodes"] or b not in model["nodes"] or a==b:
            raise ValueError(f"Invalid connectivity {m}")
        if model["areas"].get(m,0)<=0: raise ValueError(f"Missing area {m}")
    return model

def solve_truss(model,loads, modulus=2e8):
    ids=sorted(model["nodes"]); idx={n:i for i,n in enumerate(ids)}
    K=np.zeros((3*len(ids),)*2); f=np.zeros(len(K)); data={}
    for m,(a,b) in model["members"].items():
        v=np.subtract(model["nodes"][b],model["nodes"][a]); L=np.linalg.norm(v)
        if L<=0: raise ValueError("Zero-length member")
        direction=v/L; dofs=np.r_[np.arange(3)+3*idx[a],np.arange(3)+3*idx[b]]
        q=np.r_[-direction,direction]; ea=modulus*model["areas"][m]
        K[np.ix_(dofs,dofs)]+=ea/L*np.outer(q,q); data[m]=(dofs,q,ea/L)
    for n,load in loads.items(): f[3*idx[n]:3*idx[n]+3]=load
    fixed={3*idx[n]+d for n,ds in model["supports"].items() for d in ds}
    # All out-of-plane DOFs must be restrained for the planar demo.
    if all(abs(model["nodes"][n][2])<1e-12 for n in ids): fixed.update(3*i+2 for i in range(len(ids)))
    free=sorted(set(range(len(K)))-fixed); u=np.zeros(len(K))
    u[free]=np.linalg.solve(K[np.ix_(free,free)],f[free])
    r=K@u-f
    assert np.linalg.norm(r[free])<1e-7*max(1,np.linalg.norm(f))
    return {"displacements_m":dict(zip(ids,u.reshape(-1,3).tolist())),
            "reactions_kN":dict(zip(ids,r.reshape(-1,3).tolist())),
            "axial_kN":{m:float(k*q@u[d]) for m,(d,q,k) in data.items()}}

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--staad",type=Path)
    ap.add_argument("--out",type=Path,default=Path("frame_results"))
    args=ap.parse_args(); args.out.mkdir(parents=True,exist_ok=True)
    model=parse(args.staad.read_text() if args.staad else SAMPLE)
    (args.out/"model.json").write_text(json.dumps(model,indent=2))
    for name,header,rows in [
        ("nodes",["id","x_m","y_m","z_m"],[[i,*v] for i,v in model["nodes"].items()]),
        ("members",["id","start","end","area_m2"],[[i,*v,model["areas"][i]] for i,v in model["members"].items()])]:
        with (args.out/(name+".csv")).open("w",newline="") as f:
            w=csv.writer(f);w.writerow(header);w.writerows(rows)
    if not args.staad:
        result=solve_truss(model,{3:[0,-100,0]})
        assert abs(result["reactions_kN"][1][1]-50)<1e-8
        assert abs(result["reactions_kN"][2][1]-50)<1e-8
        assert abs(result["axial_kN"][1]+100*np.sqrt(13)/6)<1e-8
        (args.out/"verification.json").write_text(json.dumps(result,indent=2))
    print("Unsupported records retained for review:",model["audit"])

if __name__=="__main__" and "--advanced" not in __import__("sys").argv: main()


# ---------------- Plane frame engine and interchange audit (v2) ----------------
# SI conventions: kN, m, radians. Local x follows member i -> j.
# Positive local transverse load and local y follow the CCW normal.
from dataclasses import dataclass
from collections import defaultdict

@dataclass(frozen=True)
class Section:
    E: float
    A: float
    I: float

def frame_element(p, q, sec):
    dx,dy=np.subtract(q,p); L=float(np.hypot(dx,dy))
    if L<=1e-10 or min(sec.E,sec.A,sec.I)<=0:
        raise ValueError("Invalid frame member or section")
    c,s=dx/L,dy/L
    R=np.array([[c,s,0],[-s,c,0],[0,0,1.]])
    T=np.zeros((6,6)); T[:3,:3]=R; T[3:,3:]=R
    k=np.zeros((6,6)); axial=sec.E*sec.A/L
    k[np.ix_([0,3],[0,3])]=axial*np.array([[1,-1],[-1,1]])
    b=sec.E*sec.I/L**3
    k[np.ix_([1,2,4,5],[1,2,4,5])]=b*np.array([
        [12,6*L,-12,6*L],[6*L,4*L**2,-6*L,2*L**2],
        [-12,-6*L,12,-6*L],[6*L,2*L**2,-6*L,4*L**2]])
    return L,T,k

def consistent_load(L,qx,qy):
    return np.array([qx*L/2,qy*L/2,qy*L**2/12,qx*L/2,qy*L/2,-qy*L**2/12])

def condensed_release(k,f,releases):
    # Static condensation: released element DOFs are internal, not constrained
    # to the corresponding joint rotations.
    r=sorted(set(releases)); a=sorted(set(range(6))-set(r))
    if any(i not in (2,5) for i in r):raise ValueError("Only end rotational releases supported")
    if not r:return k.copy(),f.copy(),a,r
    inv=np.linalg.solve(k[np.ix_(r,r)],k[np.ix_(r,a)])
    kc=np.zeros_like(k);fc=np.zeros_like(f)
    kc[np.ix_(a,a)]=k[np.ix_(a,a)]-k[np.ix_(a,r)]@inv
    fc[a]=f[a]-k[np.ix_(a,r)]@np.linalg.solve(k[np.ix_(r,r)],f[r])
    return kc,fc,a,r

def analyze_frame(model, case):
    nodes={str(n):np.asarray(x,float) for n,x in model["nodes"].items()}
    ids=list(nodes); ix={n:i for i,n in enumerate(ids)}
    nd=3*len(nodes); K=np.zeros((nd,nd)); F=np.zeros(nd)
    meta={}; eq=np.zeros(3)
    for n,load in case.get("nodal",{}).items():
        v=np.asarray(load,float)
        if v.shape!=(3,):raise ValueError("Nodal force must be Fx,Fy,M")
        F[3*ix[str(n)]:3*ix[str(n)]+3]+=v
    for m,e in model["elements"].items():
        a,b=map(str,e["ends"])
        section=Section(**model["sections"][e["section"]])
        L,T,k=frame_element(nodes[a],nodes[b],section)
        d=np.r_[np.arange(3)+3*ix[a],np.arange(3)+3*ix[b]]
        qx,qy=case.get("uniform_local",{}).get(m,[0.,0.])
        f=consistent_load(L,qx,qy); kc,fc,active,released=condensed_release(k,f,e.get("releases",[]))
        K[np.ix_(d,d)]+=T.T@kc@T; F[d]+=T.T@fc
        meta[m]=(L,T,k,f,d,active,released,qx,qy,section)
    fixed=set()
    for n,ds in model["supports"].items():
        for i in ds:
            if i not in (0,1,2):raise ValueError("Support DOF must be 0,1,2")
            fixed.add(3*ix[str(n)]+i)
    inactive=set(np.flatnonzero(np.max(abs(K),axis=1)<1e-10))
    if any(abs(F[i])>1e-9 for i in inactive-fixed):raise ValueError("Loaded mechanism")
    free=sorted(set(range(nd))-fixed-inactive)
    U=np.zeros(nd)
    if free:
        kff=K[np.ix_(free,free)]
        if np.linalg.eigvalsh(kff)[0]<1e-12*np.linalg.norm(kff,2):
            raise ValueError("Mechanism or ill-conditioned model")
        U[free]=np.linalg.solve(kff,F[free])
    R=K@U-F
    if np.linalg.norm(R[free])>1e-7*max(1,np.linalg.norm(F)):
        raise RuntimeError("Equilibrium residual")
    # Recover local end forces and section diagrams using distributed loads.
    members={}
    for m,(L,T,k,f,d,a,r,qx,qy,sec) in meta.items():
        u=T@U[d]
        if r:u[r]=np.linalg.solve(k[np.ix_(r,r)],f[r]-k[np.ix_(r,a)]@u[a])
        end=k@u-f
        x=np.linspace(0,L,81)
        N=-end[0]-qx*x
        V=-end[1]-qy*x
        M=-end[2]+end[1]*x+qy*x*x/2
        if r and max(abs(end[r]))>1e-6:raise RuntimeError("Release equilibrium")
        members[m]={"local_end_forces":end.tolist(),"local_end_displacements":u.tolist(),
                    "x_m":x.tolist(),"N_kN":N.tolist(),"V_kN":V.tolist(),"M_kNm":M.tolist(),
                    "max_abs_moment_kNm":float(np.max(abs(M)))}
    forces=(F+R).reshape(-1,3)
    total=forces.sum(axis=0)
    total[2]+=sum(nodes[n][0]*forces[i,1]-nodes[n][1]*forces[i,0] for i,n in enumerate(ids))
    if np.max(abs(total))>1e-6*max(1,np.linalg.norm(F)):raise RuntimeError("Global equilibrium failed")
    return {"displacement":dict(zip(ids,U.reshape(-1,3).tolist())),
            "reaction":dict(zip(ids,R.reshape(-1,3).tolist())),"members":members,
            "global_equilibrium":total.tolist()}

def combine_cases(cases, factors):
    out={"nodal":{},"uniform_local":{}}
    for case,fac in factors.items():
        for key in out:
            for ident,v in cases[case].get(key,{}).items():
                out[key][ident]=(np.asarray(out[key].get(ident,np.zeros(len(v))))+fac*np.asarray(v)).tolist()
    return out

def frame_demo():
    return {"nodes":{"1":[0,0],"2":[0,4],"3":[6,4],"4":[6,0]},
            "sections":{"column":{"E":2e8,"A":.018,"I":.00022},
                        "beam":{"E":2e8,"A":.015,"I":.00018}},
            "elements":{"C1":{"ends":["1","2"],"section":"column"},
                        "B1":{"ends":["2","3"],"section":"beam"},
                        "C2":{"ends":["4","3"],"section":"column"}},
            "supports":{"1":[0,1,2],"4":[0,1,2]},
            "cases":{"D":{"uniform_local":{"B1":[0,-18]}},"L":{"uniform_local":{"B1":[0,-12]}},
                     "W":{"nodal":{"2":[35,0,0],"3":[35,0,0]}}},
            "combinations":{"ULS_gravity":{"D":1.25,"L":1.5},
                            "illustrative_lateral":{"D":1.25,"W":1.4,"L":.5}}}

def frame_benchmarks():
    E,I,L,P,w=2e8,.0002,6.,100.,10.
    sec={"E":E,"A":.02,"I":I}
    m={"nodes":{"1":[0,0],"2":[L,0]},"sections":{"s":sec},
       "elements":{"m":{"ends":["1","2"],"section":"s"}},"supports":{"1":[0,1,2]}}
    r=analyze_frame(m,{"nodal":{"2":[0,-P,0]}})
    exact=-P*L**3/(3*E*I)
    assert np.isclose(r["displacement"]["2"][1],exact,rtol=1e-9)
    assert np.isclose(r["reaction"]["1"][2],P*L)
    m["supports"]={"1":[0,1],"2":[1]};m["elements"]["m"]["releases"]=[2,5]
    r2=analyze_frame(m,{"uniform_local":{"m":[0,-w]}})
    assert np.isclose(r2["reaction"]["1"][1],w*L/2)
    assert np.isclose(r2["members"]["m"]["max_abs_moment_kNm"],w*L**2/8)
    assert np.max(abs(np.array(r2["members"]["m"]["local_end_forces"])[[2,5]]))<1e-8
    return {"cantilever_tip_m":exact,"simply_supported_max_kNm":w*L**2/8}

def advanced_frame(model,out):
    out.mkdir(parents=True,exist_ok=True); tests=frame_benchmarks()
    cases=model["cases"]; runs={n:analyze_frame(model,c) for n,c in cases.items()}
    for n,f in model.get("combinations",{}).items():runs[n]=analyze_frame(model,combine_cases(cases,f))
    envelope={m:max((v["members"][m]["max_abs_moment_kNm"],name) for name,v in runs.items()) for m in model["elements"]}
    (out/"frame_analysis.json").write_text(json.dumps({"benchmarks":tests,"results":runs,"moment_envelope":envelope},indent=2))
    # Export portable, explicit joint/member/section/support/load tables.
    # These are neutral mapping inputs, not vendor-native files.
    for key in ("nodes","elements","sections","supports","cases","combinations"):
        (out/(key+".json")).write_text(json.dumps(model.get(key,{}),indent=2))
    with (out/"member_envelope.csv").open("w",newline="") as f:
        w=csv.writer(f);w.writerow(["member","max_abs_moment_kNm","governing_case"])
        w.writerows([m,*v] for m,v in envelope.items())
    (out/"input_model.json").write_text(json.dumps(model,indent=2))
    print("Advanced frame benchmarks passed:",tests)

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path)
    p.add_argument("--out",type=Path,default=Path("frame_results"))
    a,_=p.parse_known_args()
    advanced_frame(json.loads(a.config.read_text()) if a.config else frame_demo(),a.out/"advanced")

if __name__=="__main__":advanced_cli()
