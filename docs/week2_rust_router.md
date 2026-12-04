# Week-2 Rust router (in progress)

## Landed

- SABRE-inspired frontier router with lookahead score \(H\), seeded SWAP tie-break, and shortest-path stall fallback (`crates/qroute-router`).
- CLI: `qroute trial` / `compile` emit JSON trial records.
- Python: `trial_backend: rust` via subprocess (`qroute_py.rust_adapter`).
- Tests: Rust legal-route + determinism; Python adapter + scheduler smoke (**9** pytest tests).

## E2 smoke (`configs/pilot_rust.yaml`)

18 runs on the same 4-qubit toy batch. All policies tied at mean \(J \approx 2.021\) (mandatory ≈ 63.5 ms with subprocess overhead). No adaptive advantage — consistent with Week-1: toy instances are too small / too often zero-gain for scheduler signal.

## Expanded E2 smoke (`configs/pilot_rust_8q.yaml`)

8-logical circuits on `line16` (ghz / QAOA-ring / random-layer / easy-line). 18 runs.

After skipping Stage-B on 0-SWAP / no-2q incumbents (was burning extras on `easy_line*`):

| Policy @ budget | Mean \(J\) |
| --- | ---: |
| fixed/random @ 2× | 3.143 |
| adaptive @ 2× | 3.145 |
| fixed @ 4× | 3.140 |
| random @ 4× | 3.137 |
| adaptive @ 4× | 3.143 |

Still no adaptive win, but baselines improve slightly once budget is not wasted on already-legal circuits. Seeded Rust trials move \(J\) only a little on this set.

Fixtures added: `pilot_batch_8q.json`, `line16.json`, `heavyhex_like16.json`.

## Scheduler fixes

- Stage-B skips circuits whose Stage-A incumbent has `status=ok_no_2q` **or** `swap_count==0` under the fixed initial layout.
- Stage-A on the Rust backend uses `qroute trials` (one process for the whole batch) to cut spawn overhead; Stage-B still dispatches per trial.

## Semantic checks

Python `qroute_py.semantic` rebuilds the Rust `emitted` op list and checks process fidelity ≥ 1−ε after undoing the final layout (`easy_line4`, `ghz4` pass).

## Next

1. Broader property tests (random connected graphs; more circuit families).
2. Optional Stage-B batching / release binary defaults for lower overhead.
3. Harder workloads with real seed-to-seed \(J\) variance before claiming scheduler gains.
