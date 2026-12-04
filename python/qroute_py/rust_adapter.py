"""Subprocess backend that runs seeded trials via the qroute Rust CLI."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import time
from typing import Any, Sequence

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
        "qroute binary not found; build with "
        "`cargo build -p qroute-cli --release` (preferred) or "
        "`cargo build -p qroute-cli`, or set QROUTE_BIN. "
        "See scripts/build_release.ps1."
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


def _payload_to_result(payload: dict[str, Any], *, cpu_ms: float, wall_ms: float) -> TrialResult:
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


def run_rust_trials_batch(
    jobs: Sequence[tuple[Circuit, int, dict[int, int]]],
    hardware: Hardware,
    *,
    heuristic: str = "basic",
    bin_path: Path | None = None,
    max_twoq_exec: int | None = None,
    max_swaps: int | None = None,
) -> list[TrialResult]:
    """Run many trials in one `qroute trials` process.

    Each job is (circuit, seed, initial_layout).
    """
    if not jobs:
        return []
    qroute = bin_path or find_qroute_bin()
    tmp_dir = ROOT / "runs" / "rust_trials"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time() * 1000)
    jobs_path = tmp_dir / f"jobs_{stamp}.json"
    hw_path = tmp_dir / f"hardware_{stamp}.json"
    payload_jobs = []
    for circuit, seed, layout in jobs:
        job = {
            "circuit": _circuit_to_json_obj(circuit),
            "seed": int(seed),
            "initial_layout": {str(k): int(v) for k, v in layout.items()},
            "heuristic": heuristic,
        }
        if max_twoq_exec is not None:
            job["max_twoq_exec"] = int(max_twoq_exec)
        if max_swaps is not None:
            job["max_swaps"] = int(max_swaps)
        payload_jobs.append(job)
    jobs_path.write_text(json.dumps({"jobs": payload_jobs}), encoding="utf-8")
    hw_path.write_text(json.dumps(_hardware_to_json_obj(hardware)), encoding="utf-8")

    cmd = [
        str(qroute),
        "trials",
        "--jobs",
        str(jobs_path),
        "--hardware",
        str(hw_path),
        "--heuristic",
        heuristic,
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
            f"qroute trials failed ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    try:
        payloads = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RustAdapterError(f"invalid JSON from qroute trials: {proc.stdout[:500]}") from exc
    if not isinstance(payloads, list) or len(payloads) != len(jobs):
        raise RustAdapterError(
            f"expected {len(jobs)} trial results, got {type(payloads)} len={getattr(payloads, '__len__', lambda: '?')()}"
        )
    # Spread measured spawn+compute time across jobs as a fallback; prefer per-trial CLI times.
    share_wall = wall_ms / max(1, len(payloads))
    share_cpu = cpu_ms / max(1, len(payloads))
    return [_payload_to_result(p, cpu_ms=share_cpu, wall_ms=share_wall) for p in payloads]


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
    """Run one Rust router trial (thin wrapper over the batch API)."""
    _ = weights
    layout = initial_layout or {i: i for i in range(circuit.num_logical)}
    return run_rust_trials_batch(
        [(circuit, seed, layout)],
        hardware,
        heuristic=heuristic,
        bin_path=bin_path,
    )[0]
