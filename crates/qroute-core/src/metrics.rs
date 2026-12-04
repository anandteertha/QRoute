//! Ranking proxy J. Not measured fidelity.

pub const DEFAULT_WEIGHTS: (f64, f64, f64) = (0.4, 0.2, 0.4);

#[derive(Debug, Clone, Copy)]
pub struct RouteMetrics {
    pub n2: usize,
    pub d2: usize,
    pub swap_count: usize,
    pub l_cost: f64,
    pub j: f64,
    pub n2_input: usize,
    pub d2_input: usize,
    pub l_ref: f64,
}

/// Score from already-counted routed statistics (shared with Python definitions).
pub fn score_counts(
    n2: usize,
    d2: usize,
    l_cost: f64,
    n2_input: usize,
    d2_input: usize,
    swap_count: usize,
    weights: (f64, f64, f64),
    nominal_cx_error: f64,
) -> RouteMetrics {
    let (w_n, w_d, w_l) = weights;
    let l_ref = (n2_input.max(1) as f64) * -(1.0 - nominal_cx_error).ln();
    let l_ref = l_ref.max(1e-12);
    let j = w_n * (n2 as f64) / (n2_input.max(1) as f64)
        + w_d * (d2 as f64) / (d2_input.max(1) as f64)
        + w_l * (l_cost / l_ref);
    RouteMetrics {
        n2,
        d2,
        swap_count,
        l_cost,
        j,
        n2_input,
        d2_input,
        l_ref,
    }
}
