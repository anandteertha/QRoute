# 16q policy / κ ablation (Rust E2)

## A. Baseline priority (EMA + UCB explore)

Config: `configs/pilot_rust_16q_ablate.yaml`  
Hardware: `grid4x4` · Circuits: `pilot_batch_16q` · Budget: 4× mandatory · Seeds: 0–4  
Binary: release `qroute` · 55 runs · mandatory ≈ 116 ms

| Policy | Mean \(J\) |
| --- | ---: |
| **fixed** | **2.4306** |
| adaptive κ=0.01 | 2.4316 |
| adaptive κ=0.2 | 2.4316 |
| adaptive κ=0.05 | 2.4334 |
| adaptive κ=1.0 | 2.4334 |
| random | 2.4360 |
| round_robin | 2.4360 |
| adaptive_no_explore (all κ) | 2.6407 |

### Takeaways (A)

1. **Exploration matters:** `adaptive_no_explore` is clearly worse (+0.21 \(J\)).
2. **Adaptive still does not beat equal fixed shares**; best κ ≈ tied with fixed (~0.001).
3. Do **not** claim a scheduler win.

## B. Priority v2 attempt (cumulative rate + stale bonus) — regression

Config: `configs/pilot_rust_16q_priority_v2.yaml` · 5 seeds · 4×

| Policy | Mean \(J\) |
| --- | ---: |
| fixed | 2.452 |
| random | 2.454 |
| adaptive κ=0.01 | 2.537 |
| adaptive κ=0.05 | 2.539 |
| adaptive κ=0.2 | 2.550 |

Cumulative/stale priority **hurt** adaptive (~+0.09 vs fixed). Reverted decision rule to EMA+UCB; kept cumulative fields on `Incumbent` for telemetry / better fixed-share accounting only.

## Status

Best current adaptive ≈ fixed on 16q training smoke; no deployable win. Next signal work should be validated against this EMA baseline before replacing it.
