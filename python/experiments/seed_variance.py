"""Probe seed-to-seed J variance for a circuit under the Rust router."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from statistics import mean, pstdev

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from qroute_py.ir import load_batch, load_hardware  # noqa: E402
from qroute_py.rust_adapter import run_rust_trials_batch  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--circuits", type=Path, required=True)
    p.add_argument("--hardware", type=Path, required=True)
    p.add_argument("--seeds", type=int, default=16)
    p.add_argument("--root-seed", type=int, default=0)
    args = p.parse_args(argv)

    hardware = load_hardware(ROOT / args.hardware if not args.hardware.is_absolute() else args.hardware)
    circuits = load_batch(ROOT / args.circuits if not args.circuits.is_absolute() else args.circuits)

    report = {"hardware": hardware.id, "seeds": args.seeds, "circuits": {}}
    for circuit in circuits:
        layout = {i: i for i in range(circuit.num_logical)}
        jobs = [
            (circuit, args.root_seed + k * 1009 + 13, layout) for k in range(args.seeds)
        ]
        results = run_rust_trials_batch(jobs, hardware)
        js = [r.metrics.j for r in results]
        swaps = [r.metrics.swap_count for r in results]
        report["circuits"][circuit.id] = {
            "mean_j": mean(js),
            "std_j": pstdev(js) if len(js) > 1 else 0.0,
            "min_j": min(js),
            "max_j": max(js),
            "unique_j": len(set(round(x, 10) for x in js)),
            "mean_swaps": mean(swaps),
            "unique_swaps": len(set(swaps)),
        }
        print(
            f"{circuit.id}: mean_j={mean(js):.4f} std={report['circuits'][circuit.id]['std_j']:.4f} "
            f"range=[{min(js):.4f},{max(js):.4f}] unique_j={report['circuits'][circuit.id]['unique_j']} "
            f"unique_swaps={report['circuits'][circuit.id]['unique_swaps']}"
        )

    out = ROOT / "benchmarks" / "results" / "seed_variance.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
