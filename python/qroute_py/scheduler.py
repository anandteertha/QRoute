"""Budget-aware compilation scheduler: fixed, random, and adaptive policies."""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import math
import random
import time
from typing import Any, Callable, Literal

from .ir import Circuit, Hardware
from .qiskit_adapter import TrialResult, run_sabre_trial, trial_to_record, trivial_layout


PolicyName = Literal[
    "fixed",
    "random",
    "adaptive",
    "round_robin",
    "adaptive_no_explore",
    "stay_on_winner",
]
TrialBackend = Literal["qiskit", "rust"]


@dataclass
class Incumbent:
    result: TrialResult
    n_extra: int = 0
    ema_delta: float = 0.0
    ema_tau: float = 0.0
    last_delta: float = 0.0
    # Cumulative Stage-B statistics for a less forgetful improvement rate.
    sum_delta: float = 0.0
    sum_tau: float = 0.0
    n_improve: int = 0
    since_improve: int = 0
    spent_cpu_ms: float = 0.0


@dataclass
class ScheduleConfig:
    cpu_ms: float
    policy: PolicyName = "adaptive"
    root_seed: int = 42
    workers: int = 1
    kappa: float = 0.05
    ema_alpha: float = 0.3
    tau_min_ms: float = 1.0
    explore_every: int = 10
    heuristic: str = "basic"
    weights: tuple[float, float, float] = (0.4, 0.2, 0.4)
    # Safety cap so zero-resolution timers cannot create an infinite Stage-B loop.
    max_extra_trials: int = 10_000
    trial_backend: TrialBackend = "qiskit"
    # For stay_on_winner: how many follow-up pulls after an improvement (large ≈ sticky).
    winner_bonus_pulls: int = 10**9


def _charge_ms(result: TrialResult, tau_min_ms: float) -> float:
    """Bill a trial against the budget.

    Prefer process CPU time, but fall back to wall time when the OS timer
    resolves to ~0 (common for short Sabre trials on Windows). Always charge
    at least tau_min_ms so the budget is finite.
    """
    return max(float(result.cpu_ms), float(result.wall_ms), float(tau_min_ms))


@dataclass
class ScheduleResult:
    policy: str
    root_seed: int
    budget_cpu_ms: float
    used_cpu_ms: float
    used_wall_ms: float
    overhead_ms: float
    incumbents: dict[str, Incumbent]
    records: list[dict[str, Any]] = field(default_factory=list)
    decisions: list[dict[str, Any]] = field(default_factory=list)
    feasible: bool = True
    notes: list[str] = field(default_factory=list)

    def mean_j(self) -> float:
        vals = [inc.result.metrics.j for inc in self.incumbents.values()]
        return sum(vals) / max(1, len(vals))


TrialFn = Callable[[Circuit, Hardware, int, dict[int, int]], TrialResult]


def _skip_further_trials(inc: Incumbent) -> bool:
    """Skip Stage-B search when no further improvement is plausible.

    Spec: skip provably optimal or no-two-qubit cases. With a *fixed* initial
    layout, a Stage-A route that inserts zero SWAPs already satisfies the
    coupling map; extra seeded trials cannot reduce native 2q count below that
    incumbent and mostly burn budget (seen on easy_line*).
    """
    if inc.result.status == "ok_no_2q":
        return True
    return inc.result.metrics.swap_count == 0


def _default_trial(
    circuit: Circuit,
    hardware: Hardware,
    seed: int,
    initial_layout: dict[int, int],
    *,
    heuristic: str,
    weights: tuple[float, float, float],
    trial_backend: TrialBackend = "qiskit",
) -> TrialResult:
    if trial_backend == "rust":
        from .rust_adapter import run_rust_trial

        return run_rust_trial(
            circuit,
            hardware,
            seed=seed,
            initial_layout=initial_layout,
            heuristic=heuristic,
            weights=weights,
        )
    return run_sabre_trial(
        circuit,
        hardware,
        seed=seed,
        initial_layout=initial_layout,
        heuristic=heuristic,
        weights=weights,
    )


def _seed_stream(root_seed: int, circuit_id: str, trial_index: int) -> int:
    # Deterministic per-circuit seed stream independent of dispatch order.
    # Use hashlib so results do not depend on PYTHONHASHSEED.
    payload = f"{root_seed}:{circuit_id}:{trial_index}".encode("utf-8")
    digest = hashlib.sha256(payload).hexdigest()
    return int(digest[:8], 16) % (2**31 - 1)


