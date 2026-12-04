"""JSON IR loaders and light validation for circuits and hardware profiles."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
import json


SUPPORTED_KINDS = {
    "x",
    "y",
    "z",
    "h",
    "s",
    "sdg",
    "t",
    "tdg",
    "sx",
    "sxdg",
    "rx",
    "ry",
    "rz",
    "p",
    "u",
    "cx",
    "cz",
    "swap",
    "barrier",
    "measure",
}


class IRError(ValueError):
    """Typed failure for invalid circuit/hardware JSON."""


@dataclass(frozen=True)
class Op:
    id: str
    kind: str
    qubits: tuple[int, ...]
    params: tuple[float, ...] = ()


@dataclass
class Circuit:
    id: str
    num_logical: int
    ops: list[Op] = field(default_factory=list)


@dataclass(frozen=True)
class Edge:
    u: int
    v: int
    cx_error: float = 0.0


@dataclass
class Hardware:
    id: str
    num_physical: int
    edges: list[Edge] = field(default_factory=list)
    profile_id: str = "synthetic"


def _require(cond: bool, message: str) -> None:
    if not cond:
        raise IRError(message)


def load_json(path: str | Path) -> Any:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def parse_circuit(data: dict[str, Any]) -> Circuit:
    _require(isinstance(data, dict), "circuit must be an object")
    cid = data.get("id")
    n = data.get("num_logical")
    ops_raw = data.get("ops", [])
    _require(isinstance(cid, str) and cid, "circuit.id must be a non-empty string")
    _require(isinstance(n, int) and n >= 0, "circuit.num_logical must be a non-negative int")
    _require(isinstance(ops_raw, list), "circuit.ops must be a list")

    seen_ids: set[str] = set()
    ops: list[Op] = []
    for i, raw in enumerate(ops_raw):
        _require(isinstance(raw, dict), f"ops[{i}] must be an object")
        oid = raw.get("id", f"op{i}")
        kind = str(raw.get("kind", "")).lower()
        qubits = tuple(int(q) for q in raw.get("qubits", []))
        params = tuple(float(p) for p in raw.get("params", []))
        _require(isinstance(oid, str) and oid, f"ops[{i}].id invalid")
        _require(oid not in seen_ids, f"duplicate op id: {oid}")
        seen_ids.add(oid)
        _require(kind in SUPPORTED_KINDS, f"unsupported gate kind: {kind}")
        for q in qubits:
            _require(0 <= q < n, f"qubit index out of range in {oid}: {q}")
        if kind == "barrier":
            _require(len(qubits) >= 1, f"barrier {oid} needs >=1 qubit")
        elif kind == "measure":
            _require(len(qubits) == 1, f"measure {oid} needs exactly 1 qubit")
        elif kind in {"cx", "cz", "swap"}:
            _require(len(qubits) == 2 and qubits[0] != qubits[1], f"{kind} {oid} needs 2 distinct qubits")
        else:
            _require(len(qubits) == 1, f"{kind} {oid} needs 1 qubit")
        ops.append(Op(id=oid, kind=kind, qubits=qubits, params=params))
    return Circuit(id=cid, num_logical=n, ops=ops)


def parse_hardware(data: dict[str, Any]) -> Hardware:
    _require(isinstance(data, dict), "hardware must be an object")
    hid = data.get("id") or data.get("profile_id") or "hardware"
    n = data.get("num_physical")
    edges_raw = data.get("edges", [])
    profile_id = str(data.get("profile_id", hid))
    _require(isinstance(hid, str) and hid, "hardware.id must be a non-empty string")
    _require(isinstance(n, int) and n >= 1, "hardware.num_physical must be >= 1")
    _require(isinstance(edges_raw, list) and edges_raw, "hardware.edges must be a non-empty list")

    edges: list[Edge] = []
    adj: dict[int, set[int]] = {i: set() for i in range(n)}
    for i, raw in enumerate(edges_raw):
        _require(isinstance(raw, dict), f"edges[{i}] must be an object")
        u, v = int(raw["u"]), int(raw["v"])
        err = float(raw.get("cx_error", 0.0))
        _require(0 <= u < n and 0 <= v < n and u != v, f"invalid edge endpoints: {u},{v}")
        _require(0.0 <= err < 1.0, f"cx_error must be in [0,1): {err}")
        a, b = (u, v) if u < v else (v, u)
        edges.append(Edge(u=a, v=b, cx_error=err))
        adj[u].add(v)
        adj[v].add(u)

    # Connectivity check (undirected BFS).
    seen = {0}
    stack = [0]
    while stack:
        cur = stack.pop()
        for nxt in adj[cur]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    _require(len(seen) == n, "hardware coupling graph must be connected")
    return Hardware(id=str(hid), num_physical=n, edges=edges, profile_id=profile_id)


def load_circuit(path: str | Path) -> Circuit:
    return parse_circuit(load_json(path))


def load_hardware(path: str | Path) -> Hardware:
    return parse_hardware(load_json(path))


def load_batch(path: str | Path) -> list[Circuit]:
    data = load_json(path)
    if isinstance(data, dict) and "circuits" in data:
        items = data["circuits"]
    elif isinstance(data, list):
        items = data
    else:
        raise IRError("batch must be a list or {circuits: [...]}")
    circuits = [parse_circuit(item) for item in items]
    ids = [c.id for c in circuits]
    _require(len(ids) == len(set(ids)), "duplicate circuit ids in batch")
    return circuits
