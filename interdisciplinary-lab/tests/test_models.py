"""Regression and end-to-end checks. Run both main scripts before this suite."""
import json
import unittest
from pathlib import Path
import numpy as np
import seismic_portfolio as s
import bridge_capital_rl as b

class SeismicTests(unittest.TestCase):
    def test_zero_motion(self):
        asset=s.portfolio()[0]
        X=s.feature_matrix([asset],[[0,1,4,0]])
        y,d=s.nonlinear_drift(X)
        self.assertEqual(y[0],0)
        self.assertLess(d["max_residual_m_s2"],1e-7)

    def test_vectorization_matches_scalar(self):
        assets=s.portfolio()[:3];m=np.array([[.1,.8,5,.3],[.25,1.2,6,1.],[.35,.5,7,2.]])
        X=s.feature_matrix(assets,m)
        vec,_=s.nonlinear_drift(X)
        scalar=np.array([s.nonlinear_drift(X[i:i+1])[0][0] for i in range(len(X))])
        # Different durations permit an additional free-vibration tail in the
        # batch solution, so align integration duration for this comparison.
        X[:,8]=7
        vec,_=s.nonlinear_drift(X)
        scalar=np.array([s.nonlinear_drift(X[i:i+1])[0][0] for i in range(len(X))])
        np.testing.assert_allclose(vec,scalar,rtol=1e-9,atol=1e-11)

    def test_loss_monotonicity_and_bounds(self):
        a=s.portfolio()[0];u=np.full(20,.5)
        loss=s.asset_event_loss(a,np.geomspace(1e-5,1,20),u)
        self.assertTrue(np.all(np.diff(loss)>=0))
        self.assertGreaterEqual(loss.min(),0)
        self.assertLessEqual(loss.max(),a.replacement_mCAD+a.annual_rent_mCAD)

    def test_group_disjoint(self):
        g=np.repeat(np.arange(90),14)
        tr,ca,te=s.group_split(np.zeros((len(g),11)),g)
        self.assertEqual(len(np.unique(np.r_[tr,ca,te])),len(g))
        self.assertFalse(set(g[tr])&set(g[te]))
        self.assertFalse(set(g[tr])&set(g[ca]))
        self.assertFalse(set(g[ca])&set(g[te]))

    def test_tail_risk_known_values(self):
        r=s.risk(np.arange(1,101,dtype=float))
        self.assertAlmostEqual(r["mean_mCAD"],50.5)
        self.assertAlmostEqual(r["ES95_mCAD"],98.)
        self.assertGreaterEqual(r["ES95_mCAD"],r["VaR95_mCAD"])

    def test_retrofit_budget_and_insurance_layer(self):
        assets=s.portfolio()[:2]
        loss=np.zeros((100,2,2));loss[:,0,0]=3;loss[:,1,0]=4
        choices=s.optimize(loss,assets,budget=2.)
        self.assertEqual(len(choices),2)
        self.assertTrue(all(r["capital_mCAD"]<=2 for r in choices))
        base=next(r for r in choices if not r["assets"])
        self.assertAlmostEqual(base["illustrative_annual_insurance_premium_mCAD"],1.2*(7-1.5))
        self.assertAlmostEqual(base["annual_insured_cost_mCAD"],1.5+1.2*(7-1.5))
        self.assertEqual(choices[0]["assets"],[assets[0].name])

    def test_output_and_holdout(self):
        d=json.loads(Path("seismic_results/summary.json").read_text())
        self.assertLess(d["physics"]["max_residual_m_s2"],1e-7)
        self.assertGreater(d["ML"]["test_buildings"],0)
        self.assertGreaterEqual(d["ML"]["heldout_group_coverage"],0.)
        self.assertLessEqual(d["ML"]["heldout_group_coverage"],1.)
        self.assertLessEqual(d["best"]["capital_mCAD"],d["budget_mCAD"])
        self.assertTrue(Path("seismic_results/direct_validation.csv").is_file())

class BridgeTests(unittest.TestCase):
    def test_transition_rows_and_posterior(self):
        P=np.array([b.true_transition(x) for x in b.fleet()])
        np.testing.assert_allclose(P.sum(-1),1)
        _,a=b.posterior_counts(P)
        np.testing.assert_allclose(b.posterior_mean(a).sum(-1),1)
        sample=b.posterior_sample(a,np.random.default_rng(4))
        np.testing.assert_allclose(sample.sum(-1),1)
        self.assertTrue(np.all(sample[P==0]==0))

    def test_joint_transition_and_state_index(self):
        fleet=b.fleet()
        e=b.Environment(fleet,np.array([b.true_transition(x) for x in fleet]),650,horizon=3)
        np.testing.assert_array_equal(e.index(e.states),np.arange(e.N))
        np.testing.assert_allclose(e.K.sum(-1),1)
        self.assertTrue(np.all(e.spend<=650))
        state=e.index([1,2,3]);action=0;next_state=e.index([2,2,4])
        expected=np.prod([e.P[i,e.actions[action,i],e.states[state,i],e.states[next_state,i]] for i in range(3)])
        self.assertAlmostEqual(e.K[state,action,next_state],expected)

    def test_exact_policy_value(self):
        f=b.fleet()[:2]
        e=b.Environment(f,np.array([b.true_transition(x) for x in f]),550,horizon=4)
        pi,V=b.dynamic_program(e)
        np.testing.assert_allclose(b.evaluate_exact(e,pi),V[0],atol=1e-8)
        qpi,_=b.fitted_q_learning(e,64)
        self.assertTrue(np.all(b.evaluate_exact(e,qpi)>=V[0]-1e-7))

    def test_identity_chain_closed_form(self):
        a=b.benchmarks()
        self.assertTrue(a["budget_test"])
        self.assertTrue(a["sampled_Q_exact_deterministic_test"])

    def test_mc_consistent_with_exact_value(self):
        f=b.fleet()[:1];e=b.Environment(f,np.array([b.true_transition(f[0])]),550,horizon=5)
        pi,V=b.dynamic_program(e);state=[2]
        rng=np.random.default_rng(24)
        r=b.simulate(e,pi,state,rng.random((10000,5,1)))
        mean=r["total"].mean();se=r["total"].std(ddof=1)/np.sqrt(len(r["total"]))
        self.assertLess(abs(mean-V[0,e.index(state)]),4*se+1e-8)
        np.testing.assert_allclose(r["total"],r["agency"]+r["user"]+r["terminal"])

    def test_financial_output(self):
        d=json.loads(Path("bridge_results/summary.json").read_text())
        self.assertGreaterEqual(d["learned_policy_gap_vs_exact_DP_kCAD"],-1e-6)
        self.assertEqual(d["state_count"],125)
        self.assertGreater(d["training_transition_draws"],0)
        for r in d["heldout_true_model_policies"].values():
            self.assertGreaterEqual(r["ES95_PV_kCAD"],r["P95_PV_kCAD"]-1e-8)
            self.assertGreaterEqual(r["expected_PV_kCAD"],0)

if __name__=="__main__":unittest.main()
