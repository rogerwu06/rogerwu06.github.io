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

if __name__=="__main__" and "--advanced" not in __import__("sys").argv:
    p=argparse.ArgumentParser();p.add_argument("--csv",type=Path);p.add_argument("--out",type=Path,default=Path("production_results"));a=p.parse_args()
    if a.csv:
        data=np.genfromtxt(a.csv,delimiter=",",names=True);t=data["month"];q=data["rate_bbl_day"];t=t-t[0]
    else:
        t=np.arange(48.);q=arps(t,1100,.13,.7)*np.exp(np.random.default_rng(5).normal(0,.055,len(t)))
    a.out.mkdir(parents=True,exist_ok=True);r,f=run(t,q)
    (a.out/"summary.json").write_text(json.dumps(r,indent=2))
    np.savetxt(a.out/"forecast.csv",f,delimiter=",",header="month,rate_bbl_day",comments="")
    print(json.dumps(r,indent=2))


# ---------------- Multi-model decline selection and stochastic economics ----------------
import csv

MODELS=("exponential","hyperbolic","harmonic","stretched")
def rate_model(t,p,kind):
    t=np.asarray(t,float);qi,d=p[:2]
    if kind=="exponential":return qi*np.exp(-d*t)
    if kind=="hyperbolic":return arps(t,qi,d,p[2])
    if kind=="harmonic":return qi/(1+d*t)
    if kind=="stretched":return qi*np.exp(-(d*np.maximum(t,0))**p[2])
    raise ValueError(kind)

def calibrate(t,q,kind):
    if kind=="hyperbolic":guess=[q[0],.1,.7];bounds=([1e-4,1e-5,.001],[1e8,3,1.5])
    elif kind=="stretched":guess=[q[0],.1,.75];bounds=([1e-4,1e-5,.2],[1e8,3,1.5])
    else:guess=[q[0],.1];bounds=([1e-4,1e-5],[1e8,3])
    r=least_squares(lambda p:np.log(np.maximum(rate_model(t,p,kind),1e-100))-np.log(q),
                    guess,bounds=bounds,loss="soft_l1",f_scale=.08,max_nfev=1000)
    if not r.success:raise RuntimeError(r.message)
    return r.x

