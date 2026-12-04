"""Compare scheduling policies under matched CPU budgets (Week-1 E1 pilot)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))

from qroute_py.ir import load_batch, load_hardware  # noqa: E402
from qroute_py.scheduler import (  # noqa: E402
    ScheduleConfig,
    _charge_ms,
    _seed_stream,
    run_scheduler,
    summarize_result,
)


def measure_mandatory_cost_ms(circuits, hardware, seed: int, heuristic: str, weights) -> float:
    from qroute_py.qiskit_adapter import run_sabre_trial, trivial_layout

    total = 0.0
    for c in circuits:
        layout = trivial_layout(c.num_logical, hardware.num_physical)
        tr = run_sabre_trial(
            c,
            hardware,
            seed=_seed_stream(seed, c.id, 0),
            initial_layout=layout,
            heuristic=heuristic,
            weights=tuple(weights),
        )
        total += _charge_ms(tr, tau_min_ms=1.0)
    return max(total, 1.0)


def run_pilot(config_path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    hardware = load_hardware(ROOT / raw["hardware"])
    circuits = load_batch(ROOT / raw["circuits"])
    weights = tuple(raw.get("weights", [0.4, 0.2, 0.4]))
    heuristic = raw.get("heuristic", "basic")
    policies = raw.get("policies", ["fixed", "random", "adaptive"])
    seeds = list(raw.get("root_seeds", [0, 1, 2]))
    multipliers = list(raw.get("budget_multipliers", [2.0, 4.0]))
    out_dir = ROOT / raw.get("out_dir", "benchmarks/results/pilot")
    out_dir.mkdir(parents=True, exist_ok=True)

    # Precompute mandatory-pass cost on this pilot instance (training/pilot only).
    base_cost = measure_mandatory_cost_ms(circuits, hardware, seed=seeds[0], heuristic=heuristic, weights=weights)

    kappa_default = float(raw.get("kappa", 0.05))
    kappa_grid = raw.get("kappa_grid")
    if kappa_grid is None:
        kappa_grid = [kappa_default]

    rows: list[dict[str, Any]] = []
    for mult in multipliers:
        budget = base_cost * float(mult)
        for seed in seeds:
            for policy in policies:
                # Only sweep kappa for adaptive-family policies.
                kappas = kappa_grid if str(policy).startswith("adaptive") else [kappa_default]
                for kappa in kappas:
                    result = run_scheduler(
                        circuits,
                        hardware,
                        ScheduleConfig(
                            cpu_ms=budget,
                            policy=policy,
                            root_seed=int(seed),
                            heuristic=heuristic,
                            weights=weights,
                            kappa=float(kappa),
                            ema_alpha=float(raw.get("ema_alpha", 0.3)),
                            explore_every=int(raw.get("explore_every", 10)),
                            trial_backend=raw.get("trial_backend", "qiskit"),
                        ),
                    )
                    summary = summarize_result(result)
                    label = (
                        f"{policy}_k{kappa}"
                        if str(policy).startswith("adaptive") and len(kappas) > 1
                        else policy
                    )
                    summary.update(
                        {
                            "budget_multiplier": mult,
                            "mandatory_cpu_ms": base_cost,
                            "kappa": float(kappa),
                            "policy_label": label,
                        }
                    )
                    rows.append(summary)
                    run_path = out_dir / f"{label}_seed{seed}_x{mult}.json"
                    run_path.write_text(
                        json.dumps(
                            {
                                "summary": summary,
                                "records": result.records,
                                "decisions": result.decisions,
                            },
                            indent=2,
                        ),
                        encoding="utf-8",
                    )

    # Aggregate mean_j by policy label / multiplier.
    aggregate: dict[str, Any] = {}
    for row in rows:
        key = f"{row.get('policy_label', row['policy'])}@x{row['budget_multiplier']}"
        aggregate.setdefault(key, []).append(row["mean_j"])
    report = {
        "config": raw,
        "mandatory_cpu_ms": base_cost,
        "mean_j_by_policy": {k: sum(v) / len(v) for k, v in aggregate.items()},
        "n_runs": len(rows),
        "rows": rows,
    }
    (out_dir / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="QRoute Week-1 policy comparison pilot")
    parser.add_argument("--config", type=Path, default=ROOT / "configs" / "pilot.yaml")
    args = parser.parse_args(argv)
    report = run_pilot(args.config)
    print(json.dumps(report["mean_j_by_policy"], indent=2))
    print(f"wrote {report['n_runs']} runs; mandatory_cpu_ms={report['mandatory_cpu_ms']:.3f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
