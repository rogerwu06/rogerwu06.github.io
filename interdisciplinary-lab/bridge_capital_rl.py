"""Bridge fleet deterioration, reinforcement learning and capital-budget allocation.

Independent educational implementation inspired by IMP-MARL, GIAMS and
dql-bridge-maintenance. Synthetic transition observations, structural condition
states and costs; NOT a bridge safety assessment or public investment advice.

Finite-horizon factored MDP with a shared annual intervention budget.
Bayesian transition estimation, exact Bellman benchmark, fitted tabular Q
learning using simulated experience, independent true-model evaluation and
posterior uncertainty stress tests. CAD thousands; discounting in real terms.
"""
from __future__ import annotations
import argparse
import csv
import json
from dataclasses import dataclass,asdict
from itertools import product
from pathlib import Path
import numpy as np

STATES=5 # 0 good -> 4 critical (not a measured collapse probability)
ACTIONS=("defer","repair","rehabilitate")
@dataclass(frozen=True)
class Bridge:
    name:str
    repair:float
    rehab:float
    user_cost:float
    critical_cost:float
    deterioration:float

def fleet():
    return [Bridge("A-river",180,550,65,900,1.10),
            Bridge("B-arterial",130,420,48,700,.85),
            Bridge("C-freight",220,680,80,1200,1.25)]

def true_transition(bridge):
    """P[action, condition, next_condition]. Interventions improve condition
    stochastically before an annual deterioration transition.
    These are illustrative probabilities, not calibrated inspection data.
    """
    D=np.zeros((STATES,STATES))
    for s in range(STATES):
        if s==4:D[s,s]=1;continue
        p=min(.65,(.18+.085*s)*bridge.deterioration)
        q=.035*bridge.deterioration if s<=2 else 0
        D[s,s]=1-p-q;D[s,s+1]=p;D[s,min(4,s+2)]+=q
    P=np.empty((len(ACTIONS),STATES,STATES))
    for a in range(3):
        R=np.zeros((STATES,STATES))
        for s in range(STATES):
            if a==0:R[s,s]=1
            elif a==1:
                R[s,max(0,s-1)]+=.80;R[s,s]+=.20
            else:
                R[s,0]+=.92;R[s,1]+=.08
        P[a]=R@D
    return P

def posterior_counts(P,seed=81,n=90):
    rng=np.random.default_rng(seed);counts=np.zeros_like(P)
    for i in range(len(P)):
        for a in range(3):
            for s in range(STATES):
                counts[i,a,s]=rng.multinomial(n,P[i,a,s])
    # Prior support is restricted to physically allowed outcomes in this
    # synthetic experiment (assumed known); real applications must justify it.
    alpha=counts+.5*(P>0)
    return counts,alpha

def posterior_mean(alpha):
    return alpha/alpha.sum(axis=-1,keepdims=True)

def posterior_sample(alpha,rng):
    gamma=rng.gamma(alpha,1.)
    return gamma/gamma.sum(axis=-1,keepdims=True)

class Environment:
    def __init__(self,assets,P,budget,discount=.04,horizon=20):
        self.assets=assets;self.P=np.asarray(P,float);self.budget=budget;self.discount=discount;self.horizon=horizon
        n=len(assets)
        if not 1<=n<=4 or self.P.shape!=(n,3,5,5) or np.any(self.P<0) or not np.allclose(self.P.sum(-1),1):
            raise ValueError("Invalid bridge transition tensor")
        if budget<0 or horizon<1 or discount<0:raise ValueError("Invalid finance settings")
        self.states=np.array(list(product(range(5),repeat=n)),int);self.N=len(self.states)
        self.mult=5**np.arange(n-1,-1,-1)
        all_a=np.array(list(product(range(3),repeat=n)),int)
        cap=np.array([[0,b.repair,b.rehab] for b in assets])
        spend=sum(cap[i,all_a[:,i]] for i in range(n))
        self.actions=all_a[spend<=budget+1e-9]
        self.spend=spend[spend<=budget+1e-9];self.A=len(self.actions)
        self.critical=(self.states==4).sum(axis=1)
        # Network costs include annual user disruption (state-dependent) and
        # an additional severe-condition penalty; neither is a collapse forecast.
        self.condition_cost=np.zeros(self.N)
        for i,b in enumerate(assets):
            self.condition_cost+=b.user_cost*(self.states[:,i]/4)**2+(self.states[:,i]==4)*b.critical_cost
        self.terminal_cost=np.zeros(self.N)
        for i,b in enumerate(assets):
            self.terminal_cost+=b.rehab*(self.states[:,i]/4)**2
        self.K=self._joint_transition()
        self.expected_cost=self.spend[None,:]+np.einsum("san,n->sa",self.K,self.condition_cost)
        self.gamma=1/(1+discount)

    def _joint_transition(self):
        K=np.ones((self.N,self.A,self.N))
        for i in range(len(self.assets)):
            # Broadcast current state x action x next state for each bridge.
            K*=self.P[i,self.actions[None,:,i,None],self.states[:,None,i,None],self.states[None,None,:,i]]
        if not np.allclose(K.sum(-1),1):raise RuntimeError("Transition rows not normalized")
        return K

    def index(self,state):
        v=np.asarray(state,int)
        if v.shape[-1]!=len(self.assets) or np.any((v<0)|(v>=5)):raise ValueError("Invalid state")
        return v@self.mult