def run_scheduler(
    circuits: list[Circuit],
    hardware: Hardware,
    config: ScheduleConfig,
    *,
    trial_fn: TrialFn | None = None,
) -> ScheduleResult:
    if config.workers != 1:
        raise NotImplementedError("MVP scheduler is serial (workers=1)")

    rng = random.Random(config.root_seed)
    layouts = {
        c.id: trivial_layout(c.num_logical, hardware.num_physical) for c in circuits
    }

    def do_trial(circuit: Circuit, trial_index: int) -> TrialResult:
        seed = _seed_stream(config.root_seed, circuit.id, trial_index)
        if trial_fn is None:
            return _default_trial(
                circuit,
                hardware,
                seed,
                layouts[circuit.id],
                heuristic=config.heuristic,
                weights=config.weights,
                trial_backend=config.trial_backend,
            )
        return trial_fn(circuit, hardware, seed, layouts[circuit.id])

    records: list[dict[str, Any]] = []
    decisions: list[dict[str, Any]] = []
    notes: list[str] = []
    incumbents: dict[str, Incumbent] = {}

    wall0 = time.perf_counter()
    used_cpu = 0.0
    sched_overhead = 0.0

    # Stage A — one valid incumbent per circuit.
    # For the Rust backend, batch Stage-A trials in one process to avoid N spawns.
    if trial_fn is None and config.trial_backend == "rust":
        from .rust_adapter import run_rust_trials_batch

        t0 = time.process_time()
        jobs = [
            (c, _seed_stream(config.root_seed, c.id, 0), layouts[c.id]) for c in circuits
        ]
        stage_a_results = run_rust_trials_batch(
            jobs,
            hardware,
            heuristic=config.heuristic,
        )
        batch_overhead = max(0.0, (time.process_time() - t0) * 1000.0)
        for result in stage_a_results:
            charge = _charge_ms(result, config.tau_min_ms)
            used_cpu += charge
            incumbents[result.circuit_id] = Incumbent(
                result=result, n_extra=0, ema_tau=charge, spent_cpu_ms=charge
            )
            records.append(
                trial_to_record(
                    result,
                    old_j=None,
                    accepted=True,
                    cumulative_cpu_ms=used_cpu,
                )
            )
        charged = sum(_charge_ms(r, config.tau_min_ms) for r in stage_a_results)
        sched_overhead += max(0.0, batch_overhead - charged)
        notes.append(f"rust Stage-A batched ({len(stage_a_results)} trials, one process)")
    else:
        for circuit in circuits:
            t0 = time.process_time()
            result = do_trial(circuit, 0)
            charge = _charge_ms(result, config.tau_min_ms)
            used_cpu += charge
            sched_overhead += max(0.0, (time.process_time() - t0) * 1000.0 - charge)
            incumbents[circuit.id] = Incumbent(
                result=result, n_extra=0, ema_tau=charge, spent_cpu_ms=charge
            )
            records.append(
                trial_to_record(
                    result,
                    old_j=None,
                    accepted=True,
                    cumulative_cpu_ms=used_cpu,
                )
            )

    if used_cpu > config.cpu_ms:
        notes.append("budget exhausted during mandatory initial routes")
        return ScheduleResult(
            policy=config.policy,
            root_seed=config.root_seed,
            budget_cpu_ms=config.cpu_ms,
            used_cpu_ms=used_cpu,
            used_wall_ms=(time.perf_counter() - wall0) * 1000.0,
            overhead_ms=sched_overhead,
            incumbents=incumbents,
            records=records,
            decisions=decisions,
            feasible=False,
            notes=notes,
        )

    # Estimate remaining trial cost from Stage A.
    mean_tau = sum(inc.ema_tau for inc in incumbents.values()) / max(1, len(incumbents))
    next_index = {c.id: 1 for c in circuits}
    dispatch_count = 0
    circuit_by_id = {c.id: c for c in circuits}
    order = [c.id for c in circuits]
    hot_cid: str | None = None
    hot_left = 0
    batched_stage_b = False

    def _commit_result(chosen: str, result: TrialResult, *, eligible: list[str], remaining: float) -> None:
        nonlocal used_cpu, dispatch_count, hot_cid, hot_left
        charge = _charge_ms(result, config.tau_min_ms)
        used_cpu += charge
        decisions.append(
            {
                "dispatch": dispatch_count,
                "chosen": chosen,
                "eligible": list(eligible),
                "priority": _priority(
                    chosen, incumbents, dispatch_count, config.kappa, config.tau_min_ms
                )
                if config.policy.startswith("adaptive")
                else None,
                "remaining_cpu_ms": remaining,
            }
        )
        inc = incumbents[chosen]
        old_j = inc.result.metrics.j
        delta = max(0.0, old_j - result.metrics.j)
        accepted = result.metrics.j < old_j - 1e-15
        if accepted:
            inc.result = result
            inc.n_improve += 1
            inc.since_improve = 0
            if config.policy == "stay_on_winner":
                hot_cid = chosen
                hot_left = int(config.winner_bonus_pulls)
        else:
            inc.since_improve += 1
            if config.policy == "stay_on_winner" and chosen == hot_cid:
                hot_cid, hot_left = None, 0
        inc.n_extra += 1
        inc.spent_cpu_ms += charge
        inc.sum_delta += delta
        inc.sum_tau += charge
        a = config.ema_alpha
        inc.last_delta = delta
        inc.ema_delta = (1 - a) * inc.ema_delta + a * delta
        inc.ema_tau = (1 - a) * inc.ema_tau + a * charge
        records.append(
            trial_to_record(
                result,
                old_j=old_j,
                accepted=accepted,
                cumulative_cpu_ms=used_cpu,
            )
        )
        dispatch_count += 1

    # Stage B — optional second pass then adaptive/fixed/random allocation.
    while True:
        remaining = config.cpu_ms - used_cpu
        if remaining <= 0:
            break
        if dispatch_count >= config.max_extra_trials:
            notes.append(f"stopped after max_extra_trials={config.max_extra_trials}")
            break

        # Eligible if predicted cost fits a conservative reserve.
        eligible = []
        for cid in order:
            tau_hat = max(incumbents[cid].ema_tau, config.tau_min_ms)
            if tau_hat <= remaining:
                if _skip_further_trials(incumbents[cid]):
                    continue
                eligible.append(cid)
        if not eligible:
            notes.append("no eligible circuits within remaining budget reserve")
            break

        # Batch one trial per eligible circuit for equal-share-like policies on Rust.
        if (
            trial_fn is None
            and config.trial_backend == "rust"
            and config.policy in {"fixed", "round_robin"}
        ):
            from .rust_adapter import run_rust_trials_batch

            if config.policy == "round_robin":
                rot = dispatch_count % len(eligible)
                picks = eligible[rot:] + eligible[:rot]
            else:
                shares = _fixed_targets(order, config, used_cpu, mean_tau)
                picks = sorted(
                    eligible,
                    key=lambda c: (shares[c] - incumbents[c].spent_cpu_ms, -eligible.index(c)),
                    reverse=True,
                )
            # Pack one pull each while predicted cost fits.
            packed: list[str] = []
            pred = 0.0
            for cid in picks:
                tau_hat = max(incumbents[cid].ema_tau, config.tau_min_ms)
                if pred + tau_hat > remaining:
                    continue
                packed.append(cid)
                pred += tau_hat
                if dispatch_count + len(packed) >= config.max_extra_trials:
                    break
            if not packed:
                break
            jobs = []
            for cid in packed:
                c = circuit_by_id[cid]
                t_idx = next_index[cid]
                jobs.append((c, _seed_stream(config.root_seed, cid, t_idx), layouts[cid]))
                next_index[cid] = t_idx + 1
            t0 = time.process_time()
            batch_results = run_rust_trials_batch(jobs, hardware, heuristic=config.heuristic)
            batch_overhead = max(0.0, (time.process_time() - t0) * 1000.0)
            charged = 0.0
            for cid, result in zip(packed, batch_results):
                before = used_cpu
                _commit_result(cid, result, eligible=eligible, remaining=remaining)
                charged += used_cpu - before
            sched_overhead += max(0.0, batch_overhead - charged)
            if not batched_stage_b:
                notes.append("rust Stage-B batched rounds for fixed/round_robin")
                batched_stage_b = True
            if used_cpu > config.cpu_ms:
                notes.append(f"soft budget overrun by {used_cpu - config.cpu_ms:.3f} ms")
                break
            continue

        if (
            config.policy == "stay_on_winner"
            and hot_cid in eligible
            and hot_left > 0
        ):
            chosen = hot_cid
            hot_left -= 1
        else:
            chosen = _choose_circuit(
                policy="fixed" if config.policy == "stay_on_winner" else config.policy,
                eligible=eligible,
                incumbents=incumbents,
                rng=rng,
                dispatch_count=dispatch_count,
                kappa=config.kappa,
                tau_min_ms=config.tau_min_ms,
                explore_every=config.explore_every,
                fixed_shares=_fixed_targets(order, config, used_cpu, mean_tau),
            )
            if config.policy == "stay_on_winner":
                hot_cid, hot_left = None, 0

        circuit = circuit_by_id[chosen]
        trial_index = next_index[chosen]
        t0 = time.process_time()
        result = do_trial(circuit, trial_index)
        next_index[chosen] = trial_index + 1
        charge_wall = max(0.0, (time.process_time() - t0) * 1000.0)
        before = used_cpu
        _commit_result(chosen, result, eligible=eligible, remaining=remaining)
        charged = used_cpu - before
        sched_overhead += max(0.0, charge_wall - charged)

        if used_cpu > config.cpu_ms:
            notes.append(f"soft budget overrun by {used_cpu - config.cpu_ms:.3f} ms")
            break

    return ScheduleResult(
        policy=config.policy,
        root_seed=config.root_seed,
        budget_cpu_ms=config.cpu_ms,
        used_cpu_ms=used_cpu,
        used_wall_ms=(time.perf_counter() - wall0) * 1000.0,
        overhead_ms=sched_overhead,
        incumbents=incumbents,
        records=records,
        decisions=decisions,
        feasible=True,
        notes=notes,
    )


