"""Verify frozen SQLite crash evidence against six independent guest-cart histories."""

import json
import struct
from collections import Counter
from itertools import product
from statistics import median

from . import catch_renew_keepsake_crash_cases as design
from . import catch_renew_keepsake_crash_overlap as overlap
from .catch_renew_keepsake_crash_cases import check, digest, feed, same

ARCHIVE = "ce5e4895053f28d71c09350c1c3a43d1bbe6ffedc24237109b828dc55eae7f45"
OVERLAP = "5575e9a6e12d6328fce47b05417dc7a6c97d6c0fe02323fde71c9d1aa28845e7"
BLOCKED = (
    "skip",
    "older",
    "changedSame",
    "wrongPriorRetry",
    "noPrior",
    "otherAdvance",
    "staleDB",
    "staleCSV",
    "staleMarker",
    "otherDB",
    "otherCSV",
    "otherMarker",
    "lostDB",
    "lostAdvance",
    "lostMarker",
    "lostCSV",
    "changedCSV",
    "badMarker",
    "badPayload",
    "badAdvance",
    "branchDB",
    "branchAdvance",
    "branchMarker",
)


def read():
    raw = design.OUT.read_bytes()
    check(digest(raw) == ARCHIVE, "crash archive")
    return json.loads(raw)


def oracle(inputs, history):
    # Derive the complete record from cart totals by scanning backwards. Do
    # not run the production incremental writer or trust its stored metadata.
    expected = []
    previous = None
    for rev, (raw, at, until) in enumerate(inputs, 1):
        shop, zone, index, items = feed.u.catalog(raw)
        same(index, rev, "order")
        blocks = []
        highs = {}
        breaks = {}
        for key in sorted(items):
            wall = 0
            maximum = 0
            points = []
            for r in range(rev, 0, -1):
                amount = history[r - 1][key]
                if amount is None:
                    wall = r
                    breaks[key] = r
                    break
                if amount > maximum:
                    maximum = amount
                    points.append([r, amount])
            points.reverse()
            blocks.append(struct.pack(">II", wall, len(points)))
            blocks.extend(struct.pack(">II", *pair) for pair in points)
            if len(points) > 1:
                highs[key] = points[:-1]
        payload = b"".join(blocks)
        packet = feed.u.pack(
            {
                "format": feed.FORMAT,
                "shop": shop,
                "zone": zone,
                "first": 1,
                "revision": rev,
                "issued": at,
                "until": until,
                "items": items,
                "highs": highs,
                "breaks": breaks,
            }
        )
        head = feed.u.pack(
            {
                "version": "OfferWatch-Continuous-1",
                "shop": shop,
                "zone": zone,
                "revision": rev,
                "digest": digest(raw),
                "products": digest(feed.u.pack(sorted(items))),
                "previous": previous,
                "state": digest(payload),
            }
        )
        expected.append(
            {"head": head.decode(), "payload": payload.hex(), "packet": packet.decode()}
        )
        previous = digest(head)
    return expected


def row_hash(ref):
    return [digest(ref["head"].encode()), digest(bytes.fromhex(ref["payload"]))]


def packet_hash(ref):
    return digest(ref["packet"].encode())


def child(log, previous, pids, exit_code, expected):
    same(log["code"], exit_code, "exit")
    check(
        len(log["events"]) == len(expected)
        and all(type(e) is list and len(e) == 3 for e in log["events"]),
        "worker receipts",
    )
    stamps = [log["start"], *[event[1] for event in log["events"]], log["end"]]
    for at in stamps:
        check(type(at) is int and at > previous, "process clock order")
        previous = at
    pid = log["events"][0][0]
    check(type(pid) is int and pid > 1 and pid not in pids, "new child")
    pids.add(pid)
    same(
        log["events"],
        [[pid, at, item] for at, item in zip(stamps[1:-1], expected, strict=True)],
        "worker trace",
    )
    return previous


