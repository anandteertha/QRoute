"""Measure whether early-stop probes predict full-route J (foresight proxy)."""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from qroute_py.ir import load_batch, load_hardware  # noqa: E402
from qroute_py.rust_adapter import run_rust_trials_batch  # noqa: E402
from qroute_py.scheduler import _seed_stream  # noqa: E402


def spearman(xs: list[float], ys: list[float]) -> float:
    def rank(vals: list[float]) -> list[float]:
        order = sorted(range(len(vals)), key=lambda i: vals[i])
        ranks = [0.0] * len(vals)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = 0.5 * (i + j) + 1.0
            for k in range(i, j + 1):
                ranks[order[k]] = avg
            i = j + 1
        return ranks

    rx, ry = rank(xs), rank(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) or 1.0
    return num / den


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--circuits", type=Path, default=Path("benchmarks/circuits/pilot_batch_16q.json"))
    p.add_argument("--hardware", type=Path, default=Path("benchmarks/hardware/grid4x4.json"))
    p.add_argument("--trials", type=int, default=24)
    p.add_argument("--root-seed", type=int, default=0)
    p.add_argument("--probe-twoq", type=int, default=None)
    p.add_argument("--probe-swaps", type=int, default=None)
    p.add_argument("--out", type=Path, default=Path("benchmarks/results/probe_foresight.json"))
    args = p.parse_args(argv)
    if args.probe_twoq is None and args.probe_swaps is None:
        args.probe_swaps = 12

    circuits = load_batch(ROOT / args.circuits if not args.circuits.is_absolute() else args.circuits)
    hardware = load_hardware(ROOT / args.hardware if not args.hardware.is_absolute() else args.hardware)

    report: dict = {
        "probe_twoq": args.probe_twoq,
        "probe_swaps": args.probe_swaps,
        "trials": args.trials,
        "circuits": {},
    }
    for circuit in circuits:
        if circuit.id.startswith("easy"):
            continue
        layout = {i: i for i in range(circuit.num_logical)}
        jobs = [
            (circuit, _seed_stream(args.root_seed, circuit.id, t), layout)
            for t in range(args.trials)
        ]
        t0 = time.perf_counter()
        full = run_rust_trials_batch(jobs, hardware)
        full_ms = (time.perf_counter() - t0) * 1000.0
        t1 = time.perf_counter()
        probe = run_rust_trials_batch(
            jobs,
            hardware,
            max_twoq_exec=args.probe_twoq,
            max_swaps=args.probe_swaps,
        )
        probe_ms = (time.perf_counter() - t1) * 1000.0

        full_j = [r.metrics.j for r in full]
        probe_j = [r.metrics.j for r in probe]
        # Can probe rank seeds the same way as full for oracle_online arm choice?
        # For each trial index, compare whether probe_j and full_j order circuits...
        corr = spearman(probe_j, full_j)
        # Top-1 agreement: seed with best probe vs best full
        best_probe = min(range(len(probe_j)), key=lambda i: probe_j[i])
        best_full = min(range(len(full_j)), key=lambda i: full_j[i])
        report["circuits"][circuit.id] = {
            "spearman": corr,
            "top1_agree": best_probe == best_full,
            "full_ms": full_ms,
            "probe_ms": probe_ms,
            "speedup": full_ms / max(probe_ms, 1e-9),
            "full_mean_j": sum(full_j) / len(full_j),
            "probe_mean_j": sum(probe_j) / len(probe_j),
            "mean_cli_full_ms": sum(r.wall_ms for r in full) / len(full),
            "mean_cli_probe_ms": sum(r.wall_ms for r in probe) / len(probe),
        }
        row = report["circuits"][circuit.id]
        print(
            f"{circuit.id}: spearman={corr:+.3f} top1={row['top1_agree']} "
            f"speedup={row['speedup']:.2f}x cli_full={row['mean_cli_full_ms']:.3f} "
            f"cli_probe={row['mean_cli_probe_ms']:.3f}"
        )

    out = ROOT / args.out if not args.out.is_absolute() else args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
