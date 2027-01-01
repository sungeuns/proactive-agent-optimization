"""Audit asynchronous GET decisions and compare their actual private display outcomes."""

import json
from hashlib import sha256
from statistics import median

from . import catch_renew_proof as original
from .catch_renew_proof import live, need
from .catch_renew_proof_probe_live import AGE, METHODS

OUT = original.OUT.with_name("catch-renew-proof-probe.json")
PINS = {
    "first": "50d6a5513ca45c59a71edc603b3600b1ee0dcb43ac292ae590205fae65ddf8ae",
    "repeat": "8fdeb5b9722f1f45611912bd9d894c34e2452cb6f1cf65d78214cf39a649d0b9",
}


def raw(run):
    data = (OUT.parent / "measured" / f"{OUT.stem}-{run}.json").read_bytes()
    need(sha256(data).hexdigest() == PINS[run])
    return json.loads(data)


def decision(row, k, confirmed, end, stream):
    """Replay eligible deadlines, without using the client policy or trusting log.until."""
    log = row["logs"][k]
    actions = []
    attempts = log["attempts"]
    need(k != "json" or not attempts)
    need(k != "once" or len(attempts) <= 1)
    need(k != "poll" or not stream)
    count = 2
    prev = 0
    for begin, idx, applied in attempts:
        need(begin > prev)
        prev = begin
        actions.append((begin, 0, begin, False))
        blocked = row["case"] == "silent" and begin >= row["base"] * 1000 + 2560
        if blocked:
            need(idx is None and applied is None)
            continue
        need(idx == count)
        count += 1
        sent, received, n, page = log["reads"][idx]
        live.api.wire.fresh(sent / 1000, page["at"], received / 1000)
        need(
            begin <= sent <= received
            and n > 0
            and not page["more"]
            and page["next"] is None
            and page["v"] == 1
        )
        # A read can race a Woo save before the shutdown callback publishes it.
        versions = [record[1]["items"] for record in row["saves"]]
        need(page["items"] in versions)
        if len(versions) > 1:
            if received < row["changes"][1][0]:
                need(page["items"] == versions[0])
            if sent > row["changes"][1][1]:
                need(page["items"] == versions[1])
        displayed = page["items"][0]
        changed = displayed[3] + displayed[4] != 100000
        if applied is not None:
            need(received <= applied)
            actions.append((applied, 1, sent, changed))
    need(count == len(log["reads"]))
    for stamp, head, _, applied in stream:
        if applied is not None:
            actions.append((applied, 2, stamp, head == 2 and row["case"] in live.RAISE))
    last = confirmed
    pending = False
    cutoff = last + live.TTL
    for now, kind, source, changed in sorted(actions):
        need(now < cutoff)
        if kind == 0:
            need(not pending and now >= last + AGE)
            pending = True
            continue
        if kind == 1:
            need(pending)
            pending = False
        last = max(last, source)
        cutoff = now if changed else min(last + live.TTL, end - 180)
    return cutoff


def observation(row, i, k, change):
    log = row["logs"][k]
    confirmed, end, ticket = original.initial(row, k)
    stream = original.packets(row, k)
    until = decision(row, k, confirmed, end, stream)
    view = original.screen(row, i, k, change, until, end, ticket, stream)
    extra = log["reads"][2:]
    return {
        **view,
        "attempts": len(log["attempts"]),
        "http_count": len(extra),
        "http_bytes": sum(x[2] for x in extra),
        "elapsed_ms": [x[1] - x[0] for x in extra],
        "late": sum(
            idx is not None and used is None for _, idx, used in log["attempts"]
        ),
    }


def summarize(rows, k):
    obj = original.summary(rows, k)
    cases = [r["lanes"][k] for r in rows]
    times = [t for lane in cases for t in lane["elapsed_ms"]]
    for key in ("attempts", "http_count", "http_bytes", "late"):
        obj[key] = sum(c[key] for c in cases)
    obj["total_bytes"] = obj["http_bytes"] + obj["sse_bytes"]
    obj["median_http_ms"] = median(times) if times else None
    return obj


def report():
    rows = [
        row
        for run in PINS
        for row in original.audit(run, raw(run), METHODS, observation)
    ]
    return {
        "sha256": PINS,
        "trigger_ms": AGE,
        "ttl_ms": live.TTL,
        "summary": {k: summarize(rows, k) for k in METHODS},
        "rows": rows,
    }


def main():
    obj = report()
    need(obj == json.loads(OUT.read_bytes()))
    print(
        "Extra bulletin reads",
        [(k, v["http_count"], v["retained"]) for k, v in obj["summary"].items()],
    )


if __name__ == "__main__":
    main()
