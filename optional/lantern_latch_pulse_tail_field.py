"""Pinned public-catalog replay with latest-frame-only delivery opportunities."""

import argparse
import json
import sys

from tools import lantern_latch_pulse_pace_direct as sparse
from tools import lantern_latch_pulse_pace_hint as hint
from tools import lantern_latch_pulse_tail as tail
from tools.sale_times import require, unique

from . import lantern_latch_pulse_pace_single as single
from . import lantern_latch_pulse_pool_field as field

q = field.q
STEM = "lantern-latch-pulse-tail"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "8311d233efd7707e1411c7af9ad5e0d19b7b5023b1e8defe9eb0a8b8e0c334a7"
FILE = q.BASE / f"{STEM}.json"
PIN = "ae2969930971c561e9c1c21ed89d47a02908347efeb3149c086b350528da5861"
PANELS = {
    "aug25": (
        "2025-08",
        "165ca7d1648007e25f0e8dc5711dee808a45aa04592fc4d48f4666657bcf9c37",
    ),
    "jan26": (
        "2026-01",
        "e0751dddc24b9564657c96f4a9dd7bfda12baea470863e7308518991c83d479f",
    ),
}
CREDIT = single.CREDIT | {
    "sha256": dict(PANELS.values()),
    "changes": "Selected synchronized prices and replayed private caps, bounded evidence, missed transmissions and recovery. No user, sale or notification data.",
}
TICKS = tuple(range(6, 26))
SCHEDULES = {
    "every": TICKS,
    **{f"every{gap}": TICKS[gap - 1 :: gap] for gap in (2, 4, 5, 10)},
    "lost10": tuple(t for t in TICKS if (t - 5) % 10),
}
KEYS = tuple(str(i) for i in range(10))
SAMPLES = ("all", "single")
DEPTHS = {f"tail{d}": d for d in (2, 4, 8, 20)}
ARMS = ("current", "direct", *DEPTHS, "rewind4")
COUNTS = ("groups", "episodes", "ceiling", "vanished", "no_arrival")
METRICS = (
    "found",
    "missed",
    "avoidable",
    "early",
    "exact",
    "guessed_correct",
    "guessed_wrong",
    "wrong",
    "duplicates",
    "messages",
    "received",
    "bytes",
    "with64",
)


def rewind(seq, rows):
    """Latest totals, then four backward edits. Channel fixes size and depth."""
    require(len(rows) == 5 and all(len(r) == 10 for r in rows))
    out = bytearray(sparse.totals(seq, rows[-1]))
    out[0] = ord("H")
    for t in range(4, 0, -1):
        older, newer = rows[t - 1], rows[t]
        changed = [(i, v) for i, v in enumerate(older) if newer[i] != v]
        hint._put(out, len(changed))
        for i, v in changed:
            hint._put(out, i)
            hint._put(out, v)
    return bytes(out)


def restore(seq, body):
    require(body[:1] == b"H")
    number, pos = hint._take(body, 1)
    require(number == seq)
    now = []
    for _ in KEYS:
        v, pos = hint._take(body, pos)
        require(v > 0)
        now.append(v)
    rows = [tuple(now)]
    for _ in range(4):
        count, pos = hint._take(body, pos)
        require(count <= 10)
        last = -1
        for _ in range(count):
            i, pos = hint._take(body, pos)
            v, pos = hint._take(body, pos)
            require(last < i < 10 and v > 0 and v != now[i])
            now[i] = v
            last = i
        rows.append(tuple(now))
    require(pos == len(body))
    return rows[::-1]


def publish(block):
    """Make public frames before any choice of caps. Timestamps only size the header."""
    require(len(block) == 10 and all(len(row) == 25 for row in block))
    rows = list(zip(*block, strict=True))
    windows = {k: tail.Window(10, d) for k, d in DEPTHS.items()}
    packets = {name: {} for name in ARMS}
    for t, prices in enumerate(rows, 1):
        tails = {name: w.push(t, prices) for name, w in windows.items()}
        if t <= 5:
            continue
        head = sparse.stamp(t, t + 1)
        for name, body in tails.items():
            packets[name][t] = head + body if body else b""
        packets["current"][t] = head + sparse.totals(t, prices)
        packets["direct"][t] = sparse.encode(
            t,
            t,
            t + 1,
            dict(zip(KEYS, rows[t - 2], strict=True)),
            dict(zip(KEYS, prices, strict=True)),
        )
        packets["rewind4"][t] = head + rewind(t, rows[t - 5 : t])
    return packets


