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

if __name__=="__main__": main()
