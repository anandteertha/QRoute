"""Qiskit adapter: IR <-> QuantumCircuit, basis normalization, seeded Sabre trials."""

from __future__ import annotations

from dataclasses import dataclass
import time
from typing import Any

from qiskit import QuantumCircuit
from qiskit.circuit.library import standard_gates
from qiskit.transpiler import CouplingMap, Layout, PassManager
from qiskit.transpiler.passes import (
    ApplyLayout,
    EnlargeWithAncilla,
    FullAncillaAllocation,
    SabreSwap,
    SetLayout,
)

from .ir import Circuit, Hardware, Op
from .metrics import RouteMetrics, score_route, two_qubit_depth, two_qubit_gate_count


ONEQ = {
    "x": standard_gates.XGate,
    "y": standard_gates.YGate,
    "z": standard_gates.ZGate,
    "h": standard_gates.HGate,
    "s": standard_gates.SGate,
    "sdg": standard_gates.SdgGate,
    "t": standard_gates.TGate,
    "tdg": standard_gates.TdgGate,
    "sx": standard_gates.SXGate,
    "sxdg": standard_gates.SXdgGate,
}


@dataclass
class TrialResult:
    circuit_id: str
    seed: int
    cpu_ms: float
    wall_ms: float
    metrics: RouteMetrics
    initial_layout: dict[int, int]
    final_layout: dict[int, int]
    status: str = "ok"
    routed_ops: int = 0


class AdapterError(RuntimeError):
    pass


def circuit_to_qiskit(circuit: Circuit, *, include_barriers: bool = True) -> QuantumCircuit:
    qc = QuantumCircuit(circuit.num_logical, name=circuit.id)
    for op in circuit.ops:
        if op.kind == "barrier":
            if include_barriers:
                qc.barrier(*op.qubits)
            continue
        if op.kind == "measure":
            # Terminal measurements are handled by the evaluation adapter later.
            continue
        if op.kind == "cx":
            qc.cx(op.qubits[0], op.qubits[1])
        elif op.kind == "cz":
            qc.cz(op.qubits[0], op.qubits[1])
        elif op.kind == "swap":
            qc.swap(op.qubits[0], op.qubits[1])
        elif op.kind == "rx":
            qc.rx(op.params[0], op.qubits[0])
        elif op.kind == "ry":
            qc.ry(op.params[0], op.qubits[0])
        elif op.kind == "rz":
            qc.rz(op.params[0], op.qubits[0])
        elif op.kind == "p":
            qc.p(op.params[0], op.qubits[0])
        elif op.kind == "u":
            theta, phi, lam = (list(op.params) + [0.0, 0.0, 0.0])[:3]
            qc.u(theta, phi, lam, op.qubits[0])
        elif op.kind in ONEQ:
            qc.append(ONEQ[op.kind](), [op.qubits[0]])
        else:
            raise AdapterError(f"unsupported op kind at emit time: {op.kind}")
    return qc


def normalize_basis(qc: QuantumCircuit) -> QuantumCircuit:
    """Normalize to a CX + 1q basis used for fair routing comparisons."""
    from qiskit.compiler import transpile

    return transpile(
        qc,
        basis_gates=["id", "rz", "sx", "x", "cx"],
        optimization_level=0,
        seed_transpiler=0,
    )


def hardware_coupling_map(hardware: Hardware) -> CouplingMap:
    # Bidirectional CX on a symmetric coupling graph.
    edges = [(e.u, e.v) for e in hardware.edges] + [(e.v, e.u) for e in hardware.edges]
    return CouplingMap(edges)


def edge_error_map(hardware: Hardware) -> dict[tuple[int, int], float]:
    return {(e.u, e.v): e.cx_error for e in hardware.edges}


def trivial_layout(num_logical: int, num_physical: int) -> dict[int, int]:
    if num_logical > num_physical:
        raise AdapterError("not enough physical qubits for trivial layout")
    return {i: i for i in range(num_logical)}


def _layout_dict_to_qiskit(layout: dict[int, int], qc: QuantumCircuit, num_physical: int) -> Layout:
    physical = [None] * num_physical
    for logical, phys in layout.items():
        physical[phys] = qc.qubits[logical]
    return Layout.from_qubit_list(physical)


