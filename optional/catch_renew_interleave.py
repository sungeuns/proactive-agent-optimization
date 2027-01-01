"""Compare seller-completed revisions to observable intermediate Woo cart quotes."""

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PLAN = ROOT / "research/catch-renew-interleave-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-interleave.json"
PLAN_PIN = "f085af8f01c69fb4d29759071f2f3f6fd8fd3a1c446dbc18c2bde512b09f08b2"
PIN = "4d837bfb1e5496f6fceef5a56e1711ce53f106445fa303e66a191bf840a0b34c"
CASES = (
    "editing",
    "short",
    "editing_wait",
    "long",
    "below",
    "equal",
    "above",
    "end_equal",
    "end_high",
    "reverse",
    "held_first",
    "held_last",
    "open",
)
DIRECTIONS = ("price", "fee")
LIMIT = 100000


def need(ok):
    if not ok:
        raise ValueError("Mismatched interleaved store evidence")


def specs(index):
    need(index in (0, 1))
    data = [(direction, name) for direction in DIRECTIONS for name in CASES]
    return data[::-1] if index else data


def steps(index, direction, name):
    need(direction in DIRECTIONS and name in CASES and index in (0, 1))
    price, shipping = [(95000, 4000), (93000, 5500)][index]
    initial = [price, shipping]
    high = {"below": 99999, "equal": 100000, "above": 100001}.get(name, 102000)
    end = {"end_equal": 100000, "end_high": 100001}.get(name, 99000)
    j = DIRECTIONS.index(direction)
    final = initial.copy()
    final[j] += high - price - shipping
    final[1 - j] += end - high
    if name == "reverse":
        j = 1 - j
    middle = initial.copy()
    middle[j] = final[j]
    first_done = not name.startswith("editing")
    return [
        [0, "init", *initial, 0, True, False, False],
        [1, DIRECTIONS[j], *middle, 1, first_done, name == "held_first", False],
        [
            2,
            DIRECTIONS[1 - j],
            *final,
            2 if first_done else 1,
            name != "open",
            name == "held_last",
            name == "held_first",
        ],
    ]


def check_quote(q, history):
    seq, batch, done, state = history[-1]
    price, fee, held = state
    need(q["history"] == history and q["open"] == (None if done else [seq, batch]))
    need(q["public"] == [price, True, True] and q["state"] == state)
    need(q["cart"] == ([400] if held else [201, price, fee, price + fee]))
    need(q["counts"] == [1, 1, held])


CHANNELS = {
    "all": (1, 2),
    "reversed": (2, 1),
    "missing_first": (2,),
    "missing_second": (1,),
    "silent": (),
}
METHODS = (
    "current",
    "fields",
    "sorted",
    "contiguous",
    "paired",
    "stock",
    "probe",
    "wait1",
    "batch",
    "confirmed",
    "recover",
    "lost_record",
    "bad_split",
    "bad_merge",
    "identity_only",
    "close_only",
)
LABELS = ("published", "visible")
KEY = ["offline", "IL-A", "04524"]


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encode(doc):
    return (json.dumps(doc, separators=(",", ":"), allow_nan=False) + "\n").encode()


def sources():
    files = [
        PLAN,
        HERE / "catch_renew_interleave.php",
        HERE / "catch_renew_interleave_live.py",
        HERE / "catch_renew_interleave_run.sh",
        HERE / "woo/runtime.py",
        HERE / "woo/bootstrap.php",
        HERE / "woo/patch.php",
        ROOT / "tools/offerwatch_renew_postage.py",
        ROOT / "tools/offerwatch_renew_landed.py",
    ]
    observed = (
        (HERE / "catch_renew_interleave_live.py")
        .read_bytes()
        .replace(b"reserve, _release = step", b"reserve, release = step")
    )
    need(
        digest(observed)
        == "6426b96e008f958efc8e62423c9933432d14d332fc36ebbbf1a03cc0c48f3179"
    )
    return {str(p.relative_to(ROOT)): digest(p.read_bytes()) for p in files} | {
        "run_before_unused_local_rename": digest(observed)
    }


