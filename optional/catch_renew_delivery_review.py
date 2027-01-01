"""Rebuild selections, charges, ledgers and frame grades in a disposable folder."""

import base64
import json
import tempfile
import zlib
from pathlib import Path

from . import catch_renew_delivery as run
from . import catch_renew_review as prior

r, d, w, need, exact = run.r, run.delivery, run.w, run.need, run.exact
SKUS = run.SKUS


def names(*suffixes):
    return ["WX-" + str(n) for n in suffixes]


def phases(case):
    need(case in run.CASES)
    return (
        (names(102, 107), names(103, 106))
        if case == "B"
        else (names(101, 108), names(104, 105))
    )


def read_views(doc):
    t = doc["t"]
    first, second = phases(doc["case"])
    ids = doc["ids"]
    exact(sorted(ids), SKUS)
    exact(doc["early_ids"], {n: ids[n] for n in first})
    exact(doc["late_ids"], {n: ids[n] for n in first + second})
    requests = set()
    previous = 0
    views = {}
    for (tag, offset, regular), row in zip(
        [
            ("initial", -11000, []),
            ("early", -7000, first),
            ("late", -4200, second),
            ("first", 0, []),
            ("last", 0, []),
            ("reopen", 5160, []),
        ],
        doc["log"],
        strict=True,
    ):
        part = doc[tag]
        exact((part["raw"], part["attempts"]), (row["raw"], 1))
        exact((row["state"], row["route"], len(row["origin"])), ("DIRECT", "direct", 1))
        exact(r.study.wire(row, ids, requests), (True, True))
        need(
            max(t + offset, previous)
            <= part["start"]
            <= row["start"]
            <= row["end"]
            <= part["end"]
            < t + offset + 1000
        )
        previous = part["end"]
        view = run.echo.Read(
            r.STORE,
            tuple(sorted(ids.items())),
            part["start"],
            previous,
            1,
            row["raw"].encode(),
        )
        items = run.echo.fare.snapshot(ids, view.raw)
        exact(sorted(items), SKUS)
        for x in w.read(view.raw):
            n = x["sku"]
            need(
                r.renew.EXT not in x["extensions"]
                and x["prices"]["regular_price"] == "120000"
            )
            if n in regular:
                exact(
                    items[n],
                    {"sku": n, "unit": 120000, "fee": None, "status": "no_discount"},
                )
            else:
                correction = offset >= 0 and n in names(101, 102, 105, 106)
                changed = (
                    doc["case"] == "fare"
                    and n == "WX-101"
                    and tag in ("last", "reopen")
                )
                exact(
                    items[n],
                    {
                        "sku": n,
                        "unit": r.prev.unit(n),
                        "fee": 0 if changed else 4000,
                        "status": "timed",
                        "start_ms": t - (3000 if correction else 18000),
                        "end_ms": t + 10000,
                    },
                )
        if offset < 0:
            hi = t + {"initial": -8300, "early": -5500, "late": -2750}[tag]
            prior.check_items(
                doc,
                items,
                tag + "_bills",
                [n for n in SKUS if n not in regular],
                previous,
                hi,
            )
        views[tag] = view
    return views


