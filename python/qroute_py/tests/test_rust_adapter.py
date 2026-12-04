from pathlib import Path

import pytest

from qroute_py.ir import load_batch, load_hardware
from qroute_py.rust_adapter import RustAdapterError, find_qroute_bin, run_rust_trial
from qroute_py.scheduler import ScheduleConfig, run_scheduler


ROOT = Path(__file__).resolve().parents[3]


def test_rust_binary_available():
    try:
        bin_path = find_qroute_bin()
    except RustAdapterError:
        pytest.skip("qroute binary not built")
    assert bin_path.exists()


def test_rust_trial_routes_ghz():
    try:
        find_qroute_bin()
    except RustAdapterError:
        pytest.skip("qroute binary not built")
    hardware = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    circuits = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")
    ghz = next(c for c in circuits if c.id == "ghz4")
    result = run_rust_trial(ghz, hardware, seed=11)
    assert result.status in {"ok", "ok_no_2q"}
    assert result.metrics.j >= 0
    assert result.final_layout
    # GHZ on a line from trivial layout needs SWAPs.
    assert result.metrics.swap_count >= 1


def test_scheduler_with_rust_backend_smoke():
    try:
        find_qroute_bin()
    except RustAdapterError:
        pytest.skip("qroute binary not built")
    hardware = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    circuits = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")
    result = run_scheduler(
        circuits,
        hardware,
        ScheduleConfig(
            cpu_ms=200.0,
            policy="adaptive",
            root_seed=3,
            max_extra_trials=8,
            trial_backend="rust",
        ),
    )
    assert result.feasible
    assert result.incumbents["no_2q"].n_extra == 0
    assert result.incumbents["easy_line4"].n_extra == 0
