# Week-2 Rust router (in progress)

## Landed

- SABRE-inspired frontier router with lookahead score \(H\), seeded SWAP tie-break, and shortest-path stall fallback (`crates/qroute-router`).
- CLI: `qroute trial` / `trials` / `compile` emit JSON trial records.
- Python: `trial_backend: rust` via subprocess (`qroute_py.rust_adapter`), Stage-A batching.
- Property tests: random connected graphs + random circuits (`proptest`).
- Semantic checks: process fidelity for `easy_line4` / `ghz4`.
- Release binary helper: `scripts/build_release.ps1` (Python prefers `target/release/qroute`).

## Policy smoke summary

| Experiment | Adaptive vs best baseline |
| --- | --- |
| 4q Qiskit E1 | worse / flat |
| 4q Rust | flat |
| 8q Rust line16 | slightly worse |
| **16q Rust grid4x4** | **still worse** (random best @4×: 2.442 vs adaptive 2.473) |

16q mandatory ≈ 41.5 ms (release + batched Stage A). `easy_grid16` correctly gets **0** Stage-B extras.

## Seed variance (why 16q matters)

See [`seed_variance.md`](seed_variance.md). Hard 16q circuits show std(\(J\)) ≈ 0.1–0.22 across seeds — finally a regime where allocation *could* help. Adaptive still does not win with current κ / EMA settings.

## Ablation (16q @ 4×, 5 seeds)

See [`ablation_16q.md`](ablation_16q.md). **fixed** best (2.431); best adaptive κ ≈ tied; **adaptive_no_explore** much worse (2.641). Exploration helps; current adaptive priority still does not beat equal shares.

## Next

1. Improve the Stage-B signal (credit rare improvements more sharply; reduce wall-timer noise in τ).
2. Stage-B multi-trial batching / persistent worker.
3. Held-out topologies and ≥10 seeds only after a priority change beats fixed on the training 16q set.