def decisions(doc, views, *, report_unknown=False):
    t = doc["t"]
    early, late = phases(doc["case"])
    truth = sorted(early + late)
    history = [views[k] for k in ("initial", "early", "late")]
    a, b, c = [views[k] for k in ("first", "last", "reopen")]
    sel, body = run.candidates(doc, history, a)
    exact(body, doc["visible"])
    expected = {
        "html": names(108, 107, 106, 105),
        "date": names(106, 105, 102, 101),
        "markup": truth[::-1],
        "local": truth[::-1],
        "probe": early[::-1],
    }
    exact(sel, expected)
    exact(doc["selected"], expected | {"packet": truth[::-1]})
    packet, second, third = (run.packet([*history, x]) for x in (a, b, c))
    exact((doc["packet"], doc["packet2"]), (packet.decode(), second.decode()))
    exact(d.calendar.inspect(packet, t - 12000, t)["check"], truth)
    exact(d.calendar.inspect(packet, t - 5500, t)["check"], late)
    need(t - 2750 <= doc["html_ms"][0] <= doc["html_ms"][1] < t)
    need(
        a.observed_ms <= doc["claimed"] <= b.requested_ms
        and b.observed_ms <= doc["now"] <= doc["armed_ms"] < t + 1000
    )
    prior.check_items(doc, None, "bills", SKUS, doc["claimed"], b.requested_ms)
    for name, bill in zip(SKUS, doc["bills"], strict=True):
        exact(
            doc["entries"][name],
            {
                "bill": run.live.quote(bill),
                "verified": {
                    "status": "verified",
                    "sku": name,
                    "total": bill["total"],
                    "until_ms": t + 5901,
                    "announced_end_ms": None,
                },
                "guard": {"status": "current", "until_ms": t + 5901},
            },
        )
    common = r.renew.private.review_selected(
        b, store=r.STORE, entries=doc["entries"], now_ms=doc["now"], **run.TRUST
    )
    exact(common, doc["common"])
    shock = doc["case"] == "fare"
    if shock:
        need(
            max(row["end"] for row in doc["bills"])
            <= doc["change_ms"]
            <= b.requested_ms
        )
    else:
        need("change_ms" not in doc)
    for n, bill in zip(SKUS, doc["oracle"], strict=True):
        r.shop.receipt(
            bill,
            n,
            r.prev.unit(n),
            95000 if shock else 96000,
            doc["armed_ms"],
            t + 3000,
        )
        need((common[n]["status"] == "matched") == (not shock or n != "WX-101"))
    with tempfile.TemporaryDirectory() as root:
        db = Path(root) / "watch.db"

        def at(stamp):
            return run.BASE | {"clock": lambda: stamp}

        exact(
            d.open_watch(
                db,
                approved=doc["ids"],
                watches=r.settings(t)["watches"],
                until_ms=t + 10000,
                consent=True,
                kr_single=True,
                **at(t - 12000),
            ),
            doc["opened"],
        )
        selection = d.claim(db, a, packet, limit=4, **at(doc["claimed"]), **run.TRUST)
        token = selection["ticket"]
        exact(selection["check"], truth[::-1])
        exact(selection["deferred"], [])
        armed = d.arm(
            db,
            a,
            packet,
            b,
            second,
            entries={n: doc["entries"][n] for n in truth},
            ticket=token,
            **at(doc["armed_ms"]),
            **run.TRUST,
        )
        exact(armed, doc["armed"])
        frames = json.loads(
            zlib.decompress(base64.b64decode(doc["frames"], validate=True))
        )
        report = grade(doc, frames, truth, report_unknown=report_unknown)
        receipts = run.evidence(frames, armed, t)
        exact(receipts, doc["receipts"])
        for n in truth[::-1]:
            if n in receipts:
                start = frames[n]["packet"]["sends"][0][0]
                need(d.once(db, sku=n, ticket=token, consent=True, **at(start)))
        completed = d.finish(
            db, ticket=token, receipts=receipts, consent=True, **at(doc["completed_ms"])
        )
        exact(completed, doc["completed"])
        exact(completed, {"pending": False, "blocked": 0, "confirmed": 4 - int(shock)})
        need(
            t + 5160
            <= doc["completed_ms"]
            <= c.requested_ms
            <= c.observed_ms
            <= doc["restart_ms"]
            < t + 6000
        )
        fresh = d.claim(db, c, third, limit=4, **at(doc["restart_ms"]), **run.TRUST)
        exact(fresh["check"], names(101) if shock else [])
        fresh.pop("ticket")
        exact(fresh, doc["restart"])
        exact(d.cancel(db, **at(doc["restart_ms"])), doc["cancel"])
    return report


