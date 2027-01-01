"""Offline replay of Woo save hooks, late metadata and two Chrome reminders."""

import json
from itertools import pairwise
from pathlib import Path

from . import catch_renew_shelf as shelf

ROOT = Path(__file__).resolve().parents[1]
MODES = ("price", "all", "once", "after", "wait", "reload", "merge")
SKUS = [f"WX-{n}" for n in range(101, 109)]
UNITS = {k: 95000 - 100 * j for j, k in enumerate(SKUS)}
PINS = {
    "partial": "8768ca69adfe0d5f0f803003b01068f4e61b9e86eb40c11bb7ff17df4bc74fd2",
    "total": "3d4906eb8a310190473254221686a2b3a3ee9c119b9fcc65557327d69cb02f67",
}
SOURCES = {
    "research/catch-renew-saves-plan.ko.md": "ed429cc0cdffca25df9670a5427e58713ff9a4d8abe1cceb9d8dde6df590e8d0",
    "tools/offerwatch_renew_saves.js": "ca1a64a8575aa410a6c4c948a1e674cde6ff1c181c1309d0a6fc67fdc86e1410",
    "optional/catch_renew_saves.php": "a4007729d09882097ca5a82e6b318b4731e0e7d90b1a1e4b7401f331d911ff66",
    "optional/catch_renew_saves_live.py": "e448fbfab0c70ef94f97b564179e94ade3d5bcf8e1ada2c2b36243471ab686b4",
    "optional/catch_renew_saves_run.sh": "20a99f678e2b49eacb9c990b6662c732383f22c691799268a5650212c8bd5db7",
    "optional/catch_renew_shelf.py": "961003a30fa5fe153aa63aea108dc75f00483467cddaa46efdb7bd9b07dafba5",
    "optional/catch_renew_shelf_live.py": "cab42de47387f01d7cf587206bc9c93d3e9f202c825c67eb94b9af483a00897a",
    "optional/catch_renew_wake.php": "325ec15dec2bee7031f4538183a69211ceeb8dc526afabcbd0e6616ede46318d",
    "tools/offerwatch_renew_wake.js": "b3f1657f7e902f6aa136ddd87f89803c9ea1aca65074ef325bd1f1d4aba03fd1",
    "examples/renew-shelf/worker.js": "f882aa6445d481d4f761d35edaae2476836ba5bb8d54721a0c6726c487bf3134",
    "examples/renew-shelf/render.js": "4a267a20f95bbd5fc3f197c82ac88f34ad974abe11c4b238a908d089980619e9",
    "optional/catch_renew_relabel.py": "219ef2f982b96f0608a20034fd11b657df0e5323e1514d41272ffa1887d78761",
    "optional/catch_renew_native.php": "bf262aefadc0cdc1029d6ed46bf544edb10bbc6e6a9ea0e559bf0cabe939985e",
}
need, exact, integer = shelf.require, shelf.exact, shelf.integer


def encode(obj):
    return json.dumps(obj, separators=(",", ":"), allow_nan=False).encode("ascii")


