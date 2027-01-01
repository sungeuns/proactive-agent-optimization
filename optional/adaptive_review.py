"""Two private checkouts per watch. Fit on a finite prior, freeze, then stress-test."""

import argparse
import json
import random
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from itertools import combinations, product
from math import log, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/adaptive-review.json"
DRIFT = OUT.with_name("adaptive-review-drift.json")
TICKS = 10
LIMIT = 2
HIT = 90000
SALE = 105000
FULL = 140000
# Entries are repeated by *weight*, not observed frequencies.
DELAY = ((1, 60), (2, 10), (3, 10), (4, 5), (None, 15))
CHANGE = (
    ("same", 50),
    ("early", 16),
    ("late", 12),
    (1, 3),
    (2, 3),
    (3, 3),
    (4, 3),
    ("long", 5),
    ("never", 5),
)
SCENARIOS = (
    "mixed",
    "late",
    "early",
    "delayed",
    "lost",
    "no_hint",
    "longer",
    "backloaded",
)
N = 12000
SEED = 20261226


@dataclass(frozen=True)
class Watch:
    """Observation tape. A policy gets individual readings, never this object."""

    totals: tuple
    seen: int | None
    review: int | None

    def current(self, tick):
        return (
            (None, None)
            if self.seen is None or self.seen > tick
            else (self.seen, self.review)
        )


def watch(first, hint, change, delay, show=True, width=1):
    if change == "long":
        lag, width = 0, 5
    elif change == "never":
        lag = 5
    elif change == "same":
        lag = hint
    elif change == "early":
        lag = max(1, hint - 1)
    elif change == "late":
        lag = min(4, hint + 1)
    else:
        lag = change
    totals = [FULL] * TICKS
    for t in range(5):
        totals[first + t] = HIT if lag <= t < lag + width else SALE
    seen = None if delay is None else first + delay
    review = first + hint if show and delay is not None else None
    return Watch(tuple(totals), seen, review)


def prior():
    cases = Counter()
    for first, hint, (change, p), (delay, q), (show, r) in product(
        range(6), range(1, 5), CHANGE, DELAY, ((True, 9), (False, 1))
    ):
        cases[watch(first, hint, change, delay, show)] += p * q * r
    return cases


def visible(mode, seen, review):
    if mode == "direct":
        return None, None
    return seen, review if mode == "forecast" else None


@dataclass(frozen=True)
class Policy:
    mode: str
    feedback: bool
    actions: frozenset
    train_hits: int
    train_checks: int

    def due(self, tick, seen, review, checks):
        """Give only the observed message and previous (tick, total) pairs."""
        if len(checks) >= LIMIT or any(q == HIT for _, q in checks):
            return False
        if seen is None or seen > tick:
            seen = review = None
        history = tuple(checks) if self.feedback else tuple((t, 0) for t, _ in checks)
        return (tick, *visible(self.mode, seen, review), history) in self.actions

    def freeze(self):
        return {
            "mode": self.mode,
            "feedback": self.feedback,
            "train_hits": self.train_hits,
            "train_checks": self.train_checks,
            "query_if": sorted(self.actions, key=repr),
        }


def learn(mode="forecast", feedback=True, cases=None):
    """Optimal deterministic policy on weighted finite training cases.

    Each subproblem consists only of tapes still indistinguishable to the agent.
    Stop on first success. A tie on hits and spend goes to waiting.
    """
    if mode not in ("forecast", "mail", "direct"):
        raise ValueError("Unknown observation mode")
    cases = prior() if cases is None else cases

    def solve(tick, group, history):
        if tick == TICKS or not group or len(history) >= LIMIT:
            return 0, 0, set()
        branches = defaultdict(list)
        for tape, weight in group:
            branches[visible(mode, *tape.current(tick))].append((tape, weight))
        hits = count = 0
        actions = set()
        for cue, branch in branches.items():
            later, cost, skip = solve(tick + 1, branch, history)
            now = spent = 0
            take = {(tick, *cue, history)}
            failures = defaultdict(list)
            for tape, weight in branch:
                spent += weight
                amount = tape.totals[tick]
                if amount == HIT:
                    now += weight
                else:
                    failures[amount if feedback else 0].append((tape, weight))
            for amount, failed in failures.items():
                n, c, rest = solve(tick + 1, failed, history + ((tick, amount),))
                now += n
                spent += c
                take.update(rest)
            if (now, -spent) > (later, -cost):
                later, cost, skip = now, spent, take
            hits += later
            count += cost
            actions.update(skip)
        return hits, count, actions

    hits, checks, actions = solve(0, list(cases.items()), ())
    return Policy(mode, feedback, frozenset(actions), hits, checks)


@dataclass(frozen=True)
class Timetable:
    """Follow fixed times until the mail arrives, then use relative offsets."""

    fixed: tuple
    offsets: tuple
    use_hint: bool = True

    def slots(self, seen, review):
        if seen is None:
            return self.fixed
        # A future message cannot affect any earlier query.
        before = tuple(t for t in self.fixed if t < seen)
        anchor = max(seen, review) if self.use_hint and review is not None else seen
        after = sorted(
            {max(seen, anchor + d) for d in self.offsets if anchor + d < TICKS}
        )
        return (before + tuple(after))[:LIMIT]


