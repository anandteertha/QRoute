# Seed-to-seed \(J\) variance probe

Command:

```powershell
./scripts/build_release.ps1
$env:QROUTE_BIN = "$PWD\target\release\qroute.exe"
$env:PYTHONPATH = ".\python"
python -m experiments.seed_variance --circuits benchmarks/circuits/pilot_batch_8q.json --hardware benchmarks/hardware/line16.json --seeds 16
python -m experiments.seed_variance --circuits benchmarks/circuits/pilot_batch_16q.json --hardware benchmarks/hardware/grid4x4.json --seeds 12
```

## Results (2026-12-04, release binary)

### 8q on line16 (16 seeds)

| Circuit | mean \(J\) | std | unique \(J\) |
| --- | ---: | ---: | ---: |
| ghz8 | 3.571 | 0 | 1 |
| qaoa_ring8 | 2.009 | 0.050 | 7 |
| random_layer8 | 6.351 | 0.183 | 9 |
| easy_line8 | 1.000 | 0 | 1 |

### 16q on grid4x4 (12 seeds)

| Circuit | mean \(J\) | std | unique \(J\) |
| --- | ---: | ---: | ---: |
| star16 | 2.880 | 0.197 | 4 |
| qft16_skeleton | 3.030 | 0.115 | 12 |
| random_layer16 | 3.229 | 0.220 | 8 |
| nonlocal16 | 3.473 | 0.132 | 12 |

Harder 16q instances finally show **non-trivial seed diversity** (std ≈ 0.1–0.22). That is the regime where adaptive allocation *could* matter.

### Follow-up pilot (`configs/pilot_rust_16q.yaml`, 3 seeds × {2×,4×})

| Policy @ budget | Mean \(J\) |
| --- | ---: |
| fixed @ 2× | 2.489 |
| random/adaptive @ 2× | 2.496 |
| fixed @ 4× | 2.454 |
| **random @ 4×** | **2.442** |
| adaptive @ 4× | 2.473 |

Adaptive still does not beat random/fixed on this first 16q smoke (0/3 paired wins vs random @4×). Variance exists; the current UCB-like priority is not exploiting it yet.
