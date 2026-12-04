"""Ranking proxy J and related routing quality metrics.

J is a ranking proxy, not measured fidelity. Preregistered default weights:
(w_N, w_D, w_L) = (0.4, 0.2, 0.4).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Mapping

from qiskit import QuantumCircuit
from qiskit.converters import circuit_to_dag


DEFAULT_WEIGHTS = (0.4, 0.2, 0.4)
DEFAULT_NOMINAL_CX_ERROR = 1e-2


@dataclass(frozen=True)
class RouteMetrics:
    n2: int
    d2: int
    swap_count: int
    l_cost: float
    j: float
    n2_input: int
    d2_input: int
    l_ref: float


def two_qubit_gate_count(qc: QuantumCircuit) -> int:
    return sum(qc.count_ops().get(k, 0) for k in ("cx", "cz", "ecr", "rzz", "swap"))


def two_qubit_depth(qc: QuantumCircuit) -> int:
    """Dependency depth counting only two-qubit ops."""
    dag = circuit_to_dag(qc)
    # Use dag depth over a filtered circuit for a stable MVP definition.
    filtered = QuantumCircuit(qc.num_qubits)
    for inst in qc.data:
        if inst.operation.name in {"cx", "cz", "ecr", "rzz", "swap"}:
            qargs = [qc.find_bit(q).index for q in inst.qubits]
            filtered.append(inst.operation, qargs)
    return filtered.depth()


def additive_neglog_reliability(
    qc: QuantumCircuit,
    edge_errors: Mapping[tuple[int, int], float],
    default_error: float = DEFAULT_NOMINAL_CX_ERROR,
) -> float:
    """L(r) = sum_g -ln(1 - eps[g]) over native 2q CX-like gates."""
    total = 0.0
    for inst in qc.data:
        name = inst.operation.name
        if name not in {"cx", "cz", "ecr"}:
            continue
        q0 = qc.find_bit(inst.qubits[0]).index
        q1 = qc.find_bit(inst.qubits[1]).index
        key = (q0, q1) if q0 < q1 else (q1, q0)
        eps = float(edge_errors.get(key, default_error))
        eps = min(max(eps, 0.0), 1.0 - 1e-15)
        total += -math.log(1.0 - eps)
    return total


def score_route(
    routed: QuantumCircuit,
    *,
    n2_input: int,
    d2_input: int,
    edge_errors: Mapping[tuple[int, int], float],
    weights: tuple[float, float, float] = DEFAULT_WEIGHTS,
    nominal_cx_error: float = DEFAULT_NOMINAL_CX_ERROR,
    swap_count: int | None = None,
) -> RouteMetrics:
    w_n, w_d, w_l = weights
    n2 = two_qubit_gate_count(routed)
    d2 = two_qubit_depth(routed)
    l_cost = additive_neglog_reliability(routed, edge_errors, default_error=nominal_cx_error)
    l_ref = max(1e-12, max(1, n2_input) * -math.log(1.0 - nominal_cx_error))
    j = (
        w_n * (n2 / max(1, n2_input))
        + w_d * (d2 / max(1, d2_input))
        + w_l * (l_cost / l_ref)
    )
    if swap_count is None:
        # After basis normalization, SWAPs are usually decomposed; count via size delta heuristic
        # is unreliable. Prefer explicit swap_count from the trial when available.
        swap_count = int(routed.count_ops().get("swap", 0))
    return RouteMetrics(
        n2=n2,
        d2=d2,
        swap_count=swap_count,
        l_cost=l_cost,
        j=j,
        n2_input=n2_input,
        d2_input=d2_input,
        l_ref=l_ref,
    )