def tune(cases):
    """Search 45 x 21 backup/offset pairs exactly on training tapes."""
    # Many watches have the same (seen, review) but different outcomes.
    # Precompute the score of each possible pair for each message history.
    grouped = defaultdict(list)
    for tape, weight in cases.items():
        grouped[tape.seen, tape.review].append((tape, weight))
    scores = {}

    def score(packet, slots):
        key = packet, slots
        if key not in scores:
            hits = checks = 0
            for tape, weight in grouped[packet]:
                for tick in slots:
                    checks += weight
                    if tape.totals[tick] == HIT:
                        hits += weight
                        break
            scores[key] = hits, checks
        return scores[key]

    def rank(rule):
        values = [score(k, rule.slots(*k)) for k in grouped]
        return sum(x for x, _ in values), -sum(y for _, y in values)

    candidates = (
        Timetable(t, d)
        for t, d in product(
            combinations(range(TICKS), 2), combinations(range(-3, 4), 2)
        )
    )
    return max(candidates, key=rank)


def fit(train):
    return {
        "fixed": (4, 6),
        "retry": Timetable((), (0, 2), False),
        "hint": Timetable((), (0,)),
        "blend": Timetable((4, 6), (0, 1)),
        "tuned": tune(train),
        "direct": learn("direct", cases=train),
        "mail": learn("mail", cases=train),
        "coarse": learn(feedback=False, cases=train),
        "adaptive": learn(cases=train),
    }


def run(tape, policy):
    """Replay one watch. Always apply withdrawal before querying."""
    checks = []
    if isinstance(policy, Policy):
        possible = range(len(tape.totals))
    else:
        possible = (
            policy.slots(tape.seen, tape.review)
            if isinstance(policy, Timetable)
            else policy
        )
    for tick in possible:
        if tick >= len(tape.totals) or len(checks) == LIMIT:
            break
        if isinstance(policy, Policy) and not policy.due(
            tick, *tape.current(tick), checks
        ):
            continue
        total = tape.totals[tick]
        checks.append((tick, total))
        if total == HIT:
            break
    return tuple(checks)


def score(data, policies):
    scores = {k: {"hits": 0, "checks": 0, "won": 0, "lost": 0} for k in policies}
    eligible = 0
    for case, weight in data.items():
        eligible += weight * (HIT in case.totals)
        trials = {k: run(case, policy) for k, policy in policies.items()}
        hits = {
            k: bool(checks and checks[-1][1] == HIT) for k, checks in trials.items()
        }
        for k, checks in trials.items():
            scores[k]["hits"] += hits[k] * weight
            scores[k]["checks"] += weight * len(checks)
            scores[k]["won"] += weight * (hits[k] and not hits["blend"])
            scores[k]["lost"] += weight * (not hits[k] and hits["blend"])
    return {"watches": sum(data.values()), "eligible": eligible, "scores": scores}


def draw(rng, table):
    pick = rng.randrange(100)
    for value, probability in table:
        pick -= probability
        if pick < 0:
            return value
    raise ValueError("Incomplete prior")


def stress(name):
    rng = random.Random(SEED + SCENARIOS.index(name))

    for _ in range(N):
        first = rng.randrange(4 if name == "backloaded" else 0, 6)
        hint = rng.randrange(1, 5)
        change = name if name in ("early", "late") else draw(rng, CHANGE)
        delay = draw(rng, DELAY)
        if name == "delayed":
            delay = 3 if rng.randrange(10) < 7 else None
        elif name == "lost":
            delay = None
        show = name != "no_hint" and rng.randrange(10) != 0
        width = rng.randrange(2, 4) if name == "longer" else 1
        yield watch(first, hint, change, delay, show, width)


def observed():
    from .surprise_evidence import study, verify

    for r in verify(json.loads(study.OUT.read_bytes())):
        # Independent carts at each of the five sale ticks. For the rest
        # assume the initial/restored amount, verified outside the run.
        totals = [r["initial"]["total"]] * TICKS
        first = r["case"][1]
        totals[first : first + 5] = [c["total"] for c in r["controls"]]
        if r["revoked"] is not None:
            totals = [v for t, v in enumerate(totals) if t * 1000 + 250 < r["revoked"]]
        msg = r["readings"]["text"]
        seen = None if msg["read"] is None else (msg["read"] + 749) // 1000
        hint = None if seen is None else msg["hint"] // 1000
        yield Watch(tuple(totals), seen, hint)


def freeze(policies):
    return {
        k: v.freeze()
        if isinstance(v, Policy)
        else vars(v)
        if isinstance(v, Timetable)
        else v
        for k, v in policies.items()
    }


