# Engineering Computational Laboratory

Seven independent, AI-assisted computational engineering studies covering structural mechanics, construction project controls, geotechnical dynamics, hydraulics, process piping, thermodynamics and petroleum economics. Designed as reviewable research implementations: each main study is a standalone Python file with reproducible synthetic examples, configurable inputs, documented assumptions, internal benchmarks and machine-readable outputs.

**Verification:** all seven expanded scripts compiled and executed on Python 3.11. An independent regression suite of **27 tests passed**, and the graphical HTML report and CSV/JSON results were archived successfully in [GitHub Actions run 46199675311](https://github.com/rogerwu06/rogerwu06.github.io/actions/runs/46199675311). Open the run and download the engineering-results artifact; extract it and open engineering_results.html. This is numerical and software verification, not external engineering validation.

## Run locally

```bash
git clone --branch engineering-studies-review https://github.com/rogerwu06/rogerwu06.github.io.git
cd rogerwu06.github.io/engineering-lab
python -m pip install -r requirements.txt
python frame_exchange.py
python project_controls.py
python foundation_dynamics.py
python pump_selection.py
python piping_screen.py
python flash_heat_recovery.py
python production_economics.py
python -m unittest discover -s tests -v
python tools/render_results.py
```

Each script writes its own results directory. Advanced input templates are saved to the advanced subdirectory of the corresponding results folder. Run the default example once, then copy and modify the generated JSON input. Use `python SCRIPT.py --advanced --config INPUT.json --out OUTPUT_DIR`. For production rate data, use `python production_economics.py --advanced --csv well.csv --config economics.json --out well_results`. The CSV must contain month and rate_bbl_day columns, at least 30 ordered positive monthly rates, and no unhandled shut-in or missing months. The default scripts run both the original baseline and expanded study. The advanced flag runs only the expanded study. A real acceleration record may be supplied to the SSI configuration via motion_csv (time_s and acceleration_m_s2 columns). The frame legacy parser accepts a restricted STAAD input subset via --staad; the expanded solver uses its explicitly documented neutral JSON format. Use the generated default inputs as schemas.

## Studies

| Study | Expanded numerical methods | Benchmark | Comparable independent work |
|---|---|---|---|
| [Structural model interchange](frame_exchange.py) | STAAD subset audit, planar Euler–Bernoulli frame stiffness, coordinate transforms, consistent distributed loads, static condensation of moment releases, member-force diagrams, load combinations and envelopes | Axial extension, cantilever deflection, simply supported moment, rotated member, superposition and mechanism detection | [BHoM SAP2000 Toolkit](https://github.com/BHoM/SAP2000_Toolkit) |
| [Project controls and risk](project_controls.py) | CPM, resource-constrained serial schedule generation, correlated Monte Carlo cost and duration, common-random-number crash-alternative screening, P90 and conditional tail cost | Precedence, crew capacity, deterministic network, reproducibility and baseline alternative | [PyJobShop](https://github.com/PyJobShop/PyJobShop) |
| [Nonlinear soil–structure interaction](foundation_dynamics.py) | Two-mass dynamic system, bilinear kinematic-hardening soil spring, return mapping, Newton–Newmark integration, energy dissipation and time-step refinement | Elastic limit versus separate linear solver, cyclic unloading, zero motion, yielding energy balance | [OpenSeesPy SSI example](https://github.com/Dr-Wahab/Bridge-Pier-with-Soil-Structure-Interaction-OpenSeesPy-) |
| [Pump station dispatch](pump_selection.py) | Digitized pump curves, affinity laws, implicit Colebrook friction, series/parallel network balance, multi-pump speed dispatch, NPSH and motor constraints, duty-cycle reliability and energy | Hagen–Poiseuille laminar head, identical parallel branches and pumps, affinity scaling, ideal no-loss system | [EPA WNTR](https://github.com/USEPA/WNTR) |
| [Piping flexibility](piping_screen.py) | Planar pipe-frame network, anchor constraints, support springs, prescribed movement, thermal equivalent nodal forces, gravity, Lamé pressure stress, expansion-loop sensitivity | Free and restrained thermal expansion, cantilever gravity, closed-ended thick-cylinder stress | [Pipe Stress Infinity](https://github.com/denisgomes/psi) |
| [Hydrocarbon separation](flash_heat_recovery.py) | Peng–Robinson mixture EOS and roots, fugacity coefficients, successive-substitution isothermal flash, two-stage component balance, approximate heating/cooling and Pareto recovery study | Ideal-gas limit, analytical Rachford–Rice example, component balance and phase fugacity equality | [DWSIM](https://github.com/DanWBR/dwsim) |
| [Petroleum forecasting and economics](production_economics.py) | Exponential, hyperbolic, harmonic and stretched-exponential decline; expanding-window selection and holdout; terminal decline; block bootstrap; mean-reverting price simulation; discounted cash flow and price/cost sensitivity | Exact decline recovery, hand-calculated NPV, zero-volatility paths, economic limit and terminal transition | [Equinor decline curve analysis](https://github.com/equinor/decline-curve-analysis), [khb-git decline curve analysis](https://github.com/khb-git/decline-curve-analysis) |

The reference repositories are comparable work, not source code copied into these studies. Independent implementation does not imply original scientific discovery. All authorship and AI assistance should be described accurately; review and understand each method before claiming it as personal portfolio work.

## Recorded checks

* All seven expanded examples succeeded in [run 46199408008](https://github.com/rogerwu06/rogerwu06.github.io/actions/runs/46199408008), repeated with 27 independent tests in [run 46199675311](https://github.com/rogerwu06/rogerwu06.github.io/actions/runs/46199675311).
* Frame: cantilever analytical tip displacement −0.18 m and simply supported maximum bending moment 45 kN·m reproduced.
* Nonlinear SSI: peak drift difference on time-step refinement 1.135%; nonlinear energy checks passed.
* Project controls: resource-constrained scenario study selected the no-crash alternative under its illustrative expected penalized-cost objective; P90 duration 82.44 days, P90 cost CAD 954,560, joint schedule/cost success 61.73%.
* Pump: three duty conditions, hydraulic and affinity-law benchmarks passed.
* Piping: four routed networks with sustained, thermal and operating load cases; free expansion and restrained stress checks passed.
* Process: 16 two-stage separator temperature/pressure cases; phase fugacity and material balance checks passed.
* Petroleum: hyperbolic decline selected on the synthetic example; exact exponential, discounted cash flow and price-process checks passed.

## Limits and next validation

- **Interchange:** neutral JSON/CSV export and limited STAAD input are working. Native SAP2000 and RISA export/import and detailed design-code mappings have not been implemented or verified. The plane frame solver does not handle 3D torsion, geometric nonlinearity or connection design.
- **Project controls:** serial scheduling is a heuristic, not a proven global RCPSP optimum; crashing screens alternatives and optimizes the shortlisted set. Synthetic task data and simplified cost/risk distributions; no real construction record.
- **SSI:** nonlinear lumped spring and two masses, not distributed pile p–y/t–z/Q–z or site response. Synthetic acceleration by default. Compare against a calibrated OpenSees or ABAQUS model and recorded ground motion before use.
- **Pump:** example curves are fictional. No manufacturer-specific viscosity correction, transient water hammer, cavitation modeling or pressure surge certification. Optimization searches a discrete speed grid.
- **Piping:** planar elastic beam network with simplified pressure stresses. No elbow flexibility/SIF, torsion, ASME allowable stress categories, fatigue or code acceptance. Requires independent comparison with a piping package.
- **Process:** Peng–Robinson phase equilibrium with zero binary interaction parameters and no full tangent-plane stability analysis; enthalpy and heat recovery are simplified. No verified DWSIM comparison or final vessel sizing.
- **Petroleum:** default history and commodity price paths are synthetic. AER history has not been retrieved; input CSV support exists. No tax model, certified reserves or real-world forecasting validation.

Not for engineering decisions. No proprietary employer or research data are included.
