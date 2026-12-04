use serde::Deserialize;
use std::collections::HashSet;
use std::fs;
use std::path::Path;

use crate::error::CoreError;

const SUPPORTED: &[&str] = &[
    "x", "y", "z", "h", "s", "sdg", "t", "tdg", "sx", "sxdg", "rx", "ry", "rz", "p", "u", "cx",
    "cz", "swap", "barrier", "measure",
];

#[derive(Debug, Clone, Deserialize)]
pub struct Op {
    pub id: String,
    pub kind: String,
    pub qubits: Vec<usize>,
    #[serde(default)]
    pub params: Vec<f64>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Circuit {
    pub id: String,
    pub num_logical: usize,
    #[serde(default)]
    pub ops: Vec<Op>,
}

#[derive(Debug, Clone, Deserialize)]
pub struct CircuitBatch {
    pub circuits: Vec<Circuit>,
}

impl Circuit {
    pub fn validate(&self) -> Result<(), CoreError> {
        if self.id.is_empty() {
            return Err(CoreError::InvalidInput("circuit.id empty".into()));
        }
        let mut seen = HashSet::new();
        for op in &self.ops {
            if !seen.insert(op.id.clone()) {
                return Err(CoreError::InvalidInput(format!("duplicate op id {}", op.id)));
            }
            let kind = op.kind.to_lowercase();
            if !SUPPORTED.contains(&kind.as_str()) {
                return Err(CoreError::UnsupportedGate(kind));
            }
            for &q in &op.qubits {
                if q >= self.num_logical {
                    return Err(CoreError::InvalidInput(format!(
                        "qubit {q} out of range in {}",
                        op.id
                    )));
                }
            }
            match kind.as_str() {
                "cx" | "cz" | "swap" => {
                    if op.qubits.len() != 2 || op.qubits[0] == op.qubits[1] {
                        return Err(CoreError::InvalidInput(format!(
                            "{} needs 2 distinct qubits",
                            op.id
                        )));
                    }
                }
                "barrier" => {
                    if op.qubits.is_empty() {
                        return Err(CoreError::InvalidInput(format!(
                            "barrier {} needs >=1 qubit",
                            op.id
                        )));
                    }
                }
                "measure" => {
                    if op.qubits.len() != 1 {
                        return Err(CoreError::InvalidInput(format!(
                            "measure {} needs 1 qubit",
                            op.id
                        )));
                    }
                }
                _ => {
                    if op.qubits.len() != 1 {
                        return Err(CoreError::InvalidInput(format!(
                            "{} needs 1 qubit",
                            op.id
                        )));
                    }
                }
            }
        }
        Ok(())
    }

    pub fn two_qubit_count(&self) -> usize {
        self.ops
            .iter()
            .filter(|op| matches!(op.kind.to_lowercase().as_str(), "cx" | "cz" | "swap"))
            .count()
    }
}

pub fn load_circuit(path: impl AsRef<Path>) -> Result<Circuit, CoreError> {
    let text = fs::read_to_string(path)?;
    let circuit: Circuit = serde_json::from_str(&text)?;
    circuit.validate()?;
    Ok(circuit)
}

pub fn load_batch(path: impl AsRef<Path>) -> Result<Vec<Circuit>, CoreError> {
    let text = fs::read_to_string(path)?;
    // Accept either {circuits:[...]} or a bare list.
    let circuits = if let Ok(batch) = serde_json::from_str::<CircuitBatch>(&text) {
        batch.circuits
    } else {
        serde_json::from_str::<Vec<Circuit>>(&text)?
    };
    let mut ids = HashSet::new();
    for c in &circuits {
        c.validate()?;
        if !ids.insert(c.id.clone()) {
            return Err(CoreError::InvalidInput(format!("duplicate circuit id {}", c.id)));
        }
    }
    Ok(circuits)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    fn root() -> PathBuf {
        PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..")
    }

    #[test]
    fn loads_pilot_batch() {
        let batch = load_batch(root().join("benchmarks/circuits/pilot_batch.json")).unwrap();
        assert!(batch.len() >= 4);
        assert!(batch.iter().any(|c| c.id == "no_2q"));
    }
}
