//! SABRE-inspired frontier router with shortest-path stall fallback.

use std::collections::{HashMap, HashSet};

use qroute_core::{
    score_counts, Circuit, CoreError, Hardware, Mapping, RouteMetrics, DEFAULT_WEIGHTS,
};
use rand::rngs::StdRng;
use rand::{Rng, SeedableRng};

use crate::dag::{GateDag, OpKind};
use crate::distance::DistanceMatrix;

#[derive(Debug, Clone)]
pub struct RouterConfig {
    pub seed: u64,
    pub lookahead: usize,
    pub lambda: f64,
    pub mu: f64,
    pub nu: f64,
    pub stall_swaps: usize,
    pub max_iterations: usize,
    pub weights: (f64, f64, f64),
    pub nominal_cx_error: f64,
    /// If set, stop after this many *logical* two-qubit gates have executed
    /// (SWAPs do not count). Used as a cheap foresight probe.
    pub max_twoq_exec: Option<usize>,
    /// If set, stop after this many SWAP insertions (seed-sensitive foresight).
    pub max_swaps: Option<usize>,
}

impl Default for RouterConfig {
    fn default() -> Self {
        Self {
            seed: 0,
            lookahead: 20,
            lambda: 0.5,
            mu: 0.0,
            nu: 0.0,
            stall_swaps: 32,
            max_iterations: 100_000,
            weights: DEFAULT_WEIGHTS,
            nominal_cx_error: 0.01,
            max_twoq_exec: None,
            max_swaps: None,
        }
    }
}

#[derive(Debug, Clone)]
pub struct EmittedOp {
    pub kind: String,
    pub qubits: Vec<usize>, // physical
    pub logical_refs: Vec<usize>,
}

#[derive(Debug, Clone)]
pub struct RouteOutcome {
    pub emitted: Vec<EmittedOp>,
    pub initial: Mapping,
    pub final_mapping: Mapping,
    pub metrics: RouteMetrics,
    pub swap_count: usize,
    pub status: String,
}