def _priority(
    cid: str,
    incumbents: dict[str, Incumbent],
    n_total_extra: int,
    kappa: float,
    tau_min_ms: float,
) -> float:
    """UCB-inspired priority (EMA exploit + exploration).

    A cumulative/stale variant was tried on the 16q smoke and *regressed*
    versus this EMA form (see docs/ablation_16q.md). Keep cumulative stats
    on the incumbent for telemetry, but decide with EMA + UCB explore.
    """
    inc = incumbents[cid]
    tau = max(inc.ema_tau, tau_min_ms)
    exploit = inc.ema_delta / tau
    explore = kappa * math.sqrt(math.log(1.0 + max(1, n_total_extra)) / (1.0 + inc.n_extra)) / tau
    return exploit + explore


def _choose_circuit(
    *,
    policy: PolicyName,
    eligible: list[str],
    incumbents: dict[str, Incumbent],
    rng: random.Random,
    dispatch_count: int,
    kappa: float,
    tau_min_ms: float,
    explore_every: int,
    fixed_shares: dict[str, float],
) -> str:
    if policy == "random":
        return rng.choice(eligible)
    if policy == "round_robin":
        return eligible[dispatch_count % len(eligible)]
    if policy == "fixed":
        # Prefer circuits furthest below their equal CPU share target.
        def deficit(cid: str) -> float:
            return fixed_shares[cid] - incumbents[cid].spent_cpu_ms

        return max(eligible, key=lambda cid: (deficit(cid), -eligible.index(cid)))
    if policy in {"adaptive", "adaptive_no_explore"}:
        if policy == "adaptive" and explore_every > 0 and dispatch_count % explore_every == 0:
            # Bounded exploration floor: round-robin among eligible.
            return eligible[dispatch_count % len(eligible)]
        k = 0.0 if policy == "adaptive_no_explore" else kappa
        scored = [
            (
                _priority(cid, incumbents, dispatch_count, k, tau_min_ms),
                -eligible.index(cid),
                cid,
            )
            for cid in eligible
        ]
        scored.sort(reverse=True)
        return scored[0][2]
    raise ValueError(f"unknown policy: {policy}")


def _fixed_targets(
    order: list[str],
    config: ScheduleConfig,
    used_cpu: float,
    mean_tau: float,
) -> dict[str, float]:
    # Equal share of the full budget.
    share = config.cpu_ms / max(1, len(order))
    return {cid: share for cid in order}


def summarize_result(result: ScheduleResult) -> dict[str, Any]:
    return {
        "policy": result.policy,
        "root_seed": result.root_seed,
        "budget_cpu_ms": result.budget_cpu_ms,
        "used_cpu_ms": result.used_cpu_ms,
        "used_wall_ms": result.used_wall_ms,
        "overhead_ms": result.overhead_ms,
        "feasible": result.feasible,
        "mean_j": result.mean_j(),
        "notes": result.notes,
        "circuits": {
            cid: {
                "j": inc.result.metrics.j,
                "n2": inc.result.metrics.n2,
                "d2": inc.result.metrics.d2,
                "swap_count": inc.result.metrics.swap_count,
                "l_cost": inc.result.metrics.l_cost,
                "n_extra": inc.n_extra,
                "status": inc.result.status,
            }
            for cid, inc in result.incumbents.items()
        },
    }
