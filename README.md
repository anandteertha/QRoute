# QRoute

Adaptive, budget-aware quantum circuit compilation.

QRoute treats routing search as a **resource-allocation** problem: under a shared classical compute budget, allocate additional randomized routing trials where measured improvement per unit cost is expected to be largest, while still returning a valid route for every admitted circuit.

Repository: https://github.com/anandteertha/QRoute

**Status (2026-12-04):** Rust router + E2 harness working. Adaptive scheduling has **no deployable win** on current workloads; oracle analysis shows only ~0.05 online headroom vs **fixed** at 4×. Default recommendation: `fixed`. See [`docs/oracle_analysis.md`](docs/oracle_analysis.md).

## Research question

Under a common compute budget, does adaptive trial allocation improve batch circuit quality compared with fixed or random allocation?

Primary metric: paired mean normalized ranking proxy \(J\) at matched CPU budget. \(J\) is **not** measured fidelity.

## Tree

| Path | Role |
| --- | --- |
| `python/qroute_py` | JSON IR, metrics \(J\), Qiskit Sabre adapter, budget scheduler |
| `python/experiments` | Policy comparison runner (E1) |
| `crates/qroute-core` | Rust IR / hardware / mapping / metrics |
| `crates/qroute-router` | SABRE-inspired frontier router + stall fallback |
| `crates/qroute-cli` | `qroute validate` / `trial` / `compile` |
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
./scripts/build_release.ps1   # preferred binary for Python backend
cargo run -p qroute-cli --release -- validate --circuits benchmarks/circuits/pilot_batch.json --hardware benchmarks/hardware/line8.json
cargo run -p qroute-cli --release -- trial --circuit benchmarks/circuits/pilot_batch.json --hardware benchmarks/hardware/line8.json --circuit-id ghz4 --seed 11
```

`find_qroute_bin()` prefers `target/release/qroute` over debug.

## Commands

```powershell
# Python unit tests
$env:PYTHONPATH = ".\python"
pytest -q python/qroute_py/tests

# Week-1 E1 pilot (Qiskit Sabre + scheduler)
python -m experiments.compare --config configs/pilot.yaml

# E2 smoke (Rust trial backend + same scheduler)
python -m experiments.compare --config configs/pilot_rust.yaml
python -m experiments.compare --config configs/pilot_rust_16q.yaml

# Seed-to-seed J variance probe
python -m experiments.seed_variance --circuits benchmarks/circuits/pilot_batch_16q.json --hardware benchmarks/hardware/grid4x4.json --seeds 12

# Offline trial library + oracle / policy simulation
python -m experiments.trial_library --trials 32
python -m experiments.oracle_sim --multiplier 4

# Early-stop foresight probe study
python -m experiments.probe_foresight --trials 24 --probe-swaps 20
```

Raw pilot outputs: `benchmarks/results/pilot*` (gitignored). Decision write-up is committed under `docs/`.

## Path forward

1. **Done:** Rust frontier/lookahead router + stall fallback; Python `trial_backend: rust` via subprocess JSON.
2. **Next:** expand fixtures (8/16-qubit, grid/heavy-hex-like), add router property tests / semantic checks, profile Rust trial cost vs Qiskit.
3. **Before claims:** held-out adaptive vs baseline comparison on Rust at matched CPU; keep publishing honest null/negative findings.

Negative scheduler findings remain publishable; do not claim a ≥5% \(J\) win from the toy pilot.

## Spec

Project specification: local `QRoute_Project_Specification.docx`. This README tracks the implemented subset and decisions only.