pub fn route(
    circuit: &Circuit,
    hardware: &Hardware,
    initial_layout: &HashMap<usize, usize>,
    cfg: &RouterConfig,
) -> Result<RouteOutcome, CoreError> {
    let distances = DistanceMatrix::from_hardware(hardware);
    let dag = GateDag::from_circuit(circuit);
    let mut mapping = Mapping::from_layout(circuit.num_logical, hardware.num_physical, initial_layout)?;
    let initial = mapping.clone();
    let mut rng = StdRng::seed_from_u64(cfg.seed);

    let n2_input = circuit.two_qubit_count();
    if n2_input == 0 {
        // Emit 1q / measure / barrier only; no routing.
        let mut emitted = Vec::new();
        for node in &dag.nodes {
            let phys: Vec<usize> = node
                .logicals
                .iter()
                .map(|&l| mapping.physical_of(l).unwrap())
                .collect();
            emitted.push(EmittedOp {
                kind: node.gate.clone(),
                qubits: phys,
                logical_refs: node.logicals.clone(),
            });
        }
        let metrics = score_counts(0, 0, 0.0, 1, 1, 0, cfg.weights, cfg.nominal_cx_error);
        return Ok(RouteOutcome {
            emitted,
            initial,
            final_mapping: mapping,
            metrics,
            swap_count: 0,
            status: "ok_no_2q".into(),
        });
    }

    let mut remaining = dag.nodes.iter().map(|n| n.remaining_preds).collect::<Vec<_>>();
    let mut done = vec![false; dag.nodes.len()];
    let mut ready: HashSet<usize> = dag
        .nodes
        .iter()
        .filter(|n| n.remaining_preds == 0)
        .map(|n| n.index)
        .collect();

    let mut emitted: Vec<EmittedOp> = Vec::new();
    let mut swap_count = 0usize;
    let mut swaps_since_progress = 0usize;
    let mut iterations = 0usize;
    let mut twoq_executed = 0usize;
    let mut probe_stopped = false;

    while done.iter().any(|d| !*d) {
        iterations += 1;
        if iterations > cfg.max_iterations {
            return Err(CoreError::InvalidInput(format!(
                "router exceeded max_iterations for circuit {}",
                circuit.id
            )));
        }

        // Execute all currently legal ready gates.
        let mut progressed = false;
        loop {
            let executable: Vec<usize> = ready
                .iter()
                .copied()
                .filter(|&idx| can_execute(&dag.nodes[idx], &mapping, hardware))
                .collect();
            if executable.is_empty() {
                break;
            }
            // Deterministic order among executable; seed only for SWAP ties.
            let mut executable = executable;
            executable.sort_unstable();
            for idx in executable {
                if !ready.contains(&idx) || done[idx] {
                    continue;
                }
                if !can_execute(&dag.nodes[idx], &mapping, hardware) {
                    continue;
                }
                let is_twoq = dag.nodes[idx].kind == OpKind::TwoQ;
                emit_gate(&dag.nodes[idx], &mapping, &mut emitted);
                complete_node(idx, &dag, &mut remaining, &mut done, &mut ready);
                progressed = true;
                swaps_since_progress = 0;
                if is_twoq {
                    twoq_executed += 1;
                    if let Some(limit) = cfg.max_twoq_exec {
                        if twoq_executed >= limit {
                            probe_stopped = true;
                            break;
                        }
                    }
                }
            }
            if probe_stopped {
                break;
            }
        }

        if probe_stopped {
            break;
        }
        if done.iter().all(|d| *d) {
            break;
        }
        if progressed {
            continue;
        }

        // Blocked: choose a SWAP on an edge incident to a blocked frontier 2q operand.
        let blocked_twoq: Vec<usize> = ready
            .iter()
            .copied()
            .filter(|&idx| dag.nodes[idx].kind == OpKind::TwoQ)
            .collect();

        if blocked_twoq.is_empty() {
            // Only barriers/measures/1q left but somehow not executable — should not happen.
            return Err(CoreError::InvalidInput(format!(
                "router stuck with non-twoq frontier on {}",
                circuit.id
            )));
        }

        if swaps_since_progress >= cfg.stall_swaps {
            // Progress fallback: move one blocked operand along a shortest path.
            let target = *blocked_twoq.iter().min().expect("non-empty");
            let node = &dag.nodes[target];
            let a = mapping.physical_of(node.logicals[0]).unwrap();
            let b = mapping.physical_of(node.logicals[1]).unwrap();
            let path = distances.shortest_path(a, b).ok_or_else(|| {
                CoreError::InvalidInput("no path between mapped qubits".into())
            })?;
            if path.len() < 2 {
                return Err(CoreError::InvalidInput("fallback path too short".into()));
            }
            // SWAP along the path for the first qubit until adjacent.
            let p0 = path[0];
            let p1 = path[1];
            apply_and_emit_swap(
                p0,
                p1,
                &mut mapping,
                &mut emitted,
                &mut swap_count,
                hardware,
            )?;
            swaps_since_progress = 0;
            continue;
        }

        let candidates = candidate_edges(&blocked_twoq, &dag, &mapping, &distances);
        if candidates.is_empty() {
            // Force fallback on next loop.
            swaps_since_progress = cfg.stall_swaps;
            continue;
        }

        let lookahead_set = future_twoq(&dag, &done, &ready, cfg.lookahead);
        let mut best_score = f64::INFINITY;
        let mut best_edges: Vec<(usize, usize)> = Vec::new();
        for &(u, v) in &candidates {
            let score = score_swap(
                u,
                v,
                &blocked_twoq,
                &lookahead_set,
                &dag,
                &mapping,
                &distances,
                cfg,
            );
            if (score - best_score).abs() < 1e-12 {
                best_edges.push((u, v));
            } else if score < best_score {
                best_score = score;
                best_edges.clear();
                best_edges.push((u, v));
            }
        }
        best_edges.sort_unstable();
        let pick = if best_edges.len() == 1 {
            best_edges[0]
        } else {
            best_edges[rng.gen_range(0..best_edges.len())]
        };
        apply_and_emit_swap(
            pick.0,
            pick.1,
            &mut mapping,
            &mut emitted,
            &mut swap_count,
            hardware,
        )?;
        swaps_since_progress += 1;
        if let Some(limit) = cfg.max_swaps {
            if swap_count >= limit {
                probe_stopped = true;
                break;
            }
        }
    }

    let (n2, d2, l_cost) = summarize_emitted(&emitted, hardware);
    let metrics = score_counts(
        n2,
        d2,
        l_cost,
        n2_input.max(1),
        n2_input.max(1), // MVP depth baseline: use input 2q count as scale until dedicated D2_input
        swap_count,
        cfg.weights,
        cfg.nominal_cx_error,
    );

    Ok(RouteOutcome {
        emitted,
        initial,
        final_mapping: mapping,
        metrics,
        swap_count,
        status: if probe_stopped {
            "probe".into()
        } else {
            "ok".into()
        },
    })
}