def verify_case(row, condition, ref, previous, pids, counters):
    journal, rev, stage = condition
    same([row[k] for k in ("journal", "rev", "stage")], list(condition), "scenario")
    committed = stage == "committed"
    current = ref[rev - 1]
    packet = packet_hash(current)
    expected = row_hash(current)
    hooks = list(design.STAGES)
    previous = child(
        row["lost"], previous, pids, -9, ["start", *hooks[: hooks.index(stage) + 1]]
    )
    copies = row["copies"]
    # r1 has no row before the first commit. In all other cases an uncommitted
    # write must leave the exact previous row recoverable.
    old = row_hash(ref[rev - 2]) if rev > 1 else None
    same(copies["recovered"], expected if committed else old, "reopened interrupted DB")
    files = copies["bytes"]
    check(all(type(value) is int and value >= 0 for value in files.values()), "sizes")
    if journal == "wal":
        check(
            set(files) == {"", "-wal", "-shm"} and files["-shm"] and files[""] > 0,
            "wal files",
        )
        check((files["-wal"] > 0) == committed, "wal commit boundary")
    else:
        journal_exists = stage == "written" or (stage == "before" and rev == 1)
        check(
            set(files) == ({"", "-journal"} if journal_exists else {""}),
            "rollback files",
        )
        check(not journal_exists or files["-journal"] > 0, "missing journal")
    if committed:
        same(copies["bare"], packet if journal == "delete" else None, "bare file")
        same(
            [copies["bareRetry"], copies["backup"]],
            [packet, packet],
            "snapshot recovery",
        )
        counters.update(bare=int(copies["bare"] is not None), backup=1, bareRetry=1)
    else:
        check(set(copies) == {"bytes", "recovered"}, "copy probes")
    retry = [
        "start",
        *(() if committed else hooks),
        "saved",
        {"marker": current["head"], "packet": packet},
    ]
    end = child(row["again"], previous, pids, 0, retry)
    same(row["restored"], expected, "retried row")
    same(row["final"], packet_hash(ref[-1]), "r6 continuation")
    counters.update(
        kills=1,
        rolledBack=int(not committed),
        alreadyCommitted=int(committed),
        resumed=1,
    )
    return end


def alternative(inputs, history, changed_at, through):
    """Only for the counterfactual branch. Keep original cart truth immutable."""
    index = changed_at - 1
    changed = list(inputs[:through])
    carts = list(history[:through])
    store, zone, r, items = feed.u.catalog(changed[index][0])
    sku, field = {3: ("OW-C", 4), 5: ("OW-F", 2)}[changed_at]
    same(items[sku][field], 1, "altered value")
    items[sku][field] = 0
    changed[index] = (feed.u.render((store, zone, r, items)), *changed[index][1:])
    carts[index] = {**carts[index], sku: sum(items[sku][:3])}
    return oracle(changed, carts)[-1]


def verify_challenge(record, journal, ref, branch):
    same(record["journal"], journal, "challenge mode")
    four, five = ref[3:5]
    payload = bytearray.fromhex(five["payload"])
    payload[-1] ^= 1
    same(record["damaged"], [row_hash(five)[0], digest(payload)], "one byte changed")
    same(
        [record["branchHead"], record["branchPacket"]],
        [branch["head"], branch["packet"]],
        "divergent history",
    )
    old = json.loads(four["packet"])
    actual = json.loads(five["packet"])
    old.update(issued=actual["issued"], until=actual["until"])
    outcomes = {
        k: [
            "blocked",
            "OperationalError" if k in {"lostDB", "lostAdvance"} else "ValueError",
        ]
        for k in BLOCKED
    }
    outcomes.update(
        retry=["accepted", row_hash(five)[0]],
        staleTogether=["accepted", packet_hash(four)],
        staleNewClock=["accepted", digest(feed.u.pack(old))],
        branchTogether=["accepted", packet_hash(branch)],
    )
    same(record["outcomes"], outcomes, "fault probes")
    altered = feed.decode(record["branchPacket"].encode())
    same(altered["items"], actual["items"], "same r5 board")
    same(
        [feed.witness(p, "OW-C", 1, 100000, "continuous") for p in (actual, altered)],
        [None, 2],
        "undetected missed hold",
    )
    return Counter(
        blocked=len(BLOCKED), sameRetry=1, oldTogether=1, oldRetimed=1, missedHold=1
    )


