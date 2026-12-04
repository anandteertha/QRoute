from pathlib import Path

import pytest

from qroute_py.ir import IRError, load_batch, load_hardware, parse_circuit, parse_hardware


ROOT = Path(__file__).resolve().parents[3]


def test_load_pilot_fixtures():
    hw = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    assert hw.num_physical == 8
    batch = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")
    assert len(batch) >= 4
    assert len({c.id for c in batch}) == len(batch)


def test_rejects_unsupported_gate():
    with pytest.raises(IRError, match="unsupported"):
        parse_circuit(
            {
                "id": "bad",
                "num_logical": 2,
                "ops": [{"id": "r", "kind": "reset", "qubits": [0]}],
            }
        )


def test_rejects_disconnected_hardware():
    with pytest.raises(IRError, match="connected"):
        parse_hardware(
            {
                "id": "disc",
                "num_physical": 3,
                "edges": [{"u": 0, "v": 1, "cx_error": 0.01}],
            }
        )
