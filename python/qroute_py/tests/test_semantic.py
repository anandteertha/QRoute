from pathlib import Path

import pytest

from qroute_py.ir import load_batch, load_hardware
from qroute_py.rust_adapter import RustAdapterError, find_qroute_bin
from qroute_py.semantic import rust_route_process_fidelity


ROOT = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="module")
def rust_ready():
    try:
        find_qroute_bin()
    except RustAdapterError:
        pytest.skip("qroute binary not built")


def test_easy_line4_fidelity(rust_ready):
    hardware = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    circuits = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")
    c = next(x for x in circuits if x.id == "easy_line4")
    fid = rust_route_process_fidelity(c, hardware, seed=0)
    assert fid >= 1.0 - 1e-6


def test_ghz4_fidelity(rust_ready):
    hardware = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    circuits = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")
    c = next(x for x in circuits if x.id == "ghz4")
    fid = rust_route_process_fidelity(c, hardware, seed=11)
    assert fid >= 1.0 - 1e-6