fn edge_error_lookup(hardware: &Hardware) -> HashMap<(usize, usize), f64> {
    let mut m = HashMap::new();
    for e in &hardware.edges {
        let key = if e.u < e.v { (e.u, e.v) } else { (e.v, e.u) };
        m.insert(key, e.cx_error);
    }
    m
}

fn can_execute(node: &crate::dag::Node, mapping: &Mapping, hardware: &Hardware) -> bool {
    match node.kind {
        OpKind::OneQ | OpKind::Measure | OpKind::Barrier => true,
        OpKind::TwoQ => {
            let a = mapping.physical_of(node.logicals[0]).unwrap();
            let b = mapping.physical_of(node.logicals[1]).unwrap();
            hardware.is_adjacent(a, b)
        }
    }
}

fn emit_gate(node: &crate::dag::Node, mapping: &Mapping, emitted: &mut Vec<EmittedOp>) {
    let phys: Vec<usize> = node
        .logicals
        .iter()
        .map(|&l| mapping.physical_of(l).unwrap())
        .collect();
    emitted.push(EmittedOp {
        kind: node.gate.clone(),
        qubits: phys,
        logical_refs: node.logicals.clone(),
    });
}

fn complete_node(
    idx: usize,
    dag: &GateDag,
    remaining: &mut [usize],
    done: &mut [bool],
    ready: &mut HashSet<usize>,
) {
    ready.remove(&idx);
    done[idx] = true;
    for &succ in &dag.nodes[idx].successors {
        remaining[succ] -= 1;
        if remaining[succ] == 0 {
            ready.insert(succ);
        }
    }
}

fn candidate_edges(
    blocked_twoq: &[usize],
    dag: &GateDag,
    mapping: &Mapping,
    distances: &DistanceMatrix,
) -> Vec<(usize, usize)> {
    let mut set = HashSet::new();
    for &idx in blocked_twoq {
        for &logical in &dag.nodes[idx].logicals {
            let p = mapping.physical_of(logical).unwrap();
            for &n in distances.neighbors(p) {
                let (a, b) = if p < n { (p, n) } else { (n, p) };
                set.insert((a, b));
            }
        }
    }
    let mut out: Vec<_> = set.into_iter().collect();
    out.sort_unstable();
    out
}

fn future_twoq(dag: &GateDag, done: &[bool], ready: &HashSet<usize>, limit: usize) -> Vec<usize> {
    let mut out = Vec::new();
    for node in &dag.nodes {
        if done[node.index] || ready.contains(&node.index) {
            continue;
        }
        if node.kind == OpKind::TwoQ {
            out.push(node.index);
            if out.len() >= limit {
                break;
            }
        }
    }
    out
}

