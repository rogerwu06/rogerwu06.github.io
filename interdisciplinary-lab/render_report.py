"""Self-contained static report generated from actual experiment output."""
import csv
import html
import json
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent
def read(p):return json.loads((ROOT/p).read_text())
def csvrows(p):
    with (ROOT/p).open() as f:return list(csv.DictReader(f))
def esc(s):return html.escape(str(s))
def money(v):return f"{v:,.2f}"
def table(cols,rows):
    return "<table><thead><tr>"+"".join("<th>"+esc(c)+"</th>" for c in cols)+"</tr></thead><tbody>"+"".join("<tr>"+"".join("<td>"+esc(c)+"</td>" for c in r)+"</tr>" for r in rows)+"</tbody></table>"
def plot(series,xlabel,ylabel,scatter=False,zero=False):
    colors=["#225c83","#b36436","#388475","#846690"]
    pts=[(float(x),float(y)) for _,p in series for x,y in p if np.isfinite(x) and np.isfinite(y)]
    if not pts:return "<p>No data.</p>"
    xlo,xhi=min(x for x,y in pts),max(x for x,y in pts)
    ylo,yhi=min(y for x,y in pts),max(y for x,y in pts)
    if zero:ylo=min(0,ylo)
    if xhi==xlo:xhi+=1
    if yhi==ylo:yhi+=1
    W,H=760,330;left,right,top,bottom=87,732,22,250
    X=lambda x:left+(x-xlo)/(xhi-xlo)*(right-left)
    Y=lambda y:bottom-(y-ylo)/(yhi-ylo)*(bottom-top)
    parts=[f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{esc(ylabel)} vs {esc(xlabel)}">']
    for i in range(6):
        y=ylo+(yhi-ylo)*i/5;yy=Y(y);x=xlo+(xhi-xlo)*i/5;xx=X(x)
        parts.append(f'<line x1="{left}" x2="{right}" y1="{yy}" y2="{yy}" stroke="#dfe5e8"/><text x="{left-8}" y="{yy+4}" text-anchor="end">{y:.3g}</text><text x="{xx}" y="{bottom+20}" text-anchor="middle">{x:.3g}</text>')
    parts.append(f'<path d="M {left} {top} V {bottom} H {right}" stroke="#637786" fill="none"/><text x="{(left+right)/2}" y="{bottom+44}" text-anchor="middle">{esc(xlabel)}</text><text transform="translate(19 {(top+bottom)/2}) rotate(-90)" text-anchor="middle">{esc(ylabel)}</text>')
    for i,(name,points) in enumerate(series):
        c=colors[i%len(colors)]
        if scatter:
            parts.extend(f'<circle cx="{X(x):.2f}" cy="{Y(y):.2f}" r="2.6" fill="{c}" opacity=".55"/>' for x,y in points)
        else:
            parts.append('<polyline fill="none" stroke="'+c+'" stroke-width="2.3" points="'+" ".join(f"{X(x):.2f},{Y(y):.2f}" for x,y in points)+'"/>')
        lx=left+i*(right-left)/max(1,len(series))
        parts.append(f'<rect x="{lx}" y="{H-17}" width="11" height="11" fill="{c}"/><text x="{lx+16}" y="{H-7}">{esc(name)}</text>')
    return "".join(parts)+"</svg>"
def section(title,description,body):
    return f"<section><h2>{esc(title)}</h2><p>{esc(description)}</p>{body}</section>"
def main():
    s=read("seismic_results/summary.json");b=read("bridge_results/summary.json")
    rows=csvrows("seismic_results/heldout_predictions.csv")
    held=[(float(r["actual_drift"])*100,float(r["predicted_drift"])*100) for r in rows]
    opts=csvrows("seismic_results/retrofit_frontier.csv")
    front=[(float(r["capital_mCAD"]),float(r["ES95_mCAD"])) for r in opts]
    body=section("01 / Structural ML validation","ExtraTrees trained on nonlinear structural simulations; building groups are disjoint across training, calibration and test.",
      table(["Metric","Result"],[("Test building groups",s["ML"]["test_buildings"]),("Held-out drift MAE",f'{100*s["ML"]["heldout_drift_MAE"]:.3f} percentage points'),("Group interval coverage",f'{100*s["ML"]["heldout_group_coverage"]:.1f}%'),("Time-step error",f'{100*s["verification"]["time_step_relative_error"]:.2f}%')])+plot([("Held-out prediction",held)],"Direct peak drift (%)","Predicted peak drift (%)",True,True))
    body+=section("02 / Seismic finance and retrofit portfolio","Annual simulated loss distributions, expected shortfall and discounted retrofit economics. Portfolio scenarios are synthetic, not forecasts.",
      table(["Metric","Baseline","Selected retrofit"],[(k,money(s["baseline"][field]),money(s["best"][field])) for k,field in [("Capital (CAD M)","capital_mCAD"),("Annual mean loss (CAD M)","mean_mCAD"),("ES95 (CAD M)","ES95_mCAD"),("Risk-adjusted cost (CAD M)","risk_adjusted_cost_mCAD")]])+plot([("Feasible portfolios",front)],"Retrofit capital (CAD M)","Annual ES95 loss (CAD M)",True))
    r=b["heldout_true_model_policies"]
    body+=section("03 / Bridge reinforcement learning","Fitted Q-learning policy compared with exact finite-horizon dynamic programming and condition-triggered maintenance on independent simulated paths.",
      table(["Policy","Mean PV (kCAD)","ES95 (kCAD)","Critical bridge-years"],[(k,money(v["expected_PV_kCAD"]),money(v["ES95_PV_kCAD"]),money(v["mean_critical_bridge_years"])) for k,v in r.items()])+table(["Benchmark","Result"],[("States",b["state_count"]),("Sampled transitions",b["training_transition_draws"]),("Gap vs exact DP",f'{100*b["learned_policy_relative_gap"]:.3f}%'),("Evaluation paths",b["evaluation_paths"])]))
    traj=csvrows("bridge_results/trajectories.csv")
    ss=[(name,[(int(x["year"]),float(x["mean_condition"])) for x in traj if x["policy"]==name]) for name in r]
    f=csvrows("bridge_results/capital_frontier.csv")
    body+=section("04 / Infrastructure capital frontier","Condition evolves under each maintenance policy. Capital budgets are varied to show discounted cost trade-offs; a condition grade is not a structural failure probability.",
      plot(ss,"Year","Average condition grade")+plot([("Exact policy",[(float(x["annual_budget_kCAD"]),float(x["expected_PV_kCAD"])) for x in f])],"Annual budget (kCAD)","Expected lifecycle PV (kCAD)"))
    (ROOT/"results.html").write_text("""<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Engineering risk and capital allocation</title><style>body{margin:0;background:#eef2f4;color:#172f40;font:15px/1.5 system-ui,sans-serif}main{max-width:1000px;margin:auto;padding:32px 18px}header{border-bottom:3px solid #274b65;padding-bottom:16px}h1{font-size:2rem;margin:8px 0}h2{margin:0;font-size:1.35rem}section{background:white;border:1px solid #d7e1e7;border-radius:9px;padding:22px;margin:20px 0}p{color:#486170}svg{width:100%;height:auto;font:11px system-ui;fill:#415b6b}table{width:100%;border-collapse:collapse;font-size:.88rem}td,th{text-align:left;border-bottom:1px solid #e0e6e9;padding:8px}th{background:#eef4f6}.kicker{letter-spacing:.08em;color:#466779;font-size:.8rem}</style><main><header><div class="kicker">COMPUTATIONAL ENGINEERING & FINANCE</div><h1>Infrastructure risk and capital allocation</h1><p>Numerical demonstrations: nonlinear structural dynamics, machine learning, reinforcement learning and discounted financial decision models.</p><p>All inputs are synthetic. Not a real-world investment or engineering assessment.</p></header>"""+body+"</main></html>")
    print("Wrote results.html")
if __name__=="__main__":main()
