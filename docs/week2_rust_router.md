# Week-2 Rust router (in progress)

## Landed

- SABRE-inspired frontier router with lookahead score \(H\), seeded SWAP tie-break, and shortest-path stall fallback (`crates/qroute-router`).
- CLI: `qroute trial` / `compile` emit JSON trial records.
- Python: `trial_backend: rust` via subprocess (`qroute_py.rust_adapter`).
- Tests: Rust legal-route + determinism; Python adapter + scheduler smoke (**9** pytest tests).

## E2 smoke (`configs/pilot_rust.yaml`)

18 runs on the same 4-qubit toy batch. All policies tied at mean \(J \approx 2.021\) (mandatory ≈ 63.5 ms with subprocess overhead). No adaptive advantage — consistent with Week-1: toy instances are too small / too often zero-gain for scheduler signal.

## Next

1. Larger fixtures (8/16 logical qubits; grid + sparse topologies).
2. Semantic / property tests (operator equality on tiny circuits; random graph termination).
3. Profile Rust vs Qiskit per-trial cost; only then expand adaptive comparisons.
