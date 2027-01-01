"""Opt-in WooCommerce → loopback HTTPS → private display, with offline audit."""

import base64
import io
import json
import sys
import zlib
from collections import Counter, defaultdict
from functools import partial
from pathlib import Path
from statistics import median
from threading import Event
from unittest.mock import patch

from tools import offerwatch_catch_sync as wire
from tools import offerwatch_catch_sync_client as client
from tools import offerwatch_catch_sync_lab as lab
from tools.sale_times import unique

from . import catch_source_screen as base
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

old, run, rec, SKU, SERIES = base.old, base.run, base.rec, base.SKU, base.SERIES
audit, clock, reply = base.audit, base.clock, base.reply
FILE = ROOT / "results/measured/catch-sync-screen.json"
PLAN = ROOT / "research/catch-sync-screen-plan.ko.md"
PLAN_SHA = "c30c55bdbb10c6d0cf0b81a3083511187d8be97f0ec12e471f2d68f0185f5886"


def sources():
    exact(digest(PLAN.read_bytes()), PLAN_SHA)
    exact(digest(canonical(base.sources())), base.INPUTS)
    collector, _ = Path(__file__).read_bytes().split(b"\n# OFFLINE AUDIT\n")
    return {
        "plan": PLAN_SHA,
        "collector": digest(collector),
        "fixture": base.INPUTS,
        **{
            m.__name__: digest(Path(m.__file__).read_bytes())
            for m in (wire, client, lab, base, audit)
        },
    }


def pull(directory):
    """No merchant object, checksum, catalogue, DB or user data at this boundary."""
    try:
        return client.sync(directory, lab=True)
    except client.FAIL:
        return {"status": "hold"}


def observe(public, records):
    app = wire.application(SERIES, public)

    def serve(env, start):
        length = int(env["CONTENT_LENGTH"])
        need(0 < length <= 512)
        body = env["wsgi.input"].read(length)
        env["wsgi.input"] = io.BytesIO(body)
        response = app(env, start)
        (payload,) = response
        records.append(
            [body.decode("ascii"), base64.b64encode(payload).decode("ascii")]
        )
        return response

    return serve


def attempt(directory, public, records):
    need(not records)
    event = rec(pull, directory)
    if event[1]["status"] != "hold":
        copy = directory / client.COPY
        need(copy != public and copy.read_bytes() == public.read_bytes())
    need(len(records) <= 1)
    return [*event, records.pop() if records else None]


def newcomer(directory, public, watch, records):
    # Register only after the last price has already been processed.
    db = directory.with_suffix(".db")
    result = {"arm": run.event(db, "arm", watch=watch), "steps": []}
    for _ in range(2):
        event = attempt(directory, public, records)
        trial = {"sync": event}
        if event[1]["status"] != "hold":
            trial["clocks"] = []
            trial["consume"] = rec(
                run.consume, db, directory / client.COPY, trial["clocks"]
            )
        result["steps"].append(trial)
    return result


def case(screen, monitor, site, pool, paths, folder, name, ops):
    samples, transfers, records = [], [], []
    device = folder.with_name(name + "-buyer")
    fresh = folder.with_name(name + "-new")
    buyer = device / client.COPY
    public = folder / "public.ndjson"
    private = folder.with_name(name + "-private")
    private.mkdir(mode=0o700)
    db = private / "watch.db"
    consume = run.consume
    enroll = run.event

    def arm(_db, *args, **kwargs):
        return enroll(db, *args, **kwargs)

    def checkout(site, paths, _db, *args):
        return base.checkout(screen, buyer, site, paths, db, *args)

    def receive(_db, path, clocks):
        need(path == public)
        event = attempt(device, public, records)
        transfers.append(event)
        if event[1]["status"] == "hold":
            return reply("hold")
        return consume(db, buyer, clocks)

    with lab.host(SERIES, public, app=observe(public, records)) as service:
        service.trust(device)
        service.trust(fresh)
        started, done = Event(), Event()
        task = monitor.submit(
            old.prior.monitor, {name: (None, screen, 0)}, {name: samples}, started, done
        )
        try:
            need(started.wait(2))
            with (
                patch.object(run, "event", arm),
                patch.object(run, "consume", receive),
                patch.object(run, "checkout", checkout),
            ):
                row = base.run_case(site, pool, paths, folder, name, ops)
            last = row["steps"][-1]
            if "publish" in last:
                row["newcomer"] = newcomer(fresh, public, row["watch"], records)
            old.until(max(last["edit"][1]["at"] + 5050, old.now() + 850))
        finally:
            done.set()
            task.result(timeout=3)
    print(name, [r[1]["status"] for r in transfers], len(samples), flush=True)
    return row | {"transfers": transfers, "samples": samples}


