"""Count disjoint, uncompressed bytes implied by the first Signal hour."""

import json
from collections import Counter

from . import catch_signal as hour
from .catch_signal_audit import PROFILE, SERIES, SKU, encode, merchant, need

CHECKS = {"evidence": {"op": "latest"}, "basket": {"op": "cart", "sku": SKU}}


def sizes(offset, new):
    """Measure only the two canonical JSON objects and the separating LF."""
    # A length calculation, never a request. The on-wire tokens have fixed
    # widths and their lowercase hex characters never need JSON escaping.
    request = {
        "version": "OfferWatch-Sync-1",
        "profile": PROFILE,
        "series": SERIES,
        "offset": offset,
        "nonce": "0" * 32,
        "prefix": "0" * 64,
    }
    header = dict(request, size=new["bytes"], end=new["end"], sha256=new["sha256"])
    return len(encode(request)), len(encode(header)) + 1


def count(record, meta):
    """This particular trace has one advance per publication and 60 unchanged reads."""
    out = Counter()
    prior = 0
    repairing = False
    for wave in record["rounds"]:
        for _, why, rev, _ in wave["reads"]:
            if why == "repair":
                need(not repairing)
                repairing = True
            elif repairing:
                need(why == "retry")
            if rev == 0:
                continue
            need(rev == prior + int(not repairing))
            kind = "same" if repairing else "advance"
            request, header = sizes(meta[prior]["bytes"] if prior else 0, meta[rev])
            out[kind] += 1
            out[kind + "_request"] += request
            out[kind + "_header"] += header
            out["retry_" + kind] += int(why == "retry")
            prior, repairing = rev, False
        for item in wave["changes"]:
            for key, request in CHECKS.items():
                if key in item:
                    out["checks"] += 1
                    out["check_request"] += len(encode(request))
                    out["check_reply"] += len(encode(item[key]))
    need(not repairing and prior == len(meta) == record["last"])
    need(out["advance"] == 25 and out["same"] == 60)
    for _, hint, _ in record["hints"]:
        if hint:
            need(hint in meta)
            out["frames"] += 1
            out["sse"] += len(f"id: {hint}\ndata: {hint}\n\n".encode("ascii"))
    return out


def bound(counts, measured, poll):
    """Refuse to infer a committed cursor from an unanswered Sync."""
    sync = counts["same"] + counts["advance"]
    need(sync == measured["success"] == measured["sync"] - measured["busy"])
    need(measured["bad"] == 0)
    need(counts["frames"] == measured["frames"] == measured["hints"])
    need(counts["checks"] == measured["check"] == measured["responses"])
    rx = counts["same_request"] + counts["advance_request"] + counts["check_request"]
    tx = (
        counts["same_header"]
        + counts["advance_header"]
        + counts["sse"]
        + counts["check_reply"]
    )
    need(rx <= measured["rx"] and tx <= measured["tx"])
    floor = rx + tx
    no_repair = floor - counts["same_request"] - counts["same_header"]
    # Cost-only thought experiment. Keep only the literal field names and
    # values of two headers on successful advances and /check exchanges.
    # Omit even the colon, space, CRLF and all other HTTP/1.1 fields.
    fields = len(b"Cache-Control") + len(b"no-store") + len(b"Content-Type")
    as_json = fields + len(b"application/json")
    as_packet = fields + len(b"application/octet-stream")
    request_fields = (counts["advance"] + counts["checks"]) * as_json
    reply_fields = counts["advance"] * as_packet + counts["checks"] * as_json
    need(rx + request_fields <= measured["rx"] and tx + reply_fields <= measured["tx"])
    return {
        **counts,
        "floor": floor,
        "kept_fields": request_fields + reply_fields,
        "without_same_with_fields": no_repair + request_fields + reply_fields,
        "max_ratio": round(poll["bytes"] / floor, 4),
        "budget_100": poll["bytes"] // 100,
        "over_budget": floor * 100 > poll["bytes"],
        "measured_bytes": measured["bytes"],
        "poll_bytes": poll["bytes"],
        "timely": measured["timely"],
        "poll_timely": poll["timely"],
    }


def report():
    doc = hour.read(False)
    groups = hour.grade(doc, False)["groups"]
    meta = merchant(doc)
    result = {}
    for key, (arm, n) in hour.run.GROUPS.items():
        if arm not in ("event", "echo"):
            continue
        counts = Counter()
        for i in range(n):
            counts.update(count(hour.expand(doc["devices"][f"{key}-{i}"]), meta))
        result[key] = bound(counts, groups[key], groups[f"poll-{n}"])
    return result


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
