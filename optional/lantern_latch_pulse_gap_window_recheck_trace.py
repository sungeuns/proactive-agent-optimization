"""Compare fresh-read schedules using real local watches and synthetic clocks."""

import argparse
import hashlib
import json
from bisect import bisect_right
from collections import defaultdict
from itertools import islice
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_latch_pulse_gap_window_recheck as host
from tools.sale_times import require, unique

from . import lantern_latch_pulse_gap_window_pair_pending as model

w, pulse = host.w, host.p
pair, q, s, p, b = model.pair, model.q, model.s, model.p, model.b
STEM = p.field.STEM + "-window-recheck-trace"
FILE = pair.FILE.with_name(STEM + ".json")
PLAN = pair.PLAN.with_name(STEM + "-plan.ko.md")
PLAN_SHA = "2d66b97b608ae0e5bf4d705cc19dab95797a37c368c8373258a203989a346102"
PIN = "6d2a050dc72169566abdf31f9b2abbf18a689156790e3e5081ed4a3c9f607889"
YEAR = "2025"
CREDIT = {
    "author": p.CREDIT["author"],
    "source": p.CREDIT["source"],
    "archive": p.CREDIT["archives"][YEAR],
    "license": p.CREDIT["license"],
    "changes": "Local SQLite scheduling on first 100 selected 2025 diesel series. Mock time, artificial connectivity and no users or deliveries.",
}
WEEKS = range(4, 24)
WIDTH = 10
SERIES = "Trace"
POLICIES = ("all", "group", "item", "model", "none")
STATS = ("reads", "attempts", "strict", "lost", "gained", "backup", "after_return")
KEYS = (
    "weeks",
    "watches",
    "target",
    "edits",
    "notices",
    "deliveries",
    "others",
    "missed",
    "short",
    "public_clipped",
    "remembered",
    "idle",
    "late",
    "consumed",
    "expired_margin",
    "extra_flags",
    "not_requested",
    "extra_requested",
    "cap_pairs",
    "bytes_notice",
    "bytes_fresh",
    "firm_clipped",
)


def blank():
    return dict.fromkeys(KEYS, 0) | {
        "policies": {k: dict.fromkeys(STATS, 0) for k in POLICIES}
    }


def sku(i):
    return f"SKU{i:03d}"


def ledger(opening, edits, at):
    rows = [w.csv.CHANGES]
    revision = [1] * len(opening)
    rows.extend(f"{sku(i)},1,0,{price},1" for i, price in enumerate(opening))
    for t, i, _, price in edits:
        applied = t * 1000 + w.core.LAG
        if applied > at:
            break
        revision[i] += 1
        rows.append(f"{sku(i)},{revision[i]},{applied},{price},1")
    return ("\n".join(rows) + "\n").encode("ascii")


def group_firm(at, group, paths):
    firm = min(at + w.core.LAG, w.core.WEEK)
    for i in group:
        if i in paths:
            times = paths[i][0]
            j = bisect_right(times, at)
            if j < len(times) and times[j] - w.core.LAG <= at:
                firm = min(firm, times[j])
    return firm


def decision(db, at, primary):
    return host.request(
        db, at, allowed=lambda: True, ready=lambda role: role == "backup" or primary
    )


def compare(counts, paths_by_arm, public, publications, args):
    reference = set()
    for name in POLICIES:
        events = paths_by_arm[name]
        stream = (public if name == "model" else publications) + events
        stats, hits = pair.score(sorted(stream, key=lambda x: x[:2]), *args)
        if name == "all":
            reference = hits
        counts["policies"][name] = {
            "reads": len(events),
            "attempts": stats["attempts"],
            "strict": len(hits),
            "lost": len(reference - hits),
            "gained": len(hits - reference),
            "backup": stats["backup"],
            "after_return": stats["return_attempts"],
        }


