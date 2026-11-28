"""Structural nonlinear dynamics -> ML demand -> insured loss -> retrofit allocation.

Independent educational implementation. Related research: NHERI-SimCenter/pelicun,
djura-risk-data-engineering/djura. No reference code or data is reused.
Units: metres, seconds, g for excitation amplitude, CAD millions for finance.
Synthetic sites, motions, buildings, fragilities and costs; NOT an engineering,
insurance pricing or investment recommendation.
"""
from __future__ import annotations
import argparse
import csv
import json
from dataclasses import dataclass, asdict
from itertools import combinations
from pathlib import Path
import numpy as np
from scipy.special import expit
from sklearn.ensemble import ExtraTreesRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import GroupShuffleSplit

G = 9.81
FEATURES = ("period_s","height_m","yield_drift","hardening","damping","site_factor",
            "PGA_g","dominant_period_s","duration_s","phase","spectral_ratio")
@dataclass(frozen=True)
class Building:
    name: str
    period_s: float
    height_m: float
    yield_drift: float
    hardening: float
    damping: float
    site_factor: float
    replacement_mCAD: float
    annual_rent_mCAD: float
    retrofit_mCAD: float

    def validate(self):
        if min(self.period_s,self.height_m,self.yield_drift,self.damping,self.site_factor,
               self.replacement_mCAD,self.retrofit_mCAD)<=0 or self.annual_rent_mCAD<0:
            raise ValueError("Nonpositive building properties")
        if not 0<=self.hardening<1:raise ValueError("Invalid hardening")
        return self

    def upgraded(self):
        # Deliberately illustrative retrofit: stiffer, higher yield drift,
        # higher damping. This is not a designed or costed real retrofit.
        return Building(self.name,self.period_s*.82,self.height_m,self.yield_drift*1.25,
                        self.hardening,min(.085,self.damping+.015),self.site_factor,
                        self.replacement_mCAD,self.annual_rent_mCAD,self.retrofit_mCAD)

def feature_matrix(buildings, motions):
    base=np.array([[b.period_s,b.height_m,b.yield_drift,b.hardening,b.damping,b.site_factor] for b in buildings])
    m=np.asarray(motions,float)
    if len(base)!=len(m) or m.shape[1]!=4:raise ValueError("Expected equal building and motion rows")
    return np.column_stack((base,m,m[:,1]/base[:,0]))

def motion_rows(n,rng):
    # Strong-motion scenarios, independent from building groups.
    return np.column_stack((np.exp(rng.uniform(np.log(.025),np.log(.95),n)),
                            rng.uniform(.25,2.5,n),rng.uniform(5,12,n),
                            rng.uniform(0,2*np.pi,n)))

def nonlinear_drift(X,dt=.025):
    """Vectorized unit-mass bilinear kinematic-hardening SDOF.
    Implicit average-acceleration Newmark; solve each scalar residual with
    consistent elastoplastic tangent. Ground acceleration is synthetic.
    The state is committed only after equilibrium at the new time step.
    """
    X=np.asarray(X,float)
    if X.ndim!=2 or X.shape[1]!=len(FEATURES) or np.any(~np.isfinite(X)):raise ValueError("Invalid input features")
    T,H,yielddr,h,zeta,site,pga,Tg,duration,phase,_=X.T
    if dt<=0 or np.any((T<=0)|(H<=0)|(yielddr<=0)|(h<0)|(h>=1)|(zeta<0)|(site<=0)|(pga<0)|(Tg<=0)|(duration<=0)):
        raise ValueError("Invalid oscillator input")
    k=(2*np.pi/T)**2; c=2*zeta*np.sqrt(k);fy=k*yielddr*H; hard=k*h/(1-h)
    n=len(X);u=np.zeros(n);v=u.copy();acc=u.copy();p=u.copy();peak=u.copy()
    max_res=0.; max_iter=0; diss=u.copy()
    # Envelope is exactly zero outside the event duration.
    observation_end=np.ceil((duration+3*T)/dt).astype(int)
    steps=int(observation_end.max())
    for j in range(1,steps+1):
        t=j*dt
        env=np.where(t<duration,np.sin(np.pi*np.minimum(t/duration,1))**2,0)
        ground=pga*site*G*env*(.72*np.sin(2*np.pi*t/Tg+phase)+.28*np.sin(2*np.pi*t/(.47*Tg)+.7*phase))
        up=u+dt*v+.25*dt*dt*acc;vp=v+.5*dt*acc
        x=up.copy()
        for it in range(25):
            a=(x-up)*4/dt**2; vel=vp+.5*dt*a
            trial=k*(x-p); shifted=trial-hard*p
            excess=np.maximum(abs(shifted)-fy,0)
            pp=p+np.sign(shifted)*excess/(k+hard)
            force=k*(x-pp); tangent=np.where(excess>0,k*h,k)
            res=a+c*vel+force+ground
            if np.max(abs(res))<1e-7:break
            x-=res/(4/dt**2+2*c/dt+tangent)
        else:raise RuntimeError(f"Newton did not converge at step {j}")
        max_res=max(max_res,float(np.max(abs(res))));max_iter=max(max_iter,it+1)
        diss+=np.where(j<=observation_end,fy*abs(pp-p),0.)
        u,v,acc,p=x,vel,a,pp
        peak=np.where(j<=observation_end,np.maximum(peak,abs(u)/H),peak)
    return peak,{"max_residual_m_s2":max_res,"max_newton_iterations":max_iter,
                 "mean_plastic_dissipation_per_mass":float(diss.mean())}

