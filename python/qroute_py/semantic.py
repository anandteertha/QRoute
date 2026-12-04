"""Small-circuit semantic checks: ideal operator equality up to wire permutation."""

from __future__ import annotations

import json
import subprocess
import time

from qiskit import QuantumCircuit
from qiskit.quantum_info import Operator, process_fidelity

from .ir import Circuit, Hardware
from .qiskit_adapter import circuit_to_qiskit, normalize_basis
from .rust_adapter import (
    ROOT,
    _circuit_to_json_obj,
    _hardware_to_json_obj,
    find_qroute_bin,
)


def _emitted_to_circuit(emitted: list[dict], n_phys: int) -> QuantumCircuit:
    qc = QuantumCircuit(n_phys)
    for op in emitted:
        kind = op["kind"]
        qs = list(op["qubits"])
        if kind == "barrier":
            qc.barrier(*qs)
        elif kind == "measure":
            continue
        elif kind == "swap":
            # Native SWAP decomposition used by the metric model: 3 CX.
            a, b = qs
            qc.cx(a, b)
            qc.cx(b, a)
            qc.cx(a, b)
        elif kind == "cx":
            qc.cx(qs[0], qs[1])
        elif kind == "cz":
            qc.cz(qs[0], qs[1])
        elif kind == "h":
            qc.h(qs[0])
        elif kind == "x":
            qc.x(qs[0])
        elif kind == "y":
            qc.y(qs[0])
        elif kind == "z":
            qc.z(qs[0])
        elif kind == "s":
            qc.s(qs[0])
        elif kind == "sdg":
            qc.sdg(qs[0])
        elif kind == "t":
            qc.t(qs[0])
        elif kind == "tdg":
            qc.tdg(qs[0])
        elif kind == "sx":
            qc.sx(qs[0])
        elif kind == "rz":
            # Params are not currently exported on emitted ops; rz from input
            # circuits may appear only if the router echoed them. Skip unknown.
            continue
        else:
            # Best-effort: ignore unsupported for fidelity MVP on CX/H fixtures.
            continue
    return qc


def rust_route_process_fidelity(
    circuit: Circuit,
    hardware: Hardware,
    *,
    seed: int = 0,
) -> float:
    """Process fidelity between logical unitary and Rust-routed unitary on logical wires.

    Embeds the logical operator onto physical qubits via the initial layout,
    applies the routed ops, then gathers back via the final layout. Ancilla
    physical wires are assumed to start in |0⟩ and return to |0⟩ for the
    compared subspace (true for SWAP/CX routing without mid-circuit measurement).
    """
    qroute = find_qroute_bin()
    tmp = ROOT / "runs" / "rust_trials"
    tmp.mkdir(parents=True, exist_ok=True)
    stamp = int(time.time() * 1000)
    circ_path = tmp / f"sem_{circuit.id}_{stamp}.json"
    hw_path = tmp / f"sem_hw_{stamp}.json"
    circ_path.write_text(json.dumps(_circuit_to_json_obj(circuit)), encoding="utf-8")
    hw_path.write_text(json.dumps(_hardware_to_json_obj(hardware)), encoding="utf-8")
    layout = {str(i): i for i in range(circuit.num_logical)}
    proc = subprocess.run(
        [
            str(qroute),
            "trial",
            "--circuit",
            str(circ_path),
            "--hardware",
            str(hw_path),
            "--seed",
            str(seed),
            "--layout-json",
            json.dumps(layout),
        ],
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr or proc.stdout)
    payload = json.loads(proc.stdout)
    emitted = payload["emitted"]
    initial = {int(k): int(v) for k, v in payload["initial_layout"].items()}
    final = {int(k): int(v) for k, v in payload["final_layout"].items()}

    logical = normalize_basis(circuit_to_qiskit(circuit, include_barriers=False))
    n = circuit.num_logical
    m = hardware.num_physical

    # Build: prepare logical qubits on physical via initial layout, apply routed,
    # then swap physical back so logical wire i sits on physical i for comparison.
    routed = _emitted_to_circuit(emitted, m)

    # Compose comparison circuit on m wires:
    # 1) Move data from computational wires 0..n-1 onto initial physical layout.
    prep = QuantumCircuit(m)
    # We compare operators on the full m-qubit space with idle qubits = identity.
    # Embed logical gates onto initial physical qubits:
    embedded_logical = QuantumCircuit(m)
    for inst in logical.data:
        qargs = [initial[logical.find_bit(q).index] for q in inst.qubits]
        embedded_logical.append(inst.operation, qargs)

    # After routing, logical i lives on final[i]. Relabel routed op qubits is already physical.
    # For fidelity: Operator(routed) should equal Operator(embedded_logical) up to a
    # permutation of wires corresponding to final vs initial... With SWAPs, routed
    # implements the logical unitary conjugated by the mapping evolution.
    # Equivalent check used here:
    #   fidelity( routed , embedded_logical ) after accounting for final permutation
    #   by applying SWAPs that move final[i] -> i at the end (inverse final layout).
    epilogue = QuantumCircuit(m)
    # Place logical i onto wire i: swap final[i] with i if needed via a permutation circuit.
    # Build destination: physical wire i should hold logical i.
    phys_holding_logical = dict(final)  # logical -> phys
    # We want phys_holding_logical[i] == i for all logical i. Apply swaps to sort.
    inv = {p: l for l, p in phys_holding_logical.items()}
    targets = list(range(n))
    # Simple selection: for each logical i, if not at i, swap current location with i.
    pos = dict(phys_holding_logical)  # logical -> current phys
    phys_of = dict(pos)
    for logical_i in targets:
        cur = phys_of[logical_i]
        if cur == logical_i:
            continue
        # Someone at logical_i?
        other = inv.get(logical_i)
        epilogue.swap(cur, logical_i)
        if other is not None:
            phys_of[other] = cur
            inv[cur] = other
        else:
            inv.pop(cur, None)
        phys_of[logical_i] = logical_i
        inv[logical_i] = logical_i

    full_routed = routed.compose(epilogue)
    # Trim both operators to first n qubits by comparing process fidelity on m
    # (idle wires identity). Embedded logical already on initial mapping; after
    # epilogue, logical content should sit on wires 0..n-1 matching a trivial
    # embedding of the logical circuit.
    trivial_embed = QuantumCircuit(m)
    for inst in logical.data:
        qargs = [logical.find_bit(q).index for q in inst.qubits]
        trivial_embed.append(inst.operation, qargs)

    fid = float(process_fidelity(Operator(full_routed), Operator(trivial_embed)))
    return fid
