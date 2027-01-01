"""Reconstruct delayed sale hints, confirm each recheck and score sampled screens."""

import json
from hashlib import sha256
from statistics import median

from . import catch_renew_margin_live as live
from . import catch_renew_rejoin as lab
from .catch_renew_rejoin import need

OUT = lab.OUT.with_name("catch-renew-margin.json")
PINS = {
    "ready": "b953a56a0d9fe959360a7b96f1e729065fb5df8ab46bc869053354a396d5faed",
    "first": "998e4f49207e55cebb14494c002facf220a49cdcadfc01bbef39c0a767dec4ff",
    "repeat": "7987666f04bb566f9add58ec8f6e586f7ee734c7ff10f5cd5396d3682c1b4709",
    "controls": "22f048d3a6d9011b0190d104970c243a84ad278652b58ff811073cd2add2f34e",
}


def raw(group):
    blob = (OUT.parent / "measured" / f"{OUT.stem}-{group}.json").read_bytes()
    need(sha256(blob).hexdigest() == PINS[group])
    return json.loads(blob)


def connection(row, kind, pages):
    """Use actual processing times and the store's original numeric timestamps."""
    if kind in ("direct", "paced"):
        return lab.connection(row, kind, pages)
    log = row["logs"][kind]
    base = row["base"] * 1000
    ((opened, _, cursor, head),) = [c for c in row["connections"] if c[1] == kind]
    delayed = kind in ("last", "ready")
    correction = row["case"] in ("retract", "reprice")
    need(
        cursor == 1
        and head == (1 if row["case"] == "quiet" else 2 + int(delayed and correction))
    )
    need(row["saves"][head - 1][0][0] <= opened)
    if head < len(pages):
        need(opened <= row["saves"][head][0][0])
    need(log["boot"] <= log["enter"] <= opened <= log["closed"])
    need(log["closed"] >= base + 6000 and log["closed"] <= log["exit"])
    due = base + live.hold_ms(row["case"])
    if delayed:
        need(due <= log["enter"] <= opened < due + 250)
    else:
        need(opened < due)
    first = head + int(kind == "tail" or head == cursor)
    if first <= len(pages):
        received = log["received"]
        processed = log["events"][0][0]
        need(
            opened <= received <= processed
            and max(received, due) <= processed < max(received, due) + 100
        )
        if not delayed and first == head:
            need(received < due)
    else:
        need("received" not in log)
    need(log["saved"] == (len(pages) if first <= len(pages) else cursor))
    need(len(log["reads"]) == 1)
    sent = log["reads"][0][0]
    # Do not re-use the runtime parser or its margin table to decide eligibility.
    threshold = {
        "expires": 0,
        "time": 550,
        "guard": 550,
        "ready": 550,
        "strict": 2000,
    }.get(kind)
    trigger, size, previous = 0, 0, log.get("received", opened)
    triggered_at = log["closed"]
    consent = row["case"] != "withdraw"
    for seq, (page, event) in enumerate(
        zip(pages[first - 1 :], log["events"], strict=True), first
    ):
        stamp, packet, hit = event
        need(max(previous, row["saves"][seq - 1][0][0]) <= stamp <= log["closed"])
        if seq == first:
            need(log["received"] >= row["saves"][seq - 1][0][0])
        previous = stamp
        need(
            packet.encode("ascii")
            == live.frame(kind, seq, page, opened if seq == head else 0)
        )
        size += len(packet)
        matches = any(
            p[:2] == [10, "CL-01"]
            and p[5]
            and p[3] + p[4] <= 100000
            and (kind not in ("seller", "last") or seq != head or p[8] * 1000 > opened)
            and (threshold is None or p[8] * 1000 - stamp > threshold)
            for p in page["items"]
        )
        need(hit is (consent and matches))
        if hit and not trigger:
            trigger = seq
            triggered_at = stamp
            if "notice" in log:
                consent = False
    need(trigger == log["trigger"] and triggered_at <= sent < triggered_at + 100)
    return size, log["closed"] - log["enter"]


def audit(group, data):
    runs = lab.audit(group, data, live, connection)
    for item, row in zip(runs, data["rows"], strict=True):
        base = row["base"] * 1000
        for kind, result in item["results"].items():
            log = row["logs"][kind]
            sent, got = log["reads"][0][:2]
            if "received" in log:
                result["received_ms"] = log["received"] - base
                stamp, data, _ = log["events"][0]
                seq = int(data.splitlines()[0].split(": ")[1])
                items = row["saves"][seq - 1][1]["items"]
                result["first_remaining_ms"] = (
                    items[0][8] * 1000 - stamp if items else None
                )
            result["check_ms"] = got - sent
            result["checked_ms"] = sent - base
    return runs


def summary(rows, paired=True):
    counts = lab.summary(rows)
    for kind, record in counts.items():
        logs = [row["results"][kind] for row in rows]
        if paired:
            record.update(
                first_consumed=sum(log["trigger"] == 2 for log in logs),
                next_consumed=sum(log["trigger"] == 3 for log in logs),
                fallback=sum(not log["trigger"] for log in logs),
                median_check_ms=median(log["check_ms"] for log in logs),
            )
    return counts


def digest():
    runs = {g: audit(g, raw(g)) for g in live.GROUPS}
    return {
        "pooled": summary(runs["first"] + runs["repeat"]),
        "controls": summary(runs["controls"]),
        "ready": summary(runs["ready"], paired=False),
        "runs": runs,
    }


if __name__ == "__main__":
    result = digest()
    need(result == json.loads(OUT.read_bytes()))
    print(
        "Delayed hints verified", {k: v["shown"] for k, v in result["pooled"].items()}
    )
