"""Independent regression tests: closed forms, conservation, failure cases and CLI artifacts.

Run from engineering-lab: python -m unittest discover -s tests -v
These tests do not establish field accuracy or engineering code compliance.
"""
import csv
import json
import math
import unittest
from pathlib import Path
import numpy as np
import frame_exchange as frame
import project_controls as controls
import foundation_dynamics as ssi
import pump_selection as pump
import piping_screen as piping
import flash_heat_recovery as process
import production_economics as petroleum

class FrameTests(unittest.TestCase):
    def setUp(self):
        self.E=2e8;self.I=.0003;self.A=.02
        self.m={"nodes":{"a":[0.,0.],"b":[4.,0.]},"sections":{"s":{"E":self.E,"A":self.A,"I":self.I}},
                "elements":{"ab":{"ends":["a","b"],"section":"s"}},"supports":{"a":[0,1,2]}}

    def test_axial_extension(self):
        r=frame.analyze_frame(self.m,{"nodal":{"b":[80,0,0]}})
        self.assertAlmostEqual(r["displacement"]["b"][0],80*4/(self.E*self.A),places=12)
        self.assertAlmostEqual(r["reaction"]["a"][0],-80,places=8)

    def test_uniform_cantilever_load(self):
        r=frame.analyze_frame(self.m,{"uniform_local":{"ab":[0,-20]}})
        self.assertAlmostEqual(r["displacement"]["b"][1],-20*4**4/(8*self.E*self.I),places=10)
        self.assertAlmostEqual(r["reaction"]["a"][2],20*4**2/2,places=7)

    def test_rotated_member(self):
        self.m["nodes"]["b"]=[0,4]
        r=frame.analyze_frame(self.m,{"nodal":{"b":[80,0,0]}})
        self.assertAlmostEqual(r["displacement"]["b"][0],80*4**3/(3*self.E*self.I),places=9)
        self.assertAlmostEqual(r["reaction"]["a"][2],80*4,places=8)

    def test_superposition(self):
        a={"nodal":{"b":[0,-20,0]}};b={"uniform_local":{"ab":[0,-5]}}
        ra=frame.analyze_frame(self.m,a);rb=frame.analyze_frame(self.m,b)
        rc=frame.analyze_frame(self.m,frame.combine_cases({"a":a,"b":b},{"a":1.25,"b":1.5}))
        np.testing.assert_allclose(rc["displacement"]["b"],1.25*np.array(ra["displacement"]["b"])+1.5*np.array(rb["displacement"]["b"]),atol=1e-10)

    def test_mechanism_rejected(self):
        self.m["supports"]={}
        with self.assertRaises(ValueError):frame.analyze_frame(self.m,{"nodal":{"b":[0,-20,0]}})

    def test_releases(self):
        self.m["supports"]={"a":[0,1],"b":[1]};self.m["elements"]["ab"]["releases"]=[2,5]
        r=frame.analyze_frame(self.m,{"uniform_local":{"ab":[0,-15]}})
        self.assertAlmostEqual(r["reaction"]["a"][1],30.)
        self.assertAlmostEqual(r["members"]["ab"]["max_abs_moment_kNm"],30.)
        self.assertAlmostEqual(r["members"]["ab"]["local_end_forces"][2],0.)

class ControlsTests(unittest.TestCase):
    def test_precedence_and_resource(self):
        cfg=controls.controls_input();t=cfg["tasks"]
        d={k:v["duration"][1] for k,v in t.items()}
        total,start,end=controls.resource_schedule(t,d,cfg["crew_capacity"])
        for k,v in t.items():
            self.assertAlmostEqual(end[k]-start[k],d[k])
            self.assertTrue(all(start[k]>=end[p] for p in v["predecessors"]))
        events=sorted(set(start.values())|set(end.values()))
        for a,b in zip(events,events[1:]):
            mid=(a+b)/2
            used=sum(t[k]["crew"] for k in t if start[k]<=mid<end[k])
            self.assertLessEqual(used,cfg["crew_capacity"])
        self.assertEqual(total,max(end.values()))

    def test_cycle_rejected(self):
        t={"a":{"predecessors":["b"],"crew":1},"b":{"predecessors":["a"],"crew":1}}
        with self.assertRaises(ValueError):controls.resource_schedule(t,{"a":1,"b":1},2)

    def test_simulation_reproducible(self):
        cfg=controls.controls_input();cfg["trials"]=35
        a,_=controls.optimize_crashing(cfg);b,_=controls.optimize_crashing(cfg)
        self.assertEqual(a,b)
        self.assertLessEqual(a["recommended"]["expected_penalized_cost_kCAD"],a["baseline_risk"]["expected_penalized_cost_kCAD"])