def run_sabre_trial(
    circuit: Circuit,
    hardware: Hardware,
    *,
    seed: int,
    initial_layout: dict[int, int] | None = None,
    heuristic: str = "basic",
    weights: tuple[float, float, float] = (0.4, 0.2, 0.4),
) -> TrialResult:
    """Run one seeded SabreSwap trial with a fixed initial layout (E1 interface)."""
    if circuit.num_logical > hardware.num_physical:
        raise AdapterError("circuit has more logical qubits than hardware provides")

    base = normalize_basis(circuit_to_qiskit(circuit))
    n2_in = two_qubit_gate_count(base)
    d2_in = two_qubit_depth(base)
    if n2_in == 0:
        # No routing needed; return normalized circuit scored directly.
        wall0 = time.perf_counter()
        cpu0 = time.process_time()
        layout = initial_layout or trivial_layout(circuit.num_logical, hardware.num_physical)
        metrics = score_route(
            base,
            n2_input=max(1, n2_in),
            d2_input=max(1, d2_in),
            edge_errors=edge_error_map(hardware),
            weights=weights,
            swap_count=0,
        )
        cpu_ms = (time.process_time() - cpu0) * 1000.0
        wall_ms = (time.perf_counter() - wall0) * 1000.0
        return TrialResult(
            circuit_id=circuit.id,
            seed=seed,
            cpu_ms=cpu_ms,
            wall_ms=wall_ms,
            metrics=metrics,
            initial_layout=dict(layout),
            final_layout=dict(layout),
            status="ok_no_2q",
            routed_ops=len(base.data),
        )

    layout_map = initial_layout or trivial_layout(circuit.num_logical, hardware.num_physical)
    coupling = hardware_coupling_map(hardware)

    wall0 = time.perf_counter()
    cpu0 = time.process_time()
    try:
        pm = PassManager(
            [
                SetLayout(_layout_dict_to_qiskit(layout_map, base, hardware.num_physical)),
                FullAncillaAllocation(coupling),
                EnlargeWithAncilla(),
                ApplyLayout(),
                SabreSwap(coupling, heuristic=heuristic, seed=seed, trials=1),
            ]
        )
        routed = pm.run(base)
    except Exception as exc:  # noqa: BLE001 - surface as trial failure
        cpu_ms = (time.process_time() - cpu0) * 1000.0
        wall_ms = (time.perf_counter() - wall0) * 1000.0
        raise AdapterError(f"sabre trial failed for {circuit.id}: {exc}") from exc

    # Decompose any residual SWAPs into CX for a common native count.
    routed_native = normalize_basis(routed)
    final_layout = {}
    if routed_native.layout is not None and routed_native.layout.final_layout is not None:
        fl = routed_native.layout.final_layout
        for logical in range(circuit.num_logical):
            phys = fl[routed_native.qubits[logical]]
            final_layout[logical] = int(phys) if not hasattr(phys, "index") else routed_native.find_bit(phys).index
    else:
        # Fall back to property set from the pass manager output when available.
        final_layout = dict(layout_map)

    # Count SWAPs before decomposition when possible.
    swap_count = int(routed.count_ops().get("swap", 0))
    metrics = score_route(
        routed_native,
        n2_input=n2_in,
        d2_input=d2_in,
        edge_errors=edge_error_map(hardware),
        weights=weights,
        swap_count=swap_count,
    )
    cpu_ms = (time.process_time() - cpu0) * 1000.0
    wall_ms = (time.perf_counter() - wall0) * 1000.0
    return TrialResult(
        circuit_id=circuit.id,
        seed=seed,
        cpu_ms=cpu_ms,
        wall_ms=wall_ms,
        metrics=metrics,
        initial_layout=dict(layout_map),
        final_layout=final_layout,
        status="ok",
        routed_ops=len(routed_native.data),
    )


def trial_to_record(result: TrialResult, *, old_j: float | None, accepted: bool, cumulative_cpu_ms: float) -> dict[str, Any]:
    return {
        "circuit_id": result.circuit_id,
        "seed": result.seed,
        "cpu_ms": result.cpu_ms,
        "wall_ms": result.wall_ms,
        "old_j": old_j,
        "new_j": result.metrics.j,
        "accepted": accepted,
        "status": result.status,
        "cumulative_cpu_ms": cumulative_cpu_ms,
        "n2": result.metrics.n2,
        "d2": result.metrics.d2,
        "swap_count": result.metrics.swap_count,
        "l_cost": result.metrics.l_cost,
        "initial_layout": {str(k): v for k, v in result.initial_layout.items()},
        "final_layout": {str(k): v for k, v in result.final_layout.items()},
    }
