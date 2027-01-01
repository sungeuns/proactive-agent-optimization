"""Audit the two isolated Reopen trials without starting a desktop or seller."""

import argparse
import hashlib
import json
import re
from datetime import UTC, datetime
from itertools import chain, pairwise
from pathlib import Path

from . import catch_renew_reopen_app as build

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-reopen.json"
PIN = "0702202f69bd8fb91041201985169d7f7a44b29d45d40e66b3baf53a9a6b647f"
MODES = (
    "stop",
    "html",
    "offers",
    "last",
    "text",
    "marked",
    "carry",
    "once",
    "wait",
    "scout",
)
SCENES = (
    "early",
    "late",
    "offline",
    "fee",
    "first",
    "overdue",
    "split",
    "repeat",
    "held",
    "dearer",
    "silent",
    "missing",
    "revoked",
    "blocked",
)
POSITIVE = SCENES[:7]
FIELDS = ("expected", "hit", "wrong", "reads", "bytes", "cart", "samples", "ack", "ms")
CAP = 100000
HEADER = "shop,sku,zone,revision,observed_ms,unit_krw,shipping_krw,available,until_ms\n"


def need(value):
    if not value:
        raise ValueError("Inconsistent Reopen trial")


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def sources():
    # Only the application and this execution path. Later observers have their
    # own inputs and are not dependencies of these two recordings.
    names = (
        *build.FILES,
        "research/catch-renew-reopen-plan.ko.md",
        "optional/catch_renew_reopen_run.sh",
        "optional/catch_renew_reopen_app.py",
        "optional/catch_renew_reopen_cases.py",
        "optional/catch_renew_reopen_live.py",
        "optional/catch_renew_sentry_live.py",
        "optional/catch_renew_fanout_live.py",
        "optional/catch_renew_runner_cases.py",
        "optional/catch_renew_runner_live.py",
        "optional/catch_renew_show_live.py",
        "optional/native_display.py",
        "optional/catch_renew_capture_live.py",
        "optional/catch_renew_capture.php",
        "optional/catch_renew_clerk.php",
        "tools/offerwatch_renew_capture.php",
        "optional/woo/bootstrap.php",
        "optional/woo/patch.php",
        "optional/woo/runtime.py",
    )
    return {name: sha((ROOT / name).read_bytes()) for name in names}


def raw_hashes(trial):
    return {
        "trial": sha(json.dumps(trial).encode()),
        "scenes": {
            case["scene"]: sha(json.dumps(case).encode()) for case in trial["cases"]
        },
    }


def capture(folders):
    trials = []
    for folder in folders:
        content = (Path(folder) / "trial.json").read_bytes()
        trial = json.loads(content)
        need(content == json.dumps(trial).encode())
        for case in trial["cases"]:
            need(case["scene"] in SCENES)
            raw = (Path(folder) / (case["scene"] + ".json")).read_bytes()
            need(raw == json.dumps(case).encode())
        trials.append(trial)
    return {"inputs": sources(), "raw": [raw_hashes(d) for d in trials], "main": trials}


def path(scene):
    # Reconstruct this delivery zone directly from the experimental conditions.
    low = (95000, 4000, True)
    high = (100000, 4000, True)
    normal = (96000, 4000, True)
    fee = (96000, 4001, True)
    start = high if scene == "first" else low
    mid = {
        "fee": fee,
        "repeat": (95000, 3000, True),
        "first": (95000, 3000, True),
        "held": (96000, 9000, False),
        "split": (99000, 1001, True),
    }.get(scene, high)
    last = {"dearer": fee, "blocked": (96000, 4000, False)}.get(scene, normal)
    return [start, mid, normal] + ([] if scene == "missing" else [last])


def cart(g, state):
    u, f, ok = state
    need(set(g) == {"begin", "start", "finish", "counts", "public", "cart"})
    need(g["begin"] <= g["start"] <= g["finish"])
    need(g["counts"] == [1, 1, int(not ok)] and g["public"] == [u, True, True])
    need(g["cart"] == ([201, u, f, u + f] if ok else [400]))
    return u + f if ok else None


def history(rows, kind):
    # A prior available total is useful iff every later prior total is lower.
    prior = rows[:-1]
    if kind == "last":
        return [r[:4] for r in prior[-1:] if r[4]]
    if kind not in ("text", "marked"):
        return []
    return [
        r[:4]
        for i, r in enumerate(prior)
        if r[4] and all(not y[4] or y[2] + y[3] < r[2] + r[3] for y in prior[i + 1 :])
    ]


def pack(obj):
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False)


