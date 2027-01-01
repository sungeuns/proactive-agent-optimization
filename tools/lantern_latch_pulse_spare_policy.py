"""Offline evaluation of access to a second, separately permitted display path.

The schedule runs forward using only arrivals. No blocked slots are revealed
before an attempt. Afterward, score live opportunities against all observations.
This is not a sender or a permission check.
"""

from . import lantern_latch_pulse_spare as policy

ARMS = ("primary", "spread", "fixed", "bell", "first", "learned", "retry")
TICKS = tuple(range(6, 26))
METRICS = ("found", "missed", "early", "delay_sum", "attempts", "failures")


def spread(budget):
    return tuple(
        policy.OPTIONAL[(2 * i + 1) * 15 // (2 * budget)] for i in range(budget)
    )


class Catalog:
    """Prepare independent truth and causal fall signals for this one replay."""

    def __init__(self, rows, caps):
        policy._need(type(rows) in (tuple, list) and len(rows) == 25)
        for row in rows:
            policy._vector(row)
        policy._vector(caps)
        self.rows, self.caps = tuple(map(tuple, rows)), tuple(caps)
        self.hits = {}
        self.bells = set()
        self.ends = {}
        self.active = {}
        for t in TICKS:
            prev, now = self.rows[t - 2 : t]
            if any(v < prev[i] for i, v in enumerate(now)):
                self.bells.add(t)
            self.hits[t] = tuple(i for i, c in enumerate(caps) if now[i] <= c < prev[i])
            for i in self.hits[t]:
                self.ends[i, t] = next(
                    (u for u in range(t + 1, 26) if self.rows[u - 1][i] > caps[i]), 26
                )
        for t in TICKS:
            self.active[t] = frozenset(
                k for k, end in self.ends.items() if k[1] <= t < end
            )
        self.base = set().union(*(self.active[t] for t in policy.PRIMARY))
        self.vanished = tuple(
            (k[1], end) for k, end in self.ends.items() if k not in self.base
        )

    def trace(self, arm, model, budget, blocked):
        """Yield only optional attempts. Primary visits succeed unconditionally."""
        if arm == "primary":
            return ()
        if arm == "spread":
            return spread(budget)
        if arm == "fixed":
            return policy.fixed(model, budget)
        policy._need(arm in ARMS)
        attempts = []
        again = False
        for t in TICKS:
            if len(attempts) == budget:
                break
            if t in policy.PRIMARY:
                again = False
                continue
            hits = self.hits[t]
            if arm == "learned":
                take = bool(hits) and policy.choose(
                    model, t, budget - len(attempts), self.rows[t - 1], self.caps, hits
                )
            elif arm == "bell":
                take = t in self.bells
            else:
                take = bool(hits) or (arm == "retry" and again)
            if take:
                attempts.append(t)
                again = bool(hits) and t in blocked
        return tuple(attempts)

    def score(self, attempts, blocked):
        found = set()
        early = delay = failures = 0
        for t in sorted((*policy.PRIMARY, *attempts)):
            if t in blocked:
                failures += 1
                continue
            for key in self.active[t]:
                if key not in found:
                    found.add(key)
                    early += key[1] == t
                    delay += t - key[1]
        return {
            "found": len(found),
            "missed": len(self.ends) - len(found),
            "early": early,
            "delay_sum": delay,
            "attempts": len(attempts),
            "failures": failures,
        }

    def upper(self, budget, blocked):
        return len(self.base) + policy.oracle(
            self.vanished, (t for t in policy.OPTIONAL if t not in blocked), budget
        )


def compare(rows, caps, model, budget, blocked=()):
    policy._need(type(budget) is int and 0 <= budget <= 15)
    policy._need(type(blocked) in (tuple, list, set, frozenset))
    policy._need(
        all(type(t) is int and t in policy.OPTIONAL for t in blocked)
        and len(set(blocked)) == len(blocked)
    )
    catalog = Catalog(rows, caps)
    arms = {}
    upper = catalog.upper(budget, blocked)
    for arm in ARMS:
        trials = catalog.trace(arm, model, budget, blocked)
        result = catalog.score(trials, blocked)
        policy._need(len(catalog.base) <= result["found"] <= upper)
        arms[arm] = result | {"trials": list(trials)}
    return {
        "episodes": len(catalog.ends),
        "primary_found": len(catalog.base),
        "oracle_found": upper,
        "arms": arms,
    }