def week(edits, anchors, opening, number, first, second):
    n = len(anchors)
    epoch = 1735689600000 + 1000 * (p.field.base.START + number * p.WEEK)
    sale = epoch + w.core.WEEK
    bounds = [(a - 22, a - 18) for a in anchors]
    caps = [a - 20 for a in anchors]
    catalog = {sku(i): z for i, z in enumerate(bounds)}
    ends, target = p.ledger(edits, caps, opening)
    paths = b.history(edits, caps, opening)
    raw = [(t * 1000, i, before, after) for t, i, before, after in edits]
    frames = model.pace.EVENTS["0"](raw, paths, bounds, caps)
    public, baseline, _, _ = model.pending_stream(
        frames, first, second, paths, bounds, caps
    )
    counts = blank()
    counts.update(weeks=1, watches=n, target=len(target), edits=len(edits))
    arms = {key: [] for key in POLICIES}
    arms["model"] = baseline
    modeled = {(v[0], v[2]) for v in baseline}
    scopes = pair.engine.groups(n, WIDTH)
    members = defaultdict(list)
    for i, g in enumerate(scopes):
        members[g].append(i)
    markers = defaultdict(list)
    events = []
    guarantees = {}
    for at, _, rows in frames:
        if at >= w.core.WEEK:
            continue
        touched = defaultdict(dict)
        for i, _, firm, _, _ in rows:
            touched[scopes[i]][i] = firm
        for g, affected in touched.items():
            markers[g].append(at)
            guarantees[at, g] = min(affected.values())
            events.append((at, 1, g, affected))
    for i, at, _ in pair.returns(first, second, q.LENGTH):
        events.append((at, 0, i, None))

    publications = []
    for row in public:
        at, _, i, _, until, *_ = row
        guarantee = guarantees.get((at, scopes[i]), until)
        counts["public_clipped"] += guarantee < until
        publications.append((*row[:4], guarantee, *row[5:]))
    with TemporaryDirectory() as tmp:
        now = epoch
        with patch.object(pulse.f, "now", lambda: now):
            dbs = []
            for i, cap in enumerate(caps):
                dbs.append([])
                for limit in (cap, cap - 2):
                    db = Path(tmp).resolve() / f"{i}-{limit}.db"
                    private = f"{w.csv.WATCH}\n{sku(i)},{limit},\n".encode()
                    w.enroll(db, SERIES, epoch, catalog, private, WIDTH)
                    dbs[i].append(db)
            for at, kind, key, affected in sorted(events):
                now = epoch + at
                if kind:
                    g = key
                    firm = min(affected.values())
                    body = host.notice(
                        SERIES,
                        epoch,
                        catalog,
                        ledger(opening, edits, at),
                        WIDTH,
                        g,
                        now,
                        epoch + firm,
                        sale,
                    )
                    doc = pulse.parse(body)
                    require(doc["items"] == sorted(map(sku, affected)))
                    pin = pulse.digest(doc)
                    counts["notices"] += 1
                    counts["bytes_notice"] += len(body)
                    for i in members[g]:
                        unavailable = s.down(at, i, first, q.LENGTH) and s.down(
                            at, i, second, q.LENGTH
                        )
                        responses = [
                            host.remember(db, body, pin, unavailable=unavailable)
                            for db in dbs[i]
                        ]
                        require(responses[0] == responses[1])
                        watched = i in affected
                        short = at + host.LEAD >= firm
                        remember = watched and (short or unavailable)
                        require(
                            responses[0]["status"]
                            == ("remembered" if remember else "skipped")
                        )
                        counts["deliveries"] += 1
                        counts["others"] += not watched
                        counts["remembered"] += remember
                        counts["missed"] += watched and unavailable
                        counts["short"] += watched and short and not unavailable
                        counts["extra_flags"] += (
                            remember
                            and not unavailable
                            and at + host.LEAD < affected[i]
                        )
                    continue
                i = key
                g = scopes[i]
                primary = not s.down(at, i, first, q.LENGTH)
                require(primary or not s.down(at, i, second, q.LENGTH))
                # Read-only controls get the same guarantee even when their watch
                # has no edits. Such reads still count against the policy.
                firm = group_firm(at, members[g], paths)
                if i in paths:
                    rec = model.snapshot(at, i, first, paths, bounds, caps)
                    counts["firm_clipped"] += firm < rec[4]
                    rec = (*rec[:4], firm, *rec[5:])
                else:
                    rec = (at, 0, i, opening[i], firm, None, 0, not primary)
                arms["all"].append(rec)
                if s.recent(markers[g], at):
                    arms["group"].append(rec)
                tickets = [decision(db, now, primary) for db in dbs[i]]
                require(tickets[0] == tickets[1])
                counts["cap_pairs"] += 1
                ticket = tickets[0]
                again = decision(dbs[i][0], now, primary)
                if ticket["status"] != "refresh":
                    require(ticket["status"] in ("idle", "late") and again == ticket)
                    counts[ticket["status"]] += 1
                    counts["not_requested"] += (at, i) in modeled
                    if (at, i) in modeled:
                        require(ticket["status"] == "late")
                        counts["expired_margin"] += 1
                    continue
                require(again == {"status": "consumed"})
                counts["consumed"] += 1
                counts["extra_requested"] += (at, i) not in modeled
                require(ticket["scope"] == g and ticket["returned_at"] == now)
                require(now + host.LEAD < ticket["until"] <= sale)
                packet = w.snapshot(
                    SERIES,
                    epoch,
                    catalog,
                    ledger(opening, edits, at),
                    WIDTH,
                    g,
                    now,
                    epoch + firm,
                    sale,
                )
                counts["bytes_fresh"] += len(packet)
                doc = pulse.parse(packet)
                info = w.receive(dbs[i][0], packet, pulse.digest(doc))
                require(info["at"] == now)
                _, price, ranges = next(r for r in doc["rows"] if r[0] == sku(i))
                entry = w.core.match(ranges, caps[i])
                require(
                    price == rec[3]
                    and entry == (None if rec[5] is None else epoch + rec[5])
                )
                arms["item"].append(
                    (*rec[:4], min(firm, ticket["until"] - epoch), *rec[5:])
                )
    compare(counts, arms, public, publications, (caps, opening, ends, target))
    return counts


