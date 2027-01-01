"""Replay every opportunity-bearing retail group through the wait-list CLI engine."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import lantern_latch_pulse_gap_window_overlap_partial_wait as client

from . import lantern_latch_pulse_gap_window_overlap_partial_join as audit
from .lantern_forecast_trial import exact
from .lantern_latch_pulse_http import need

run = audit.run
trial = run.db


def replay(rows, k, continuous):
    """Activate each opt-in at its first public appearance. Never reopen after gap."""
    users = {str(i): trial.CONFIG | {"sku": f"SKU{i:03d}"} for i in range(len(rows))}
    starts, closed, found = {}, {}, set()
    with TemporaryDirectory() as tmp:
        path = Path(tmp).resolve() / "pilot.db"
        for hour in range(1, 168):
            _, raw = trial._sheet(rows, hour, k, continuous)
            if raw is None:
                continue
            now = trial.ORIGIN + hour * trial.HOUR
            changes = (
                client.handle(path, "sync", now, now, raw)
                if path.exists()
                else client.handle(path, "init", now, now, raw, users)
            )
            need(changes.keys() == users.keys())
            pending = []
            for tag, change in changes.items():
                index = int(tag)
                if change["status"] == "started":
                    need(index not in starts)
                    starts[index] = hour
                if change["status"] == "gap":
                    closed.setdefault(index, hour)
                if index not in starts:
                    exact(
                        change, client.one.view("waiting", through=now, pending=False)
                    )
                if change.get("pending"):
                    pending.append(tag)
            if pending:
                tickets = client.handle(path, "take", now, now, keys=pending)
                exact(sorted(tickets), sorted(pending))
                for tag, ticket in tickets.items():
                    exact(
                        ticket,
                        client.one.view(
                            "review", observed=now, over_at=now - trial.HOUR, total=99
                        ),
                    )
                    i = int(tag)
                    need(rows[i][hour - 1 : hour + 1] == "HL")
                    found.add((i, hour))
                exact(
                    client.handle(path, "take", now, now, keys=pending),
                    dict.fromkeys(pending, client.one.view("empty")),
                )
    need((starts, closed, found) == run.simulate(rows, k, continuous, True))
    # On the same feed, other watches may not change the opening cohort's hits.
    early = {(i, hour) for i, hour in found if starts[i] == 1}
    need(early == run.simulate(rows, k, continuous, False)[2])
    return len(early), len(found)


def verify():
    doc = audit.read()
    source, shops = run.base.data.retail()
    exact(source, run.audit.read()["retail"]["source"])
    selected = [
        rows
        for shop in shops
        for rows in run.base.chunks(shop, 500)
        if run.crossings(rows)
    ]
    exact(len(selected), doc["totals"]["with_target"])
    exact(sum(len(run.crossings(rows)) for rows in selected), doc["totals"]["target"])
    for k in run.LENGTHS:
        for label, continuous in run.CASES.items():
            results = [replay(rows, k, continuous) for rows in selected]
            for index, policy in enumerate(("opening", "waiting")):
                expected = doc["windows"][str(k)][label][policy]
                counts = [row[index] for row in results]
                exact(
                    [sum(counts), sum(x > 0 for x in counts)],
                    [expected["found"], expected["with_found"]],
                )
            print(
                k,
                label,
                len(results),
                sum(r[0] for r in results),
                sum(r[1] for r in results),
                flush=True,
            )


def smoke():
    rows = [s.ljust(168, "-") for s in ["HHL", "----HHL"]]
    exact(list(replay(rows, 2, False)), [1, 2])
    exact(list(replay(rows, 2, True)), [1, 2])


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    smoke()
    if args.replay:
        verify()
