"""Reconstruct origin prices and three seller bodies, then score all six desktop lanes."""

import base64
import csv
import io
import itertools
import json
import sys
import zlib
from datetime import UTC, datetime
from unittest.mock import patch

from . import catch_renew_delivery_review as grade
from . import catch_renew_relay as lab

run, need, exact = lab.run, lab.need, lab.run.exact
num = run.w.num


def frames(doc):
    return json.loads(zlib.decompress(base64.b64decode(doc["frames"], validate=True)))


def publications(doc):
    exact(doc["relay_sources"], lab.sources())
    views = list(grade.read_views(doc).values())
    order = lab.METHODS[::-1] if doc["case"] == "B" else lab.METHODS
    body = doc["relay"]
    costs = body["cost"]
    exact(sorted(costs), sorted(lab.METHODS))
    previous = 0
    for i, (kind, record) in enumerate(
        zip((*order, "active", "active"), body["records"], strict=True)
    ):
        name, built, start, end, size, text = record
        exact(kind, name)
        ix = max(0, i - 2)
        current = views[3 + ix]
        csv_data = lab.prev.panel(views[:3] + [current])
        expected = lab.publish(csv_data, name)
        exact(expected.decode(), text)
        exact(size, len(lab.wire.packed(expected)))
        limit = (doc["claimed"], doc["armed_ms"], doc["restart_ms"])[ix]
        need(
            max(previous, current.observed_ms)
            <= num(built)
            <= num(start)
            <= num(end)
            <= limit
        )
        previous = end
        if name == "latest":
            need(ix == 0)
            exact([p[0] for p in json.loads(text)[4]], grade.phases(doc["case"])[1])
        elif name == "active":
            rec = lab.digest.restore(
                expected, store=lab.STORE, sample=lab.current(current)
            )
            need(rec == run.packet(views[:3] + [current]))
            if ix < 2:
                exact(doc["packet" if not ix else "packet2"], rec.decode())
    for name, stats in costs.items():
        exact(
            sorted(stats),
            sorted(["rx", "tx", "bytes", "connections", "check", "revision"]),
        )
        need(num(stats["tx"]) > sum(r[4] for r in body["records"] if r[0] == name))
        need(num(stats["rx"]) > 0)
        exact(stats["rx"] + stats["tx"], stats["bytes"])
        exact(
            [stats["connections"], stats["revision"], stats["check"]],
            [1, 0, 3 if name == "active" else 1],
        )


def verify_one(doc):
    publications(doc)
    early, late = grade.phases(doc["case"])
    exact(doc["selected"]["latest"], late[::-1])
    recorded = frames(doc)
    with patch.object(run, "MODES", lab.MODES):
        scores = grade.grade(doc, recorded, sorted(early + late), report_unknown=True)
    # The original verifier has a fixed five-lane schema. Recheck that exact
    # projection, including the persistent private ledger and the six reads.
    inner = {
        sku: {k: v for k, v in items.items() if k != "latest"}
        for sku, items in recorded.items()
    }
    reduced = doc | {
        "frames": base64.b64encode(
            zlib.compress(run.w.encode(inner).encode())
        ).decode(),
        "selected": {k: v for k, v in doc["selected"].items() if k != "latest"},
    }
    previous = grade.verify_one(reduced, original=False, report_unknown=True)
    exact(previous, {k: scores[k] for k in run.MODES})
    return scores


def verify(docs):
    exact([doc["case"] for doc in docs], list(run.CASES))
    need(all(a["t"] + 10000 < b["t"] for a, b in itertools.pairwise(docs)))
    return {doc["case"]: verify_one(doc) for doc in docs}


def stamp(ms):
    return (
        datetime.fromtimestamp(ms / 1000, UTC)
        .isoformat(timespec="milliseconds")
        .replace("+00:00", "Z")
    )


def ledger(docs):
    """For the short-window history auditor. Mark ambiguous frames, including silent ones."""
    verify(docs)
    out = io.StringIO()
    fields = (
        (lab.ROOT / "pilot/observations.csv").read_text().splitlines()[0].split(",")
    )
    writer = csv.DictWriter(out, fieldnames=fields, lineterminator="\n")
    writer.writeheader()
    for doc in docs:
        t = doc["t"]
        rows = frames(doc)
        early, late = grade.phases(doc["case"])
        published = next(r for r in doc["relay"]["records"] if r[0] == "active")
        for bill in doc["oracle"]:
            sku = bill["sku"]
            pair = f"{doc['case']}-{sku}"
            for arm, lane in (("A", "html"), ("B", "packet")):
                row = rows[sku][lane]
                status = (
                    "unknown"
                    if row["unknown"]
                    else "received"
                    if row["runs"]
                    else "silent"
                )
                got = status == "received"
                writer.writerow(
                    {
                        "run_id": pair + "-" + arm,
                        "pair_id": pair,
                        "arm": arm,
                        "intent": "watch",
                        "consent_mode": "watch",
                        "platform": "local-lab",
                        "version": "1",
                        "region": "KR",
                        "truth_start_utc": stamp(t),
                        "truth_end_utc": stamp(t + 10000),
                        "scheduled_at_utc": stamp(t),
                        "visible_at_utc": stamp(doc["html_ms"][1]),
                        "feed_at_utc": stamp(published[2]) if arm == "B" else "",
                        "read_at_utc": stamp(
                            published[3] if arm == "B" else doc["first"]["end"]
                        ),
                        "sent_at_utc": stamp(row["sends"][0][0])
                        if row["sends"]
                        else "",
                        "received_at_utc": stamp(row["first"]) if got else "",
                        "sku": sku,
                        "expected_total_krw": bill["total"],
                        "observed_sku": sku if got else "",
                        "observed_total_krw": bill["total"] if got else "",
                        "stock": "true",
                        "qualifies": str(sku in early + late).lower(),
                        "evidence_status": status,
                        "notes_code": "isolated",
                    }
                )
    return out.getvalue().encode("ascii")


def main(args):
    if args == ["--assemble"]:
        docs = [
            json.loads((lab.FOLDER / f"renew-relay-{k}.json").read_bytes())
            for k in run.CASES
        ]
        verify(docs)
        with lab.OUTPUT.open("xb") as f:
            f.write(run.w.encode(docs).encode())
    elif args == ["--csv"]:
        sys.stdout.buffer.write(ledger(json.loads(lab.OUTPUT.read_bytes())))
        return
    else:
        need(not args)
    print(json.dumps(verify(json.loads(lab.OUTPUT.read_bytes())), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
