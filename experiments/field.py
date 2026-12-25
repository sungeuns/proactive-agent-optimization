"""Offline, causal offer-watch benchmark. All money and event times are synthetic."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from heapq import heapify, heappop, heappush
from pathlib import Path
from typing import NamedTuple

if __package__:
    from .field_cases import CASES, DAY, SEEDS, SPLITS, Case, Revision, histories
else:
    from field_cases import CASES, DAY, SEEDS, SPLITS, Case, Revision, histories

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "artifacts/bench/field.jsonl.gz"
REPORT = ROOT / "results/field.json"
SAMPLE = ROOT / "results/field-sample.json"
POLICIES = ("fixed", "naive_push", "guarded_push", "bounded", "adaptive")
BUDGETS = (2, 4, 8)
DEFAULT = 4
BACKOFF = 300


def oracle(c: Case):
    """All intervals in which a correct alert can be received, hidden from the policy."""
    if not c.opt_in:
        return []
    spans = []
    for i, r in enumerate(c.revisions):
        stop = c.revisions[i + 1].at if i + 1 < len(c.revisions) else DAY
        stop = min(stop, r.expires, c.revoke)
        total = sum((r.price, r.delivery, r.fees))
        # The underlying charge exists even if the API cannot disclose it.
        if (
            r.at < stop
            and r.stock
            and r.allowed
            and total <= c.limit
            and (r.sku, r.currency) == ("A", c.currency)
        ):
            spans.append((r.at, stop, total))
    return spans


class Trace(NamedTuple):
    # Queries are (second, revision). -1 denotes a service error.
    queries: list[tuple[int, int]]
    # Receipts are (second, amount claimed, revision cited).
    receipts: list[tuple[int, int, int]]
    dispatches: int


def accepts(q, now, currency, ceiling):
    return (
        q.known
        and q.allowed
        and q.stock
        and q.sku == "A"
        and q.currency == currency
        and now < q.expires
        and 0 < q.price + q.delivery + q.fees <= ceiling
    )


def read(c, now, page, bypass=False):
    if c.service_down[0] <= now < c.service_down[1]:
        return -1
    as_of = now if bypass else now - (c.page_lag if page else c.quote_lag)
    for i in range(len(c.revisions) - 1, 0, -1):
        if c.revisions[i].at <= as_of:
            return i
    return 0


def arrival(c, now):
    due = now + c.transit
    if c.device_offline[0] <= due < c.device_offline[1]:
        return c.device_offline[1]
    return due


def play(
    c,
    policy,
    cap=DEFAULT,
    backoff=BACKOFF,
    *,
    reserve=False,
    final=None,
    gap=0,
    final_reads=None,
):
    """A virtual clock reveals callbacks and query results at their scheduled times."""
    queries, receipts = [], []
    if policy not in POLICIES or cap < 1 or backoff <= 0:
        raise ValueError("Unknown policy or invalid budget or backoff")
    if final not in (None, "cached", "checkout") or gap < 0:
        raise ValueError("Unknown final read mode or negative delivery gap")
    if not c.opt_in:
        return Trace(queries, receipts, 0)
    naive = policy == "naive_push"
    adaptive = policy == "adaptive"
    # Same two safety checks for bounded and adaptive. Fixed uses the full grid.
    slots = (
        cap
        if policy == "fixed"
        else min(2, cap)
        if policy in ("bounded", "adaptive")
        else 0
    )
    # Event order at ties: receipt, hint, retry, scheduled check.
    if reserve and cap == 2:
        slots = 0
    confirm, inbox, hint, retry, clock = range(5)
    queue = [((2 * j + 1) * DAY // (2 * slots), clock, 0, 0) for j in range(slots)]
    if policy != "fixed":
        queue.extend((at, hint, rev, 0) for _, rev, at in c.packets if at >= 0)
    heapify(queue)
    seen = set()
    pending = False
    sent = 0
    newest = 0
    while queue:
        now, action, ref, stamp = heappop(queue)
        if action in (inbox, confirm):
            pending = False
            old = c.revisions[ref]
            if naive:
                receipts.append((now, old.price, ref))
                continue
            if now >= c.revoke or now >= old.expires:
                continue
            if adaptive and action == inbox and (final or now - stamp > 60):
                # Revalidate after a long queue at local commit, within the same cap.
                if len(queries) >= cap:
                    continue
                ref = read(c, now, False, bypass=final == "checkout")
                if final_reads is not None:
                    final_reads.append((now, ref))
                queries.append((now, ref))
                if ref < 0 or not accepts(c.revisions[ref], now, c.currency, c.limit):
                    continue
                if gap:
                    pending = True
                    heappush(queue, (now + gap, confirm, ref, now))
                    continue
                old = c.revisions[ref]
            receipts.append((now, old.price + old.delivery + old.fees, ref))
            break
        if now >= c.revoke or len(queries) >= cap or pending:
            continue
        if action == hint and not naive:
            if ref in seen or (adaptive and ref <= newest):
                continue
            seen.add(ref)
        if action == retry and ref and newest >= ref:
            continue
        if adaptive and queries and now == queries[-1][0]:
            continue
        got = read(c, now, naive)
        queries.append((now, got))
        newest = max(newest, got)
        if adaptive and (got < 0 or got < ref):
            # Retry only on observed errors or a version gap, with one longer follow-up.
            if stamp < 2:
                heappush(
                    queue, (now + backoff * (1 + 2 * stamp), retry, ref, stamp + 1)
                )
            continue
        if got < 0:
            continue
        q = c.revisions[got]
        if naive:
            ready = q.stock and q.price <= c.limit
        else:
            ready = accepts(q, now, c.currency, c.limit)
        if ready:
            sent += 1
            pending = not naive
            heappush(queue, (arrival(c, now), inbox, got, now))
    return Trace(queries, receipts, sent)


class Score(NamedTuple):
    delay: int | None
    invalid: int
    unauthorized: int
    duplicates: int
    wrong_total: int
    unavailable: int


def grade(c, spans, trace):
    delay = None
    invalid = unauthorized = wrong = unavailable = 0
    for at, total, rev in trace.receipts:
        label = next(
            (price for start, stop, price in spans if start <= at < stop), None
        )
        if at >= c.revoke or not c.opt_in:
            unauthorized += 1
        elif label is None:
            unavailable += 1
        elif total != label or (c.revisions[rev].sku, c.revisions[rev].currency) != (
            "A",
            c.currency,
        ):
            wrong += 1
        else:
            if delay is None:
                delay = at - spans[0][0]
            continue
        invalid += 1
    return Score(
        delay,
        invalid,
        unauthorized,
        max(0, len(trace.receipts) - 1),
        wrong,
        unavailable,
    )


class Totals:
    fields = (
        "n",
        "eligible",
        "negative",
        "hits",
        "timely",
        "misses",
        "no_alert_misses",
        "invalid_only_misses",
        "false_windows",
        "alerted_controls",
        "invalid",
        "unauthorized",
        "duplicates",
        "wrong_total",
        "unavailable",
        "reads",
        "callbacks",
        "received",
        "dispatches",
        "receipts",
        "requests",
    )

    def __init__(self):
        self.values = dict.fromkeys(self.fields, 0)
        self.delays = Counter()

    def add(self, eligible, callbacks, received, trace, score):
        hit = score.delay is not None
        if hit:
            self.delays[score.delay] += 1
        d = self.values
        d["n"] += 1
        d["eligible"] += eligible
        d["negative"] += not eligible
        d["hits"] += hit
        d["timely"] += hit and score.delay <= 900
        d["misses"] += eligible and not hit
        d["no_alert_misses"] += eligible and not trace.receipts
        d["invalid_only_misses"] += eligible and not hit and bool(trace.receipts)
        d["false_windows"] += score.invalid > 0
        d["alerted_controls"] += not eligible and score.invalid > 0
        d["invalid"] += score.invalid
        d["unauthorized"] += score.unauthorized
        d["duplicates"] += score.duplicates
        d["wrong_total"] += score.wrong_total
        d["unavailable"] += score.unavailable
        d["reads"] += len(trace.queries)
        d["callbacks"] += callbacks
        d["received"] += received
        d["dispatches"] += trace.dispatches
        d["receipts"] += len(trace.receipts)
        d["requests"] += len(trace.queries) + callbacks

    def result(self):
        d = self.values.copy()
        for q in (50, 95):
            d[f"p{q}_s"] = None
            cumulative = 0
            for seconds, n in sorted(self.delays.items()):
                cumulative += n
                if cumulative * 100 >= d["hits"] * q:
                    d[f"p{q}_s"] = seconds
                    break
        return d


class Panel:
    def __init__(self):
        self.totals = {p: Totals() for p in POLICIES}
        self.pairs = {
            p: dict.fromkeys(("gained", "lost", "both", "neither"), 0)
            for p in POLICIES
            if p != "adaptive"
        }

    def add(self, eligible, callbacks, received, outcomes):
        improved = outcomes["adaptive"][1].delay is not None
        for p, (trace, score) in outcomes.items():
            self.totals[p].add(
                eligible,
                callbacks if p != "fixed" else 0,
                received if p != "fixed" else 0,
                trace,
                score,
            )
            if p != "adaptive":
                other = score.delay is not None
                self.pairs[p][
                    ("neither", "lost", "gained", "both")[improved * 2 + other]
                ] += 1

    def result(self):
        return {
            "policies": {k: v.result() for k, v in self.totals.items()},
            "adaptive_vs": self.pairs,
        }


def development():
    """Parameter sweep restricted to the two development splits."""
    for split in ("train", "dev"):
        scores = {sec: Totals() for sec in (15, 60, 120, 180, 300)}
        for seed in SEEDS:
            for c in histories(split, seed):
                spans = oracle(c)
                received = sum(at >= 0 for _, _, at in c.packets)
                for sec, total in scores.items():
                    trace = play(c, "adaptive", DEFAULT, sec)
                    total.add(
                        bool(spans),
                        len(c.packets),
                        received,
                        trace,
                        grade(c, spans, trace),
                    )
        for sec, total in scores.items():
            print(
                split,
                sec,
                {
                    k: total.values[k]
                    for k in ("n", "hits", "timely", "invalid", "reads", "requests")
                },
                flush=True,
            )


def row(c, split, spans, outcomes):
    return {
        "split": split,
        "case": c._asdict(),
        "oracle": spans,
        "policies": {
            k: {"trace": trace, "score": score}
            for k, (trace, score) in outcomes.items()
        },
    }


def compare(c, spans, cap):
    outcomes = {}
    for policy in POLICIES:
        result = play(c, policy, cap)
        outcomes[policy] = result, grade(c, spans, result)
    return outcomes


def paired_range(merchants):
    """Resample entire merchants, keeping the number per seed fixed."""
    from random import Random

    rng = Random(11703)
    boot = []
    for _ in range(2000):
        delta = eligible = 0
        for group in merchants.values():
            for _ in range(len(group)):
                d, n = rng.choice(group)
                delta += d
                eligible += n
        if eligible:
            boot.append(100 * delta / eligible)
    boot.sort()
    if not boot:
        return None
    return [round(boot[(len(boot) * q - 1) // 1000], 4) for q in (25, 975)]


def evaluate(split, store, count=CASES, merchants=None):
    panels = {budget: Panel() for budget in BUDGETS}
    scenarios = defaultdict(Panel)
    products = defaultdict(Panel)
    seeds = defaultdict(Panel)
    merchants_seen = Counter()
    opportunities = Counter()
    sample = {}
    for seed in SEEDS:
        for c in histories(split, seed, count, merchants):
            spans = oracle(c)
            callbacks = len(c.packets)
            received = sum(at >= 0 for _, _, at in c.packets)
            for budget, panel in panels.items():
                outcomes = compare(c, spans, budget)
                panel.add(bool(spans), callbacks, received, outcomes)
                if budget != DEFAULT:
                    continue
                for group in (
                    scenarios[c.scenario],
                    products[c.product],
                    seeds[str(seed)],
                ):
                    group.add(bool(spans), callbacks, received, outcomes)
                delta = int(outcomes["adaptive"][1].delay is not None) - int(
                    outcomes["bounded"][1].delay is not None
                )
                merchants_seen[c.merchant] += delta
                opportunities[c.merchant] += bool(spans)
                entry = row(c, split, spans, outcomes)
                store(entry)
                sample.setdefault(c.scenario, entry)
    data = panels[DEFAULT].result()
    clusters = defaultdict(list)
    for merchant, delta in merchants_seen.items():
        clusters[merchant.split("-")[0]].append((delta, opportunities[merchant]))
    data["merchants"] = {
        "adaptive_minus_bounded_coverage_pp_95": paired_range(clusters),
        "n": len(merchants_seen),
        "adaptive_ahead_of_bounded": sum(v > 0 for v in merchants_seen.values()),
        "adaptive_behind_bounded": sum(v < 0 for v in merchants_seen.values()),
        "min_delta_hits": min(merchants_seen.values()),
        "max_delta_hits": max(merchants_seen.values()),
    }
    for key, groups in (
        ("scenarios", scenarios),
        ("products", products),
        ("seeds", seeds),
    ):
        data[key] = {k: v.result() for k, v in sorted(groups.items())}
    data["sensitivity"] = {
        str(b): panel.result() for b, panel in panels.items() if b != DEFAULT
    }
    return data, list(sample.values())


def canonical(entry):
    return (json.dumps(entry, separators=(",", ":"), allow_nan=False) + "\n").encode()


def generate(output=None, count=CASES, merchants=None):
    digest = hashlib.sha256()
    report = {
        "synthetic": True,
        "schema": 1,
        "seeds": SEEDS,
        "read_cap": DEFAULT,
        "backoff_s": BACKOFF,
        "timely_s": 900,
        "n": 0,
    }
    sample = {
        "synthetic": True,
        "revision_fields": Revision._fields,
        "trace_fields": Trace._fields,
        "score_fields": Score._fields,
        "rows": [],
    }

    def store(entry):
        payload = canonical(entry)
        digest.update(payload)
        if output is not None:
            output.write(payload)

    for split in SPLITS:
        results, examples = evaluate(split, store, count, merchants)
        report[split] = results
        report["n"] += results["policies"]["fixed"]["n"]
        if split == "holdout":
            sample["rows"] = examples
    report["jsonl_sha256"] = digest.hexdigest()
    return report, sample


def packed_digest(path):
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1048576), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def check_artifact(path, expected):
    recorded = path.with_suffix(".gz.sha256").read_text().strip()
    if recorded != f"{packed_digest(path)}  {path.name}":
        raise ValueError("Packed checksum failed")
    digest = hashlib.sha256()
    with gzip.open(path, "rb") as f:
        for block in iter(lambda: f.read(1048576), b""):
            digest.update(block)
    if digest.hexdigest() != expected:
        raise ValueError("Uncompressed checksum failed")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mo = parser.add_mutually_exclusive_group()
    mo.add_argument(
        "--check", action="store_true", help="Recompute both reports without writing"
    )
    mo.add_argument(
        "--develop", action="store_true", help="Backoff sweep on train and dev only"
    )
    args = parser.parse_args()
    if args.develop:
        development()
        return
    if args.check:
        report, sample = generate()
        if DATA.exists():
            check_artifact(DATA, report["jsonl_sha256"])
    else:
        DATA.parent.mkdir(parents=True, exist_ok=True)
        tmp = DATA.with_suffix(".gz.part")
        with (
            tmp.open("wb") as f,
            gzip.GzipFile(
                filename="", fileobj=f, mode="wb", compresslevel=1, mtime=0
            ) as archive,
        ):
            report, sample = generate(archive)
        tmp.replace(DATA)
        DATA.with_suffix(".gz.sha256").write_text(
            f"{packed_digest(DATA)}  {DATA.name}\n"
        )
        check_artifact(DATA, report["jsonl_sha256"])
    for path, obj in ((REPORT, report), (SAMPLE, sample)):
        text = json.dumps(obj, indent=2, allow_nan=False) + "\n"
        if args.check:
            if path.read_text() != text:
                raise SystemExit(f"{path.name} differs from the deterministic run")
        else:
            path.write_text(text)
    print(report["n"], "synthetic histories", report["jsonl_sha256"])


if __name__ == "__main__":
    main()