def grade(doc, frames, truth, *, report_unknown=False):
    t = doc["t"]
    exact(
        r.lab.digest(w.encode(doc["templates"]).encode()),
        "8cab36f7194471ff14d50c98091a3ed2ab943e19f23f8d3f6e571f2c6a752a15",
    )
    exact(sorted(frames), SKUS)
    need(
        set(doc["images"])
        == {v for item in doc["templates"].values() for v in item.values()}
    )
    for key, encoded in doc["images"].items():
        exact(
            r.lab.digest(zlib.decompress(base64.b64decode(encoded, validate=True))), key
        )
    report = {}
    for mode in run.MODES:
        seen = []
        unknown = {}
        delays = []
        durations = []
        gaps = []
        for name, bill in zip(SKUS, doc["oracle"], strict=True):
            exact(sorted(frames[name]), sorted(run.MODES))
            row = frames[name][mode]
            q = r.screen.grade(row, t, t + 5000)
            need(q["covered"] and not q["wrong"])
            if q["unknown"]:
                need(report_unknown)
                unknown[name] = q["unknown"]
            gaps.append(q["gap_ms"])
            chosen = name in doc["selected"][mode]
            decision = doc["armed" if mode == "packet" else "common"].get(name, {})
            if not chosen or decision.get("status") != "matched":
                need(not q["shown"] and not q["sends"])
                continue
            need(
                q["timely"]
                and q["first_ms"] < 1000
                and decision["total"] == bill["total"]
            )
            begin, _, end = row["sends"][0]
            need(
                doc["armed_ms"] <= begin < decision["start_before_ms"]
                and end <= bill["start"]
            )
            if name in unknown:
                continue
            seen.append(name)
            delays.append(q["first_ms"])
            durations.append(q["ms"])
        hit = len(set(seen).intersection(truth))
        report[mode] = {
            "selected": len(doc["selected"][mode]),
            "hit": hit,
            "missed": len(truth) - hit,
            "outside": len(seen) - hit,
            "held": sum(
                doc["armed" if mode == "packet" else "common"][n]["status"] != "matched"
                for n in doc["selected"][mode]
            ),
            "delay": [min(delays), max(delays)],
            "dwell": [min(durations), max(durations)],
            "gap": max(gaps),
        }
        if unknown:
            report[mode]["unconfirmed"] = unknown
    return report


def original_sources():
    """Recover only the original source fingerprint. Replay always runs the fixed code."""
    sources = run.sources()
    content = Path(d.__file__).read_bytes()
    patch = (
        b"            # A shorter offer can expire between observation and reservation.\n"
        b'            watches={name: s["watches"][name] for name in p["names"]},'
    )
    need(content.count(patch) == 1)
    before = content.replace(patch, b"            watches=_watching(s),")
    exact(
        run.lab.digest(before),
        "7804bc43819a21f25c61726a34cd3bd65c1bb52930c89454898efcfe82193e22",
    )
    exact(sources["files"][4], run.lab.digest(content))
    sources["files"][4] = run.lab.digest(before)
    return sources


def verify_one(doc, *, original=True, report_unknown=False):
    exact(doc["sources"], original_sources() if original else run.sources())
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0)
    t = w.num(doc["t"])
    for tag, edge, offset, begin, end in [
        ("activated", "start", -18000, -16800, -12000),
        ("closed", "end", 10000, 10500, 16000),
    ]:
        for n, event in zip(SKUS, doc[tag], strict=True):
            exact(
                event, {"sku": n, "edge": edge, "due_ms": t + offset, "at": event["at"]}
            )
            need(t + begin <= event["at"] < t + end)
    return decisions(doc, read_views(doc), report_unknown=report_unknown)


def verify(data, *, original=True, report_unknown=False):
    reports = {}
    previous = 0
    for name, row in zip(run.CASES, data, strict=True):
        need(row["case"] == name and row["t"] > previous)
        previous = row["t"]
        reports[name] = verify_one(
            row, original=original, report_unknown=report_unknown
        )
    return reports
