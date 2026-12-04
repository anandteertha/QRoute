//! Routing trial engine (Week-2).
//!
//! Status after Week-1 decision: scaffold only. Implement greedy / SABRE-inspired
//! frontier search with stall fallback next; keep the Python scheduler as the
//! policy source of truth and speak JSON `TrialResult` contracts.

use qroute_core::{Circuit, CoreError, Hardware, Mapping, RouteMetrics};

#[derive(Debug, Clone)]
pub struct TrialConfig {
    pub seed: u64,
    pub heuristic: String,
}

#[derive(Debug, Clone)]
pub struct TrialResult {
    pub circuit_id: String,
    pub seed: u64,
    pub initial_layout: Mapping,
    pub final_layout: Mapping,
    pub metrics: RouteMetrics,
    pub status: String,
}

/// Placeholder router: returns a trivial mapping score without inserting SWAPs.
/// Used only to prove crate wiring until the real frontier router lands.
pub fn route_trivial(
    circuit: &Circuit,
    hardware: &Hardware,
    cfg: &TrialConfig,
) -> Result<TrialResult, CoreError> {
    let mapping = Mapping::trivial(circuit.num_logical, hardware.num_physical)?;
    let n2 = circuit.two_qubit_count();
    let metrics = qroute_core::score_counts(
        n2,
        n2,
        0.0,
        n2.max(1),
        n2.max(1),
        0,
        qroute_core::DEFAULT_WEIGHTS,
        0.01,
    );
    Ok(TrialResult {
        circuit_id: circuit.id.clone(),
        seed: cfg.seed,
        initial_layout: mapping.clone(),
        final_layout: mapping,
        metrics,
        status: "stub_trivial".into(),
    })
}
