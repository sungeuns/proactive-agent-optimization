"""Verify observed HTTP bytes, recovered state, timestamps and comparison metrics."""

import json
import zlib
from collections import defaultdict
from hashlib import sha256

from tools import offerwatch_renew_compact_codec as codec
from tools import offerwatch_renew_switchboard_server as sw
from tools.offerwatch_renew_watchlist import require, unique

from . import catch_renew_compact_scale_model as model

NAME = "catch-renew-compact-scale.json"
OUT = model.BASE / "results" / NAME
OBS = OUT.parent / "measured" / NAME
PIN = "3cef9078b7ba3f63d7ba10afbf86bf60865b0d2108d6061d1810a4e42b506140"


def observed():
    data = OBS.read_bytes()
    require(sha256(data).hexdigest() == PIN)
    return json.loads(data, object_pairs_hook=unique)


def quantile(values, pct):
    return sorted(values)[(len(values) * pct - 1) // 100]


def packet_bytes(packet, encoder):
    if not encoder:
        return len(packet)
    return len(encoder.compress(packet) + encoder.flush(zlib.Z_SYNC_FLUSH))


def chunk(size):
    return size + len(f"{size:x}") + 4


def whole(page):
    return (
        b"data: "
        + codec.dump(
            {
                "v": 1,
                "at": page.at,
                "items": list(page.items.values()),
                "next": None,
                "more": False,
            }
        )
        + b"\n\n"
    )


def packets(page, seq, old, joining):
    if page is None:
        return {"full": sw.BEAT, "compact": sw.BEAT}, "beat"
    snap = codec.full(seq, page)
    small = snap
    if not joining:
        diff = codec.delta(seq, page, seq - 1, old)
        if len(diff) < len(snap):
            small = diff
    return {
        "full": whole(page),
        "compact": small,
    }, "delta" if small != snap else "snapshot"


def summarize(items):
    by_method = {}
    for key in model.METHODS:
        rows = [
            item
            for stage in items
            for item in stage["clients"]
            if item["method"] == key
        ]
        if not rows:
            continue
        by_method[key] = {
            "frames": len(rows),
            "matched": sum(p["status"] == "matched" for p in rows),
            "gaps": sum(p["status"] == "gap" for p in rows),
            "dropped": sum(p["status"] == "dropped" for p in rows),
            "deltas": sum(p["kind"] == "delta" for p in rows),
            "publisherBody": sum(p["raw"] for p in rows),
            "publisherResponse": sum(
                p["raw"] + 230 * int(p["header"] > 0) for p in rows
            ),
            "clientBody": sum(p["body"] for p in rows),
            "clientResponse": sum(p["response"] for p in rows),
            "lagP50us": quantile([p["lagUs"] for p in rows], 50),
            "lagP95us": quantile([p["lagUs"] for p in rows], 95),
            "decodeP95ns": quantile([p["decodeNs"] for p in rows], 95),
            "maxLagUs": max(p["lagUs"] for p in rows),
        }
    direct = [record for step in items for record in step["direct"]]
    return {
        "originRequests": sum(len(s["origin"]) for s in items),
        "originResponse": sum(v[2] for s in items for v in s["origin"]),
        "directRecoveryReads": len(direct),
        "maxDirectRecoveryUs": max([v[1] for v in direct], default=0),
        "methods": by_method,
    }


def validate_trial(trial, size, reverse, since, stages):
    require(trial["rows"] == size and trial["reverse"] is reverse)
    prices = []
    prior = None
    seq = 0
    encoders = {}
    for i, (stage, step) in enumerate(
        zip(model.plan(size), trial["steps"], strict=True)
    ):
        require(stage == step["stage"])
        joining = stage in ("initial", "return", "repair")
        idle = stage == "idle"
        prices = model.advance(size, stage, prices, i)
        seq += int(stage not in ("idle", "return", "repair"))
        reads = step["origin"]
        require(len(reads) == (0 if idle else 3 if stage == "repair" else 1))
        page = None
        for at, body, length in reads:
            require(type(at) is int and since <= at < since + 480)
            page = model.catalog(prices, since, at)
            source = whole(page)[6:-2]
            require(len(source) == body and len(model.response(source)) == length)
        direct = step["direct"]
        require(len(direct) == (2 if stage == "repair" else 0))
        for size_wire, us in direct:
            require(size_wire == reads[0][2] and type(us) is int and 0 < us < 3_000_000)
        if page is not None and prior:
            require(page.at >= prior.at)
        frame, compact_kind = packets(page, seq, prior, joining)
        expected = [
            (key, k)
            for key, k in model.readers(reverse)
            if model.audience(key, stage, k)
        ]
        require(step["hubHeaders"] == ([230] * len(expected) if joining else []))
        # All clients of a group receive the same frame upstream. Check the
        # per-connection compression state separately across disconnects.
        checksum = {name: zlib.crc32(blob) for name, blob in frame.items()}
        for (key, k), p in zip(expected, step["clients"], strict=True):
            require(p["method"] == key and p["index"] == k)
            require(
                all(
                    type(v) is int and v >= 0
                    for name, v in p.items()
                    if name not in ("method", "kind", "status")
                )
            )
            require(p["lagUs"] > 0 and p["decodeNs"] > 0)
            name = key.split(".")[0]
            gz = key.endswith(".gz")
            kind = "beat" if idle else "full" if name == "full" else compact_kind
            require(p["kind"] == kind)
            require(p["seq"] == (seq if name == "compact" and not idle else 0))
            require(p["at"] == (page.at if page else 0))
            if page:
                require(0 <= p["wallUs"] - page.at * 1_000_000 <= 3_000_000)
            else:
                require(1_000_000 < p["lagUs"] < 4_000_000)
            status = "beat" if idle else "matched"
            if k == 0 and stage == "drop":
                status = "dropped"
            if k == 0 and stage == "next" and name == "compact":
                status = "gap"
            require(p["status"] == status)
            require(p["crc"] == checksum[name] and p["raw"] == len(frame[name]))
            if joining:
                encoders[key, k] = zlib.compressobj(6, wbits=31) if gz else None
            wire = packet_bytes(frame[name], encoders[key, k])
            h = len(model.header(gz)) if joining else 0
            require(
                p["header"] == h
                and p["body"] == wire
                and p["response"] == h + chunk(wire)
            )
        if page:
            prior = page
        stages[stage].append(step)
        if i < len(model.SERIES):
            stages["session"].append(step)
            if i <= 8:
                stages["initialAndSparse"].append(step)


def sensitivity(data):
    # Additional synthetic widths using the two measured 1000-row clocks.
    # No new socket latency is inferred for these post hoc counterfactuals.
    cases = [t for t in data["trials"] if t["rows"] == 1000]
    sweep = {}
    widths = (
        50,
        100,
        150,
        200,
        250,
        300,
        350,
        400,
        440,
        450,
        460,
        470,
        471,
        472,
        473,
        474,
        475,
        476,
        477,
        478,
        480,
        490,
        500,
        550,
        600,
        700,
        800,
        900,
        1000,
    )
    for size, prefix in [*((n, "") for n in widths), (400, "PROMO-WINTER-")]:
        values = {key: 0 for key in model.METHODS}
        for t in cases:
            prices = []
            prev = None
            enc = {
                key: zlib.compressobj(6, wbits=31) if key.endswith(".gz") else None
                for key in model.METHODS
            }
            for i, step in enumerate(t["steps"][:9]):
                prices = model.advance(size, step["stage"], prices, i)
                page = model.catalog(prices, data["since"], step["origin"][0][0])
                if prefix:
                    page = page._replace(
                        items={
                            k: v._replace(sku=prefix + v.sku)
                            for k, v in page.items.items()
                        }
                    )
                frame, _ = packets(page, i + 1, prev, i == 0)
                for key in model.METHODS:
                    length = packet_bytes(frame[key.split(".")[0]], enc[key])
                    if i:
                        values[key] += chunk(length)
                prev = page
        sweep[str(size) + ("-wide" if prefix else "")] = {
            "snapshotBody": len(frame["full"]),
            **values,
        }
    return sweep


def derive(data):
    require(data["dataset"] == "compact-http-gzip-v1")
    require(data["source"] == model.fingerprints())
    require(model.COUNT == 4 and model.SIZES == (1, 100, 1000))
    require(
        model.SERIES == ("initial",) + ("single",) * 8 + ("tenth",) * 4 + ("all",) * 3
    )
    records = {n: defaultdict(list) for n in model.SIZES}
    order = [(n, b) for b in (False, True) for n in model.SIZES]
    for (size, reverse), trial in zip(order, data["trials"], strict=True):
        validate_trial(trial, size, reverse, data["since"], records[size])
    groups = {
        str(n): {k: summarize(stages) for k, stages in phases.items()}
        for n, phases in records.items()
    }
    sweep = sensitivity(data)
    for k in model.METHODS:
        require(
            sweep["1000"][k] * model.COUNT
            == groups["1000"]["single"]["methods"][k]["clientResponse"]
        )
    return {
        "dataset": data["dataset"],
        "python": data["python"],
        "zlib": data["zlib"],
        "runs": 2,
        "clientsPerGroup": 4,
        "groups": groups,
        "counterfactual": sweep,
    }


def check():
    actual = derive(observed())
    expected = json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    require(json.dumps(actual, sort_keys=True) == json.dumps(expected, sort_keys=True))
    return actual


if __name__ == "__main__":
    summary = check()
    print("Observed downstream HTTP responses over two runs, 64 single changes per arm")
    for n, groups in summary["groups"].items():
        print(
            n, {k: v["clientResponse"] for k, v in groups["single"]["methods"].items()}
        )
