# 16q policy / κ ablation (Rust E2)

Config: `configs/pilot_rust_16q_ablate.yaml`  
Hardware: `grid4x4` · Circuits: `pilot_batch_16q` · Budget: 4× mandatory · Seeds: 0–4  
Binary: release `qroute` · 55 runs · mandatory ≈ 116 ms

## Mean \(J\) @ 4× (lower is better)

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

## Takeaways

1. **Exploration matters:** removing the exploration term / floor (`adaptive_no_explore`) is clearly worse (+0.21 \(J\)).
2. **Adaptive still does not beat equal fixed shares** on this smoke; best κ settings are within ~0.001 of fixed (noise-level).
3. Random and round-robin are slightly behind fixed.
4. Do **not** claim a scheduler win. Next levers: better improvement signal (not just EMA of rare positive Δ), cost-normalized priorities with less timer noise, and larger seed counts.

`compare.py` now accepts optional `kappa_grid` for adaptive-family policies.
