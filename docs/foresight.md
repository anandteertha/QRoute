# Foresight proxy study

Goal: approach `oracle_online` (~−0.05 \(J\) vs fixed at 4×) without knowing the next trial’s true \(J\).

## What failed

### Seed / lag statistics
On the 16q library, lag-1 autocorrelation of \(J\) is ≈ 0; seed magnitude correlates weakly. Stay-on-winner is therefore weakly justified.

### Early-stop probes (`max_twoq_exec` / `max_swaps`)
Full Rust routes are already ~0.1–1.7 ms. Probes are only ~1.1–1.6× faster and **do not rank seeds**:

| Circuit | probe mode | Spearman(probe, full) | top-1 agree |
| --- | --- | ---: | --- |
| star16 | twoq≤8 | ~1.0 | yes (short circuit) |
| qft16 | twoq≤8 / swaps≤20 | ~0 / ~0 | no |
| random_layer16 | swaps≤40 | 0.52 | yes |
| nonlocal16 | swaps≤40 | 1.0 | yes (often finishes) |
| qft16 | swaps≤40 | −0.32 | accidental |

Hard circuits (especially QFT) need nearly a full route before seed identity shows up in \(J\). Paying a probe for every eligible arm is not a win.

## What still works (upper bounds)

Noisy omniscient arm choice remains strong even with substantial noise:

| Policy @ 4× | Mean \(J\) |
| --- | ---: |
| fixed | 2.614 |
| oracle_online | 2.563 |
| noisy σ=0.05 | 2.563 |
| noisy σ=0.10 | 2.565 |
| noisy σ=0.20 | 2.567 |

So a **mid-accuracy predictor of next-trial \(J\)** would suffice — we just do not have one from early-stop routing or seed features yet.

## Engineering fallout

- Added router/CLI `max_twoq_exec` and `max_swaps` for probe experiments.
- Stage-B for Rust **`fixed` / `round_robin`** now runs **batched rounds** (one subprocess per round) to cut spawn overhead where foresight is not available.

## Commands

```powershell
python -m experiments.probe_foresight --trials 24 --probe-swaps 20
python -m experiments.oracle_sim --multiplier 4
```
