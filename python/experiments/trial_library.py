"""Build a multi-seed Rust trial library for offline oracle / policy simulation."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from qroute_py.ir import load_batch, load_hardware  # noqa: E402
from qroute_py.rust_adapter import run_rust_trials_batch  # noqa: E402
from qroute_py.scheduler import _charge_ms, _seed_stream  # noqa: E402


def build_library(
    *,
    circuits_path: Path,
    hardware_path: Path,
    trials_per_circuit: int,
    root_seed: int,
    out_path: Path,
) -> dict:
    hardware = load_hardware(hardware_path)
    circuits = load_batch(circuits_path)
    library: dict = {
        "hardware": hardware.id,
        "circuits_path": str(circuits_path),
        "hardware_path": str(hardware_path),
        "trials_per_circuit": trials_per_circuit,
        "root_seed": root_seed,
        "circuits": {},
    }

    for circuit in circuits:
        layout = {i: i for i in range(circuit.num_logical)}
        jobs = [
            (circuit, _seed_stream(root_seed, circuit.id, t), layout)
            for t in range(trials_per_circuit)
        ]
        results = run_rust_trials_batch(jobs, hardware)
        rows = []
        for t, result in enumerate(results):
            charge = _charge_ms(result, tau_min_ms=1.0)
            rows.append(
                {
                    "trial_index": t,
                    "seed": result.seed,
                    "j": result.metrics.j,
                    "n2": result.metrics.n2,
                    "d2": result.metrics.d2,
                    "swap_count": result.metrics.swap_count,
                    "cpu_ms": result.cpu_ms,
                    "wall_ms": result.wall_ms,
                    "charge_ms": charge,
                    "status": result.status,
                }
            )
        library["circuits"][circuit.id] = {
            "num_logical": circuit.num_logical,
            "trials": rows,
            "best_j": min(r["j"] for r in rows),
            "worst_j": max(r["j"] for r in rows),
            "stage_a_j": rows[0]["j"],
            "stage_a_charge_ms": rows[0]["charge_ms"],
        }
        print(
            f"{circuit.id}: stage_a={rows[0]['j']:.4f} best={library['circuits'][circuit.id]['best_j']:.4f} "
            f"unique_j={len({round(r['j'], 10) for r in rows})} swaps0={rows[0]['swap_count']}"
        )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(library, indent=2), encoding="utf-8")
    print(f"wrote {out_path}")
    return library


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--circuits", type=Path, default=Path("benchmarks/circuits/pilot_batch_16q.json"))
    p.add_argument("--hardware", type=Path, default=Path("benchmarks/hardware/grid4x4.json"))
    p.add_argument("--trials", type=int, default=32)
    p.add_argument("--root-seed", type=int, default=0)
    p.add_argument(
        "--out",
        type=Path,
        default=Path("benchmarks/results/trial_library_16q.json"),
    )
    args = p.parse_args(argv)
    circuits = args.circuits if args.circuits.is_absolute() else ROOT / args.circuits
    hardware = args.hardware if args.hardware.is_absolute() else ROOT / args.hardware
    out = args.out if args.out.is_absolute() else ROOT / args.out
    build_library(
        circuits_path=circuits,
        hardware_path=hardware,
        trials_per_circuit=args.trials,
        root_seed=args.root_seed,
        out_path=out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
