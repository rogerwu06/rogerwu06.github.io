# AI, civil engineering and financial risk laboratory

Two independently implemented educational research projects. Source repositories below are conceptual comparisons, not copied source code. All building, bridge, loss, inspection and finance inputs are synthetic; do not use results for engineering, insurance or investment decisions. AI assistance and authorship should be described accurately.

## Projects

1. **Seismic portfolio risk and retrofit investment** — nonlinear bilinear SDOF Newmark simulation; grouped ExtraTrees demand surrogate; held-out building groups and group conformal calibration; correlated annual hazard events; direct damage and downtime; expected loss, VaR, expected shortfall, illustrative aggregate insurance premium, discounted avoided-loss NPV and exact small-budget retrofit enumeration. A separate scenario catalog is evaluated using direct structural simulation to quantify surrogate financial error.
   - References: [Pelicun](https://github.com/NHERI-SimCenter/pelicun), [DJURA](https://github.com/djura-risk-data-engineering/djura), [PBE](https://github.com/NHERI-SimCenter/PBE).
   - Main script: [seismic_portfolio.py](seismic_portfolio.py).
2. **Bridge capital allocation with reinforcement learning** — synthetic factored Markov deterioration process, Bayesian transition estimation, feasible annual intervention actions, finite-horizon fitted tabular Q-learning using sampled Bellman targets, exact dynamic programming comparison, paired Monte Carlo policy evaluations, lifecycle discounted costs, risk penalties, posterior sensitivity and capital/risk frontier.
   - References: [IMP-MARL](https://github.com/moratodpg/imp_marl), [GIAMS](https://github.com/vd1371/GIAMS), [Deep Q-learning bridge maintenance](https://github.com/tk-yasuno/dql-bridge-maintenance).
   - Main script: [bridge_capital_rl.py](bridge_capital_rl.py).

## Run
Python 3.11 recommended. Install dependencies and run from this folder:
```
python -m pip install -r requirements.txt
python seismic_portfolio.py
python bridge_capital_rl.py
python -m unittest discover -s tests -v
```
The main applications are each a single file; regression tests and the optional report generator are separate. CSV/JSON/NPZ outputs are stored in seismic_results and bridge_results. Change budget or Monte Carlo sample counts with command-line flags (see --help).

## Model limitations
Seismic: unit-mass SDOF is not a building frame model, synthetic motions are not recorded earthquakes or code spectra, loss curves are illustrative, group conformal validity requires exchangeability, portfolio extrapolation is not guaranteed, premium excludes expenses/capital/regulatory pricing, and retrofit costs/performance require actual engineering design. Annual aggregate insurance is simplified. The surrogate uncertainty stress is not a calibrated probability distribution.
Bridge: condition states and penalties are illustrative rather than collapse probabilities, transitions are synthetic with assumed known support, full observation and conditional independence are simplifying assumptions. The learned algorithm is fitted tabular Q-learning, not deep RL; exact DP is feasible only for small fleets. Lifecycle economics exclude taxes, inflation and other real procurement constraints. No real bridge inspection data or field validation.
