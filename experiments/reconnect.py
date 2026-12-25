"""Compare webhook dispatch with one separately approved read at recovery."""

import argparse
import json
import tempfile
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from http.client import HTTPException
from pathlib import Path

from . import reliability as r

REPORT = Path(__file__).resolve().parents[1] / "results" / "reconnect.json"
FRESH = 20270113
RETURNS = (390, 391, 400, 419, 420, 425, 449, 450, 461, 480, 696, 3600)
PANELS = {
    "original": (r.SEED, (390,) * 12),
    "fresh": (FRESH, (390,) * 12),
    "varied_return": (FRESH, RETURNS),
}


def reconcile(lab, approvals, counts):
    """Consume only explicit one-time permissions. Caller owns the permission list."""
    for sid in tuple(approvals):
        approvals.remove(sid)
        with lab.publication:
            w = lab.agent.watch(sid)
            if w["state"] != "active" or lab.clock() >= w["expires"]:
                counts["skipped_inactive"] += 1
                continue
            counts["extra_reads"] += 1
            try:
                snapshot = lab.snapshot(w["sku"])
            except (OSError, HTTPException, ValueError, RecursionError):
                counts["read_error"] += 1
                continue
            # decide rechecks permission and expiry at commit. Never synthesize
            # a merchant callback or open a new grant on an unsuccessful read.
            decision = lab.agent.decide(sid, snapshot, w["version"], "local-reconnect")
            counts["read_" + decision] += 1


def opportunity(p, role):
    if role == "tight":
        return p.final_sale
    if role != "target" or p.scenario == "withdraw_before_retry":
        return False
    return (
        p.scenario in r.SALE_AT_DISPATCH or p.scenario == "setup_sale" or p.final_sale
    )


def reference(p, role, *, when, read_once):
    """First eligible receipt from the preassigned sale, failure and recovery times."""
    if not opportunity(p, role):
        return None
    if role == "target":
        if p.scenario == "setup_sale":
            return [2, 0, p.ceiling]
        if when < 420 and p.scenario in r.SALE_AT_DISPATCH:
            if when == 390:
                if p.scenario in ("replica_lag", "incomplete_quote"):
                    return [5, 391, p.ceiling]
                if read_once:
                    return [5, 390, p.ceiling]
                return r.expected(p, role)
            # The temporary endpoint disruptions were tied to second 390.
            # Delayed returns still face old hints and persistent 503 failures.
            if read_once or p.scenario not in ("age_299", "age_300", "retry_exhausted"):
                return [5, when, p.ceiling]
    if p.final_sale and when < 480:
        return [7, max(450, when), p.tight]
    return None


def measure(seed, wave, when, read_once, batch=None):
    if when < 390:
        raise ValueError("Recovery must follow the restart")
    counts = Counter()
    batch = r.products(seed, wave) if batch is None else batch
    opt_in = {p.sku: set(r.ROLES) for p in batch} if read_once else {}

    def after_dispatch(lab, members, totals):
        # These synthetic users authorized one extra read before the trial.
        # Consent is distinct from having a watch and is scoped to its grant.
        approvals = {members[sku][role] for sku in opt_in for role in opt_in[sku]}
        reconcile(lab, approvals, totals)

    with tempfile.TemporaryDirectory(prefix="pao-resume-") as folder:
        rows = r.run_wave(
            folder,
            batch,
            counts,
            resume_at=when,
            after_dispatch=after_dispatch,
            oracle=partial(reference, when=when, read_once=read_once),
        )
    by_sku = {p.sku: p for p in batch}
    signals = {}
    for row in rows:
        for role, outcome in row["outcomes"].items():
            if not outcome["exact"]:
                raise RuntimeError(
                    f"Wrong receipt for {row['sku']} {role} at {when}: {outcome}"
                )
            positive = opportunity(by_sku[row["sku"]], role)
            counts["positive"] += int(positive)
            counts["negative"] += int(not positive)
            actual = outcome["actual"]
            if actual and not positive:
                raise RuntimeError("Unexpected alert without a valid opportunity")
            if actual:
                signals[row["sku"] + "/" + role] = actual[0]
    if counts["revived_subscriptions"] or counts["duplicates"] or counts["unexpected"]:
        raise RuntimeError("Invalid grant or receipt")
    counts["missed_histories"] = counts["positive"] - len(signals)
    counts["v5_missed"] = counts["v5_opportunities"] - counts["v5_hits"]
    counts["extra_reads_without_receipt"] = (
        counts["extra_reads"] - counts["read_recorded"]
    )
    return counts, signals


def pair(seed, wave, when):
    before, initial = measure(seed, wave, when, False)
    after, updated = measure(seed, wave, when, True)
    return {
        "wave": wave,
        "return_second": when,
        "dispatch": dict(before),
        "one_read": dict(after),
        "gained": len(updated.keys() - initial.keys()),
        "lost": len(initial.keys() - updated.keys()),
        "earlier": sum(
            updated[k][1] < initial[k][1] for k in updated.keys() & initial.keys()
        ),
        "later": sum(
            updated[k][1] > initial[k][1] for k in updated.keys() & initial.keys()
        ),
    }


def summarize(rows):
    summary = {
        key: sum(item[key] for item in rows)
        for key in ("gained", "lost", "earlier", "later")
    }
    for policy in ("dispatch", "one_read"):
        c = Counter()
        for row in rows:
            c.update(row[policy])
        summary[policy] = dict(c)
    summary["net_extra_reads"] = (
        summary["one_read"]["offer_reads"] - summary["dispatch"]["offer_reads"]
    )
    summary["net_extra_callbacks"] = (
        summary["one_read"]["attempts"] - summary["dispatch"]["attempts"]
    )
    return summary


def run():
    panels = {}
    with ProcessPoolExecutor(max_workers=2) as pool:
        for label, (seed, times) in PANELS.items():
            jobs = [pool.submit(pair, seed, w, t) for w, t in enumerate(times)]
            rows = [job.result() for job in jobs]
            totals = summarize(rows)
            panels[label] = {"seed": seed, "rows": rows, "summary": totals}
            print(label, json.dumps(totals, sort_keys=True), flush=True)
    return {
        "environment": "Synthetic loopback HTTP, SQLite, manual dispatch and virtual seconds",
        "panels": panels,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--save", action="store_true")
    options.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = (json.dumps(run(), sort_keys=True, indent=2) + "\n").encode()
    if args.save:
        REPORT.write_bytes(data)
    if args.check and data != REPORT.read_bytes():
        raise SystemExit("Reconnect report differs from saved bytes")


if __name__ == "__main__":
    main()