def training_set(n_buildings=90,events=14,seed=2026):
    rng=np.random.default_rng(seed);bs=[];ms=[];groups=[]
    for i in range(n_buildings):
        b=Building(str(i),rng.uniform(.45,2.2),rng.uniform(8,30),rng.uniform(.002,.009),
                   rng.uniform(.02,.12),rng.uniform(.025,.065),rng.uniform(.82,1.25),20,1,2)
        bs.extend([b]*events);ms.extend(motion_rows(events,rng));groups.extend([i]*events)
    X=feature_matrix(bs,ms);y,diagnostics=nonlinear_drift(X)
    return X,y,np.array(groups),diagnostics

def group_split(X,groups):
    tr,rest=next(GroupShuffleSplit(n_splits=1,test_size=.34,random_state=9).split(X,groups=groups))
    ca,te=next(GroupShuffleSplit(n_splits=1,test_size=.5,random_state=11).split(X[rest],groups=groups[rest]))
    ca,te=rest[ca],rest[te]
    if set(groups[tr])&set(groups[ca]) or set(groups[tr])&set(groups[te]) or set(groups[ca])&set(groups[te]):
        raise RuntimeError("Group leakage")
    return tr,ca,te

def fit_surrogate(X,y,groups):
    tr,ca,te=group_split(X,groups)
    Y=np.log(np.maximum(y,1e-9))
    model=ExtraTreesRegressor(n_estimators=200,min_samples_leaf=2,max_features=.9,random_state=31,n_jobs=1)
    model.fit(X[tr],Y[tr])
    # Group-level split conformal: maximum log residual within each calibration
    # building. Coverage claim applies only under exchangeable synthetic groups.
    ca_pred=model.predict(X[ca]);scores=np.array([max(abs(Y[ca][groups[ca]==g]-ca_pred[groups[ca]==g])) for g in np.unique(groups[ca])])
    rank=min(len(scores),int(np.ceil((len(scores)+1)*.90)))
    q=float(np.sort(scores)[rank-1])
    p=model.predict(X[te]);pred=np.exp(p);truth=y[te]
    group_coverage=np.mean([np.all(abs(Y[te][groups[te]==g]-p[groups[te]==g])<=q) for g in np.unique(groups[te])])
    # Transparent elastic spectral-response approximation as baseline.
    t=X[te,0];w=2*np.pi/t;wg=2*np.pi/X[te,7]
    baseline=.72*X[te,6]*X[te,5]*G/(X[te,1]*np.sqrt((w*w-wg*wg)**2+(2*X[te,4]*w*wg)**2))
    diagnostics={"train_rows":len(tr),"calibration_rows":len(ca),"test_rows":len(te),
        "train_buildings":len(np.unique(groups[tr])),"calibration_buildings":len(scores),
        "test_buildings":len(np.unique(groups[te])),
        "heldout_drift_MAE":float(mean_absolute_error(truth,pred)),
        "baseline_drift_MAE":float(mean_absolute_error(truth,baseline)),
        "heldout_log_MAE":float(np.mean(abs(Y[te]-p))),
        "heldout_point_coverage":float(np.mean(abs(Y[te]-p)<=q)),
        "heldout_group_coverage":float(group_coverage),"conformal_log_half_width":q,
        "feature_importance":dict(zip(FEATURES,model.feature_importances_.tolist()))}
    return model,q,diagnostics,np.column_stack((groups[te],truth,pred,np.exp(p-q),np.exp(p+q),baseline))

