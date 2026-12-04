use qroute_core::{Circuit, Op};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum OpKind {
    OneQ,
    TwoQ,
    Barrier,
    Measure,
}

#[derive(Debug, Clone)]
pub struct Node {
    pub index: usize,
    pub kind: OpKind,
    pub gate: String,
    pub logicals: Vec<usize>,
    #[allow(dead_code)]
    pub params: Vec<f64>,
    pub remaining_preds: usize,
    pub successors: Vec<usize>,
}

#[derive(Debug, Clone)]
pub struct GateDag {
    pub nodes: Vec<Node>,
}

impl GateDag {
    pub fn from_circuit(circuit: &Circuit) -> Self {
        let mut last_on_wire: Vec<Option<usize>> = vec![None; circuit.num_logical];
        let mut nodes = Vec::with_capacity(circuit.ops.len());

        for (index, op) in circuit.ops.iter().enumerate() {
            let (kind, logicals) = classify(op);
            let mut preds = Vec::new();
            for &q in &logicals {
                if let Some(prev) = last_on_wire[q] {
                    preds.push(prev);
                }
            }
            // Unique predecessors.
            preds.sort_unstable();
            preds.dedup();

            let node = Node {
                index,
                kind,
                gate: op.kind.to_lowercase(),
                logicals: logicals.clone(),
                params: op.params.clone(),
                remaining_preds: preds.len(),
                successors: Vec::new(),
            };
            nodes.push(node);
            for p in preds {
                nodes[p].successors.push(index);
            }
            for &q in &logicals {
                last_on_wire[q] = Some(index);
            }
        }

        Self { nodes }
    }
}

fn classify(op: &Op) -> (OpKind, Vec<usize>) {
    let kind = op.kind.to_lowercase();
    match kind.as_str() {
        "barrier" => (OpKind::Barrier, op.qubits.clone()),
        "measure" => (OpKind::Measure, op.qubits.clone()),
        "cx" | "cz" | "swap" => (OpKind::TwoQ, op.qubits.clone()),
        _ => (OpKind::OneQ, op.qubits.clone()),
    }
}
