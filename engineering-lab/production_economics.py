"""Arps decline with holdout validation, residual bootstrap and discounted cash flow.
Comparable: khb-git/decline-curve-analysis, bolleddupraveen/oil-gas-economics-dca.
CSV columns month,rate_bbl_day; sample is synthetic, not AER data.
"""
import argparse,json
from pathlib import Path
import numpy as np
from scipy.optimize import least_squares,brentq

def arps(t,qi,d,b):
    t=np.asarray(t)
    if b<1e-7:return qi*np.exp(-d*t)
    return qi*np.exp(-np.log1p(b*d*t)/b)

def fit(t,q):
    res=least_squares(lambda x:np.log(arps(t,*x))-np.log(q),
                      [q[0],.10,.6],bounds=([1e-5,.00001,0],[1e7,2.,1.5]),loss="soft_l1",f_scale=.1)
    if not res.success:raise RuntimeError(res.message)
    return res.x

def forecast(t,pars,terminal=.008):
    qi,d,b=pars
    switch=max(0.,(d/terminal-1)/(b*d)) if b>1e-7 else float("inf")
    return np.where(t>switch,arps(switch,*pars)*np.exp(-terminal*np.maximum(t-switch,0)) if np.isfinite(switch) else 0,arps(t,*pars))

def cashflow(q,price,capex=4e6,opex=22.,fixed=18000.,royalty=.12,annual_discount=.10):
    volume=q*30.4375; cash=volume*(price*(1-royalty)-opex)-fixed
    # Shut in after the first nonpositive operating cash flow.
    stop=np.flatnonzero(cash<=0); end=int(stop[0]) if len(stop) else len(cash)
    cash=cash[:end]; vol=volume[:end]
    discount=(1+annual_discount)**(np.arange(1,end+1)/12)
    return float(np.sum(cash/discount)-capex),float(vol.sum()),end

def run(t,q,trials=150):
    if len(t)<18 or np.any(q<=0) or np.any(np.diff(t)<=0):raise ValueError("Need 18+ increasing months, positive rates")
    cut=int(len(t)*.8); hold=fit(t[:cut],q[:cut]); pred=arps(t[cut:],*hold)
    mape=float(np.mean(abs(pred/q[cut:]-1)))
    pars=fit(t,q); residual=np.log(q/arps(t,*pars))
    horizon=t[-1]+np.arange(1,241); rates=forecast(horizon,pars)
    npv,volume,months=cashflow(rates,75.)
    rng=np.random.default_rng(42); draws=[]
    for _ in range(trials):
        qstar=arps(t,*pars)*np.exp(rng.choice(residual,len(t),replace=True))
        p=fit(t,qstar); value,recovery,_=cashflow(forecast(horizon,p),75.)
        draws.append((value,recovery))
    p10,p50,p90=np.percentile(draws,[10,50,90],axis=0)
    try:breakeven=brentq(lambda price:cashflow(rates,price)[0],0,500)
    except ValueError:breakeven=None
    assert arps(0,100,.1,.5)==100
    assert np.all(np.diff(rates)<=1e-8)
    report=dict(qi_bbl_day=pars[0],decline_per_month=pars[1],b=pars[2],holdout_MAPE=mape,
                forward_NPV_CAD=npv,forward_economic_recovery_bbl=volume,economic_months=months,
                breakeven_CAD_bbl=breakeven,bootstrap_low=p10.tolist(),bootstrap_median=p50.tolist(),bootstrap_high=p90.tolist(),
                quantile_order="ordinary ascending percentiles; not certified reserves")
    return report,np.column_stack((horizon,rates))

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--csv",type=Path);p.add_argument("--out",type=Path,default=Path("production_results"));a=p.parse_args()
    if a.csv:
        data=np.genfromtxt(a.csv,delimiter=",",names=True);t=data["month"];q=data["rate_bbl_day"];t=t-t[0]
    else:
        t=np.arange(48.);q=arps(t,1100,.13,.7)*np.exp(np.random.default_rng(5).normal(0,.055,len(t)))
    a.out.mkdir(parents=True,exist_ok=True);r,f=run(t,q)
    (a.out/"summary.json").write_text(json.dumps(r,indent=2))
    np.savetxt(a.out/"forecast.csv",f,delimiter=",",header="month,rate_bbl_day",comments="")
    print(json.dumps(r,indent=2))
