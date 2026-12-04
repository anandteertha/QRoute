# Offline trial library & oracle analysis (16q / grid4x4)

Library: 32 Rust trials/circuit, `root_seed=0`  
Builders: `python -m experiments.trial_library`, `python -m experiments.oracle_sim`

## Per-circuit headroom (Stage-A \(J\) − best logged \(J\))

| Circuit | Stage-A | Best | Headroom |
| --- | ---: | ---: | ---: |
| star16 | 3.080 | 2.600 | 0.480 |
| qft16_skeleton | 3.225 | 2.697 | 0.528 |
| random_layer16 | 3.292 | 2.858 | 0.433 |
| nonlocal16 | 3.900 | 3.156 | 0.744 |
| easy_grid16 | 0.850 | 0.850 | 0.000 |

## Mean batch \(J\) under budget (lower better)

| Policy | 2× | 4× | 8× |
| --- | ---: | ---: | ---: |
| stage_a_only | 2.869 | 2.869 | 2.869 |
| **fixed** | 2.787 | **2.614** | 2.491 |
| random | 2.781 | 2.616 | 2.501 |
| adaptive (EMA+UCB) | 2.825 | 2.702 | 2.486 |
| stay_on_winner / fixed_bonus* | — | 2.659 | 2.486 |
| explore_then_focus | — | 2.649 | 2.518 |
| **oracle_online** (omniscient arm choice, ordered streams) | **2.768** | **2.563** | 2.486 |
| oracle_offline (may reorder trials) | 2.432 | 2.432 | 2.432 |
| utopia_best_each | 2.432 | 2.432 | 2.432 |

\*stay-on-winner and fixed_bonus1/2/3 tied on this library.

## Interpretation

1. **Offline portfolio value is large** (oracle_offline − fixed ≈ −0.18 at 4×), but that oracle **reorders** logged seeds — not an online policy.
2. **Fair online headroom is small but real** (oracle_online − fixed ≈ −0.05 at 4×): knowing which circuit’s *next* seed improves helps.
3. **No simple online heuristic beaten fixed at 4×** among: adaptive, gap, plateau, focus-worst, stay-on-winner, explore-then-focus. Several are harmful.
4. At **8×**, adaptive / stay-on-winner / online-oracle converge (~2.486) and only barely beat fixed (2.491).
5. **Noisy foresight still wins** (σ≤0.20 ≈ oracle_online); early-stop routing probes do **not** provide that signal — see [`foresight.md`](foresight.md).
6. **MVP recommendation:** default to **fixed** equal shares for deployment claims; keep adaptive as a researched baseline; treat ≥5% adaptive wins as requiring a real next-trial \(J\) predictor or a different workload.

## Commands

```powershell
./scripts/build_release.ps1
$env:QROUTE_BIN = "$PWD\target\release\qroute.exe"
$env:PYTHONPATH = ".\python"
python -m experiments.trial_library --trials 32
python -m experiments.oracle_sim --multiplier 4
```
