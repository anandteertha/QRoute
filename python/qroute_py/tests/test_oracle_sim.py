"""Unit checks for offline oracle simulation helpers (no Rust required)."""

from experiments.oracle_sim import (
    Arm,
    mean_j,
    run_fixed,
    run_oracle_offline,
    run_oracle_online,
)


def _toy_library() -> dict:
    # Two circuits; second seed improves only circuit A.
    return {
        "circuits": {
            "A": {
                "trials": [
                    {"j": 3.0, "charge_ms": 1.0, "swap_count": 1, "status": "ok"},
                    {"j": 2.0, "charge_ms": 1.0, "swap_count": 1, "status": "ok"},
                    {"j": 2.0, "charge_ms": 1.0, "swap_count": 1, "status": "ok"},
                ]
            },
            "B": {
                "trials": [
                    {"j": 3.0, "charge_ms": 1.0, "swap_count": 1, "status": "ok"},
                    {"j": 2.9, "charge_ms": 1.0, "swap_count": 1, "status": "ok"},
                    {"j": 2.8, "charge_ms": 1.0, "swap_count": 1, "status": "ok"},
                ]
            },
        }
    }


def _arms_from_library(library: dict) -> dict[str, Arm]:
    arms = {}
    for cid, payload in library["circuits"].items():
        arm = Arm(circuit_id=cid, trials=list(payload["trials"]))
        tr = arm.take()
        arm.incumbent_j = float(tr["j"])
        arm.ema_tau = float(tr["charge_ms"])
        arm.skip = int(tr.get("swap_count", 0)) == 0
        arms[cid] = arm
    return arms


def test_oracle_offline_beats_or_matches_fixed_on_toy():
    lib = _toy_library()
    budget = 4.0  # stage A uses 2; one extra each under fixed
    fixed = run_fixed(_arms_from_library(lib), budget)
    offline = run_oracle_offline(_arms_from_library(lib), budget)
    online = run_oracle_online(_arms_from_library(lib), budget)
    assert offline <= fixed + 1e-9
    assert online <= fixed + 1e-9
    assert mean_j(_arms_from_library(lib)) == 3.0