def select_model(t,q):
    # Expanding-window validation: reserve final 20% as untouched test set.
    cut=int(len(t)*.8);train_t,train_q=t[:cut],q[:cut];h=max(2,cut//8)
    candidates=[]
    for kind in MODELS:
        scores=[]
        for end in range(max(12,cut//2),cut-h+1,h):
            p=calibrate(train_t[:end],train_q[:end],kind)
            pred=rate_model(train_t[end:end+h],p,kind)
            scores.extend(abs(np.log(pred/train_q[end:end+h])))
        p=calibrate(train_t,train_q,kind)
        e=np.log(rate_model(train_t,p,kind)/train_q);n=len(e);k=len(p)
        aicc=n*np.log(max(1e-20,np.sum(e*e)/n))+2*k+2*k*(k+1)/(n-k-1)
        candidates.append({"model":kind,"rolling_log_MAE":float(np.mean(scores)),
                           "training_AICc":float(aicc)})
    candidates.sort(key=lambda r:(r["rolling_log_MAE"],r["training_AICc"]))
    kind=candidates[0]["model"];p=calibrate(train_t,train_q,kind)
    test=rate_model(t[cut:],p,kind)
    mape=float(np.mean(abs(test/q[cut:]-1)))
    return kind,calibrate(t,q,kind),candidates,mape

def terminal_forecast(t,p,kind,terminal=.008):
    t=np.asarray(t,float);qi,d=p[:2]
    # After instantaneous nominal decline falls below terminal rate,
    # continue exponentially with continuity in rate and derivative.
    if kind=="exponential":switch=np.inf
    elif kind in ("hyperbolic","harmonic"):
        b=p[2] if kind=="hyperbolic" else 1.
        switch=max(0.,(d/terminal-1)/(b*d))
    else:
        beta=p[2]
        switch=max(0.,(terminal/(beta*d**beta))**(1/(beta-1))) if beta<1-1e-8 else np.inf
    natural=rate_model(t,p,kind)
    if not np.isfinite(switch):return natural
    return np.where(t>switch,rate_model(switch,p,kind)*np.exp(-terminal*np.maximum(t-switch,0)),natural)

def block_resample(resid,rng,block):
    n=len(resid);indices=[]
    while len(indices)<n:
        i=int(rng.integers(0,n));indices.extend((i+np.arange(block))%n)
    return resid[np.asarray(indices[:n],int)]

def monthly_economics(q,prices,cfg):
    q=np.asarray(q,float);prices=np.broadcast_to(prices,q.shape)
    volumes=q*30.4375*cfg["uptime"]
    gross=volumes*prices
    royalty=gross*cfg["royalty_fraction"]
    operating=volumes*cfg["variable_opex_CAD_bbl"]+cfg["fixed_opex_CAD_month"]
    net=gross-royalty-operating
    # Shut-in after three consecutive negative operating months.
    bad=net<0;end=len(q)
    for i in range(len(q)-2):
        if np.all(bad[i:i+3]):end=i;break
    disc=(1+cfg["discount_rate"])**(np.arange(1,end+1)/12)
    salvage=-cfg["abandonment_CAD"]/(1+cfg["discount_rate"])**(end/12)
    npv=-cfg["investment_CAD"]+float(np.sum(net[:end]/disc))+salvage
    return {"NPV_CAD":npv,"economic_recovery_bbl":float(volumes[:end].sum()),"economic_months":end,
            "undiscounted_operating_cash_CAD":float(net[:end].sum())}

def oil_price_paths(n,months,cfg,rng):
    # Mean-reverting log price, explicitly not a market prediction.
    x=np.full(n,np.log(cfg["initial_price_CAD_bbl"]));mu=np.log(cfg["long_run_price_CAD_bbl"])
    speed=cfg["price_mean_reversion_per_year"];vol=cfg["price_volatility_per_year"];dt=1/12
    out=np.empty((n,months))
    for j in range(months):
        x=mu+(x-mu)*np.exp(-speed*dt)+vol*np.sqrt((1-np.exp(-2*speed*dt))/(2*speed))*rng.normal(size=n)
        out[:,j]=np.exp(x)
    return out

def economics_config():
    return {"horizon_months":240,"trials":250,"seed":123,"terminal_decline_per_month":.008,
            "initial_price_CAD_bbl":75.,"long_run_price_CAD_bbl":82.,"price_mean_reversion_per_year":.8,
            "price_volatility_per_year":.28,"uptime":.95,"royalty_fraction":.12,
            "variable_opex_CAD_bbl":22.,"fixed_opex_CAD_month":18000.,"discount_rate":.10,
            "investment_CAD":4e6,"abandonment_CAD":250000.}

def economics_benchmarks():
    t=np.arange(36.);q=800*np.exp(-.08*t)
    kind,p,ranking,error=select_model(t,q)
    assert error<1e-5 and np.allclose(rate_model(t,p,kind),q,rtol=1e-4)
    cfg=economics_config();cfg.update({"investment_CAD":0.,"abandonment_CAD":0.,"discount_rate":0.,
          "uptime":1.,"royalty_fraction":0.,"variable_opex_CAD_bbl":0.,"fixed_opex_CAD_month":0.})
    cf=monthly_economics(np.array([100.,100.]),50.,cfg)
    assert abs(cf["NPV_CAD"]-2*100*30.4375*50)<1e-6
    pp=[1000.,.12,.6];sw=(pp[1]/.008-1)/(pp[2]*pp[1])
    ff=terminal_forecast(np.array([sw-1e-4,sw,sw+1e-4]),pp,"hyperbolic")
    assert np.all(np.diff(ff)<0) and abs((ff[2]-ff[0])/.0002/ff[1]+.008)<1e-7
    return {"exact_exponential_holdout_error":error,"two_month_cashflow_CAD":cf["NPV_CAD"],
            "terminal_transition_continuity":True}

def portfolio_study(t,q,cfg,out):
    out.mkdir(parents=True,exist_ok=True);tests=economics_benchmarks()
    t=np.asarray(t,float);q=np.asarray(q,float)
    if len(q)<30 or len(t)!=len(q) or np.any(~np.isfinite(q)) or np.any(q<=0) or np.any(np.diff(t)<=0):
        raise ValueError("Provide 30+ ordered positive monthly rates; missing or shut-in months require separate handling")
    kind,p,ranking,mape=select_model(t,q)
    horizon=t[-1]+np.arange(1,int(cfg["horizon_months"])+1)
    rates=terminal_forecast(horizon,p,kind,cfg["terminal_decline_per_month"])
    resid=np.log(q/rate_model(t,p,kind));resid-=np.mean(resid)
    n=int(cfg["trials"]);rng=np.random.default_rng(cfg["seed"])
    prices=oil_price_paths(n,len(horizon),cfg,rng)
    draws=[];all_rates=[]
    for i in range(n):
        synthetic=rate_model(t,p,kind)*np.exp(block_resample(resid,rng,4))
        fitp=calibrate(t,synthetic,kind)
        r=terminal_forecast(horizon,fitp,kind,cfg["terminal_decline_per_month"])
        all_rates.append(r)
        v=monthly_economics(r,prices[i],cfg)
        draws.append([v["NPV_CAD"],v["economic_recovery_bbl"],v["economic_months"]])
    draws=np.asarray(draws);rates_pct=np.percentile(all_rates,[10,50,90],axis=0)
    base=monthly_economics(rates,cfg["initial_price_CAD_bbl"],cfg)
    try:breakeven=brentq(lambda price:monthly_economics(rates,price,cfg)["NPV_CAD"],0,500)
    except ValueError:breakeven=None
    prices_grid=np.arange(45,121,5);cost_grid=np.linspace(.8,1.4,7)
    sensitivity=[]
    for price in prices_grid:
        for factor in cost_grid:
            altered=dict(cfg,variable_opex_CAD_bbl=cfg["variable_opex_CAD_bbl"]*factor)
            sensitivity.append([price,factor,monthly_economics(rates,price,altered)["NPV_CAD"]])
    report={"benchmarks":tests,"selected_model":kind,"model_comparison":ranking,"holdout_MAPE":mape,
            "parameters":p.tolist(),"deterministic_base":base,"breakeven_CAD_bbl":breakeven,
            "probability_positive_NPV":float(np.mean(draws[:,0]>0)),
            "NPV_and_recovery_quantiles":np.percentile(draws,[10,50,90],axis=0).tolist(),
            "quantile_definition":"ascending percentiles; no certified reserves"}
    (out/"report.json").write_text(json.dumps(report,indent=2))
    (out/"input.json").write_text(json.dumps(cfg,indent=2))
    np.savetxt(out/"forecast_bands.csv",np.column_stack((horizon,rates,rates_pct.T)),delimiter=",",comments="",
               header="month,base_rate_bbl_day,P10_rate,P50_rate,P90_rate")
    np.savetxt(out/"monte_carlo.csv",draws,delimiter=",",comments="",header="NPV_CAD,recovery_bbl,economic_months")
    np.savetxt(out/"price_cost_sensitivity.csv",sensitivity,delimiter=",",comments="",header="price_CAD_bbl,opex_multiplier,NPV_CAD")
    print("Decline model and discounted-cash-flow benchmarks passed; selected:",kind)

def advanced_cli():
    import sys
    p=argparse.ArgumentParser(add_help="--advanced" in sys.argv)
    p.add_argument("--advanced",action="store_true");p.add_argument("--config",type=Path);p.add_argument("--csv",type=Path)
    p.add_argument("--out",type=Path,default=Path("production_results"))
    a,_=p.parse_known_args();cfg=json.loads(a.config.read_text()) if a.config else economics_config()
    if a.csv:
        data=np.genfromtxt(a.csv,delimiter=",",names=True);t=data["month"];q=data["rate_bbl_day"];t=t-t[0]
    else:
        t=np.arange(60.);q=arps(t,1100,.13,.7)*np.exp(np.random.default_rng(5).normal(0,.055,len(t)))
    portfolio_study(t,q,cfg,a.out/"advanced")

if __name__=="__main__":advanced_cli()