def meta():
    require(hashlib.sha256(PLAN.read_bytes()).hexdigest() == PLAN_SHA)
    return {"plan": PLAN_SHA, "credit": CREDIT, "reference": model.PIN}


def totals(doc):
    out = blank()
    for row in doc["weeks"].values():
        s.topics.prior.add(out, row)
    return out


def check(doc):
    require(
        set(doc) == {*meta(), "weeks"} and all(doc[k] == v for k, v in meta().items())
    )
    require(set(doc["weeks"]) == set(map(str, WEEKS)))
    for row in doc["weeks"].values():
        s.topics.prior.add(blank(), row)
        require(row["weeks"] == 1 and row["watches"] == 100)
        require(row["notices"] * WIDTH == row["deliveries"])
        require(
            row["remembered"]
            == row["missed"] + row["short"]
            <= row["deliveries"] - row["others"]
        )
        require(row["extra_flags"] <= row["short"])
        policies = row["policies"]
        reads = policies["all"]["reads"]
        require(
            reads == row["cap_pairs"] == row["idle"] + row["late"] + row["consumed"]
        )
        require(
            reads
            >= policies["group"]["reads"]
            >= policies["item"]["reads"]
            == row["consumed"]
        )
        require(row["not_requested"] == row["expired_margin"] <= row["late"])
        require(
            policies["model"]["reads"] - row["not_requested"] + row["extra_requested"]
            == row["consumed"]
        )
        require(policies["none"]["reads"] == 0)
        for entry in policies.values():
            require(
                entry["strict"]
                == policies["all"]["strict"] + entry["gained"] - entry["lost"]
            )
            require(
                entry["backup"]
                <= entry["strict"]
                <= min(row["target"], entry["attempts"])
            )
            require(entry["after_return"] <= entry["reads"])
    return doc


def measure():
    series = list(islice(p.series("diesel", YEAR), 100))
    require(len(series) == 100)
    anchors = [v[0] for _, v in series]
    doc = meta() | {"weeks": {}}
    for number in WEEKS:
        start = p.field.base.START + number * p.WEEK
        opening = [v[bisect_right(ts, start) - 1] for ts, v in series]
        edits = p.prior.grid.band.events(series, number)
        first = s.starts(YEAR, 0, number, len(series))
        second = q.schedule(YEAR, 0, number, len(series), 0)
        doc["weeks"][str(number)] = week(edits, anchors, opening, number, first, second)
    return check(doc)


def read():
    raw = FILE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == PIN)
    doc = json.loads(raw, object_pairs_hook=unique)
    require(pair.base.canonical(doc) == raw)
    return check(doc)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    command = cli.add_mutually_exclusive_group()
    command.add_argument("--measure", action="store_true")
    command.add_argument("--replay", action="store_true")
    args = cli.parse_args()
    if args.measure:
        data = pair.base.canonical(measure())
        with FILE.open("xb") as f:
            f.write(data)
        print(hashlib.sha256(data).hexdigest())
    else:
        doc = read()
        if args.replay:
            require(doc == measure())
        print(json.dumps(totals(doc), sort_keys=True))