def catalog(log, trial):
    exact(len(log), 8)
    expected = {k: [0, 0] for k in SKUS}
    snapshots = []
    last_time = 0
    for j, (i, op, start, stop, proof, items) in enumerate(log):
        exact([i, op], [j // 4, ["reset", "normal", "again", "end"][j % 4]])
        need(integer(start) and integer(stop) and last_time <= start < stop)
        last_time = stop
        b = trial["cases"][i]
        due = b["due"]
        exact(len(proof), 8)
        exact(len(items), 8)
        if op == "reset":
            exact(items, b["previous"])
            if i:
                exact(items, log[j - 1][-1])
            for k, row in zip(SKUS, items, strict=True):
                exact(row[:3], [k, UNITS[k], True])
                need(row[3] < start < due < row[4])
        elif op == "normal":
            exact(items, b["observed"])
            need(start >= due - 5800 and stop <= b["stamp"] < due)
            target = SKUS[2:7] if not i else SKUS[:5]
            for k, row, p, old in zip(SKUS, items, proof, log[j - 1][-1], strict=True):
                if k in target:
                    exact(row, [k, 120000, False, 0, 0])
                    need(integer(p[1]) and start <= p[1] <= stop)
                    expected[k] = [p[1], 120000]
                else:
                    exact(row, old)
        elif op == "again":
            need(start >= due - 1800 and stop <= b["ready"] < due - 300)
            until = due + 9600
            close = items[0][4]
            need(
                integer(close)
                and close % 1000 == 0
                and start // 1000 <= close // 1000 - 180 <= stop // 1000
                and close > until
            )
            for k, row, current in zip(SKUS, items, b["current"], strict=True):
                exact(row, [k, UNITS[k], True, row[3], close])
                need(
                    integer(row[3])
                    and row[3] % 1000 == 0
                    and start // 1000 <= row[3] // 1000 + 1 <= stop // 1000
                )
                exact(current, [*row[:4], until])
            eligible = [
                k
                for k, v in zip(SKUS, b["observed"], strict=True)
                if not v[2] and v[1] > UNITS[k]
            ]
            snapshots.append((eligible, expected.copy(), stop, until, close))
        else:
            exact(items, log[j - 1][-1])
            exact(items, b["normal"])
            need(start >= due + 9600)
        exact(proof, [[k, *expected[k]] for k in SKUS])
    return snapshots


def reply(read, op, payload, answer, start, until):
    size = len(encode(answer))
    exact(read, [op, read[1], payload, size, answer])
    need(integer(read[1]) and start <= read[1] < until)
    return read[1], size


def blank_window(visual):
    key = shelf.digest(visual["blank"])
    [(h, offsets)] = visual["frames"]
    exact(h, key)
    need(all(map(integer, offsets)) and offsets[0] < 0 and offsets[-1] >= 9600)
    gaps = [b - a for a, b in pairwise(offsets)]
    need(min(gaps) > 0 and max(gaps) <= 150)
    return {
        "frames": len(offsets),
        "visible": [],
        "reasons": [],
        "max_gap_ms": max(gaps),
        "unknown": 0,
    }


def mode_score(t, mode, partial, snaps):
    events = iter(t["records"][mode])
    reads = iter(t["reads"][mode])
    armed = next(events)
    times = [b["due"] for b in t["cases"]]
    since = armed[2]["since"]
    exact(armed, ["armed", armed[1], {"times": times, "since": since}])
    need(
        integer(since)
        and integer(armed[1])
        and 0 < since <= armed[1] <= times[0] - 35000
    )
    last = {}
    decisions = []
    for i, (eligible, source, rev, until, end) in enumerate(snaps):
        due = times[i]
        slow = mode in ("wait", "reload", "merge") and i == 1
        pending = (
            (["WX-103", "WX-104", "WX-105", "WX-107", "WX-108"] if partial else SKUS)
            if slow
            else []
        )
        received = {
            k: (
                [0, 0]
                if mode == "price"
                else snaps[0][1][k]
                if k in pending
                else source[k]
            )
            for k in SKUS
        }

        def block(table, missing, rev=rev, until=until, end=end):
            return [
                "obs1",
                rev,
                until,
                missing,
                [[k, UNITS[k], end, *table[k]] for k in SKUS],
            ]

        read, size = reply(next(reads), "read", i, block(received, pending), due, until)
        done = read
        extra = 0
        if pending and mode != "wait":
            data = (
                block(source, [])
                if mode == "reload"
                else ["amend1", rev, until, [[k, *source[k]] for k in pending]]
            )
            done, extra = reply(next(reads), mode, [i, rev], data, done, until)
            received = source
        pool = []
        for k, (stamp, regular) in received.items():
            if mode == "price" or (
                (mode != "wait" or k not in pending)
                and not (mode == "once" and k in last)
                and (since if mode == "all" else last.get(k, since)) < stamp <= rev
                and UNITS[k] < regular
            ):
                pool.append(k)
        chosen = sorted(pool, key=UNITS.get)[:5]
        items = []
        for k in chosen:
            row = next(reads)
            a, b = row[1:3]
            need(integer(a) and integer(b) and done <= a < b < until)
            total = UNITS[k] + 4000
            exact(row, ["quote", a, b, k, 200, [UNITS[k], 4000, total, True]])
            need(total <= 100000)
            items.append([k, total, until])
            done = b
        checked = next(events)
        event = checked[2]["event"]
        t0 = event["time"]
        need(integer(t0) and due <= t0 <= read and type(event["newWorker"]) is bool)
        need(integer(checked[1]) and done <= checked[1] < until)
        base = {"time": t0, "due": due, "newWorker": event["newWorker"], "items": items}
        visual = t["cases"][i]["visual"][mode]
        if chosen:
            shown, accepted, clear = (event[k] for k in ("shown", "accepted", "clear"))
            need(
                all(map(integer, (shown, accepted, clear)))
                and done <= shown <= accepted <= checked[1] < clear
                and shown + 2500 < until
            )
            exact(clear, min(shown + 4000, until - 500))
            base.update(shown=shown, accepted=accepted, clear=clear, state="registered")
            deleted = next(events)
            stop = deleted[2]["time"]
            need(
                integer(stop)
                and integer(deleted[1])
                and clear <= stop <= deleted[1] < until
            )
            exact(
                deleted,
                ["removed", deleted[1], {"phase": i, "time": stop, "removed": True}],
            )
            text = [k[3:] + "/" + str(total) for k, total, _ in items]
            cut = 2 if len(text) > 3 else 1
            exact(
                visual["text"],
                [
                    "WX 배송포함₩ " + " ".join(text[:cut]),
                    " ".join(text[cut:]) or "단품 1개 기준",
                ],
            )
            pixels = shelf.display(visual, chosen, due, until, shown)
        else:
            base.update(state="hold")
            pixels = blank_window(visual)
        exact(checked, ["checked", checked[1], {"phase": i, "event": base}])
        visible = pixels["visible"]
        decisions.append(
            {
                "eligible": eligible,
                "quoted": chosen,
                "hit": [k for k in visible if k in eligible],
                "outside": [k for k in visible if k not in eligible],
                "duplicate": [k for k in visible if k not in eligible and k in last],
                "miss": [k for k in eligible if k not in visible],
                "page": size,
                "extra": extra,
                "pixels": pixels,
                "wake_ms": t0 - due,
                "new_worker": event["newWorker"],
            }
        )
        if chosen:
            last.update({k: accepted for k in chosen})
    exact(list(events), [])
    exact(list(reads), [])
    return {
        "rounds": decisions,
        "requests": 2 + sum(bool(x["extra"]) for x in decisions),
        "bytes": sum(x["page"] + x["extra"] for x in decisions),
        "extra": decisions[1]["extra"],
        **{
            k: sum(len(x[k]) for x in decisions)
            for k in ("quoted", "hit", "outside", "duplicate", "miss")
        },
    }


def validate(doc, group):
    t = doc["trial"]
    need(group in ("partial", "total"))
    exact(t["width"], 380 if group == "partial" else 560)
    exact(t["chrome"], "Google Chrome for Testing 153.0.8010.12")
    exact(t["versions"], shelf.VERSIONS)
    exact([t["sessions"], t["before"], t["after"]], [0, 0, 0])
    exact(len(t["cases"]), 2)
    exact(t["cases"][1]["due"] - t["cases"][0]["due"], 47000)
    for table in (t["reads"], t["records"], *(b["visual"] for b in t["cases"])):
        exact(sorted(table), sorted(MODES))
    facts = catalog(doc["observations"], t)
    summary = {m: mode_score(t, m, group == "partial", facts) for m in MODES}
    checks = sum(s["quoted"] for s in summary.values())
    exact(
        [t["php"], t["callbacks"], t["codes"]],
        [checks, checks * 3, [[200, 200, 201]] * checks],
    )
    runs = [x for s in summary.values() for x in s["rounds"]]
    shots = [x["pixels"] for x in runs]
    windows = [x for x in shots if "duration_ms" in x]
    return {
        "modes": summary,
        "php": checks,
        "frames": sum(x["frames"] for x in shots),
        "max_gap": max(x["max_gap_ms"] for x in shots),
        "unknown": sum(x["unknown"] for x in shots),
        "confirmed": sum(not x["reasons"] for x in windows),
        "blank": len(shots) - len(windows),
        "new_worker": sum(x["new_worker"] for x in runs),
        "duration": shelf.bounds([x["duration_ms"] for x in windows]),
        "margin": shelf.bounds([x["margin_ms"] for x in windows]),
        "wake": shelf.bounds([x["wake_ms"] for x in runs]),
    }


def compact(result):
    return result | {
        "modes": {
            m: {k: v for k, v in r.items() if k != "rounds"}
            for m, r in result["modes"].items()
        }
    }


def verify():
    for name, digest in SOURCES.items():
        shelf.pinned(ROOT / name, digest)
    exact(sorted(PINS), ["partial", "total"])
    return {
        k: validate(
            json.loads(shelf.pinned(shelf.DATA / f"catch-renew-saves-{k}.json", pin)), k
        )
        for k, pin in PINS.items()
    }


if __name__ == "__main__":
    for group, result in verify().items():
        print(group, json.dumps(compact(result)))
