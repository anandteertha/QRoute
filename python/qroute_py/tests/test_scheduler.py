from pathlib import Path

from qroute_py.ir import load_batch, load_hardware
from qroute_py.metrics import RouteMetrics
from qroute_py.qiskit_adapter import TrialResult
from qroute_py.scheduler import ScheduleConfig, _seed_stream, run_scheduler


ROOT = Path(__file__).resolve().parents[3]


def test_adaptive_scheduler_smoke():
    hardware = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    circuits = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")
    # Small but nonzero Stage-B budget; tau_min ensures finite progress on Windows.
    result = run_scheduler(
        circuits,
        hardware,
        ScheduleConfig(cpu_ms=250.0, policy="adaptive", root_seed=7, max_extra_trials=20),
    )
    assert result.feasible
    assert len(result.incumbents) == len(circuits)
    assert all(inc.result.metrics.j >= 0 for inc in result.incumbents.values())
    # no_2q and topology-easy (0-SWAP) circuits should not receive extra trials
    assert result.incumbents["no_2q"].n_extra == 0
    assert result.incumbents["easy_line4"].n_extra == 0
    assert sum(inc.n_extra for inc in result.incumbents.values()) >= 1


def test_seed_stream_is_stable():
    assert _seed_stream(123, "ghz4", 0) == _seed_stream(123, "ghz4", 0)
    assert _seed_stream(123, "ghz4", 0) != _seed_stream(123, "ghz4", 1)


def test_adaptive_decisions_deterministic_with_fixed_trial_costs():
    hardware = load_hardware(ROOT / "benchmarks/hardware/line8.json")
    circuits = load_batch(ROOT / "benchmarks/circuits/pilot_batch.json")

    def fake_trial(circuit, _hardware, seed, initial_layout):
        # Fixed costs/scores so policy decisions do not depend on wall-clock noise.
        base = 1.0 + 0.1 * (abs(seed) % 7)
        if circuit.id == "no_2q":
            status = "ok_no_2q"
            j = 0.5
        else:
            status = "ok"
            j = base
        metrics = RouteMetrics(
            n2=4,
            d2=2,
            swap_count=1,
            l_cost=0.1,
            j=j,
            n2_input=3,
            d2_input=2,
            l_ref=0.1,
        )
        return TrialResult(
            circuit_id=circuit.id,
            seed=seed,
            cpu_ms=5.0,
            wall_ms=5.0,
            metrics=metrics,
            initial_layout=dict(initial_layout),
            final_layout=dict(initial_layout),
            status=status,
        )

    cfg = ScheduleConfig(cpu_ms=80.0, policy="adaptive", root_seed=123, max_extra_trials=12)
    a = run_scheduler(circuits, hardware, cfg, trial_fn=fake_trial)
    b = run_scheduler(circuits, hardware, cfg, trial_fn=fake_trial)
    assert [r["seed"] for r in a.records] == [r["seed"] for r in b.records]
    assert [d["chosen"] for d in a.decisions] == [d["chosen"] for d in b.decisions]
    assert a.mean_j() == b.mean_j()
