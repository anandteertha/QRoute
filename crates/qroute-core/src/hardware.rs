use serde::Deserialize;
use std::collections::{HashSet, VecDeque};
use std::fs;
use std::path::Path;

use crate::error::CoreError;

#[derive(Debug, Clone, Deserialize)]
pub struct Edge {
    pub u: usize,
    pub v: usize,
    #[serde(default)]
    pub cx_error: f64,
}

#[derive(Debug, Clone, Deserialize)]
pub struct Hardware {
    pub id: String,
    pub num_physical: usize,
    pub edges: Vec<Edge>,
    #[serde(default = "default_profile")]
    pub profile_id: String,
}

fn default_profile() -> String {
    "synthetic".into()
}

impl Hardware {
    pub fn validate(&self) -> Result<(), CoreError> {
        if self.num_physical == 0 {
            return Err(CoreError::InvalidInput("num_physical must be >= 1".into()));
        }
        if self.edges.is_empty() {
            return Err(CoreError::InvalidInput("edges must be non-empty".into()));
        }
        let mut adj = vec![HashSet::new(); self.num_physical];
        for e in &self.edges {
            if e.u >= self.num_physical || e.v >= self.num_physical || e.u == e.v {
                return Err(CoreError::InvalidInput(format!(
                    "invalid edge {}-{}",
                    e.u, e.v
                )));
            }
            if !(0.0..1.0).contains(&e.cx_error) {
                return Err(CoreError::InvalidInput(format!(
                    "cx_error out of range on {}-{}",
                    e.u, e.v
                )));
            }
            adj[e.u].insert(e.v);
            adj[e.v].insert(e.u);
        }
        let mut seen = HashSet::from([0usize]);
        let mut q = VecDeque::from([0usize]);
        while let Some(cur) = q.pop_front() {
            for &nxt in &adj[cur] {
                if seen.insert(nxt) {
                    q.push_back(nxt);
                }
            }
        }
        if seen.len() != self.num_physical {
            return Err(CoreError::InvalidInput(
                "hardware coupling graph must be connected".into(),
            ));
        }
        Ok(())
    }

    pub fn undirected_edges(&self) -> Vec<(usize, usize)> {
        let mut out = Vec::new();
        let mut seen = HashSet::new();
        for e in &self.edges {
            let (a, b) = if e.u < e.v { (e.u, e.v) } else { (e.v, e.u) };
            if seen.insert((a, b)) {
                out.push((a, b));
            }
        }
        out
    }

    pub fn is_adjacent(&self, a: usize, b: usize) -> bool {
        self.edges
            .iter()
            .any(|e| (e.u == a && e.v == b) || (e.u == b && e.v == a))
    }
}

pub fn load_hardware(path: impl AsRef<Path>) -> Result<Hardware, CoreError> {
    let text = fs::read_to_string(path)?;
    let hw: Hardware = serde_json::from_str(&text)?;
    hw.validate()?;
    Ok(hw)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;

    #[test]
    fn loads_line8() {
        let root = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../..");
        let hw = load_hardware(root.join("benchmarks/hardware/line8.json")).unwrap();
        assert_eq!(hw.num_physical, 8);
        assert!(hw.is_adjacent(0, 1));
        assert!(!hw.is_adjacent(0, 2));
    }
}