def truth(block, caps):
    """Observe every adjacent pair. End is exclusive, 26 means still active."""
    episodes = {}
    active = {}
    for i, (prices, cap) in enumerate(zip(block, caps, strict=True)):
        if cap is None:
            continue
        for start in TICKS:
            if prices[start - 2] > cap >= prices[start - 1]:
                end = next((t for t in range(start + 1, 26) if prices[t - 1] > cap), 26)
                episodes[i, start] = end
                for t in range(start, end):
                    active[i, t] = start
    return episodes, active


def read_candidates(arm, body, t, after, caps):
    if arm in DEPTHS:
        return tail.match(t, DEPTHS[arm], caps, body[16:], after)
    if arm == "direct":
        _, _, found = sparse.candidates(
            KEYS, dict(zip(KEYS, caps, strict=True)), t, body
        )
        return {int(k): (v["origin"], v["total"]) for k, v in found.items()}
    require(arm == "rewind4")
    rows = restore(t, body[16:])
    found = {}
    for i, cap in enumerate(caps):
        if rows[-1][i] <= cap:
            for age in range(1, min(t - after, 4) + 1):
                if rows[-1 - age][i] > cap:
                    found[i] = (t - age + 1, rows[-1][i])
                    break
    return found


def detect(arm, packets, times, initial, caps):
    """Advance only on delivered, nonempty frames. Never consume old queued frames."""
    after = 5
    received = 0
    candidates = []
    prev = initial
    for t in times:
        body = packets[t]
        if not body:
            continue
        received += 1
        if arm == "current":
            now = tuple(sparse.unpack(t, KEYS, body[16:]).values())
            for i, cap in enumerate(caps):
                if prev[i] > cap >= now[i]:
                    candidates.append((i, t, t if after == t - 1 else None, now[i]))
            prev = now
        else:
            for i, (start, value) in read_candidates(arm, body, t, after, caps).items():
                require(after < start <= t)
                candidates.append((i, t, start, value))
        after = t
    return received, candidates


def blank():
    return dict.fromkeys(COUNTS, 0) | {
        "arms": {name: dict.fromkeys(METRICS, 0) for name in ARMS}
    }


def score(results, index, block):
    packets = publish(block)
    caps = single.limits("all", index, block)
    watch = single.limits("single", index, block)
    initial = tuple(row[4] for row in block)
    episodes, active = truth(block, caps)
    costs = {
        name: (sum(map(bool, p.values())), sum(map(len, p.values())))
        for name, p in packets.items()
    }
    for schedule, times in SCHEDULES.items():
        # Availability is independent of the selected frame format.
        reachable = {
            e for e, end in episodes.items() if any(e[1] <= t < end for t in times)
        }
        rows = {sample: results[sample][schedule] for sample in SAMPLES}
        for sample, row in rows.items():
            row["groups"] += 1
            for e, end in episodes.items():
                if sample == "single" and watch[e[0]] is None:
                    continue
                row["episodes"] += 1
                row[
                    "ceiling"
                    if e in reachable
                    else "no_arrival"
                    if end == 26
                    else "vanished"
                ] += 1
        for arm, p in packets.items():
            received, detected = detect(arm, p, times, initial, caps)
            messages, size = costs[arm]
            seen = set()
            hits = []
            for i, t, start, value in detected:
                origin = active.get((i, t))
                require((i, origin) in reachable and block[i][t - 1] == value)
                require(
                    (i, origin) not in seen
                    and (origin == start or (arm == "current" and start is None))
                )
                seen.add((i, origin))
                hits.append((i, origin == t, start is not None))
            # Frames are public and each cap is tested independently. Projection
            # onto one watched item leaves receipt order and traffic unchanged.
            for sample, row in rows.items():
                out = row["arms"][arm]
                out["messages"] += messages
                out["received"] += received
                out["bytes"] += size
                out["with64"] += size + 64 * messages
                for i, early, exact in hits:
                    if sample == "single" and watch[i] is None:
                        continue
                    out["found"] += 1
                    out["early"] += early
                    out[
                        "exact"
                        if exact
                        else "guessed_correct"
                        if early
                        else "guessed_wrong"
                    ] += 1
                out["missed"] = row["episodes"] - out["found"]
                out["avoidable"] = row["ceiling"] - out["found"]


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    doc = {"plan": PLAN_SHA, "credit": CREDIT, "panels": {}}
    for name, (month, sha) in PANELS.items():
        print(name, file=sys.stderr, flush=True)
        raw = field.d.daily(month, sha, 31)
        support, paths = field.panel.cohorts(raw, 25)
        results = {s: {schedule: blank() for schedule in SCHEDULES} for s in SAMPLES}
        index = 0
        for rows in paths.values():
            for j in range(0, len(rows) - 9, 10):
                score(results, index, [tuple(row) for row in rows[j : j + 10]])
                index += 1
        doc["panels"][name] = {
            "support": support | {"groups": index},
            "results": results,
        }
        print(
            name,
            index,
            results["all"]["every4"]["episodes"],
            file=sys.stderr,
            flush=True,
        )
    return doc


