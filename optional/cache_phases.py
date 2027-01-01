"""Count synthetic sale opportunities between successful polling and refresh ticks."""

import argparse
import json
from bisect import bisect_right
from dataclasses import asdict, dataclass
from math import lcm
from pathlib import Path

from optional import station_history as history

RESULTS = Path(__file__).resolve().parents[1] / "results"
REPORT = RESULTS / "cache-phases.json"
TTLS = (0, 60, 600, 900)
POLLS = (30, 60, 300)
DURATIONS = (30, 60, 120, 300, 900, 3600)
DELAYS = (2, 15)
SECONDS = 3600
BODY = '{"sku":"Q","total":700000,"currency":"KRW","stock":true}'


def following(time, period, offset=0):
    """First tick on or after time. Equality observes the new state."""
    return time + (offset - time) % period


@dataclass(frozen=True)
class Clocks:
    poll: int
    agent_ttl: int
    seller_ttl: int
    mode: str = "demand"

    def __post_init__(self):
        if self.poll <= 0 or min(self.agent_ttl, self.seller_ttl) < 0:
            raise ValueError("Invalid period")
        if self.mode not in ("demand", "aligned", "after") or (
            self.mode != "demand" and self.seller_ttl <= 1
        ):
            raise ValueError("Unknown or inapplicable refresh policy")

    @property
    def http(self):
        return following(max(1, self.agent_ttl), self.poll)

    @property
    def origin(self):
        if self.mode == "demand":
            return following(max(1, self.seller_ttl), self.http)
        return self.seller_ttl

    @property
    def offset(self):
        return int(self.mode == "after")

    def sampled_at(self, poll):
        """Timestamp represented by a successful poll in steady state."""
        fetched = poll - poll % self.http
        return fetched - (fetched - self.offset) % self.origin

    def detection(self, start):
        """Scorer only. Find the first poll whose sampled state is at least start."""
        refresh = following(start, self.origin, self.offset)
        observed = following(refresh, self.http)
        return observed - start, self.sampled_at(observed) - start


def policies():
    for p in POLLS:
        for a in TTLS:
            for s in TTLS:
                yield Clocks(p, a, s)
                if s:
                    for mode in ("aligned", "after"):
                        yield Clocks(p, a, s, mode)


def summarize(config):
    http, origin = config.http, config.origin
    period = lcm(http, origin)
    if SECONDS % period:
        raise ValueError("Hour must contain whole joint cycles")
    copies = SECONDS // period
    pairs = [config.detection(t) for t in range(period)]
    latency = sorted(lag for lag, _ in pairs)
    # An independent, already warm monitor sees a withdrawal. A new watch
    # becomes active then and its first poll may reuse the prior quote.
    old = (
        sum(config.sampled_at(following(t, config.poll)) < t for t in range(period))
        * copies
    )
    outcomes = {}
    for length in DURATIONS:
        observed = sum(source < length for _, source in pairs) * copies
        fresh = sum(lag < length for lag in latency) * copies
        hits = {
            str(delay): sum(lag + delay < length for lag in latency) * copies
            for delay in DELAYS
        }
        outcomes[str(length)] = {
            "confirmations": observed,
            "already_withdrawn": observed - fresh,
            "expired_in_transit": {delay: fresh - n for delay, n in hits.items()},
            "timely": hits,
        }
    return {
        **asdict(config),
        "http_period": http,
        "origin_period": origin,
        "monitor_per_hour": {
            "polls": SECONDS // config.poll,
            "http_gets": SECONDS // http,
            "origin_reads": SECONDS // origin,
            "http_body_bytes": SECONDS // http * len(BODY),
            "origin_body_bytes": SECONDS // origin * len(BODY),
        },
        "change_lag_s": {
            "p50": latency[(period - 1) // 2],
            "p95": latency[(95 * period - 1) // 100],
            "max": latency[-1],
        },
        "withdrawal_first_poll_stale": old,
        "sales": outcomes,
    }


def validators(poll):
    """Consecutive entity comparisons on a periodic catalog, independent of TTLs."""
    ticks = range(0, SECONDS, poll)
    changed = 0
    seen = 0
    for start in range(SECONDS):
        # Last tick of the previous hour warms the validator.
        sale = [((t - start) % SECONDS) < 120 for t in ticks]
        changed += sum(current != sale[i - 1] for i, current in enumerate(sale))
        seen += int(any(sale))
    calls = SECONDS * len(ticks)
    return {
        "poll": poll,
        "phases_with_sale_sampled": seen,
        "http_gets_both": calls,
        "conditional_304": calls - changed,
        "full_body_bytes": calls * len(BODY),
        "conditional_body_bytes": changed * len(BODY),
    }


def synthetic():
    return {
        "scope": "modeled continuous monitoring with a single interval per trial",
        "seconds_and_start_phases": SECONDS,
        "json_body": BODY,
        "conditional_120s_repeating_sale_all_phases": [validators(p) for p in POLLS],
        "rows": [summarize(c) for c in policies()],
    }


def transfer(archive=history.ARCHIVE):
    # Only first unchanged price intervals, not the entire sequence of opportunities.
    _, (_, *holdouts) = history.load(archive)
    policies_60 = [c for c in policies() if c.poll == 60]
    hits = [0] * len(policies_60)
    fast = [0] * len(policies_60)
    counts = {"watches": 0, "eligible": 0, "truncated": 0, "under_hour": 0}
    for group in holdouts:
        for week in group:
            counts["watches"] += 1
            start = week.first
            if start is None:
                continue
            counts["eligible"] += 1
            index = bisect_right(week.times, start)
            if index == len(week.times):
                counts["truncated"] += 1
                end = history.WEEK
            else:
                end = week.times[index]
            counts["under_hour"] += int(end - start < 3600)
            for i, config in enumerate(policies_60):
                lag, _ = config.detection(start)
                if start + lag + 15 < end:
                    hits[i] += 1
                    fast[i] += int(lag + 15 < 900)
    return {
        "archive_sha256": history.DIGEST,
        "scope": "reconstructed diesel updates, first unchanged quote only, 15 s delay",
        **counts,
        "rows": [
            {**asdict(c), "same_quote": hits[i], "within_900s": fast[i]}
            for i, c in enumerate(policies_60)
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true")
    action.add_argument("--archive", action="store_true")
    action.add_argument("--save", action="store_true")
    args = parser.parse_args()
    study = synthetic()
    if args.archive or args.save:
        study["transfer"] = transfer()
    if args.save:
        REPORT.write_text(json.dumps(study, indent=2) + "\n", encoding="utf8")
    elif args.archive or args.check:
        prior = json.loads(REPORT.read_bytes())
        if args.check:
            prior.pop("transfer")
        if prior != study:
            raise SystemExit("Results differ")
    else:
        print(json.dumps(study, indent=2))


if __name__ == "__main__":
    main()
