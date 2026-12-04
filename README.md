# QRoute

Adaptive, budget-aware quantum circuit compilation.

QRoute treats routing search as a **resource-allocation** problem: under a shared classical compute budget, allocate additional randomized routing trials where measured improvement per unit cost is expected to be largest, while still returning a valid route for every admitted circuit.

Status: Week-1 Python pilot in progress (Qiskit SabreSwap trials + scheduler). Custom Rust router is intentionally deferred until the scheduler hypothesis is tested.

Repository: https://github.com/anandteertha/QRoute

## Research question

Under a common compute budget, does adaptive trial allocation improve batch circuit quality compared with fixed or random allocation?

Primary metric: paired mean normalized ranking proxy \(J\) at matched CPU budget. \(J\) is **not** measured fidelity.

## Week-1 MVP (this tree)

| Module | Role |
| --- | --- |
| `python/qroute_py` | JSON IR, metrics \(J\), Qiskit Sabre adapter, budget scheduler |
| `python/experiments` | Policy comparison runner |
| `benchmarks/` | Synthetic hardware + small circuit fixtures |
| `configs/pilot.yaml` | Preregistered pilot settings |

Policies implemented: `fixed`, `random`, `round_robin`, `adaptive`, `adaptive_no_explore`.

## Environment

Use the existing CSC569 virtualenv (Qiskit 2.5.2 / Aer 0.17.2):

```powershell
cd C:\Users\anand\Development\quantum
.\csc569\Scripts\activate
cd projects\qroute
pip install -r requirements.txt   # no-op if already satisfied; installs pytest if missing
```

## Commands

Validate fixtures / unit tests:

```powershell
$env:PYTHONPATH = ".\python"
pytest -q python/qroute_py/tests
```

Run the Week-1 policy comparison pilot:

```powershell
$env:PYTHONPATH = ".\python"
python -m experiments.compare --config configs/pilot.yaml
```

Outputs land in `benchmarks/results/pilot/` (gitignored raw runs except `.gitkeep`).

## Decision gate

Validate the scheduler with Qiskit’s Sabre router **before** committing to a custom Rust compiler. Negative experimental results are acceptable; unsupported novelty or performance claims are not.

## Spec

Project specification: `QRoute_Project_Specification.docx` (local authoring copy). This README tracks the implemented subset only.
