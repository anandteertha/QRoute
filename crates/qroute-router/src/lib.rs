//! SABRE-inspired seeded routing trials for QRoute.

mod dag;
mod distance;
mod proptest;
mod sabre;

pub use sabre::{route, EmittedOp, RouteOutcome, RouterConfig};

use std::collections::HashMap;
use std::time::Instant;

use qroute_core::{Circuit, CoreError, Hardware};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Deserialize)]
pub struct TrialConfig {
    pub seed: u64,
    #[serde(default = "default_heuristic")]
    pub heuristic: String,
    #[serde(default)]
    pub initial_layout: Option<HashMap<String, usize>>,
    #[serde(default = "default_lookahead")]
    pub lookahead: usize,
    #[serde(default = "default_lambda")]
    pub lambda: f64,
    #[serde(default)]
    pub max_twoq_exec: Option<usize>,
    #[serde(default)]
    pub max_swaps: Option<usize>,
}

fn default_heuristic() -> String {
    "basic".into()
}
fn default_lookahead() -> usize {
    20
}
fn default_lambda() -> f64 {
    0.5
}

#[derive(Debug, Clone, Serialize)]
pub struct EmittedOpJson {
    pub kind: String,
    pub qubits: Vec<usize>,
}

#[derive(Debug, Clone, Serialize)]
pub struct TrialResultJson {
    pub circuit_id: String,
    pub seed: u64,
    pub cpu_ms: f64,
    pub wall_ms: f64,
    pub status: String,
    pub j: f64,
    pub n2: usize,
    pub d2: usize,
    pub swap_count: usize,
    pub l_cost: f64,
    pub n2_input: usize,
    pub d2_input: usize,
    pub initial_layout: HashMap<String, usize>,
    pub final_layout: HashMap<String, usize>,
    pub routed_ops: usize,
    pub emitted: Vec<EmittedOpJson>,
}

fn layout_to_string_keys(layout: &HashMap<usize, usize>) -> HashMap<String, usize> {
    layout
        .iter()
        .map(|(k, v)| (k.to_string(), *v))
        .collect()
}

fn layout_from_string_keys(
    raw: &Option<HashMap<String, usize>>,
    num_logical: usize,
) -> Result<HashMap<usize, usize>, CoreError> {
    if let Some(map) = raw {
        let mut out = HashMap::new();
        for (k, v) in map {
            let logical: usize = k
                .parse()
                .map_err(|_| CoreError::InvalidInput(format!("bad layout key {k}")))?;
            out.insert(logical, *v);
        }
        if out.len() != num_logical {
            return Err(CoreError::InvalidInput(
                "initial_layout must cover all logical qubits".into(),
            ));
        }
        Ok(out)
    } else {
        Ok((0..num_logical).map(|i| (i, i)).collect())
    }
}

/// Run one seeded routing trial and return a JSON-serializable result.
pub fn run_trial(
    circuit: &Circuit,
    hardware: &Hardware,
    cfg: &TrialConfig,
) -> Result<TrialResultJson, CoreError> {
    let layout = layout_from_string_keys(&cfg.initial_layout, circuit.num_logical)?;
    let mut router_cfg = RouterConfig::default();
    router_cfg.seed = cfg.seed;
    router_cfg.lookahead = cfg.lookahead;
    router_cfg.lambda = cfg.lambda;
    router_cfg.max_twoq_exec = cfg.max_twoq_exec;
    router_cfg.max_swaps = cfg.max_swaps;
    // heuristic currently selects the SABRE-inspired frontier policy only.
    let _ = cfg.heuristic.as_str();

    let wall0 = Instant::now();
    // process_time is not in std; approximate CPU with wall for the CLI contract,
    // Python still applies max(cpu, wall, tau_min) when charging.
    let outcome = route(circuit, hardware, &layout, &router_cfg)?;
    let wall_ms = wall0.elapsed().as_secs_f64() * 1000.0;

    Ok(TrialResultJson {
        circuit_id: circuit.id.clone(),
        seed: cfg.seed,
        cpu_ms: wall_ms,
        wall_ms,
        status: outcome.status,
        j: outcome.metrics.j,
        n2: outcome.metrics.n2,
        d2: outcome.metrics.d2,
        swap_count: outcome.swap_count,
        l_cost: outcome.metrics.l_cost,
        n2_input: outcome.metrics.n2_input,
        d2_input: outcome.metrics.d2_input,
        initial_layout: layout_to_string_keys(&outcome.initial.to_layout()),
        final_layout: layout_to_string_keys(&outcome.final_mapping.to_layout()),
        routed_ops: outcome.emitted.len(),
        emitted: outcome
            .emitted
            .iter()
            .map(|op| EmittedOpJson {
                kind: op.kind.clone(),
                qubits: op.qubits.clone(),
            })
            .collect(),
    })
}

/// Back-compat smoke helper used by early CLI.
pub fn route_trivial(
    circuit: &Circuit,
    hardware: &Hardware,
    cfg: &TrialConfig,
) -> Result<TrialResultJson, CoreError> {
    run_trial(circuit, hardware, cfg)
}
