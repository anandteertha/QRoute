# Week-1 pilot decision (E1 / Qiskit Sabre)

Date: 2026-12-04  
Config: `configs/pilot.yaml`  
Command: `python -m experiments.compare --config configs/pilot.yaml`  
Environment: CSC569 venv, Qiskit 2.5.2 / Aer 0.17.2  
Raw runs: `benchmarks/results/pilot/` (local; gitignored)

## Result (lower mean \(J\) is better)

| Policy @ budget | Mean \(J\) (5 seeds) |
| --- | ---: |
| fixed @ 2× | 2.138 |
| random @ 2× | 2.143 |
| **adaptive @ 2×** | **2.165** |
| fixed @ 4× | 2.165 |
| random @ 4× | 2.133 |
| **adaptive @ 4×** | **2.171** |

Mandatory Stage-A cost ≈ **25.4 ms** (process/wall charged with `tau_min`).  
30 runs completed; all feasible.

Paired gaps (adaptive − baseline); negative would favor adaptive:

- vs fixed @2×: **+0.027** (0/5 wins)
- vs random @2×: **+0.022** (0/5 wins)
- vs fixed @4×: **+0.005** (1/5 wins)
- vs random @4×: **+0.037** (0/5 wins)

### What the telemetry shows

- Extra trials rarely improve the incumbent (example adaptive seed0 @4×: **2 / 28** accepted improvements; most extras are zero-gain).
- `no_2q` correctly received **0** extra trials; `easy_line4` already sits at \(J=1.0\) but still absorbs exploration budget.
- Adaptive allocation is alive (non-uniform extras), but on this fixture the ranking proxy does not move enough for a ≥5% mean-\(J\) win.
- Trial cost is tiny and timer-limited; scheduler overhead / wall charging can dominate true search signal on 4-qubit toys.

**Research claim from this pilot: none.** Null/negative adaptive result on the toy batch. That is an acceptable Week-1 outcome under the spec.

## Decision gate: custom Rust router

| Question | Verdict |
| --- | --- |
| Did we validate the scheduler harness on a strong existing router? | **Yes** (seeded SabreSwap single-trial interface, shared metrics, fixed/random/adaptive policies, manifests). |
| Did adaptive beat baselines enough to justify research claims? | **No** on this pilot. |
| Go/no-go on a custom Rust router? | **Conditional GO** as a *separable engineering* track (E2), not as evidence that adaptive scheduling works. |

### Why still build Rust now

1. **E2 needs a controllable trial engine** — cancellable workers, explicit stall guards, deterministic cost accounting without opaque Qiskit pass internals.
2. **Separate router quality from scheduler effect** — required by the evaluation matrix; Python-only E1 cannot finish that separation.
3. **Cheaper trials** — on larger circuits, lower per-trial overhead is what makes budget allocation measurable; the toy pilot is cost-starved for signal, not proof the idea is wrong.
4. Spec already treats the Rust engine as a **second, separable contribution**; Week-1 only required Qiskit validation before *committing* to that build, not a positive adaptive win.

### What would flip this to NO-GO / pause

- Inability to keep the Python scheduler as the source of truth while swapping trial backends.
- Scope creep into parsers, QPU access, or ML policies before E2 equivalence tests exist.

## Path forward

### Immediate (Week 2 start)

1. Stand up a Cargo workspace: `qroute-core` → `qroute-router` → `qroute-cli` (JSON IR parity with Python).
2. Implement greedy + SABRE-inspired frontier router with stall fallback; property tests for injectivity / legal edges / termination.
3. Keep Python scheduler calling either Qiskit or Rust trials through the same `TrialResult` contract (subprocess JSON first).

### Before any performance claim

1. Expand the **Python E1** pilot: 8/16-qubit families, grid + heavy-hex-like, ≥10 seeds, budgets from measured mandatory cost, held-out weights/κ.
2. Add ablations already named in the spec (`round_robin`, `adaptive_no_explore`, complexity-only).
3. Only after E2: compare adaptive vs baselines on the Rust engine at matched CPU.

### Success bar (unchanged)

≥5% lower mean \(J\) at matched compute on held-out workloads with an uncertainty interval excluding zero — still a **target**, not a prerequisite for shipping a rigorous negative finding.

## Resume-safe wording after this pilot

> Built a reproducible Qiskit-backed batch routing scheduler (fixed/random/adaptive) with telemetry; on a 4-qubit synthetic pilot, adaptive did not beat fixed/random. Proceeding to a Rust trial engine to separate router and scheduler effects under controlled budgets.