def dynamic_program(env):
    """Exact optimal finite-horizon expected discounted cost, with terminal liability."""
    V=np.zeros((env.horizon+1,env.N));pi=np.zeros((env.horizon,env.N),int)
    V[-1]=env.terminal_cost
    for t in range(env.horizon-1,-1,-1):
        Q=env.expected_cost+env.gamma*np.einsum("san,n->sa",env.K,V[t+1],optimize=True)
        pi[t]=np.argmin(Q,axis=1);V[t]=np.min(Q,axis=1)
    return pi,V

def fitted_q_learning(env,samples=256,seed=111):
    """Off-policy fitted tabular Q-learning with a generative environment.
    For each time/state/action, sample next states independently and fit
    Bellman targets by their empirical mean. Backwards stages avoid target
    drift; targets are sampled, unlike the exact expectation in DP.
    No policy lookup from the DP benchmark is used.
    """
    if samples<16:raise ValueError("Too few samples")
    rng=np.random.default_rng(seed);Q=np.empty((env.horizon,env.N,env.A))
    pi=np.empty((env.horizon,env.N),int);V=env.terminal_cost.copy()
    flat=env.K.reshape(-1,env.N)
    cdf=np.cumsum(flat,axis=1);cdf[:,-1]=1.
    for t in range(env.horizon-1,-1,-1):
        # Sample one batch per state/action from factored joint transition.
        target=env.condition_cost+env.gamma*V
        fit=np.empty(len(flat))
        for j,row in enumerate(cdf):
            next_states=np.searchsorted(row,rng.random(samples),side="right")
            fit[j]=np.mean(target[next_states])
        Q[t]=fit.reshape(env.N,env.A)+env.spend[None,:]
        pi[t]=np.argmin(Q[t],axis=1);V=np.min(Q[t],axis=1)
    return pi,Q

def evaluate_exact(env,policy):
    v=env.terminal_cost.copy()
    for t in range(env.horizon-1,-1,-1):
        a=policy[t];idx=np.arange(env.N)
        v=env.expected_cost[idx,a]+env.gamma*np.einsum("sn,n->s",env.K[idx,a],v)
    return v

def heuristic(env,kind):
    result=np.zeros((env.horizon,env.N),int)
    for s,condition in enumerate(env.states):
        if kind=="defer":a=np.zeros(len(env.assets),int)
        elif kind=="threshold":
            a=np.where(condition>=3,2,np.where(condition>=2,1,0))
        else:
            a=np.where(condition>=4,2,np.where(condition>=2,1,0))
        # choose feasible subset maximizing severity-weighted intervention.
        score=np.array([sum((1+c)**2*min(x,y) for c,x,y in zip(condition,act,a))
                        for act in env.actions])
        feasible=np.all(env.actions<=a,axis=1)
        score=np.where(feasible,score,-1)
        winner=np.lexsort((env.spend,-score))[0];result[:,s]=winner
    return result