class SSITests(unittest.TestCase):
    def test_return_mapping_and_unloading(self):
        soil=ssi.SoilSpring(1000,20,.05)
        f,k,p=soil.response(.08,0)
        self.assertAlmostEqual(f,23)
        self.assertAlmostEqual(k,50)
        fu,ku,pu=soil.response(.07,p)
        self.assertAlmostEqual(fu,f-10)
        self.assertAlmostEqual(ku,1000)
        self.assertEqual(p,pu)

    def test_linear_limit_matches_separate_solver(self):
        dt=.01;seconds=8
        baseline,history=ssi.simulate(25e6,dt=dt,seconds=seconds)
        r,nonlinear=ssi.nonlinear_response(history[:,0],history[:,1],[120000,40000],18e6,ssi.SoilSpring(25e6,1e12,.08))
        np.testing.assert_allclose(nonlinear[:,2:4],history[:,2:4],atol=1e-8,rtol=1e-5)
        self.assertEqual(r["plastic_dissipation_J"],0)
        self.assertLess(r["energy_balance_relative"],.005)

    def test_yielding_energy(self):
        t=np.linspace(0,4,401);g=3*np.sin(2*np.pi*t)
        r,_=ssi.nonlinear_response(t,g,[120000,40000],18e6,ssi.SoilSpring(25e6,80000,.1))
        self.assertGreater(r["plastic_dissipation_J"],0)
        self.assertLess(r["energy_balance_relative"],.05)

class PumpTests(unittest.TestCase):
    def test_single_pump_no_pipe_loss(self):
        p=pump.PumpCurve("P",[0,.1,.2],[80,60,20],[0,.8,.7],[1,2,3],100)
        system={"discharge":[],"suction":[],"suction_abs_Pa":200000,"vapor_Pa":10000,"suction_elevation_m":0}
        r=pump.parallel_station([p],[1],system,1000,.001,60)
        self.assertAlmostEqual(r["flow_m3_s"],.1,places=8)
        self.assertAlmostEqual(r["shaft_kW"],1000*9.81*.1*60/.8/1000,places=6)

    def test_parallel_identical_pumps(self):
        p=pump.PumpCurve("P",[0,.1,.2],[80,60,20],[0,.8,.7],[1,2,3],100)
        system={"discharge":[],"suction":[],"suction_abs_Pa":200000,"vapor_Pa":10000,"suction_elevation_m":0}
        r=pump.parallel_station([p,p],[1,1],system,1000,.001,60)
        self.assertAlmostEqual(r["flow_m3_s"],.2,places=8)
        self.assertAlmostEqual(r["individual_flows"][0],r["individual_flows"][1])

    def test_invalid_curve(self):
        with self.assertRaises(ValueError):pump.PumpCurve("P",[0,.1,.2],[20,60,80],[0,.8,.7],[1,2,3],100)

    def test_no_extrapolation(self):
        p=pump.PumpCurve("P",[0,.1,.2],[80,60,20],[0,.8,.7],[1,2,3],100)
        self.assertIsNone(p.flow_at_head(1,1))

class PipeTests(unittest.TestCase):
    def test_weight_and_bending(self):
        s=piping.PipeSection(.3239,.012)
        m={"nodes":{"a":[0,0],"b":[5,0]},"sections":{"s":{"od_m":s.od_m,"thickness_m":s.thickness_m}},
           "pipes":{"p":{"ends":["a","b"],"section":"s"}},"supports":{"a":{"fixed":{"0":0,"1":0,"2":0}}}}
        r=piping.flexibility(m,{"gravity_factor":1})
        self.assertAlmostEqual(r["support_reactions_N_Nm"]["a"][1],s.line_weight*5,places=7)
        self.assertAlmostEqual(r["node_displacements_m_rad"]["b"][1],-s.line_weight*5**4/(8*s.E_Pa*s.inertia),places=10)

    def test_thermal_support_reaction(self):
        r=piping.pipe_benchmarks()
        self.assertAlmostEqual(r["free_expansion_m"],.012)
        self.assertAlmostEqual(r["restrained_stress_MPa"],240.)

    def test_pressure_only_inner_wall(self):
        s=piping.PipeSection(.3239,.012)
        m={"nodes":{"a":[0,0],"b":[5,0]},"sections":{"s":{"od_m":s.od_m,"thickness_m":s.thickness_m}},
           "pipes":{"p":{"ends":["a","b"],"section":"s"}},"supports":{"a":{"fixed":{"0":0,"1":0,"2":0}}}}
        P=4e6;r=piping.flexibility(m,{"pressure_Pa":P})
        # Closed-ended thick cylinder von Mises at inner surface.
        exact=math.sqrt(3)*P*s.ro**2/(s.ro**2-s.ri**2)/1e6
        self.assertAlmostEqual(r["member_results"]["p"]["elastic_normal_VM_MPa"],exact,places=8)