fn score_swap(
    u: usize,
    v: usize,
    blocked_twoq: &[usize],
    lookahead: &[usize],
    dag: &GateDag,
    mapping: &Mapping,
    distances: &DistanceMatrix,
    cfg: &RouterConfig,
) -> f64 {
    // Hypothetical mapping after SWAP(u,v).
    let mut hypo = mapping.clone();
    hypo.apply_swap(u, v).expect("candidate edge valid");

    let front = mean_distance(blocked_twoq, dag, &hypo, distances);
    let future = if lookahead.is_empty() {
        0.0
    } else {
        mean_distance(lookahead, dag, &hypo, distances)
    };
    // swap_risk / decay disabled in MVP (mu=nu=0) but keep hooks.
    let swap_risk = 3.0; // three CX
    let decay = 0.0;
    front + cfg.lambda * future + cfg.mu * swap_risk + cfg.nu * decay
}

fn mean_distance(
    gate_ids: &[usize],
    dag: &GateDag,
    mapping: &Mapping,
    distances: &DistanceMatrix,
) -> f64 {
    if gate_ids.is_empty() {
        return 0.0;
    }
    let mut sum = 0.0;
    for &idx in gate_ids {
        let node = &dag.nodes[idx];
        let a = mapping.physical_of(node.logicals[0]).unwrap();
        let b = mapping.physical_of(node.logicals[1]).unwrap();
        sum += distances.hop(a, b) as f64;
    }
    sum / gate_ids.len() as f64
}

fn apply_and_emit_swap(
    u: usize,
    v: usize,
    mapping: &mut Mapping,
    emitted: &mut Vec<EmittedOp>,
    swap_count: &mut usize,
    hardware: &Hardware,
) -> Result<(), CoreError> {
    if !hardware.is_adjacent(u, v) {
        return Err(CoreError::InvalidInput(format!("cannot swap non-edge {u}-{v}")));
    }
    mapping.apply_swap(u, v)?;
    // Emit SWAP; metrics expand to 3 CX.
    emitted.push(EmittedOp {
        kind: "swap".into(),
        qubits: vec![u, v],
        logical_refs: Vec::new(),
    });
    *swap_count += 1;
    if !mapping.is_injective() {
        return Err(CoreError::InvalidInput("mapping lost injectivity".into()));
    }
    Ok(())
}

fn summarize_emitted(emitted: &[EmittedOp], hardware: &Hardware) -> (usize, usize, f64) {
    // Expand SWAPs into 3 CX for N2 / L; depth counts expanded 2q ops.
    let mut twoq: Vec<(usize, usize)> = Vec::new();
    let mut l_cost = 0.0;
    let errors = edge_error_lookup(hardware);
    for op in emitted {
        match op.kind.as_str() {
            "cx" | "cz" => {
                let a = op.qubits[0];
                let b = op.qubits[1];
                twoq.push((a, b));
                let key = if a < b { (a, b) } else { (b, a) };
                let eps = errors.get(&key).copied().unwrap_or(0.01).clamp(0.0, 1.0 - 1e-15);
                l_cost += -(1.0 - eps).ln();
            }
            "swap" => {
                let a = op.qubits[0];
                let b = op.qubits[1];
                let key = if a < b { (a, b) } else { (b, a) };
                let eps = errors.get(&key).copied().unwrap_or(0.01).clamp(0.0, 1.0 - 1e-15);
                for _ in 0..3 {
                    twoq.push((a, b));
                    l_cost += -(1.0 - eps).ln();
                }
            }
            _ => {}
        }
    }
    let n2 = twoq.len();
    let d2 = twoq_depth(&twoq);
    (n2, d2, l_cost)
}

fn twoq_depth(twoq: &[(usize, usize)]) -> usize {
    // Greedy layering by qubit occupancy.
    let mut last_layer: HashMap<usize, usize> = HashMap::new();
    let mut depth = 0usize;
    for &(a, b) in twoq {
        let la = *last_layer.get(&a).unwrap_or(&0);
        let lb = *last_layer.get(&b).unwrap_or(&0);
        let layer = la.max(lb) + 1;
        last_layer.insert(a, layer);
        last_layer.insert(b, layer);
        depth = depth.max(layer);
    }
    depth
}