def collect():
    need(FILE.resolve() == FILE and not FILE.exists())
    initial = sources()
    print(digest(canonical(initial)), flush=True)
    with patch.object(base, "case", case):
        doc = base.measure()
    exact(doc["sources"], base.sources())
    exact(sources(), initial)
    late = {
        key: row.pop("newcomer")
        for key, row in doc["cases"].items()
        if "newcomer" in row
    }
    raw = canonical({"sources": initial, "screen": doc, "newcomers": late})
    with FILE.open("xb") as out:
        out.write(raw)
    print(len(raw), digest(raw))


if __name__ == "__main__" and sys.argv[1:] == ["--measure"]:
    collect()
    raise SystemExit

# OFFLINE AUDIT

INPUTS = "cad533ccd9fa9e30fc5e8f9008ada4d958c9999a4a25322dc20bdda98678746f"
PIN = "45ee4a6d004de14bdeb7e34846ed7f88452a26787cf2d974fea3d9c4101f6a6b"


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    need(digest(raw) == PIN and canonical(doc) == raw)
    return doc


def inspect_packet(record, raw, end, offset, seen):
    body, encoded = record
    message = body.encode("ascii")
    request = json.loads(message, object_pairs_hook=unique)
    nonce = request["nonce"]
    need(len(nonce) == 32 and bytes.fromhex(nonce).hex() == nonce and nonce not in seen)
    seen.add(nonce)
    expected = {
        "version": "OfferWatch-Sync-1",
        "profile": "KR-single-no-extras-v1",
        "series": SERIES,
        "offset": offset,
        "prefix": digest(raw[:offset]),
        "nonce": nonce,
    }
    exact(request, expected)
    need(json.dumps(expected, sort_keys=True, separators=(",", ":")) == body)
    envelope = base64.b64decode(encoded, validate=True)
    clock(1, len(message), 512)
    if envelope:
        header, compressed = envelope.split(b"\n", 1)
        clock(1, len(header) + 1, 1024)
        expected.update(size=len(raw), end=end, sha256=digest(raw))
        need(
            header.decode("ascii")
            == json.dumps(expected, sort_keys=True, separators=(",", ":"))
        )
        member = zlib.decompressobj(31)
        suffix = member.decompress(compressed, len(raw) - offset + 1)
        need(member.eof and not member.unused_data and not member.unconsumed_tail)
        need(suffix == raw[offset:])
    return len(message), len(envelope)


def transfer(event, start, step, offset, timings, group, seen):
    a, result, b, record = event
    clock(start, a, b)
    elapsed = b - a
    tally = timings[group]
    tally["ms"].append(elapsed)
    raw = step["journal"].encode("ascii")
    end = step["publish"][1]["end"]
    request, received = 0, 0
    if record is not None:
        request, received = inspect_packet(record, raw, end, offset, seen)
        tally["request_bytes"] += request
        tally["received_bytes"] += received
    if result["status"] == "hold":
        exact(result, {"status": "hold"})
        tally["failures"] += 1
        return None
    expected = {
        "status": "synced" if offset < len(raw) else "unchanged",
        "series": SERIES,
        "end": end,
        "lines": raw.count(b"\n"),
        "bytes": len(raw),
        "sha256": digest(raw),
    }
    clock(20, received)
    exact(result, expected | {"request_bytes": request, "received_bytes": received})
    return [a, expected, b]


source_receive = base.receive