def totals(doc, sample="all", schedule="every4", keys=tuple(PANELS)):
    result = blank()
    for name in keys:
        panel = doc["panels"][name]["results"][sample][schedule]
        for k in COUNTS:
            result[k] += panel[k]
        for arm, row in panel["arms"].items():
            for k, v in row.items():
                result["arms"][arm][k] += v
    return result


def verdict(doc):
    arms = totals(doc)["arms"]
    base, missed = arms["current"]["missed"], arms["tail4"]["missed"]
    return {
        "baseline": base,
        "missed": missed,
        "ten": bool(base and 10 * missed <= base),
        "hundred": bool(base and 100 * missed <= base),
    }


def check(doc):
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    for panel in doc["panels"].values():
        support, results = panel["support"], panel["results"]
        n = support["groups"]
        require(0 < n * 10 <= support["selected_watches"] <= support["source_watches"])
        require(support["observations_per_watch"] == 25 and support["ticks"] == 31)
        require(set(results) == set(SAMPLES))
        ref = results["all"]["every"]["arms"]
        for schedules in results.values():
            require(schedules.keys() == SCHEDULES.keys())
            for name, data in schedules.items():
                times = SCHEDULES[name]
                require(set(data) == {*COUNTS, "arms"} and data["groups"] == n)
                require(all(type(data[k]) is int and data[k] >= 0 for k in COUNTS))
                require(
                    data["episodes"]
                    == schedules["every"]["episodes"]
                    <= results["all"][name]["episodes"]
                )
                require(
                    data["episodes"]
                    == data["ceiling"] + data["vanished"] + data["no_arrival"]
                )
                if 25 in times:
                    require(data["no_arrival"] == 0)
                if name == "every":
                    require(data["episodes"] == data["ceiling"])
                arms = data["arms"]
                require(set(arms) == set(ARMS))
                gap = max(
                    t - prior for prior, t in zip((5, *times[:-1]), times, strict=True)
                )
                for arm, row in arms.items():
                    require(
                        set(row) == set(METRICS)
                        and all(type(v) is int and v >= 0 for v in row.values())
                    )
                    require(row["found"] + row["missed"] == data["episodes"])
                    require(row["found"] + row["avoidable"] == data["ceiling"])
                    require(
                        row["found"]
                        == row["exact"] + row["guessed_correct"] + row["guessed_wrong"]
                    )
                    require(
                        row["wrong"] == row["duplicates"] == 0
                        and row["early"] <= row["found"]
                    )
                    require(row["with64"] == row["bytes"] + 64 * row["messages"])
                    require(row["received"] <= min(len(times) * n, row["messages"]))
                    require(
                        row["messages"] <= 20 * n
                        and row["bytes"] >= 16 * row["messages"]
                    )
                    require(
                        row["bytes"] == ref[arm]["bytes"]
                        and row["messages"] == ref[arm]["messages"]
                    )
                    require(
                        row["received"] == results["all"][name]["arms"][arm]["received"]
                    )
                    if name == "every":
                        require(
                            row["received"] == row["messages"] and row["missed"] == 0
                        )
                    if arm in ("current", "rewind4"):
                        require(
                            row["messages"] == 20 * n
                            and row["received"] == len(times) * n
                        )
                    if arm == "current":
                        require(row["early"] == row["exact"] + row["guessed_correct"])
                    else:
                        require(
                            row["exact"] == row["found"]
                            and row["early"] == arms["direct"]["found"]
                        )
                    if arm in DEPTHS and DEPTHS[arm] >= gap:
                        require(row["avoidable"] == 0)
                require(arms["tail4"]["found"] == arms["rewind4"]["found"])
                counts = [arms[k]["found"] for k in ("direct", *DEPTHS)]
                require(counts == sorted(counts))


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw, object_pairs_hook=unique)
    require(q.digest(raw) == PIN and raw == q.canonical(doc))
    check(doc)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    saved = read()
    if parser.parse_args().replay:
        require(measure() == saved)
    print(verdict(saved))