def validate(doc, s):
    need(doc["index"] == s and doc["seed"] == [1, 1, 0] and doc["end"] == [0, 0, 0])
    need(
        doc["versions"]["woocommerce"] == "11.4.1"
        and doc["versions"]["wordpress"] == "7.2"
    )
    last = 0
    by_key = {}
    for run, (direction, name) in zip(doc["runs"], specs(s), strict=True):
        need(run["name"] == name and run["direction"] == direction)
        history = []
        need(len(run["writes"]) == 3 and len(run["quotes"]) == 4)
        for command, write, q in zip(
            steps(s, direction, name), run["writes"], run["quotes"][:3], strict=True
        ):
            n, field, p, f, batch, done, reserve, _ = command
            need(
                last
                <= write["begin"]
                <= write["before"]
                <= write["after"]
                <= write["end"]
                <= q["begin"]
                <= q["start"]
                <= q["finish"]
            )
            if n:
                need(len(write["events"]) == 1)
            for stamp, axis, value in write["events"]:
                need(write["before"] <= stamp <= write["after"] and axis in DIRECTIONS)
                need(
                    (not n or axis == field) and value == (p if axis == "price" else f)
                )
            history.append([n, batch, done, [p, f, int(reserve)]])
            check_quote(q, history)
            last = q["finish"]
        final = run["quotes"][3]
        check_quote(final, history)
        need(last <= final["begin"] <= final["start"] <= final["finish"])
        last = final["finish"]
        if name in ("editing_wait", "long"):
            need(run["writes"][2]["begin"] - run["quotes"][1]["finish"] >= 1200)
        by_key[direction, name] = run
    for d in DIRECTIONS:
        for a, b in (("editing", "short"), ("editing_wait", "long"), ("short", "open")):
            left = by_key[d, a]
            right = by_key[d, b]
            need(
                [q["cart"] for q in left["quotes"]]
                == [q["cart"] for q in right["quotes"]]
            )
            need(
                [w["events"][0][1:] for w in left["writes"][1:]]
                == [w["events"][0][1:] for w in right["writes"][1:]]
            )
            need(ground(left)["published"] != ground(right)["published"])
    return len(by_key)


def ground(run):
    """Independent eligibility labels from the preregistered intent and guest replies."""
    start, middle, after, last = [q["cart"] for q in run["quotes"]]
    need(start[0] == 201 and start[-1] <= LIMIT and after == last)
    above = middle[0] == 201 and middle[-1] > LIMIT
    now = last[0] == 201 and last[-1] <= LIMIT
    visible = above and now
    return {
        "published": visible and run["name"] not in ("editing", "editing_wait", "open"),
        "visible": visible,
    }


def timings(run):
    _, left, right = run["writes"]
    _, first, post, final = run["quotes"]
    return {
        "hook_gap_ms": right["events"][0][0] - left["events"][0][0],
        "write_gap_ms": right["before"] - left["after"],
        "after_quote_ms": right["begin"] - first["finish"],
        "quote_after_ms": first["finish"] - left["end"],
        "recheck_after_ms": final["finish"] - post["finish"],
    }


def above(row, stock=True):
    p, fee, held = row[3]
    return p + fee > LIMIT and (not stock or not held)


def assembled(base, signals):
    fields = list(base[:2])
    for _, name, value in signals:
        fields[DIRECTIONS.index(name)] = value
        if sum(fields) > LIMIT:
            return True
    return False


def replay(run, channel):
    """Policy replay. The final live check is common, not the private ledger."""
    order = CHANNELS[channel]
    seq = sorted(order)
    q = run["quotes"]
    # The terminal verdict uses only the current cart. A revision-aware
    # reader also gets its completion marker and the open-work indicator.
    initial = q[0]["state"]
    events = {i: run["writes"][i]["events"][0] for i in order}
    packets = {i: q[i]["history"][-1] for i in order}
    end = q[-1]["history"][-1]
    final = q[-1]["cart"]
    now = final[0] == 201 and final[-1] <= LIMIT
    closed = end[2] and q[-1]["open"] is None
    prices = assembled(initial, [events[i] for i in order])
    chronological = assembled(initial, [events[i] for i in seq])
    contiguous = assembled(initial, [events[i] for i in seq if 1 in order])
    paired = any(above(r, False) for r in packets.values())
    available = any(above(r) for r in packets.values())
    # A late notification cannot query yesterday's cart. If both arrive
    # after write 2, coalesce them to one live query at state 2.
    reads = [2] if channel == "reversed" else list(seq)
    probe = any(q[i]["cart"][0] == 201 and q[i]["cart"][-1] > LIMIT for i in reads)
    elapsed = (
        len(seq) == 2 and events[2][0] - events[1][0] >= 1000 and above(packets[1])
    )

    def check(rows, stock=True):
        return closed and any(
            r[2] and r[1] < end[1] and r[0] > 0 and above(r, stock) for r in rows
        )

    batch = check(packets.values(), False)
    confirmed = check(packets.values())
    # Fetch only when the registration-to-current interval has a gap.
    gap = 1 not in order
    recovered = q[-1]["history"][1] if gap else packets[1]
    full = check([recovered])
    split = closed and above(
        recovered
    )  # Counterfactual: every intermediate edit marked separate.
    # Counterfactual: report all 102,000 -> 99,000 transitions as one edit.
    merged = full and not (sum(recovered[3][:2]) == 102000 and sum(end[3][:2]) == 99000)
    options = (
        False,
        prices,
        chronological,
        contiguous,
        paired,
        available,
        probe,
        elapsed,
        batch,
        confirmed,
        full,
        confirmed,
        split,
        merged,
        any(r[1] != end[1] and above(r) for r in packets.values()),
        available and closed,
    )
    return {
        "decisions": {
            name: bool(now and flag)
            for name, flag in zip(METHODS, options, strict=True)
        },
        "extra_carts": len(reads),
        "recoveries": int(gap),
        "unresolved_if_lost": int(gap and now and closed),
    }


