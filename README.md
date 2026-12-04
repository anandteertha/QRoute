# QRoute

Adaptive, budget-aware quantum circuit compilation.

QRoute treats routing search as a **resource-allocation** problem: under a shared classical compute budget, allocate additional randomized routing trials where measured improvement per unit cost is expected to be largest, while still returning a valid route for every admitted circuit.

Repository: https://github.com/anandteertha/QRoute

**Status (2026-12-04):** Week-1 Python pilot complete. Adaptive did **not** beat fixed/random on the toy 4-qubit batch (null/negative). **Conditional GO** on the Rust router as a separable E2 engineering track — see [`docs/week1_pilot_decision.md`](docs/week1_pilot_decision.md).

## Research question

Under a common compute budget, does adaptive trial allocation improve batch circuit quality compared with fixed or random allocation?

Primary metric: paired mean normalized ranking proxy \(J\) at matched CPU budget. \(J\) is **not** measured fidelity.

## Tree

| Path | Role |
| --- | --- |
| `python/qroute_py` | JSON IR, metrics \(J\), Qiskit Sabre adapter, budget scheduler |
| `python/experiments` | Policy comparison runner (E1) |
| `crates/qroute-core` | Rust IR / hardware / mapping / metrics |
| `crates/qroute-router` | Rust trial engine (**stub** → SABRE-inspired next) |
| `crates/qroute-cli` | `qroute validate` / stub `compile` |
| `benchmarks/` | Synthetic hardware + small circuit fixtures |
| `configs/pilot.yaml` | Preregistered pilot settings |
| `docs/week1_pilot_decision.md` | Pilot numbers + Rust go/no-go |

Policies implemented in Python: `fixed`, `random`, `round_robin`, `adaptive`, `adaptive_no_explore`.

## Environment

Python (CSC569 venv — Qiskit 2.5.2 / Aer 0.17.2):

```powershell
cd C:\Users\anand\Development\quantum
.\csc569\Scripts\activate
cd projects\qroute
pip install -r requirements.txt
```

Rust (Cargo 1.89+):

```powershell
cargo test --workspace
cargo run -p qroute-cli -- validate --circuits benchmarks/circuits/pilot_batch.json --hardware benchmarks/hardware/line8.json
```

## Commands

```powershell
# Python unit tests
$env:PYTHONPATH = ".\python"
pytest -q python/qroute_py/tests

# Week-1 E1 pilot (Qiskit Sabre + scheduler)
python -m experiments.compare --config configs/pilot.yaml
```

Raw pilot outputs: `benchmarks/results/pilot/` (gitignored). Decision write-up is committed under `docs/`.

## Path forward

1. **Now:** implement real Rust frontier/lookahead router + stall fallback; keep Python scheduler as policy owner.
2. **Then:** subprocess/JSON trial backend so E2 reuses the same scheduler against Rust trials.
3. **Before claims:** expand E1 (larger circuits/topologies/seeds) and only then test adaptive vs baselines on Rust at matched CPU.

Negative scheduler findings remain publishable; do not claim a ≥5% \(J\) win from the toy pilot.

## Spec

Project specification: local `QRoute_Project_Specification.docx`. This README tracks the implemented subset and decisions only.
