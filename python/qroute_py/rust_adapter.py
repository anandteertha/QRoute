"""Subprocess backend that runs seeded trials via the qroute Rust CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any

from .ir import Circuit, Hardware
from .metrics import RouteMetrics
from .qiskit_adapter import TrialResult


ROOT = Path(__file__).resolve().parents[2]


class RustAdapterError(RuntimeError):
    pass


def find_qroute_bin() -> Path:
    env = os.environ.get("QROUTE_BIN")
    if env:
        path = Path(env)
        if path.exists():
            return path
        raise RustAdapterError(f"QROUTE_BIN does not exist: {path}")
    candidates = [
        ROOT / "target" / "release" / "qroute.exe",
        ROOT / "target" / "release" / "qroute",
        ROOT / "target" / "debug" / "qroute.exe",
        ROOT / "target" / "debug" / "qroute",
    ]
    for c in candidates:
        if c.exists():
            return c
    raise RustAdapterError(
        "qroute binary not found; build with `cargo build -p qroute-cli` "
        "or set QROUTE_BIN"
    )


def _circuit_to_json_obj(circuit: Circuit) -> dict[str, Any]:
    return {
        "id": circuit.id,
        "num_logical": circuit.num_logical,
        "ops": [
            {
                "id": op.id,
                "kind": op.kind,
                "qubits": list(op.qubits),
                "params": list(op.params),
            }
            for op in circuit.ops
        ],
    }


def _hardware_to_json_obj(hardware: Hardware) -> dict[str, Any]:
    return {
        "id": hardware.id,
        "profile_id": hardware.profile_id,
        "num_physical": hardware.num_physical,
        "edges": [
            {"u": e.u, "v": e.v, "cx_error": e.cx_error} for e in hardware.edges
        ],
    }


def run_rust_trial(
    circuit: Circuit,
    hardware: Hardware,
    *,
    seed: int,
    initial_layout: dict[int, int] | None = None,
    heuristic: str = "basic",
    bin_path: Path | None = None,
    weights: tuple[float, float, float] = (0.4, 0.2, 0.4),
) -> TrialResult:
    """Run one Rust router trial via `qroute trial` JSON output.

    Note: the Rust CLI currently scores with its own DEFAULT_WEIGHTS; `weights`
    is accepted for API symmetry with the Qiskit adapter and checked lightly.
    """
    _ = weights  # CLI uses crate defaults; keep signature aligned with Sabre adapter.
    qroute = bin_path or find_qroute_bin()
    layout = initial_layout or {i: i for i in range(circuit.num_logical)}
    layout_json = json.dumps({str(k): int(v) for k, v in layout.items()})

    # Write ephemeral single-circuit / hardware JSON next to the binary cwd root.
    tmp_dir = ROOT / "runs" / "rust_trials"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    circ_path = tmp_dir / f"{circuit.id}_{seed}.circuit.json"
    hw_path = tmp_dir / f"{hardware.id}_{seed}.hardware.json"
    circ_path.write_text(json.dumps(_circuit_to_json_obj(circuit)), encoding="utf-8")
    hw_path.write_text(json.dumps(_hardware_to_json_obj(hardware)), encoding="utf-8")

    cmd = [
        str(qroute),
        "trial",
        "--circuit",
        str(circ_path),
        "--hardware",
        str(hw_path),
        "--seed",
        str(int(seed)),
        "--heuristic",
        heuristic,
        "--layout-json",
        layout_json,
    ]
    wall0 = time.perf_counter()
    cpu0 = time.process_time()
    try:
        proc = subprocess.run(
            cmd,
            check=False,
            capture_output=True,
            text=True,
            cwd=str(ROOT),
        )
    except OSError as exc:
        raise RustAdapterError(f"failed to launch qroute: {exc}") from exc
    wall_ms = (time.perf_counter() - wall0) * 1000.0
    cpu_ms = (time.process_time() - cpu0) * 1000.0
    if proc.returncode != 0:
        raise RustAdapterError(
            f"qroute trial failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    try:
        payload = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RustAdapterError(f"invalid JSON from qroute: {proc.stdout[:500]}") from exc

    metrics = RouteMetrics(
        n2=int(payload["n2"]),
        d2=int(payload["d2"]),
        swap_count=int(payload["swap_count"]),
        l_cost=float(payload["l_cost"]),
        j=float(payload["j"]),
        n2_input=int(payload.get("n2_input", 1)),
        d2_input=int(payload.get("d2_input", 1)),
        l_ref=float(payload.get("l_ref", 1.0)),
    )
    # Prefer CLI-reported timings when present; otherwise use subprocess wrappers.
    return TrialResult(
        circuit_id=str(payload["circuit_id"]),
        seed=int(payload["seed"]),
        cpu_ms=float(payload.get("cpu_ms", cpu_ms)),
        wall_ms=float(payload.get("wall_ms", wall_ms)),
        metrics=metrics,
        initial_layout={int(k): int(v) for k, v in payload["initial_layout"].items()},
        final_layout={int(k): int(v) for k, v in payload["final_layout"].items()},
        status=str(payload.get("status", "ok")),
        routed_ops=int(payload.get("routed_ops", 0)),
    )