def report():
    train = prior()
    policies = fit(train)
    frozen = freeze(policies)
    result = {
        "frozen": frozen,
        "train": score(train, policies),
        "seeds": {k: SEED + i for i, k in enumerate(SCENARIOS)},
        "stress": {k: score(Counter(stress(k)), policies) for k in SCENARIOS},
    }
    rows = list(observed())
    result["prior_grid"] = score(Counter(rows[:24]), policies)
    result["prior_exceptions"] = score(Counter(rows[24:]), policies)
    result["exception_queries"] = [
        {k: run(case, rule) for k, rule in policies.items()} for case in rows[24:]
    ]
    return result


def encode(data):
    return json.dumps(data, separators=(",", ":"), sort_keys=True) + "\n"


ARMS = ("blend", "tuned", "direct", "adaptive")


class Selector:
    """Uses only outcomes from earlier, completed watches of the chosen arm."""

    def __init__(self, window=None):
        self.window = window
        self.recent = deque()
        self.count = Counter()
        self.hits = Counter()

    def choose(self):
        for arm in ARMS:
            if not self.count[arm]:
                return arm
        c = 2 * log(sum(self.count.values()))
        return max(
            ARMS,
            key=lambda arm: (
                self.hits[arm] / self.count[arm] + sqrt(c / self.count[arm])
            ),
        )

    def update(self, arm, success):
        self.count[arm] += 1
        self.hits[arm] += success
        if self.window:
            self.recent.append((arm, success))
            if len(self.recent) > self.window:
                old, hit = self.recent.popleft()
                self.count[old] -= 1
                self.hits[old] -= hit


def series(seed, block):
    rng = random.Random(seed)
    for i in range(4096):
        regime = (i // block) % 4 if block < 4096 else None
        first = rng.randrange(4 if regime == 3 else 0, 6)
        hint = rng.randrange(1, 5)
        if regime in (0, 1):
            shift = 1 if rng.randrange(10) < 8 else 2
            change = max(1, min(4, hint + (shift if regime else -shift)))
            delay = 1 if rng.randrange(10) < 9 else 2
        else:
            change = draw(rng, CHANGE)
            delay = draw(rng, DELAY)
            if regime == 2:
                delay = 3 if rng.randrange(20) == 0 else None
        yield watch(first, hint, change, delay, rng.randrange(10) != 0)


def compare_stream(tapes, frozen, block):
    learners = {"all": Selector(), "recent": Selector(window=512)}
    picks = {k: Counter() for k in learners}
    hits, checks, per_block = Counter(), Counter(), Counter()
    hindsight = eligible = n = 0
    for n, case in enumerate(tapes, 1):
        selected = {k: learner.choose() for k, learner in learners.items()}
        # The unused outcomes below are for evaluation only.
        observations = {k: run(case, frozen[k]) for k in ARMS}
        eligible += HIT in case.totals
        for k, queries in observations.items():
            success = bool(queries and queries[-1][1] == HIT)
            hits[k] += success
            per_block[k] += success
            checks[k] += len(queries)
            for name, arm in selected.items():
                if k == arm:
                    learners[name].update(arm, success)
                    hits[name] += success
                    checks[name] += len(queries)
                    picks[name][arm] += 1
        if n % block == 0:
            hindsight += max(per_block.values())
            per_block.clear()
    hindsight += max(per_block.values(), default=0)
    return {
        "watches": n,
        "eligible": eligible,
        "hits": hits,
        "checks": checks,
        "picks": picks,
        "best_fixed_after": max(hits[k] for k in ARMS),
        "best_blocks_after": hindsight,
    }


def drift_report():
    policies = fit(prior())
    return {
        str(block): {
            str(seed): compare_stream(series(seed, block), policies, block)
            for seed in range(start, start + 8)
        }
        for block, start in ((4096, 36100), (512, 36200), (32, 36300))
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group()
    opts.add_argument("--fit", action="store_true", help="train without test data")
    opts.add_argument("--write", action="store_true", help="create a new result file")
    parser.add_argument("--drift", action="store_true", help="sequential follow-up")
    flags = parser.parse_args()
    if flags.fit:
        print(encode(freeze(fit(prior()))), end="")
        return
    data = drift_report() if flags.drift else report()
    path = DRIFT if flags.drift else OUT
    if flags.write:
        with path.open("x", encoding="utf-8") as f:
            f.write(encode(data))
    elif encode(data) != path.read_text(encoding="utf-8"):
        raise SystemExit("Stored simulation differs")
    if flags.drift:
        for block, runs in data.items():
            print(block)
            for key in (
                "eligible",
                "hits",
                "checks",
                "best_fixed_after",
                "best_blocks_after",
            ):
                values = [r[key] for r in runs.values()]
                if isinstance(values[0], dict):
                    print(key, dict(sum(values, Counter())))
                else:
                    print(key, sum(values))
        return
    for name in ("train", *SCENARIOS, "prior_grid", "prior_exceptions"):
        row = data["stress"][name] if name in SCENARIOS else data[name]
        print(
            name,
            row["eligible"],
            {k: tuple(s.values()) for k, s in row["scores"].items()},
        )


if __name__ == "__main__":
    main()
