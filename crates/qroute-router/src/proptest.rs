//! Lightweight property-style generators for router invariants.

use qroute_core::{Circuit, Edge, Hardware, Op};
use rand::rngs::StdRng;
use rand::seq::SliceRandom;
use rand::{Rng, SeedableRng};

use crate::sabre::{route, RouterConfig};

#[allow(dead_code)]
pub fn random_tree_hardware(n: usize, seed: u64, cx_error: f64) -> Hardware {
    assert!(n >= 2);
    let mut rng = StdRng::seed_from_u64(seed);
    // Build a random tree by attaching each new node to a random earlier node.
    let mut edges = Vec::new();
    for v in 1..n {
        let u = rng.gen_range(0..v);
        let (a, b) = if u < v { (u, v) } else { (v, u) };
        edges.push(Edge {
            u: a,
            v: b,
            cx_error,
        });
    }
    // Add a few extra random edges for denser connected graphs.
    let extra = n / 2;
    for _ in 0..extra {
        let u = rng.gen_range(0..n);
        let v = rng.gen_range(0..n);
        if u == v {
            continue;
        }
        let (a, b) = if u < v { (u, v) } else { (v, u) };
        if edges.iter().any(|e| e.u == a && e.v == b) {
            continue;
        }
        edges.push(Edge {
            u: a,
            v: b,
            cx_error,
        });
    }
    let hw = Hardware {
        id: format!("rand_hw_{seed}"),
        num_physical: n,
        edges,
        profile_id: "synthetic-random".into(),
    };
    hw.validate().expect("generated hardware must be valid");
    hw
}

#[allow(dead_code)]
pub fn random_circuit(num_logical: usize, n_twoq: usize, seed: u64) -> Circuit {
    let mut rng = StdRng::seed_from_u64(seed ^ 0x9e37_79b9);
    let mut ops = Vec::new();
    let mut op_i = 0usize;
    for q in 0..num_logical {
        ops.push(Op {
            id: format!("h{op_i}"),
            kind: "h".into(),
            qubits: vec![q],
            params: vec![],
        });
        op_i += 1;
    }
    for _ in 0..n_twoq {
        let a = rng.gen_range(0..num_logical);
        let mut b = rng.gen_range(0..num_logical);
        while b == a {
            b = rng.gen_range(0..num_logical);
        }
        ops.push(Op {
            id: format!("cx{op_i}"),
            kind: "cx".into(),
            qubits: vec![a, b],
            params: vec![],
        });
        op_i += 1;
    }
    // Shuffle non-prefix ops a bit while keeping a valid program order is hard;
    // keep generation order (wire deps still well-defined).
    let _ = ops.choose(&mut rng);
    let c = Circuit {
        id: format!("rand_circ_{seed}"),
        num_logical,
        ops,
    };
    c.validate().expect("generated circuit must be valid");
    c
}

#[allow(dead_code)]
pub fn assert_route_invariants(circuit: &Circuit, hardware: &Hardware, seed: u64) {
    let layout = (0..circuit.num_logical).map(|i| (i, i)).collect();
    let mut cfg = RouterConfig::default();
    cfg.seed = seed;
    let out = route(circuit, hardware, &layout, &cfg).unwrap_or_else(|e| {
        panic!("route failed for {} on {}: {e}", circuit.id, hardware.id);
    });
    assert!(
        out.final_mapping.is_injective(),
        "mapping not injective for {}",
        circuit.id
    );
    for op in &out.emitted {
        if matches!(op.kind.as_str(), "cx" | "cz" | "swap") {
            assert!(
                hardware.is_adjacent(op.qubits[0], op.qubits[1]),
                "illegal {} on {}-{} for {}",
                op.kind,
                op.qubits[0],
                op.qubits[1],
                circuit.id
            );
        }
    }
    assert_eq!(out.final_mapping.num_logical(), circuit.num_logical);
    assert_eq!(out.final_mapping.num_physical(), hardware.num_physical);
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn random_graphs_and_circuits_route_legally() {
        for seed in 0..12u64 {
            let n_phys = 6 + (seed as usize % 5); // 6..10
            let n_log = 4 + (seed as usize % 3); // 4..6
            let hw = random_tree_hardware(n_phys, seed, 0.01);
            let circ = random_circuit(n_log, 8 + (seed as usize % 8), seed + 99);
            assert_route_invariants(&circ, &hw, seed);
        }
    }

    #[test]
    fn denser_random_instances_terminate() {
        for seed in 100..108u64 {
            let hw = random_tree_hardware(10, seed, 0.02);
            let circ = random_circuit(8, 20, seed);
            assert_route_invariants(&circ, &hw, seed ^ 7);
        }
    }
}