def simulate(env,policy,initial,uniforms):
    """Independent common random-number paths for policy comparison."""
    n=len(uniforms);state=np.full(n,env.index(initial),int)
    cash=np.zeros(n);agency=np.zeros(n);user=np.zeros(n);critical=np.zeros(n)
    spend_history=[];condition_history=[]
    CDF=np.cumsum(env.P,axis=-1);CDF[...,-1]=1
    for t in range(env.horizon):
        a=policy[t,state];spend=env.spend[a]
        if np.any(spend>env.budget+1e-8):raise RuntimeError("Budget violation")
        s=env.states[state];acts=env.actions[a];next_state=np.empty_like(s)
        for i in range(len(env.assets)):
            prob=CDF[i,acts[:,i],s[:,i]]
            next_state[:,i]=(uniforms[:,t,i,None]>=prob).sum(axis=1)
        state=env.index(next_state)
        factor=env.gamma**t;uc=env.condition_cost[state]
        agency+=factor*spend;user+=factor*uc;cash+=factor*(spend+uc)
        critical+=env.critical[state]
        spend_history.append(float(spend.mean()));condition_history.append(float(np.mean(next_state)))
    terminal=env.gamma**env.horizon*env.terminal_cost[state];cash+=terminal
    return {"total":cash,"agency":agency,"user":user,"terminal":terminal,"critical_years":critical,
            "mean_spend_by_year":spend_history,"mean_condition_by_year":condition_history}

def summarize(sim):
    x=sim["total"];tail=np.sort(x)[-max(1,int(np.ceil(.05*len(x)))):]
    return {"expected_PV_kCAD":float(x.mean()),"P50_PV_kCAD":float(np.median(x)),
            "P95_PV_kCAD":float(np.quantile(x,.95)),"ES95_PV_kCAD":float(tail.mean()),
            "mean_agency_PV_kCAD":float(sim["agency"].mean()),"mean_user_risk_PV_kCAD":float(sim["user"].mean()),
            "mean_terminal_PV_kCAD":float(sim["terminal"].mean()),
            "mean_critical_bridge_years":float(sim["critical_years"].mean()),
            "probability_any_critical_year":float(np.mean(sim["critical_years"]>0))}

def benchmarks():
    assets=fleet()[:1];P=np.array([true_transition(assets[0])])
    env=Environment(assets,P,0,horizon=3)
    pi,V=dynamic_program(env)
    assert env.A==1 and np.all(pi==0)
    direct=evaluate_exact(env,pi)
    np.testing.assert_allclose(direct,V[0],atol=1e-10)
    # Deterministic identity chain and zero intervention budget:
    # annual cost plus terminal liability has a closed form.
    I=np.repeat(np.eye(5)[None,None,:,:],3,axis=1)
    env=Environment(assets,I,0,discount=.05,horizon=4)
    pi,V=dynamic_program(env);s=env.index([3])
    expected=env.condition_cost[s]*sum(env.gamma**t for t in range(4))+env.gamma**4*env.terminal_cost[s]
    assert abs(V[0,s]-expected)<1e-8
    qpi,Q=fitted_q_learning(env,samples=16)
    assert np.all(qpi==pi)
    np.testing.assert_allclose(Q[0,s,0],expected)
    rng=np.random.default_rng(3);sim=simulate(env,pi,[3],rng.random((20,4,1)))
    np.testing.assert_allclose(sim["total"],expected)
    # Budget and probability normalization for heterogeneous assets.
    f=fleet();env2=Environment(f,np.array([true_transition(b) for b in f]),600,horizon=2)
    assert max(env2.spend)<=600
    np.testing.assert_allclose(env2.K.sum(-1),1)
    return {"identity_chain_closed_form_PV_kCAD":float(expected),"budget_test":True,
            "joint_probability_test":True,"sampled_Q_exact_deterministic_test":True}

def write_rows(path,rows):
    with path.open("w",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)