def receive(timings, seen, step, event, offset, i, at, t, stats, keys, name):
    a, reply_body, b = step["consume"]
    clock(t, a, event[0], event[2], b)
    if name == "late" and i == 2:
        clock(step["edit"][1]["at"] + 1600, a)
    receipt = transfer(
        event, a, step, offset, timings, "resume" if offset else "cold", seen
    )
    if receipt is None:
        keys.update(("consume", "clocks"))
        exact(step["clocks"], [])
        exact(reply_body, reply("hold"))
        return b, offset, "hold"
    # Source checks the same canonical journal, local clock sequence and claim.
    projection = {"bytes": len(step["journal"]) - offset, "mirror": receipt}
    return source_receive(step, projection, offset, i, at, t, stats, keys, name)


def probe(row, control, timings, seen):
    final = row["steps"][-1]
    t = max(final[key][2] for key in ("consume", "confirm", "repeat") if key in final)
    exact(sorted(control), ["arm", "steps"])
    t = audit.receipt(control["arm"], t, reply("armed"))
    exact(len(control["steps"]), 2)
    completed = False
    for stage in control["steps"]:
        event = stage["sync"]
        receipt = transfer(
            event,
            t,
            final,
            len(final["journal"]) if completed else 0,
            timings,
            "repeat" if completed else "after_sale",
            seen,
        )
        t = event[2]
        if receipt is None:
            exact(sorted(stage), ["sync"])
            continue
        completed = True
        exact(sorted(stage), ["clocks", "consume", "sync"])
        a, result, b = stage["consume"]
        clock(t, a, *stage["clocks"], b)
        exact(len(stage["clocks"]), 1)
        need(result["status"] in ("waiting", "armed"))
        exact(result, reply(result["status"]))
        t = b
    clock(t, row["samples"][-1][0], row["watch"]["stop"] * 1000 - 1)


def candidates(cases, outcomes):
    """Paired price signals only, before time, consent and price changes."""
    counts = Counter()
    for name, row in cases.items():
        units, totals = [], []
        for step in row["steps"]:
            product = step["products"][1]["products"][SKU]
            unit = audit.product(product, SKU, product["id"], step["edit"][1]["unit"])
            units.append(unit)
            totals.append(unit + step["carts"][SKU][1]["fee"])
        expected = outcomes[name]
        exact(totals, expected["prices"])
        for key, values in (
            ("html", units[::2]),
            ("html_with_fee", totals[::2]),
            ("all_totals", totals),
        ):
            candidate = audit.opportunity(values)
            counts[key] += candidate
            counts[key + "_eligible"] += candidate and expected["eligible"]
    return dict(counts)


def stages(cases, outcomes):
    """Keep the actual publication and quote costs visible beside transport."""
    result = {}
    for name, outcome in outcomes.items():
        if not outcome["eligible"]:
            continue
        row = cases[name]
        final = row["steps"][-1]
        saved = final["edit"][1]["at"]
        stages = result[name] = {"first_ms": outcome["first_ms"]}
        if "publish" in final:
            start, _, stop, _ = row["transfers"][-1]
            post = final["publish"][2]
            stages.update(
                publish_ms=post - saved, wait_ms=start - post, pull_ms=stop - start
            )
        if "fresh" in final:
            first, _, last = final["fresh"]
            stages.update(cart_ms=last - first)
    return result


def grade(doc):
    exact(sorted(doc), ["newcomers", "screen", "sources"])
    exact(doc["sources"], sources())
    exact(digest(canonical(doc["sources"])), INPUTS)
    timings = defaultdict(
        lambda: {"ms": [], "failures": 0, "request_bytes": 0, "received_bytes": 0}
    )
    screen = doc["screen"]
    # Keep the Source screen/grant/consent validators and substitute only admission.
    seen = set()
    with patch.object(base, "receive", partial(receive, timings, seen)):
        result = base.grade(screen)
    cases = screen["cases"]
    controls = {k for k, row in cases.items() if "publish" in row["steps"][-1]}
    exact(sorted(doc["newcomers"]), sorted(controls))
    for name, control in doc["newcomers"].items():
        probe(cases[name], control, timings, seen)
    for values in timings.values():
        values["median_ms"] = median(values["ms"])
        values["attempts"] = len(values["ms"])
    return result | {
        "transport": dict(timings),
        "candidates": candidates(cases, result["cases"]),
        "newcomers": len(controls),
        "verified_requests": len(seen),
        "eligible_stages": stages(cases, result["cases"]),
    }


if __name__ == "__main__":
    need(len(sys.argv) == 1)
    print(json.dumps(grade(read()), indent=2))