class ProcessTests(unittest.TestCase):
    def test_rr_balance(self):
        v,x,y=process.rr_split(np.array([.5,.5]),np.array([2.,.5]))
        self.assertAlmostEqual(v,.5)
        np.testing.assert_allclose((1-v)*x+v*y,[.5,.5])

    def test_fugacity_and_material(self):
        r=process.pr_flash(330,2)
        np.testing.assert_allclose((1-r["vapor_fraction"])*r["x"]+r["vapor_fraction"]*r["y"],process.Z,atol=1e-8)
        self.assertLess(r["fugacity_log_error"],1e-6)

    def test_low_pressure_limit(self):
        phi,z=process.pr_phase(500,.0001,process.Z,"vapor")
        self.assertLess(abs(z-1),1e-3)
        self.assertLess(np.linalg.norm(phi,np.inf),1e-3)

class EconomicsTests(unittest.TestCase):
    def test_deterministic_cashflow(self):
        c=petroleum.economics_config()
        c.update({"uptime":1,"royalty_fraction":0,"fixed_opex_CAD_month":0,"variable_opex_CAD_bbl":0,"discount_rate":.12,
                  "investment_CAD":100,"abandonment_CAD":0})
        r=petroleum.monthly_economics([100,100],50,c)
        expected=sum(100*30.4375*50/(1.12**(i/12)) for i in (1,2))-100
        self.assertAlmostEqual(r["NPV_CAD"],expected)

    def test_zero_volatility_prices(self):
        c=petroleum.economics_config();c["price_volatility_per_year"]=0
        a=petroleum.oil_price_paths(5,24,c,np.random.default_rng(1))
        np.testing.assert_allclose(a[0],a[4])
        self.assertTrue(np.all(np.diff(a[0])>0))

    def test_exact_curve_calibration(self):
        t=np.arange(48.);q=petroleum.arps(t,1200,.13,.7)
        p=petroleum.calibrate(t,q,"hyperbolic")
        np.testing.assert_allclose(p,[1200,.13,.7],rtol=1e-5)

    def test_economic_limit(self):
        c=petroleum.economics_config()
        r=petroleum.monthly_economics(np.zeros(10),75,c)
        self.assertEqual(r["economic_months"],0)
        self.assertEqual(r["economic_recovery_bbl"],0)

class OutputTests(unittest.TestCase):
    def test_outputs_when_present(self):
        specs={"frame_results/advanced/frame_analysis.json":"benchmarks",
               "controls_results/advanced/analysis.json":"recommended",
               "ssi_results/advanced/summary.json":"cases",
               "pump_results/advanced/station_dispatch.json":"dispatch",
               "piping_results/advanced/verification.json":"free_expansion_m",
               "process_results/advanced/pareto.json":"benchmarks",
               "production_results/advanced/report.json":"selected_model"}
        for file,key in specs.items():
            p=Path(file)
            self.assertTrue(p.is_file(),"Run all seven default scripts before the tests: "+file)
            self.assertIn(key,json.loads(p.read_text()))
        for file in ("controls_results/advanced/recommended_trials.csv","pump_results/advanced/dispatch_candidates.csv",
                     "piping_results/advanced/network_comparison.csv","process_results/advanced/separator_sensitivity.csv",
                     "production_results/advanced/forecast_bands.csv"):
            with Path(file).open() as f:self.assertGreater(len(list(csv.reader(f))),1)

if __name__=="__main__":
    unittest.main()