def postage(run, seal):
    """Apply the existing CSV publisher and watch checker to physical or closed rows."""
    from tools import offerwatch_renew_postage as tool

    q = run["quotes"]
    final = q[-1]
    if seal and final["open"] is not None:
        return {"status": "open", "bytes": 0, "alert": False}
    deadline = final["finish"] + 10000
    lines = [tool.HEADER]
    for seq, _, done, (p, f, held) in final["history"]:
        if seal and not done:
            continue
        stamp = run["writes"][seq]["end"]
        lines.append(
            ",".join(map(str, [*KEY, len(lines), stamp, p, f, int(not held), deadline]))
        )
    packet = tool.publish("\n".join(lines) + "\n")
    wire = tool.p.pack(packet)
    packet = tool.read(wire)
    watch = {
        "scope": KEY,
        "anchor": 1,
        "budget": LIMIT,
        "at": final["finish"],
        "consent": True,
        "receipt": None,
    }
    status = tool.check(packet, watch)
    if status["status"] == "ask":
        need(final["cart"][0] == 201)
        _, price, fee, _ = final["cart"]
        watch["receipt"] = {
            "scope": KEY,
            "revision": len(lines) - 1,
            "checked": final["finish"],
            "unit": price,
            "fee": fee,
            "available": True,
            "until": deadline,
        }
        status = tool.check(packet, watch)
    return {
        "status": status["status"],
        "bytes": len(wire.encode()),
        "alert": status["status"] == "would_alert",
    }


def analyze(run):
    q = run["quotes"]
    return {
        "direction": run["direction"],
        "case": run["name"],
        "labels": ground(run),
        "cart": [a["cart"] for a in q],
        "timing": timings(run),
        "replay": {k: replay(run, k) for k in CHANNELS},
        "postage": {"physical": postage(run, False), "sealed": postage(run, True)},
    }


def tally(truth, answers):
    counts = dict.fromkeys(("tp", "fp", "fn", "tn"), 0)
    for label, answer in zip(truth, answers, strict=True):
        key = ("tp" if answer else "fn") if label else ("fp" if answer else "tn")
        counts[key] += 1
    return counts


def aggregate(rows):
    out = {}
    for label in LABELS:
        truth = [r["labels"][label] for r in rows]
        out[label] = {
            "yes": sum(truth),
            "no": len(truth) - sum(truth),
            "channels": {
                ch: {
                    method: tally(
                        truth, [r["replay"][ch]["decisions"][method] for r in rows]
                    )
                    for method in METHODS
                }
                for ch in CHANNELS
            },
            "postage": {
                mode: tally(truth, [r["postage"][mode]["alert"] for r in rows])
                for mode in ("physical", "sealed")
            },
        }
    return out


def duration_probe(primary, replica):
    """Post hoc. Optimize a continuous threshold even granting a final status and full availability."""

    def evaluate(rows, threshold):
        return tally(
            [r["labels"]["published"] for r in rows],
            [
                r["replay"]["all"]["decisions"]["close_only"]
                and r["timing"]["hook_gap_ms"] >= threshold
                for r in rows
            ],
        )

    def choose(rows):
        # Integer-ms thresholds give a new decision only just above an observed gap.
        points = {0} | {r["timing"]["hook_gap_ms"] + 1 for r in rows}
        values = []
        for threshold in sorted(points):
            counts = evaluate(rows, threshold)
            values.append((counts["fn"] + counts["fp"], threshold, counts))
        minimum, first, table = min(values)
        return {"errors": minimum, "threshold_ms": first, "counts": table}

    fit = choose(primary)
    return {
        "first": fit,
        "second_using_first": evaluate(replica, fit["threshold_ms"]),
        "oracle_both": choose(primary + replica),
    }


def package(raw):
    need(digest(PLAN.read_bytes()) == PLAN_PIN and len(raw) == 2)
    need([validate(store, s) for s, store in enumerate(raw)] == [26, 26])
    cases = [[analyze(r) for r in d["runs"]] for d in raw]
    return {
        "sources": sources(),
        "raw": raw,
        "raw_sha256": digest(encode(raw)),
        "cases": cases,
        "stores": [aggregate(rows) for rows in cases],
        "total": aggregate(cases[0] + cases[1]),
        "posthoc": {
            "duration": duration_probe(*cases),
            "ablation": ["identity_only", "close_only"],
            "bridge": ["physical", "sealed"],
        },
    }


def read():
    payload = OUT.read_bytes()
    need(digest(payload) == PIN)
    return json.loads(payload)


def audit(doc):
    need(encode(doc) == encode(package(doc["raw"])))
    return {label: doc["total"][label]["postage"] for label in LABELS}


if __name__ == "__main__":
    if len(sys.argv) == 1:
        print(audit(read()))
    elif sys.argv[1:] == ["--rebuild"]:
        sys.stdout.buffer.write(encode(package(read()["raw"])))
    elif sys.argv[1:] == ["--from-raw"]:
        sys.stdout.buffer.write(
            encode(package(json.loads(sys.stdin.buffer.read(1048576))))
        )
    else:
        raise SystemExit(
            "Usage: python3 -B -m optional.catch_renew_interleave [--rebuild | --from-raw]"
        )
