# Engineering computational studies — review drafts

Seven independent, AI-assisted educational research prototypes aligned with the Plans tab. Source repositories below are comparable projects, not code copied into this collection. Review and understand the algorithms before claiming personal authorship or including them on a resume. No proprietary employer or research data used. Not for engineering decisions.

## Run
Python 3.10+; pip install -r requirements.txt. Run each Python file from this directory. Each contains a reproducible sample, internal assertions and CSV/JSON results. The sample data are synthetic; external software and field validation remain outstanding. All seven scripts compiled and executed successfully in [GitHub Actions run 46198736021](https://github.com/rogerwu06/rogerwu06.github.io/actions/runs/46198736021), Python 3.11.18, NumPy 2.4.6 and SciPy 1.17.1. These are smoke and internal checks only, not external validation.

| Script | Method / intended verification | Comparable reference |
|---|---|---|
| frame_exchange.py | Restricted STAAD geometry and axial areas, neutral CSV/JSON, unsupported records audit, direct stiffness truss reaction/force benchmark | https://github.com/BHoM/SAP2000_Toolkit ; https://github.com/DannCarlo/openbuilding |
| project_controls.py | CPM, correlated cost/schedule Monte Carlo, criticality, EAC, simple hand-calculated network | https://github.com/arikanatakan/pmcontrols |
| foundation_dynamics.py | 2DOF linear SSI, Rayleigh damping, Newmark, time-step refinement and equilibrium checks; footing bearing/sliding screening | https://github.com/Dr-Wahab/Bridge-Pier-with-Soil-Structure-Interaction-OpenSeesPy- |
| pump_selection.py | Darcy friction, curve root, VFD speed sensitivity, NPSH margin, uncertainty ranking | https://github.com/aks498-cmyk/pumpsizer |
| piping_screen.py | Lamé pressure, beam gravity, elastic thermal restraint, parameter grid and scaling checks | https://github.com/denisgomes/psi |
| flash_heat_recovery.py | Wilson K and Rachford–Rice flash, material balance and sensible heat recovery | https://github.com/DanWBR/dwsim-case-library |
| production_economics.py | Arps robust fit, chronological holdout, residual bootstrap, terminal decline, discounted future cash flow | https://github.com/khb-git/decline-curve-analysis ; https://github.com/bolleddupraveen/oil-gas-economics-dca |

## Important gaps
- Frame exchange: CSV handoff only; not native SAP2000/RISA conversion. No code design parameters transferred automatically. Validate actual formats and compare frame models and load combinations before expanding.
- Project controls: simplified cost model; no resource leveling, actual construction data or PMI credential.
- SSI: synthetic motion and linear stiffness; no nonlinear pile springs, site-specific response spectrum or code-compliant bearing checks. Negative bearing pressure means full-contact assumption fails.
- Pump: fictitious curves and fixed fluid-property samples; no vendor data, viscosity correction or transient analysis.
- Piping: straight simply supported pipe, not a network or B31.3 code stress acceptance check; no SIFs, fatigue, expansion loops or allowable stresses.
- Process: idealized equilibrium and sensible heat only; no latent heat, EOS, hydraulic sizing or DWSIM comparison.
- Production: synthetic demo by default; supply public production CSV yourself. Future-only economics, simplified royalty and cost assumptions; no historical EUR, taxes or reserves certification.

## Recorded demonstration results

- Structural: symmetric 100 kN truss benchmark passed the 50 kN support reaction and analytical axial-force assertions.
- Project controls: 64-day baseline, CAD 780,000 budget, 5,000 trials; P80 duration 77.48 days and P80 cost CAD 876,078.
- SSI: equilibrium residual and time-step drift convergence assertions passed across the specified stiffness cases.
- Pump: fictional Pump B at 75% speed, 0.06071 m³/s, 35.75 m head, 21.91 kW shaft power and 100% pass fraction in 400 sampled scenarios; not a vendor selection.
- Piping: 108 elastic screening cases completed.
- Process: at 330 K and 2 MPa, vapor fraction 0.7302; simplified sensible heat recovered 53.72 kW.
- Production: 5.68% holdout MAPE on synthetic data; forward NPV −CAD 591,921 at CAD 75/bbl and breakeven CAD 80.85/bbl.

All results are demonstrations from synthetic data and cannot establish real-world accuracy.
