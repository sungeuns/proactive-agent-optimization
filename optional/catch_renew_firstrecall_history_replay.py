"""Replay a previously shown Q-ceiling message from condition bits, not future prices."""

from collections import Counter
from functools import lru_cache

from . import catch_renew_firstrecall_history_source as src

need, N = src.need, src.FOLLOW
FIELDS = (
    "checks",
    "wrong",
    "unverified",
    "lost",
    "changes",
    "wrongTail",
    "unverifiedTail",
    "lostTail",
)
MODES = (
    "keep",
    "hide",
    "poll2",
    "poll3",
    "every",
    "edge",
    "resume",
    "sender",
    "lag",
    "lostEdge",
    "lostFrame",
    "lostPause",
    "lostProbe",
)
RANGES = {
    "valid": "V",
    "stillInBudget": "S",
    "overBudget": "B",
    "off": "O",
    "unknown": "U",
}


def policy(name, bits, gap=(3, 4)):
    """A check observes the current synthetic basket only on request.

    bits holds the seller's Q-ceiling status in edition order. Lagged activation
    requests still need to pass a current cart check. A lostProbe requests one
    fresh status on reconnect, then receives ordinary condition changes again.
    """
    need(name in MODES)
    visible = True
    sender = True
    online = True
    checks = 0
    changes = 0
    trace = []
    for t, bit in enumerate(bits, 1):
        prev = visible
        pulse = sender != bit
        available = t not in gap
        inspect = False
        received = None
        if name == "hide":
            visible = False
        elif name in ("poll2", "poll3"):
            inspect = t % int(name[-1]) == 0
        elif name == "every":
            inspect = True
        elif name == "edge":
            inspect = pulse
        elif name == "sender":
            visible = bit
        elif name == "resume":
            if pulse:
                received = bit
        elif name == "lag":
            received = sender
        elif name == "lostEdge":
            if available and pulse:
                received = bit
        elif name == "lostProbe":
            if available and (pulse or not online):
                received = bit
        elif name in ("lostFrame", "lostPause"):
            if available:
                received = bit
            elif name == "lostPause":
                visible = False
        else:
            need(name == "keep")
        if received is False:
            visible = False
        if received is True and not visible:
            inspect = True
        if inspect:
            checks += 1
            visible = bit
        changes += visible != prev
        trace.append(visible)
        sender, online = bit, available
    return tuple(trace), checks, changes


@lru_cache(maxsize=128)
def actions(bits):
    return {mode: policy(mode, bits) for mode in MODES}


@lru_cache(maxsize=5**N)
def evaluate(path):
    bits = tuple(ch == "V" for ch in path)
    invalid = sum(1 << i for i, c in enumerate(path) if c in "SBO")
    unsure = sum(1 << i for i, c in enumerate(path) if c == "U")
    valid = sum(1 << i for i, c in enumerate(path) if c == "V")
    need(valid | invalid | unsure == (1 << N) - 1)
    tail = ((1 << N) - 1) ^ ((1 << 4) - 1)
    out = {}
    for name, (seq, checks, changes) in actions(bits).items():
        visible = sum(v << i for i, v in enumerate(seq))
        wrong, unknown, lost = visible & invalid, visible & unsure, valid & ~visible
        out[name] = (
            checks,
            wrong.bit_count(),
            unknown.bit_count(),
            lost.bit_count(),
            changes,
            (wrong & tail).bit_count(),
            (unknown & tail).bit_count(),
            (lost & tail).bit_count(),
        )
    return out


class Sample:
    """Collect weighted counts of anonymised paths and trigger counts."""

    def __init__(self):
        self.paths = Counter()
        self.signals = Counter()
        self.day_weights = Counter()
        self.day_signals = Counter()

    def append(self, row, length):
        need(len(row["signals"]) == N)
        self.paths.update(row["patterns"])
        self.day_weights.update(
            {path: n * length for path, n in row["patterns"].items()}
        )
        for step in row["signals"]:
            counts = dict(
                zip(
                    ("items", "anyItem", "total", "edge", "cheaperOver"),
                    step,
                    strict=True,
                )
            )
            self.signals.update(counts)
            self.day_signals.update({name: n * length for name, n in counts.items()})

    def results(self, days=False):
        paths = self.day_weights if days else self.paths
        signals = self.day_signals if days else self.signals
        by_time = {k: [0] * N for k in src.STATES}
        first = {k: [0] * N for k in src.STATES if k != "V"}
        first_bad = [0] * N
        output = {name: [0] * len(FIELDS) for name in MODES}
        active = 0
        recoveries = 0
        for path, n in paths.items():
            for i, k in enumerate(path):
                by_time[k][i] += n
            if path != "V" * N:
                t = len(path) - len(path.lstrip("V"))
                first[path[t]][t] += n
                active += n * int("V" in path[t:])
                recoveries += n * sum(path.count(k + "V") for k in "SBOU")
            j = next((i for i, k in enumerate(path) if k in "SBO"), None)
            if j is not None:
                first_bad[j] += n
            for name, vals in evaluate(path).items():
                row = output[name]
                for i, v in enumerate(vals):
                    row[i] += n * v
        totals = {k: dict(zip(FIELDS, v, strict=True)) for k, v in output.items()}
        for name in ("anyItem", "total"):
            # Any transition between valid and paused also changes the delivered
            # amount or availability, and at least one product code.
            totals[name] = totals["every"] | {"checks": signals[name]}
        sample = sum(paths.values())
        outcome = {label: sum(by_time[status]) for label, status in RANGES.items()}
        need(sum(outcome.values()) == sample * N)
        need(signals["edge"] == totals["edge"]["checks"] == totals["every"]["changes"])
        need(totals["every"]["checks"] == sample * N)
        need(
            totals["keep"]["wrong"]
            == sum(outcome[k] for k in ("stillInBudget", "overBudget", "off"))
        )
        need(totals["keep"]["unverified"] == outcome["unknown"])
        need(totals["hide"]["lost"] == outcome["valid"])
        need(recoveries == totals["resume"]["checks"])
        for k in ("resume", "edge", "sender", "every", "total", "anyItem"):
            v = totals[k]
            need(not (v["wrong"] or v["unverified"] or v["lost"]))
        a, b = totals["lostFrame"], totals["lostProbe"]
        need(a == b and a["wrongTail"] + a["unverifiedTail"] + a["lostTail"] == 0)
        need(totals["lostPause"]["wrong"] == totals["lostPause"]["unverified"] == 0)
        return {
            "alerts": sample,
            "states": outcome,
            "byTime": by_time,
            "firstPause": first,
            "firstDefinite": first_bad,
            "recoveredAtLeastOnce": active,
            "remainedValid": paths["V" * N],
            "signals": dict(signals),
            "policies": totals,
        }

    def days(self):
        s = self.results(True)
        # The other endpoint approximation starts with one always-valid
        # observation and drops each last post-display observation.
        earlier = {}
        for name in MODES + ("anyItem", "total"):
            earlier[name] = {k: 0 for k in ("wrong", "unverified", "lost")}
        for path, n in self.day_weights.items():
            earlier_bits = tuple(c == "V" for c in path)
            for name, (trace, _, _) in actions(earlier_bits).items():
                for i, state in enumerate(path[:-1]):
                    if trace[i] and state != "V":
                        earlier[name]["unverified" if state == "U" else "wrong"] += n
                    elif not trace[i] and state == "V":
                        earlier[name]["lost"] += n
        return {
            "days": sum(s["states"].values()),
            "prior": earlier,
            "current": {
                name: {k: r[k] for k in earlier[name]}
                for name, r in s["policies"].items()
            },
        }