def study(out,budget=650,horizon=20,samples=256,paths=4000):
    if horizon<3 or paths<200:raise ValueError("Need 3+ years and 200+ paths")
    out.mkdir(parents=True,exist_ok=True);tests=benchmarks();assets=fleet();trueP=np.array([true_transition(b) for b in assets])
    counts,alpha=posterior_counts(trueP);estimated=posterior_mean(alpha)
    env=Environment(assets,estimated,budget,horizon=horizon)
    pi,V=dynamic_program(env);learned,Q=fitted_q_learning(env,samples)
    initial=[2,1,3];s=env.index(initial)
    expected_gap=float(evaluate_exact(env,learned)[s]-V[0,s])
    if expected_gap<-1e-6:raise RuntimeError("Learned policy beats exact DP in same model; implementation error")
    true_env=Environment(assets,trueP,budget,horizon=horizon)
    policies={"fitted_Q":learned,"exact_DP_estimated":pi,"condition_threshold":heuristic(env,"threshold"),
              "defer":heuristic(env,"defer")}
    rng=np.random.default_rng(779);U=rng.random((paths,horizon,len(assets)))
    results={};trajectories=[];cashflows={}
    for name,policy in policies.items():
        v=simulate(true_env,policy,initial,U);cashflows[name]=v["total"];results[name]=summarize(v)
        for t in range(horizon):
            trajectories.append({"policy":name,"year":t+1,"mean_annual_spend_kCAD":v["mean_spend_by_year"][t],
                                 "mean_condition":v["mean_condition_by_year"][t]})
    # Paired sampling reduces variance when comparing policy returns.
    delta=cashflows["condition_threshold"]-cashflows["fitted_Q"]
    ci=[float(delta.mean()-1.96*delta.std(ddof=1)/np.sqrt(paths)),
        float(delta.mean()+1.96*delta.std(ddof=1)/np.sqrt(paths))]
    # Posterior sensitivity: evaluate frozen learned and benchmark policies on
    # parameter draws, not used for training or tuning.
    posterior=[]
    for j in range(30):
        P=posterior_sample(alpha,rng)
        e=Environment(assets,P,budget,horizon=horizon)
        posterior.append({"draw":j,"fitted_Q_PV_kCAD":float(evaluate_exact(e,learned)[s]),
                          "threshold_PV_kCAD":float(evaluate_exact(e,policies["condition_threshold"])[s])})
    # Trace capital/risk frontier with independently solved exact policies.
    frontier=[]
    for b in sorted(set([0.,budget*.5,budget,budget*1.5,budget*2])):
        e=Environment(assets,estimated,b,horizon=horizon);p,_=dynamic_program(e)
        e_test=Environment(assets,trueP,b,horizon=horizon);r=simulate(e_test,p,initial,U)
        frontier.append({"annual_budget_kCAD":b,**summarize(r)})
    report={"verification":tests,"state_count":env.N,"feasible_actions":env.A,"horizon_years":horizon,
            "annual_budget_kCAD":budget,"training_samples_per_state_action_stage":samples,
            "training_transition_draws":horizon*env.N*env.A*samples,
            "transition_estimation":"Dirichlet posterior from synthetic inspections",
            "transition_mean_absolute_error":float(np.mean(abs(estimated-trueP))),
            "learned_policy_gap_vs_exact_DP_kCAD":expected_gap,
            "learned_policy_relative_gap":expected_gap/max(V[0,s],1e-12),
            "evaluation_paths":paths,"heldout_true_model_policies":results,
            "paired_savings_vs_threshold_kCAD":float(delta.mean()),"paired_mean_95_CI_kCAD":ci,
            "posterior_learned_PV_5_50_95":np.percentile([r["fitted_Q_PV_kCAD"] for r in posterior],[5,50,95]).tolist(),
            "initial_conditions":initial,"initial_fitted_Q_action":list(map(int,env.actions[learned[0,s]]))}
    (out/"summary.json").write_text(json.dumps(report,indent=2))
    (out/"assets.json").write_text(json.dumps([asdict(b) for b in assets],indent=2))
    np.savez_compressed(out/"policy_and_transition.npz",Q=Q,learned=learned,optimal=pi,states=env.states,
                        actions=env.actions,counts=counts,posterior=alpha,true_transition=trueP)
    write_rows(out/"trajectories.csv",trajectories);write_rows(out/"capital_frontier.csv",frontier)
    write_rows(out/"posterior_sensitivity.csv",posterior)
    np.savetxt(out/"policy_cashflow_paths.csv",np.column_stack(list(cashflows.values())),delimiter=",",comments="",
               header=",".join(cashflows))
    print(json.dumps(report,indent=2))

def main():
    p=argparse.ArgumentParser();p.add_argument("--out",type=Path,default=Path("bridge_results"))
    p.add_argument("--budget",type=float,default=650);p.add_argument("--horizon",type=int,default=20)
    p.add_argument("--samples",type=int,default=256);p.add_argument("--paths",type=int,default=4000)
    a=p.parse_args();study(a.out,a.budget,a.horizon,a.samples,a.paths)

if __name__=="__main__":main()