def document(rows, profile):
    """Rebuild the exact declared evidence, independent of the Reopen client."""
    rev, t, u, f, ok, end = rows[-1]
    kind = "text" if profile == "last" else profile
    past = history(rows, profile)
    raw = (
        f'<article data-store="PocketLab"><h2>CL-101</h2><p>KR 63122 · KRW {u} + {f}</p>'
        f"<p>Can add one {int(ok)}</p><time>{end}</time>"
    )
    if kind == "text":
        raw += "".join(
            f"<p>Revision {n} at {at} · KRW {price} + {fee}</p>"
            for n, at, price, fee in past
        )
    raw += "</article>"
    if kind in ("offers", "marked"):
        stamp = (
            datetime.fromtimestamp(end // 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S")
            + f".{end % 1000:03d}Z"
        )
        product = {
            "@context": "https://schema.org",
            "@type": "Product",
            "sku": "CL-101",
            "offers": {
                "@type": "Offer",
                "price": str(u),
                "priceCurrency": "KRW",
                "availability": "https://schema.org/"
                + ("InStock" if ok else "OutOfStock"),
                "validThrough": stamp,
                "shippingDetails": {
                    "@type": "OfferShippingDetails",
                    "shippingDestination": {
                        "@type": "DefinedRegion",
                        "addressCountry": "KR",
                        "postalCode": "63122",
                    },
                    "shippingRate": {
                        "@type": "MonetaryAmount",
                        "value": str(f),
                        "currency": "KRW",
                    },
                },
            },
        }
        if kind == "marked":
            product["additionalProperty"] = [
                {
                    "@type": "PropertyValue",
                    "name": "OfferWatch delivered history",
                    "value": pack(past),
                }
            ]
        raw += '<script type="application/ld+json">' + pack(product) + "</script>"
    return {"revision": rev, "format": kind, "time": t, "body": raw}


def evidence(c, head, prefix, previous):
    scene = c["scene"]
    states = path(scene)
    cut = c["cut"]
    fixed = {
        "scene",
        "head",
        "lanes",
        "templates",
        "steps",
        "pages",
        "cut",
        "start",
        "done",
        "truth",
        "final",
    }
    need(fixed <= set(c) <= fixed | {"miss", "published", "guest"})
    need(c["head"] == head and len(c["steps"]) == len(states))
    rows = []
    for i, ((edit, r), (u, f, ok)) in enumerate(
        zip(c["steps"], states, strict=True), 1
    ):
        t = r[1]
        need(type(t) is int and type(edit) is int and previous < edit <= t)
        need(r == [head + i, t, u, f, ok, t + 30000] and r[4] is ok)
        prefix += (
            f"PocketLab,CL-101,63122,{head + i},{t},{u},{f},{int(ok)},{t + 30000}\n"
        )
        previous = t
        rows.append(r.copy())
    need(c["final"] == prefix and rows[2][1] <= cut - 940)
    need(("published" in c) == (scene != "missing"))
    need(("miss" in c) == (scene == "silent"))
    rows[2][5] = cut
    if scene != "missing":
        published = c["published"]
        need(rows[3][1] <= published <= c["start"])
        if scene == "late":
            need(cut <= c["steps"][-1][0] <= published < cut + 800)
        elif scene == "overdue":
            need(cut + 800 <= c["steps"][-1][0])
        else:
            need(published < cut)
        if scene == "silent":
            need(rows[3][1] < c["miss"] < published)
        rows[3][5] = cut + 5000
    need(cut + 800 <= c["start"] < c["done"] < cut + 5000)
    truth = (96000, 4001, True) if scene == "silent" else states[-1]
    need(c["done"] <= c["truth"]["begin"])
    total = cart(c["truth"], truth)
    if "guest" in c:
        need(cut + 800 <= c["guest"]["begin"] <= c["guest"]["finish"] <= c["start"])
        need(cart(c["guest"], truth) == total)
    expected = bool(
        scene != "revoked"
        and len(rows) == 4
        and total == CAP
        and any(ok and u + f > CAP for u, f, ok in states[:-1])
    )
    need(expected == (scene in POSITIVE))
    return rows, prefix, expected


def calibration(templates, revision, by_card, by_hash):
    need(len(templates) == len(MODES))
    for mapping in templates:
        need(sorted(mapping.values()) == ["blank", "expected", "item", "old", "wrong"])
        for digest, label in mapping.items():
            need(re.fullmatch("[0-9a-f]{64}", digest))
            card = (
                ("expected", revision - 1)
                if label == "old"
                else (label, 0 if label == "blank" else revision)
            )
            need(
                by_card.setdefault(card, digest) == digest
                and by_hash.setdefault(digest, card) == card
            )


def visits(mode, scene):
    if mode == "scout":
        yield "remember", 2, "html", None
    profile = "marked" if mode in ("carry", "once", "wait", "stop") else "html"
    yield "defer", 3, profile, None
    if mode == "stop" or scene == "revoked":
        return
    kind = mode if mode in ("offers", "text", "marked", "last") else "html"
    if mode != "wait":
        first = 3 if scene in ("late", "overdue", "missing") else 4
        yield "refresh", first, kind, False
        if first == 4 or mode == "once":
            return
    yield "refresh", 3 if scene in ("overdue", "missing") else 4, kind, True


def decide(memory):
    _, _, u, f, ok, _ = memory[max(memory)]
    if not ok or u + f > CAP:
        return "skip"
    if any(r[4] and r[2] + r[3] > CAP for r in memory.values()):
        return "ask"
    return "skip" if len(memory) == 4 else "incomplete"


def calls(c, x, rows, documents, *, save_same=False):
    scene = c["scene"]
    cut = c["cut"]
    mode = x["mode"]
    need(x["crash"] == -9)
    boot = "revoked" if scene == "revoked" else "due" if scene == "offline" else "wait"
    need(x["boot"] == boot)
    if scene == "offline":
        need(cut + 350 <= x["restart"] < cut + 800)
    else:
        need(x["restart"] < cut)
    memory = {rows[0][0]: rows[0]}
    status = "revoked" if scene == "revoked" else "due"
    size = 0
    schedule = list(visits(mode, scene))
    need(len(x["calls"]) == len(schedule))
    prior = rows[1][1]
    for call, (op, count, kind, second) in zip(x["calls"], schedule, strict=True):
        begin, action, ref, out, end = call
        row = rows[count - 1]
        need(action == op and ref == f"{row[0]}-{kind}")
        need(prior <= begin <= end <= c["start"] and row[1] <= begin)
        prior = end
        if ref not in documents:
            documents[ref] = document(rows[:count], kind)
            need(documents[ref] == c["pages"][ref])
        size += len(documents[ref]["body"].encode("utf-8"))
        # Re-reading the expired base can set a retry but the existing receiver
        # does not commit newly attached historical rows on this particular path.
        if save_same or not (op == "refresh" and count == 3):
            for n, *_ in history(rows[:count], kind):
                memory[n] = rows[n - rows[0][0]]
            memory[row[0]] = row
        if op == "remember":
            need(out == "stored" and end <= c["steps"][2][0])
        elif op == "defer":
            need(
                cut - 940 <= begin <= end < cut
                and out == "wait"
                and end <= x["restart"]
            )
            if len(rows) == 4:
                need(end <= c["steps"][3][0])
        else:
            need(x["restart"] <= begin and cut <= begin)
            need(begin >= cut + 800 if second else end < cut + 800)
            if count == 3:
                need(scene == "missing" or end <= c["steps"][3][0])
                need(out == ("closed" if second else "wait"))
                status = "closed" if second else "due"
            else:
                need(c["published"] <= begin and out == decide(memory))
                status = out
    return status, size


def lane(c, x, rep, rows, expected, documents, *, save_same=False):
    status, size = calls(c, x, rows, documents, save_same=save_same)
    cut = c["cut"]
    ask = status == "ask"
    ready = ask and c["guest"]["cart"] == [201, 96000, 4000, CAP]
    required = {
        "mode",
        "calls",
        "frames",
        "crash",
        "boot",
        "restart",
        "claim",
        "after",
        "after_due",
    }
    if ask:
        required.add("cart")
    if ready:
        required.update(
            ("card", "send", "close", "done", "ack", "evidence", "duplicate")
        )
    need(set(x) == required)
    if ask:
        need(x["cart"] == ("ready" if ready else "skip"))
        need(x["calls"][-1][-1] <= c["guest"]["begin"])
    need(x["claim"] == ("claimed" if ready else "empty") and x["after"] == "empty")
    frames = x["frames"]
    need(
        [label for label, _ in frames]
        == (["blank", "expected", "blank"] if ready else ["blank"])
    )
    need(all(ts for _, ts in frames))
    stamps = [t for _, ts in frames for t in ts]
    need(
        all(type(t) is int for t in stamps) and all(a < b for a, b in pairwise(stamps))
    )
    need(c["start"] <= stamps[0] < stamps[-1] <= c["done"])
    elapsed = None
    if ready:
        revision = rows[-1][0]
        need(
            x["card"]
            == {
                "status": "ready",
                "revision": revision,
                "sku": "CL-101",
                "total": CAP,
                "currency": "KRW",
                "until": cut + 5000,
            }
        )
        points = frames[1][1]
        need(
            stamps[0]
            <= x["send"]
            <= points[0]
            < points[-1]
            <= x["close"]
            <= stamps[-1]
            <= x["done"]
            <= c["done"]
        )
        gap = max(b - a for a, b in pairwise(points))
        need(points[-1] - points[0] >= 1000 and gap <= 150)
        need(x["ack"] == "confirmed" and x["duplicate"] == "empty")
        need(x["evidence"] == [points[0], points[-1], len(points), gap, revision])
        elapsed = x["done"] - cut
    after = "empty" if ready else status if status in ("due", "revoked") else "closed"
    need(x["after_due"] == after)
    return {
        "rep": rep,
        "scene": c["scene"],
        "mode": x["mode"],
        "expected": int(expected),
        "hit": int(ready and expected),
        "wrong": int(ready and not expected),
        "reads": len(x["calls"]),
        "bytes": size,
        "cart": int(ask),
        "samples": len(stamps),
        "ack": int(ready),
        "ms": elapsed,
    }


def ordering(c):
    # One coordinator sampled screens serially each pass and initiated the
    # second round only after all first-round requests had returned.
    clocks = [[t for _, ts in x["frames"] for t in ts] for x in c["lanes"]]
    ordered = chain.from_iterable(zip(*clocks, strict=True))
    need(all(a <= b for a, b in pairwise(ordered)))
    restarts = [x["restart"] for x in c["lanes"]]
    need(restarts == sorted(restarts))
    if c["scene"] not in ("late", "overdue", "missing"):
        need(c["published"] <= restarts[0])
    schedule = [[], [], [], []]
    for x in c["lanes"]:
        for t, op, _, _, u in x["calls"]:
            index = {"remember": 0, "defer": 1, "refresh": 2 + (t >= c["cut"] + 800)}[
                op
            ]
            schedule[index].append((t, u))
    prior = 0
    for stage, actions in enumerate(schedule):
        for t, u in actions:
            need(prior <= t <= u)
            prior = u
        if stage == 1:
            need(prior <= restarts[0])
            prior = restarts[-1]
    need(prior <= c.get("guest", {}).get("begin", c["start"]))


def audit(record):
    need(set(record) == {"inputs", "main", "raw"})
    need(
        record["inputs"] == sources() and len(record["main"]) == len(record["raw"]) == 2
    )
    app = sha(build.package())
    by_card, by_hash = {}, {}
    output = []
    for rep, d in enumerate(record["main"]):
        need(set(d) == {"rep", "app", "versions", "initial", "end", "cases"})
        need(type(d["rep"]) is int and d["rep"] == rep and d["app"] == app)
        need(
            d["versions"]
            == {
                "wordpress": "7.2",
                "woocommerce": "11.4.1",
                "php": "8.5.4",
                "database": "11.8.6",
                "timezone": "Asia/Seoul",
                "db_schema": "11.4.1",
            }
        )
        need(d["initial"] == [1, 1, 0] and d["end"] == [0, 0, 0])
        scenes = SCENES[::-1] if rep else SCENES
        need(tuple(c["scene"] for c in d["cases"]) == scenes)
        head, prefix, previous = 0, HEADER, 0
        for index, c in enumerate(d["cases"]):
            rows, prefix, expected = evidence(c, head, prefix, previous)
            calibration(c["templates"], head + 4, by_card, by_hash)
            need(len(c["lanes"]) == len(MODES))
            docs = {}
            active = []
            for slot, x in enumerate(c["lanes"]):
                need(x["mode"] == MODES[(slot + index + 3 * rep) % len(MODES)])
                active.append(lane(c, x, rep, rows, expected, docs))
            need(
                docs == c["pages"]
                and bool(sum(r["cart"] for r in active)) == ("guest" in c)
            )
            need(len({r["samples"] for r in active}) == 1)
            ordering(c)
            head += len(rows)
            previous = c["truth"]["finish"]
            output.extend(active)
        need(record["raw"][rep] == raw_hashes(d))
    return output


def totals(rows):
    return {
        mode: {
            field: sum(r[field] or 0 for r in rows if r["mode"] == mode)
            for field in FIELDS
        }
        for mode in MODES
    }


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare",
        nargs=2,
        type=Path,
        metavar=("REP0", "REP1"),
        help="Compare the original trial and per-scene files with the archive",
    )
    args = parser.parse_args()
    rows = verified()
    if args.compare:
        need(capture(args.compare) == json.loads(OUT.read_bytes()))
    print(totals(rows))


if __name__ == "__main__":
    main()