#[cfg(test)]
mod tests {
    use super::*;
    use qroute_core::{load_batch, load_hardware};
    use std::path::PathBuf;

    fn root() -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
    }

    #[test]
    fn routes_pilot_circuits_legally() {
        let hw = load_hardware(root().join("benchmarks/hardware/line8.json")).unwrap();
        let batch = load_batch(root().join("benchmarks/circuits/pilot_batch.json")).unwrap();
        for c in batch {
            let layout = (0..c.num_logical).map(|i| (i, i)).collect();
            let mut cfg = RouterConfig::default();
            cfg.seed = 7;
            let out = route(&c, &hw, &layout, &cfg).unwrap();
            assert!(out.final_mapping.is_injective());
            for op in &out.emitted {
                if matches!(op.kind.as_str(), "cx" | "cz" | "swap") {
                    assert!(hw.is_adjacent(op.qubits[0], op.qubits[1]), "{} illegal", c.id);
                }
            }
            if c.id == "no_2q" {
                assert_eq!(out.status, "ok_no_2q");
                assert_eq!(out.swap_count, 0);
            } else if c.id == "easy_line4" {
                assert_eq!(out.swap_count, 0);
            }
        }
    }

    #[test]
    fn seeded_trials_are_deterministic() {
        let hw = load_hardware(root().join("benchmarks/hardware/line8.json")).unwrap();
        let batch = load_batch(root().join("benchmarks/circuits/pilot_batch.json")).unwrap();
        let c = batch.into_iter().find(|c| c.id == "ghz4").unwrap();
        let layout = (0..c.num_logical).map(|i| (i, i)).collect();
        let mut cfg = RouterConfig::default();
        cfg.seed = 123;
        let a = route(&c, &hw, &layout, &cfg).unwrap();
        let b = route(&c, &hw, &layout, &cfg).unwrap();
        assert_eq!(a.swap_count, b.swap_count);
        assert_eq!(a.metrics.j, b.metrics.j);
        assert_eq!(a.emitted.len(), b.emitted.len());
    }

    #[test]
    fn routes_eight_qubit_batch_on_line16() {
        let hw = load_hardware(root().join("benchmarks/hardware/line16.json")).unwrap();
        let batch = load_batch(root().join("benchmarks/circuits/pilot_batch_8q.json")).unwrap();
        for c in batch {
            let layout = (0..c.num_logical).map(|i| (i, i)).collect();
            let mut cfg = RouterConfig::default();
            cfg.seed = 3;
            let out = route(&c, &hw, &layout, &cfg).unwrap();
            assert!(out.final_mapping.is_injective(), "{}", c.id);
            for op in &out.emitted {
                if matches!(op.kind.as_str(), "cx" | "cz" | "swap") {
                    assert!(hw.is_adjacent(op.qubits[0], op.qubits[1]), "{} illegal edge", c.id);
                }
            }
            if c.id == "easy_line8" {
                assert_eq!(out.swap_count, 0);
            }
            if c.id == "ghz8" {
                assert!(out.swap_count > 0);
            }
        }
    }

    #[test]
    fn routes_sixteen_qubit_batch_on_grid4x4() {
        let hw = load_hardware(root().join("benchmarks/hardware/grid4x4.json")).unwrap();
        let batch = load_batch(root().join("benchmarks/circuits/pilot_batch_16q.json")).unwrap();
        for c in batch {
            let layout = (0..c.num_logical).map(|i| (i, i)).collect();
            let mut cfg = RouterConfig::default();
            cfg.seed = 5;
            let out = route(&c, &hw, &layout, &cfg).unwrap();
            assert!(out.final_mapping.is_injective(), "{}", c.id);
            for op in &out.emitted {
                if matches!(op.kind.as_str(), "cx" | "cz" | "swap") {
                    assert!(hw.is_adjacent(op.qubits[0], op.qubits[1]), "{} illegal edge", c.id);
                }
            }
            if c.id == "easy_grid16" {
                assert_eq!(out.swap_count, 0, "grid-native easy circuit should need no SWAPs");
            }
        }
    }
}
