"""Check the SDK transcript, replay both seller histories and grade all five screens."""

import json
import sys
import tempfile
from pathlib import Path

from . import catch_renew_delivery_review as grade
from . import catch_renew_reconnect as trial

run, keeper = trial.run, trial.keeper
need, exact = run.need, run.exact
pack = run.delivery.calendar.pack


def compare(doc, views):
    """Give the session-only reader and the protected reader the same changed export."""
    history = list(views.values())[:3]
    current = views["first"]
    first = trial.panel(history[:2])
    edited = trial.panel(history, edit=True)
    extended = trial.panel([*history, current], edit=True)
    need(not edited.startswith(first) and extended.startswith(edited))
    with tempfile.TemporaryDirectory() as root:
        csv, state = Path(root) / "prices.csv", Path(root) / "published.sqlite"
        csv.write_bytes(first)
        keeper.initialize(csv, state, "Store")
        exact(
            keeper.Session(csv, state, "Store").read(),
            doc["connection"][0]["read"]["text"],
        )
        csv.write_bytes(edited)
        try:
            keeper.Session(csv, state, "Store")
        except ValueError:
            pass
        else:
            raise ValueError("Price history was replaced")
        old = keeper.public.Session(csv)
        exact(old.read(), doc["connection"][2]["read"]["text"])
        csv.write_bytes(extended)
        altered = old.read().encode()
        # A newly provisioned service with no prior prefix has the same blind spot.
        fresh = Path(root) / "new.sqlite"
        keeper.initialize(csv, fresh, "Store")
        need(keeper.Session(csv, fresh, "Store").read().encode() == altered)
        for n, event in enumerate(doc["connection"][3:], start=4):
            csv.write_bytes(trial.panel(list(views.values())[:n]))
            exact(keeper.Session(csv, state, "Store").read(), event["read"]["text"])
    linked = run.delivery.bind(current, altered, store=run.r.STORE, origin_current=True)
    bad = run.r.renew.select(
        linked,
        store=run.r.STORE,
        **run.TRUST,
        now_ms=doc["claimed"],
        watches=run.r.settings(doc["t"])["watches"],
        limit=4,
    )
    actual = set(doc["selected"]["packet"])
    other = set(bad["check"])
    first, second = ("WX-102", "WX-101") if doc["case"] == "B" else ("WX-101", "WX-102")
    need(
        not bad["deferred"] and actual - other == {first} and other - actual == {second}
    )
    return {"missed": first, "outside": second, "check": bad["check"]}


def transport(doc, views):
    exact(doc["transport"], trial.sources())
    version = "2026-07-28" if doc["case"] == "B" else "2025-11-25"
    prefix = [] if doc["case"] == "B" else ["initialize", "notifications/initialized"]
    limits = [min(x["start"] for x in doc[p + "_bills"]) for p in ("early", "late")]
    plan = [
        ("early", 2, limits[0], 1),
        ("hold", 3, limits[1], 0),
        ("changed", 3, limits[1], 1),
        ("first", 4, doc["claimed"], 1),
        ("last", 5, doc["armed_ms"], 2),
        ("reopen", 6, doc["restart_ms"], 3),
    ]
    previous = 0
    samples = list(views.values())
    for event, (phase, n, stop, count) in zip(doc["connection"], plan, strict=True):
        begin, done = run.w.num(event["begin"]), run.w.num(event["done"])
        need(max(previous, samples[n - 1].observed_ms) <= begin <= done <= stop)
        previous = done
        if not count:
            exact(
                event,
                {
                    "phase": "hold",
                    "begin": begin,
                    "done": done,
                    "status": 2,
                    "stdout": 0,
                    "error": "hold\n",
                },
            )
            continue
        old = phase == "changed"
        record = event["read"]
        received = run.w.num(event["received"])
        start, end = run.w.num(record["start"]), run.w.num(record["end"])
        need(begin <= start <= end <= received <= done)
        text = pack(trial.panel(samples[:n], edit=old)).decode()
        if n in (4, 5):
            exact(text, doc["packet" if n == 4 else "packet2"])
        exact(
            event,
            {
                "phase": phase,
                "mode": "old" if old else "new",
                "begin": begin,
                "cold": count == 1,
                "received": received,
                "done": done,
                "read": {
                    "sdk": "2.6.0",
                    "calls": [*prefix, "resources/list"] + ["resources/read"] * count,
                    "version": version,
                    "text": text,
                    "start": start,
                    "end": end,
                },
            },
        )
    first = doc["connection"][3]
    return {
        "protocol": version,
        "cold_ms": first["received"] - first["begin"],
        "armed_ms": doc["armed_ms"] - doc["t"],
        "if_accepted": compare(doc, views),
    }


def verify(rows):
    screens = grade.verify(rows, original=False, report_unknown=True)
    out = {}
    for row in rows:
        case = row["case"]
        out[case] = transport(row, grade.read_views(row)) | {"screens": screens[case]}
    return out


def main(args):
    if args == ["--assemble"]:
        rows = [
            json.loads(
                (trial.ROOT / "artifacts" / f"renew-reconnect-{k}.json").read_bytes()
            )
            for k in run.CASES
        ]
        verify(rows)
        with trial.OUTPUT.open("xb") as f:
            f.write(run.w.encode(rows).encode())
    else:
        need(not args)
    print(json.dumps(verify(json.loads(trial.OUTPUT.read_bytes())), indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