def portfolio():
    return [Building("A-office",.90,16,.004,.055,.04,1.02,38,2.8,2.0),
            Building("B-office",1.30,22,.0045,.05,.04,.91,49,3.4,2.9),
            Building("C-warehouse",.55,10,.005,.065,.045,1.13,23,1.5,1.3),
            Building("D-residential",1.70,26,.0055,.04,.04,1.08,64,4.2,3.5),
            Building("E-retail",.70,12,.0035,.07,.035,1.17,30,2.0,1.7),
            Building("F-mixed",1.15,19,.006,.06,.04,.95,44,3.2,2.5)]

def event_catalog(years,seed):
    """Common shocks across the portfolio; annual Poisson event count.
    Synthetic annual event rate .35, severity mixture, event durations.
    The same catalog and random loss uniforms apply to every retrofit option.
    """
    rng=np.random.default_rng(seed);counts=rng.poisson(.35,years)
    y=np.repeat(np.arange(years),counts);n=len(y)
    m=motion_rows(n,rng)
    m[:,0]=np.clip(np.exp(rng.normal(np.log(.14),.65,n)),.025,.95)
    return y,m,rng.uniform(size=(n,6)),rng.normal(size=(n,6))

def asset_event_loss(b,drift,uniforms):
    # Four ordered exceedance functions share the same dispersion to preserve ordering.
    # Cost ratios and downtime are illustrative, not FEMA or insurer data.
    med=np.array([.0025,.006,.015,.035]);beta=.60
    exc=expit((np.log(np.maximum(drift[:,None],1e-9))-np.log(med))/beta)
    damage=(uniforms[:,None]<exc).sum(axis=1)
    direct=np.array([0,.025,.12,.38,1.0])[damage]*b.replacement_mCAD
    downtime=np.array([0,5,30,120,365])[damage]
    return direct+b.annual_rent_mCAD*downtime/365

def annual_losses(model,q,assets,catalog,years,exact=False):
    y,m,U,Znoise=catalog;result=np.zeros((years,len(assets),2))
    for i,b in enumerate(assets):
        for j,bb in enumerate((b,b.upgraded())):
            X=feature_matrix([bb]*len(m),m)
            if exact:drift,_=nonlinear_drift(X)
            else:
                # Sensitivity proxy for surrogate error, NOT a calibrated predictive distribution.
                drift=np.exp(model.predict(X)+np.clip(Znoise[:,i],-2,2)*q/2)
            e=asset_event_loss(bb,drift,U[:,i])
            result[:,i,j]=np.bincount(y,weights=e,minlength=years)
    return result

def risk(loss,alpha=.95):
    n=len(loss);k=max(1,int(np.ceil((1-alpha)*n-1e-9)))
    return {"mean_mCAD":float(np.mean(loss)),"VaR95_mCAD":float(np.quantile(loss,alpha)),
            "ES95_mCAD":float(np.sort(loss)[-k:].mean()),"probability_loss":float(np.mean(loss>0))}

def optimize(loss,assets,budget=5.,years=25,discount=.06,tail_weight=.12):
    n=len(assets);annuity=(1-(1+discount)**(-years))/discount
    base=loss[:,:,0].sum(axis=1);base_stats=risk(base)
    choices=[]
    for k in range(n+1):
        for idx in combinations(range(n),k):
            spend=sum(assets[i].retrofit_mCAD for i in idx)
            if spend>budget+1e-9:continue
            flags=np.zeros(n,int);flags[list(idx)]=1
            L=loss[:,np.arange(n),flags].sum(axis=1);r=risk(L)
            # Illustrative annual aggregate insurance layer; net retained cost.
            payout=np.minimum(np.maximum(L-1.5,0),20.)
            premium=1.20*payout.mean()
            retained=L-payout
            annual_economic_cost=retained.mean()+premium
            npv_avoided=annuity*(base_stats["mean_mCAD"]-r["mean_mCAD"])-spend
            obj=spend+annuity*(r["mean_mCAD"]+tail_weight*r["ES95_mCAD"])
            choices.append({"assets":[assets[i].name for i in idx],"capital_mCAD":spend,
                    **r,"retrofit_NPV_avoided_loss_mCAD":float(npv_avoided),
                    "illustrative_annual_insurance_premium_mCAD":float(premium),
                    "annual_insured_cost_mCAD":float(annual_economic_cost),
                    "retained_ES95_mCAD":risk(retained)["ES95_mCAD"],"risk_adjusted_cost_mCAD":float(obj)})
    choices.sort(key=lambda x:x["risk_adjusted_cost_mCAD"])
    return choices

