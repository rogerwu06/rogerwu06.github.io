"""Generate a self-contained HTML report from the verified synthetic outputs.

Uses standard-library SVG charts; no network, dashboard dependencies or remote assets.
"""
import csv
import html
import json
import math
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
def load(p):return json.loads((ROOT/p).read_text())
def records(p):
    with (ROOT/p).open() as f:return list(csv.DictReader(f))
def escape(x):return html.escape(str(x))

def svg_plot(series,xlabel,ylabel,width=760,height=310):
    # Each series is (name,color,[(x,y),...]).
    pts=[p for _,_,s in series for p in s if all(math.isfinite(v) for v in p)]
    if not pts:return "<p>No plot data.</p>"
    xmin,xmax=min(p[0] for p in pts),max(p[0] for p in pts)
    ymin,ymax=min(p[1] for p in pts),max(p[1] for p in pts)
    if xmin==xmax:xmax+=1
    if ymin==ymax:ymax+=1
    dy=(ymax-ymin)*.06;ymin-=dy;ymax+=dy
    x0,x1,y0,y1=77,width-24,height-67,23
    X=lambda x:x0+(x-xmin)/(xmax-xmin)*(x1-x0)
    Y=lambda y:y0-(y-ymin)/(ymax-ymin)*(y0-y1)
    s=[f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{escape(ylabel)} versus {escape(xlabel)}">']
    for i in range(6):
        v=ymin+(ymax-ymin)*i/5;yy=Y(v)
        s.append(f'<line x1="{x0}" x2="{x1}" y1="{yy:.2f}" y2="{yy:.2f}" stroke="#d9e1e7"/>')
        s.append(f'<text x="{x0-9}" y="{yy+4:.2f}" text-anchor="end">{v:.3g}</text>')
        u=xmin+(xmax-xmin)*i/5;xx=X(u)
        s.append(f'<text x="{xx:.2f}" y="{y0+18}" text-anchor="middle">{u:.3g}</text>')
    s.append(f'<path d="M {x0} {y1} V {y0} H {x1}" fill="none" stroke="#536678"/>')
    s.append(f'<text x="{(x0+x1)/2}" y="{y0+37}" text-anchor="middle">{escape(xlabel)}</text>')
    s.append(f'<text transform="translate(16 {(y0+y1)/2}) rotate(-90)" text-anchor="middle">{escape(ylabel)}</text>')
    for i,(name,col,p) in enumerate(series):
        pp=" ".join(f"{X(x):.2f},{Y(y):.2f}" for x,y in p if math.isfinite(x) and math.isfinite(y))
        s.append(f'<polyline points="{pp}" fill="none" stroke="{col}" stroke-width="2.1" stroke-linejoin="round"/>')
        lx=x0+i*(x1-x0)/max(1,len(series))
        s.append(f'<line x1="{lx}" x2="{lx+15}" y1="{height-11}" y2="{height-11}" stroke="{col}" stroke-width="3"/>')
        s.append(f'<text x="{lx+20}" y="{height-7}">{escape(name)}</text>')
    return "".join(s)+"</svg>"

def table(headers,rows):
    return "<table><thead><tr>"+"".join("<th>"+escape(x)+"</th>" for x in headers)+"</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+escape(x)+"</td>" for x in row)+"</tr>" for row in rows)+"</tbody></table>"

def section(name,desc,chart="",tbl=""):
    return f'<section><h2>{escape(name)}</h2><p>{escape(desc)}</p>{chart}{tbl}</section>'

def main():
    out=[]
    d=load("frame_results/advanced/frame_analysis.json")
    case=next(iter(d["results"].values()))
    m=case["members"]
    chart=svg_plot([(k,c,list(zip(v["x_m"],v["M_kNm"]))) for (k,v),c in zip(m.items(),["#205a86","#a25131","#37766a"])],"Member station (m)","Bending moment (kN·m)")
    out.append(section("01 / Structural frame analysis","Linear plane frame, load combinations and section-force recovery. The diagrams show the first sample load case.",chart,table(["Member","Max |M| (kN·m)","Governing case"],[(k,f"{v[0]:.2f}",v[1]) for k,v in d["moment_envelope"].items()])))
    d=load("controls_results/advanced/analysis.json")
    rows=records("controls_results/advanced/recommended_trials.csv")
    durations=sorted(float(r["days"]) for r in rows)
    chart=svg_plot([("Empirical CDF","#205a86",[(x,(i+1)/len(durations)) for i,x in enumerate(durations)])],"Completion time (days)","Probability")
    out.append(section("02 / Project controls","Resource-constrained schedule and crash alternatives with correlated duration and cost uncertainty.",chart,table(["Crash selection","P90 days","P90 cost (kCAD)","Joint success"],[(", ".join(x["crashed"]) or "None",f'{x["P90_days"]:.2f}',f'{x["P90_cost_kCAD"]:.1f}',f'{100*x["joint_success"]:.1f}%') for x in d["finalists"]])))
    d=load("ssi_results/advanced/summary.json")
    series=[]
    for i,c in enumerate(["#205a86","#a25131","#37766a"]):
        r=records(f"ssi_results/advanced/history_{i}.csv")
        series.append((f"Soil {i+1}",c,[(float(v["time_s"]),1000*(float(v["u_structure_m"])-float(v["u_foundation_m"]))) for v in r[::4]]))
    out.append(section("03 / Nonlinear soil–structure interaction","Newmark–Newton response under synthetic ground motion. Soil stiffness and yield force vary by case.",svg_plot(series,"Time (s)","Relative drift (mm)"),table(["Soil stiffness (MN/m)","Peak drift (mm)","Plastic energy (J)","Energy error"],[(f'{r["stiffness"]/1e6:.1f}',f'{r["peak_drift_m"]*1000:.2f}',f'{r["plastic_dissipation_J"]:.0f}',f'{100*r["energy_balance_relative"]:.2f}%') for r in d["cases"]])))
    d=load("pump_results/advanced/station_dispatch.json")
    r=d["dispatch"]
    out.append(section("04 / Pump station dispatch","Synthetic digitized pump curves and parallel-pipe hydraulic losses; uncertain static head, density and viscosity.",svg_plot([("Dispatch","#205a86",[(x["nominal_flow_m3_s"]*1000,x["shaft_kW"]) for x in sorted(r,key=lambda x:x["nominal_flow_m3_s"])])],"Flow (L/s)","Shaft power (kW)"),table(["Duty","Speed ratios","Flow (L/s)","Power (kW)","Pass fraction"],[(x["duty"],x["speeds"],f'{1000*x["nominal_flow_m3_s"]:.2f}',f'{x["shaft_kW"]:.2f}',f'{100*x["scenario_pass_fraction"]:.1f}%') for x in r])))
    r=records("piping_results/advanced/network_comparison.csv")
    series=[]
    for case,c in zip(("sustained","thermal","operating"),("#205a86","#a25131","#37766a")):
        points=sorted((float(x["model"].split("_")[-1]),float(x["peak_VM_MPa"])) for x in r if x["case"]==case)
        series.append((case,c,points))
    out.append(section("05 / Piping flexibility","Elastic pressure, gravity and thermal expansion of four routed pipe networks. This is not a B31.3 compliance calculation.",svg_plot(series,"Spool offset (m)","Peak elastic VM (MPa)")))
    r=records("process_results/advanced/separator_sensitivity.csv")
    series=[]
    for pressure,c in zip(sorted({float(x["stage2_P_MPa"]) for x in r}),("#205a86","#a25131","#37766a","#795781")):
        series.append((f"{pressure:g} MPa",c,sorted((float(x["stage2_T_K"]),100*float(x["C3plus_recovery"])) for x in r if float(x["stage2_P_MPa"])==pressure)))
    out.append(section("06 / Two-stage hydrocarbon separation","Peng–Robinson equilibrium with simplified enthalpy. Temperature and second-stage pressure affect C3+ recovery.",svg_plot(series,"Second-stage temperature (K)","C3+ molar recovery (%)")))
    r=records("production_results/advanced/forecast_bands.csv");d=load("production_results/advanced/report.json")
    series=[(key,c,[(float(v["month"]),float(v[key])) for v in r]) for key,c in (("P10_rate","#a25131"),("P50_rate","#205a86"),("P90_rate","#37766a"))]
    out.append(section("07 / Production and economics","Chronological model selection, residual bootstrap and simulated prices. Input well history is synthetic.",svg_plot(series,"Month","Forecast rate (bbl/day)"),table(["Metric","Result"],[("Selected decline model",d["selected_model"]),("Holdout MAPE",f'{100*d["holdout_MAPE"]:.2f}%'),("Probability positive NPV",f'{100*d["probability_positive_NPV"]:.1f}%')])))
    doc='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Engineering laboratory | Computational studies</title>
<style>body{font-family:system-ui,sans-serif;color:#203243;background:#f4f6f8;margin:0}main{max-width:900px;margin:auto;padding:30px 20px}h1{font-size:2rem;margin:5px 0}h2{font-size:1.3rem;margin:0}p{line-height:1.55;color:#4d6072}section{background:white;border:1px solid #dbe2e8;border-radius:8px;margin:20px 0;padding:20px}svg{width:100%;height:auto;font-size:11px;fill:#435668}table{border-collapse:collapse;width:100%;font-size:.86rem}th,td{padding:8px;text-align:left;border-bottom:1px solid #dbe2e8}th{background:#eef3f7}header{border-bottom:2px solid #203243;padding-bottom:15px}.note{font-size:.85rem}</style><main><header><div>ENGINEERING COMPUTATIONAL LABORATORY</div><h1>Seven numerical studies</h1><p>Reproducible demonstration results generated by the verification workflow.</p><p class="note">Synthetic inputs only. Independent educational implementations, not licensed design tools or evidence of field accuracy. Review each project's limitations.</p></header>'''+''.join(out)+"</main></html>"
    (ROOT/"engineering_results.html").write_text(doc)
    print("Wrote engineering_results.html")

if __name__=="__main__":main()