def audit(doc):
    same(doc["sources"], design.sources(), "capture sources")
    same(doc["sqlite"], "3.53.1", "measured sqlite")
    check(type(doc["parent"]) is int and doc["parent"] > 1, "parent")
    pids = {doc["parent"]}
    previous = 0
    totals = {j: Counter() for j in design.JOURNALS}
    checks = Counter()
    faults = Counter()
    ns = []
    for mode, run in zip(design.STORES, doc["runs"], strict=True):
        same(run["mode"], mode, "store")
        inputs, history = design.store(mode)
        ref = oracle(inputs, history)
        same(run["reference"], ref, "uninterrupted baseline")
        for r, row in enumerate(ref, 1):
            values = design.verify_packet(row["packet"].encode(), inputs, history, r)
            checks.update(cartRows=values["items"], witnesses=values["checks"])
            if r == 6:
                checks.update(finalEligible=values["eligible"])
        matrix = product(design.JOURNALS, design.REVS, design.STAGES)
        for condition, row in zip(matrix, run["cases"], strict=True):
            previous = verify_case(
                row, condition, ref, previous, pids, totals[condition[0]]
            )
            ns.append(row["again"]["end"] - row["again"]["start"])
        branch = alternative(inputs, history, 3, 5)
        for journal, record in zip(design.JOURNALS, run["challenges"], strict=True):
            faults.update(verify_challenge(record, journal, ref, branch))
    return {
        "sqlite": doc["sqlite"],
        "checks": checks,
        "modes": totals,
        "children": len(pids) - 1,
        "probes": faults,
        "retryProcessNs": {"min": min(ns), "median": median(ns), "max": max(ns)},
    }


def read_overlap():
    raw = overlap.OUT.read_bytes()
    check(digest(raw) == OVERLAP, "overlap archive")
    return json.loads(raw)


def audit_overlap(doc):
    same(doc["sources"], overlap.sources(), "overlap inputs")
    check(type(doc["pid"]) is int and doc["pid"] > 1, "overlap process")
    streams = {k: design.store(k) for k in design.STORES}
    references = {k: oracle(*v) for k, v in streams.items()}
    matrix = product(
        design.STORES, design.JOURNALS, (3, 5), ("commit", "abort"), ("same", "changed")
    )
    counts = Counter()
    previous = 0
    for condition, row in zip(matrix, doc["rows"], strict=True):
        same(row["condition"], list(condition), "overlap order")
        mode, _, rev, action, content = condition
        reference = references[mode]
        normal = reference[rev - 1]
        events = ["before", "written", "contending", "read", "release"]
        if action == "commit":
            events += ["committed"]
            result = normal
            first = result["head"]
            second = first if content == "same" else "rejected"
        else:
            events += ["abort", "second-before", "second-written", "second-committed"]
            result = (
                normal if content == "same" else alternative(*streams[mode], rev, rev)
            )
            first = "abort"
            second = result["head"]
        events += ["done"]
        same(list(row["events"]), events, "serialized writers")
        for at in row["events"].values():
            check(type(at) is int and at > previous, "overlap interval")
            previous = at
        same(
            [row["old"], row["newVisible"]],
            [packet_hash(reference[rev - 2]), False],
            "read while pending",
        )
        same(
            [row[k] for k in ("first", "second", "restored", "matches")],
            [first, second, packet_hash(result), result == normal],
            "outcome",
        )
        counts.update(
            pendingReads=1,
            identical=int(content == "same"),
            rejectedConflict=int(second == "rejected"),
            differentWinner=int(result != normal),
        )
    return counts


if __name__ == "__main__":
    print(
        json.dumps(
            {**audit(read()), "overlap": audit_overlap(read_overlap())}, indent=2
        )
    )