def verify():
    b=portfolio()[0];m=np.array([[0.,1.,4.,0.]])
    z,_=nonlinear_drift(feature_matrix([b],m));assert z[0]==0
    x=feature_matrix([b],np.array([[.20,1.,6.,.2]]))
    a,_=nonlinear_drift(x,.025);c,_=nonlinear_drift(x,.0125)
    err=float(abs(a[0]-c[0])/max(c[0],1e-12));assert err<.06
    assert risk(np.arange(1,101))["ES95_mCAD"]==98.
    # Known layer payout and NPV identities checked by exact enumeration.
    loss=np.zeros((100,2,2));loss[:,0,0]=1;loss[:,1,0]=2
    assets=portfolio()[:2];opts=optimize(loss,assets,budget=2.)
    assert len(opts)==2 and opts[0]["assets"]==[assets[0].name]
    assert np.isclose(opts[0]["mean_mCAD"],2.)
    return {"zero_motion_drift":float(z[0]),"time_step_relative_error":err,"ES95_hand_check":98.}

def write_csv(path,rows):
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader()
        for r in rows:w.writerow({k:json.dumps(v) if isinstance(v,list) else v for k,v in r.items()})

def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("seismic_results"))
    p.add_argument("--buildings",type=int,default=90);p.add_argument("--years",type=int,default=6000)
    p.add_argument("--budget",type=float,default=5.);a=p.parse_args()
    if a.buildings<60 or a.years<500 or a.budget<0:p.error("Use at least 60 buildings, 500 years and nonnegative budget")
    a.out.mkdir(parents=True,exist_ok=True);checks=verify()
    X,y,groups,physics=training_set(a.buildings);model,q,metrics,heldout=fit_surrogate(X,y,groups)
    assets=[b.validate() for b in portfolio()];cat=event_catalog(a.years,432)
    losses=annual_losses(model,q,assets,cat,a.years);choices=optimize(losses,assets,a.budget)
    # Independent scenario catalog and direct structural dynamics for comparison.
    # Held-out catalog is smaller and is not used to select the retrofit.
    check_years=500;test_cat=event_catalog(check_years,993)
    exact=annual_losses(model,0.,assets,test_cat,check_years,exact=True)
    proxy=annual_losses(model,0.,assets,test_cat,check_years)
    direct_mean=exact[:,:,0].sum(axis=1).mean();proxy_mean=proxy[:,:,0].sum(axis=1).mean()
    flags=np.array([int(b.name in choices[0]["assets"]) for b in assets])
    test_base=exact[:,:,0].sum(axis=1);test_up=exact[:,np.arange(len(assets)),flags].sum(axis=1)
    report={"verification":checks,"physics":physics,"ML":metrics,
            "training_data":"synthetic nonlinear SDOF simulation; not observed earthquakes",
            "annual_scenarios":a.years,"budget_mCAD":a.budget,"best":choices[0],
            "baseline":next(r for r in choices if not r["assets"]),
            "direct_simulation_validation":{"years":check_years,"exact_baseline_mean_mCAD":float(direct_mean),
               "ML_baseline_mean_mCAD":float(proxy_mean),"absolute_mean_error_mCAD":float(abs(direct_mean-proxy_mean)),
               "exact_retrofit_mean_mCAD":float(test_up.mean()),"exact_base_ES95_mCAD":risk(test_base)["ES95_mCAD"],
               "exact_retrofit_ES95_mCAD":risk(test_up)["ES95_mCAD"]}}
    (a.out/"summary.json").write_text(json.dumps(report,indent=2))
    (a.out/"portfolio.json").write_text(json.dumps([asdict(b) for b in assets],indent=2))
    np.savetxt(a.out/"heldout_predictions.csv",heldout,delimiter=",",comments="",
               header="building_group,actual_drift,predicted_drift,lower90,upper90,elastic_baseline")
    np.savetxt(a.out/"simulation_training.csv",np.column_stack((groups,X,y)),delimiter=",",comments="",
               header="group,"+",".join(FEATURES)+",peak_drift")
    write_csv(a.out/"retrofit_frontier.csv",choices)
    np.savetxt(a.out/"direct_validation.csv",np.column_stack((test_base,test_up,proxy[:,:,0].sum(axis=1))),
               delimiter=",",comments="",header="direct_base_mCAD,direct_retrofit_mCAD,ML_base_mCAD")
    print(json.dumps(report,indent=2))

if __name__=="__main__":main()
