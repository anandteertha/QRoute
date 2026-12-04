"""Simulate budget policies on a logged multi-seed trial library.

Optimistic reference: a myopic oracle that always spends the next trial on the
circuit/trial with the largest immediate J improvement per unit charge among
unused logged trials. If the oracle cannot beat fixed by much, online adaptive
cannot either on this workload.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "python"))


@dataclass
class Arm:
    circuit_id: str
    trials: list[dict[str, Any]]
    next_idx: int = 0
    incumbent_j: float = 0.0
    spent: float = 0.0
    n_extra: int = 0
    ema_delta: float = 0.0
    ema_tau: float = 1.0
    n_improve: int = 0
    since_improve: int = 0
    skip: bool = False

    def peek(self) -> dict[str, Any] | None:
        if self.next_idx >= len(self.trials):
            return None
        return self.trials[self.next_idx]

    def take(self, alpha: float = 0.3) -> dict[str, Any]:
        tr = self.trials[self.next_idx]
        self.next_idx += 1
        charge = float(tr["charge_ms"])
        old = self.incumbent_j
        delta = max(0.0, old - float(tr["j"]))
        improved = float(tr["j"]) < old - 1e-15
        if improved:
            self.incumbent_j = float(tr["j"])
            self.n_improve += 1
            self.since_improve = 0
        elif self.next_idx > 1:
            self.since_improve += 1
        if self.next_idx > 1:
            self.n_extra += 1
            self.ema_delta = (1 - alpha) * self.ema_delta + alpha * delta
            self.ema_tau = (1 - alpha) * self.ema_tau + alpha * max(charge, 1.0)
        self.spent += charge
        return tr


def mean_j(arms: dict[str, Arm]) -> float:
    return sum(a.incumbent_j for a in arms.values()) / max(1, len(arms))


def stage_a(library: dict, tau_min: float = 1.0) -> tuple[dict[str, Arm], float]:
    arms: dict[str, Arm] = {}
    used = 0.0
    for cid, payload in library["circuits"].items():
        trials = list(payload["trials"])
        arm = Arm(circuit_id=cid, trials=trials)
        tr = arm.take()
        arm.incumbent_j = float(tr["j"])
        arm.ema_tau = max(float(tr["charge_ms"]), tau_min)
        # Mirror online skip: no-2q or zero-SWAP Stage-A.
        arm.skip = tr.get("status") == "ok_no_2q" or int(tr.get("swap_count", 0)) == 0
        arms[cid] = arm
        used += float(tr["charge_ms"])
    return arms, used


def run_fixed(arms: dict[str, Arm], budget: float) -> float:
    order = [cid for cid, a in arms.items() if not a.skip]
    if not order:
        return mean_j(arms)
    target = budget / max(1, len(arms))
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        chosen = max(eligible, key=lambda c: (target - arms[c].spent, -order.index(c)))
        arms[chosen].take()
    return mean_j(arms)


def run_random(arms: dict[str, Arm], budget: float, rng: random.Random) -> float:
    order = [cid for cid, a in arms.items() if not a.skip]
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        arms[rng.choice(eligible)].take()
    return mean_j(arms)


def run_adaptive(arms: dict[str, Arm], budget: float, kappa: float = 0.05) -> float:
    order = [cid for cid, a in arms.items() if not a.skip]
    dispatch = 0
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        if dispatch % 10 == 0:
            chosen = eligible[dispatch % len(eligible)]
        else:
            def pri(cid: str) -> float:
                a = arms[cid]
                tau = max(a.ema_tau, 1.0)
                exploit = a.ema_delta / tau
                explore = kappa * math.sqrt(math.log(1.0 + max(1, dispatch)) / (1.0 + a.n_extra)) / tau
                return exploit + explore

            chosen = max(eligible, key=lambda c: (pri(c), -eligible.index(c)))
        arms[chosen].take()
        dispatch += 1
    return mean_j(arms)


def run_gap(arms: dict[str, Arm], budget: float) -> float:
    """Priority = incumbent J (worse circuits first) + light exploration by n_extra."""
    order = [cid for cid, a in arms.items() if not a.skip]
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        chosen = max(
            eligible,
            key=lambda c: (arms[c].incumbent_j, -arms[c].n_extra, -eligible.index(c)),
        )
        arms[chosen].take()
    return mean_j(arms)


def run_stay_on_winner(arms: dict[str, Arm], budget: float, *, bonus_pulls: int = 10**9) -> float:
    """If a pull improved, prefer that arm for up to `bonus_pulls` follow-ups."""
    order = [cid for cid, a in arms.items() if not a.skip]
    if not order:
        return mean_j(arms)
    target = budget / max(1, len(arms))
    hot: str | None = None
    hot_left = 0
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        if hot in eligible and hot_left > 0:
            chosen = hot
            hot_left -= 1
        else:
            chosen = max(eligible, key=lambda c: (target - arms[c].spent, -order.index(c)))
            hot, hot_left = None, 0
        old_j = arms[chosen].incumbent_j
        arms[chosen].take()
        if arms[chosen].incumbent_j < old_j - 1e-15:
            hot = chosen
            hot_left = bonus_pulls
        elif chosen == hot:
            hot, hot_left = None, 0
    return mean_j(arms)


def run_fixed_bonus(arms: dict[str, Arm], budget: float, *, bonus_pulls: int = 1) -> float:
    """Fixed equal shares with a short stay-on-winner bonus after improvements."""
    return run_stay_on_winner(arms, budget, bonus_pulls=bonus_pulls)


def run_explore_then_focus(arms: dict[str, Arm], budget: float, *, explore_frac: float = 0.5) -> float:
    """Phase 1 equal-share explore, phase 2 focus on current worst incumbents."""
    order = [cid for cid, a in arms.items() if not a.skip]
    if not order:
        return mean_j(arms)
    target = budget / max(1, len(arms))
    switch = arms[order[0]].spent  # after stage A roughly mandatory already in spent
    # Stage A already spent; phase1 uses explore_frac of *remaining* budget.
    used0 = sum(a.spent for a in arms.values())
    phase1_end = used0 + explore_frac * (budget - used0)
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        if used < phase1_end:
            chosen = max(eligible, key=lambda c: (target - arms[c].spent, -order.index(c)))
        else:
            chosen = max(eligible, key=lambda c: (arms[c].incumbent_j, -arms[c].n_extra))
        arms[chosen].take()
    return mean_j(arms)


def run_focus_worst(arms: dict[str, Arm], budget: float, *, top_k: int | None = None) -> float:
    """Spend Stage-B only on the worst Stage-A incumbents (by J)."""
    order = [cid for cid, a in arms.items() if not a.skip]
    if not order:
        return mean_j(arms)
    ranked = sorted(order, key=lambda c: (-arms[c].incumbent_j, c))
    k = top_k if top_k is not None else max(1, (len(ranked) + 1) // 2)
    focus = set(ranked[:k])
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if cid in focus
            and arms[cid].peek() is not None
            and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            # If focus arms exhausted, spill to others.
            eligible = [
                cid
                for cid in order
                if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
            ]
            if not eligible:
                break
        chosen = max(eligible, key=lambda c: (arms[c].incumbent_j, -arms[c].n_extra))
        arms[chosen].take()
    return mean_j(arms)


def run_plateau(
    arms: dict[str, Arm],
    budget: float,
    *,
    patience: int = 3,
    kappa: float = 0.05,
) -> float:
    """EMA adaptive, but freeze circuits after `patience` consecutive misses."""
    order = [cid for cid, a in arms.items() if not a.skip]
    dispatch = 0
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        eligible = [
            cid
            for cid in order
            if arms[cid].peek() is not None and arms[cid].peek()["charge_ms"] <= remaining
        ]
        if not eligible:
            break
        active = [cid for cid in eligible if arms[cid].since_improve < patience]
        pool = active if active else eligible

        def pri(cid: str) -> float:
            a = arms[cid]
            tau = max(a.ema_tau, 1.0)
            hit = a.n_improve / max(1, a.n_extra)
            exploit = 0.5 * (a.ema_delta / tau) + 0.5 * hit / tau
            # Prefer worse incumbents slightly (gap pressure).
            gap = a.incumbent_j
            explore = kappa * math.sqrt(math.log(1.0 + max(1, dispatch)) / (1.0 + a.n_extra)) / tau
            return exploit + 0.01 * gap + explore

        if dispatch % 10 == 0:
            chosen = pool[dispatch % len(pool)]
        else:
            chosen = max(pool, key=lambda c: (pri(c), -pool.index(c)))
        arms[chosen].take()
        dispatch += 1
    return mean_j(arms)


def run_oracle_offline(arms: dict[str, Arm], budget: float) -> float:
    """Offline oracle: may reorder unused trials within each circuit (upper bound)."""
    order = [cid for cid, a in arms.items() if not a.skip]
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        best = None
        for cid in order:
            arm = arms[cid]
            for idx in range(arm.next_idx, len(arm.trials)):
                tr = arm.trials[idx]
                charge = float(tr["charge_ms"])
                if charge > remaining:
                    continue
                delta = max(0.0, arm.incumbent_j - float(tr["j"]))
                if delta <= 1e-15:
                    continue
                score = delta / max(charge, 1.0)
                cand = (score, delta, -charge, cid, idx)
                if best is None or cand > best:
                    best = cand
        if best is None:
            break
        _, _, _, cid, idx = best
        arm = arms[cid]
        arm.trials[arm.next_idx], arm.trials[idx] = arm.trials[idx], arm.trials[arm.next_idx]
        arm.take()
    return mean_j(arms)


def run_noisy_oracle_online(
    arms: dict[str, Arm],
    budget: float,
    rng: random.Random,
    *,
    noise_std: float,
) -> float:
    """Like oracle_online, but next-trial J is observed with Gaussian noise."""
    order = [cid for cid, a in arms.items() if not a.skip]
    target = budget / max(1, len(arms))
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        improving = []
        wasting = []
        for cid in order:
            tr = arms[cid].peek()
            if tr is None or float(tr["charge_ms"]) > remaining:
                continue
            noisy_j = float(tr["j"]) + rng.gauss(0.0, noise_std)
            delta = max(0.0, arms[cid].incumbent_j - noisy_j)
            if delta > 1e-15:
                improving.append((delta / max(float(tr["charge_ms"]), 1.0), delta, cid))
            else:
                wasting.append(cid)
        if improving:
            improving.sort(reverse=True)
            arms[improving[0][2]].take()
            continue
        if not wasting:
            break
        chosen = max(wasting, key=lambda c: (target - arms[c].spent, -order.index(c)))
        arms[chosen].take()
    return mean_j(arms)


def run_oracle_online(arms: dict[str, Arm], budget: float) -> float:
    """Fair online oracle: must consume each circuit's seed stream in order.

    Knows whether the *next* trial improves before choosing which arm to pull
    (omniscient arm choice, not omniscient reordering). When every next trial is
    a known zero-gain, keep digging with equal-share pressure so later gems in
    the stream remain reachable — matching what a real policy must do (you pay
    to learn a trial is useless).
    """
    order = [cid for cid, a in arms.items() if not a.skip]
    target = budget / max(1, len(arms))
    while True:
        used = sum(a.spent for a in arms.values())
        remaining = budget - used
        improving = []
        wasting = []
        for cid in order:
            tr = arms[cid].peek()
            if tr is None or float(tr["charge_ms"]) > remaining:
                continue
            delta = max(0.0, arms[cid].incumbent_j - float(tr["j"]))
            if delta > 1e-15:
                improving.append((delta / max(float(tr["charge_ms"]), 1.0), delta, cid))
            else:
                wasting.append(cid)
        if improving:
            improving.sort(reverse=True)
            arms[improving[0][2]].take()
            continue
        if not wasting:
            break
        # Dig through zeros with fixed-share pressure.
        chosen = max(wasting, key=lambda c: (target - arms[c].spent, -order.index(c)))
        arms[chosen].take()
    return mean_j(arms)


def run_oracle(arms: dict[str, Arm], budget: float) -> float:
    """Backward-compatible alias for the offline (reorder) oracle."""
    return run_oracle_offline(arms, budget)


def clone_arms(library: dict) -> dict[str, Arm]:
    arms, _ = stage_a(library)
    return arms


def evaluate(library: dict, multiplier: float, seeds: int) -> dict[str, Any]:
    base_arms, mandatory = stage_a(library)
    # Restore by rebuilding each time.
    budget = mandatory * multiplier
    rows = []
    for seed in range(seeds):
        rng = random.Random(1000 + seed)
        arms_utopia = clone_arms(library)
        for a in arms_utopia.values():
            a.incumbent_j = min(float(t["j"]) for t in a.trials)
        result = {
            "seed": seed,
            "budget": budget,
            "mandatory": mandatory,
            "fixed": run_fixed(clone_arms(library), budget),
            "random": run_random(clone_arms(library), budget, rng),
            "adaptive": run_adaptive(clone_arms(library), budget),
            "gap": run_gap(clone_arms(library), budget),
            "plateau": run_plateau(clone_arms(library), budget),
            "focus_worst": run_focus_worst(clone_arms(library), budget),
            "focus_top1": run_focus_worst(clone_arms(library), budget, top_k=1),
            "stay_on_winner": run_stay_on_winner(clone_arms(library), budget),
            "fixed_bonus1": run_fixed_bonus(clone_arms(library), budget, bonus_pulls=1),
            "fixed_bonus2": run_fixed_bonus(clone_arms(library), budget, bonus_pulls=2),
            "fixed_bonus3": run_fixed_bonus(clone_arms(library), budget, bonus_pulls=3),
            "explore_then_focus": run_explore_then_focus(clone_arms(library), budget),
            "oracle_offline": run_oracle_offline(clone_arms(library), budget),
            "oracle_online": run_oracle_online(clone_arms(library), budget),
            "noisy_oracle_0.05": run_noisy_oracle_online(
                clone_arms(library), budget, random.Random(seed + 17), noise_std=0.05
            ),
            "noisy_oracle_0.10": run_noisy_oracle_online(
                clone_arms(library), budget, random.Random(seed + 19), noise_std=0.10
            ),
            "noisy_oracle_0.20": run_noisy_oracle_online(
                clone_arms(library), budget, random.Random(seed + 23), noise_std=0.20
            ),
            "stage_a_only": mean_j(clone_arms(library)),
            "utopia_best_each": mean_j(arms_utopia),
        }
        rows.append(result)

    def avg(key: str) -> float:
        return sum(r[key] for r in rows) / len(rows)

    keys = [
        "stage_a_only",
        "fixed",
        "random",
        "adaptive",
        "gap",
        "plateau",
        "focus_worst",
        "focus_top1",
        "stay_on_winner",
        "fixed_bonus1",
        "fixed_bonus2",
        "fixed_bonus3",
        "explore_then_focus",
        "oracle_online",
        "noisy_oracle_0.05",
        "noisy_oracle_0.10",
        "noisy_oracle_0.20",
        "oracle_offline",
        "utopia_best_each",
    ]
    summary = {
        "multiplier": multiplier,
        "mandatory_ms": mandatory,
        "budget_ms": budget,
        "n_seeds": seeds,
        "mean_j": {k: avg(k) for k in keys},
        "rows": rows,
    }
    return summary


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument(
        "--library",
        type=Path,
        default=Path("benchmarks/results/trial_library_16q.json"),
    )
    p.add_argument("--multiplier", type=float, default=4.0)
    p.add_argument("--sim-seeds", type=int, default=5)
    p.add_argument(
        "--out",
        type=Path,
        default=Path("benchmarks/results/oracle_sim_16q.json"),
    )
    args = p.parse_args(argv)
    lib_path = args.library if args.library.is_absolute() else ROOT / args.library
    out_path = args.out if args.out.is_absolute() else ROOT / args.out
    library = json.loads(lib_path.read_text(encoding="utf-8"))
    summary = evaluate(library, args.multiplier, args.sim_seeds)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary["mean_j"], indent=2))
    mj = summary["mean_j"]
    print(
        f"online_oracle-fixed={mj['oracle_online'] - mj['fixed']:+.4f} "
        f"offline_oracle-fixed={mj['oracle_offline'] - mj['fixed']:+.4f} "
        f"utopia-fixed={mj['utopia_best_each'] - mj['fixed']:+.4f}"
    )
    print(f"wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
