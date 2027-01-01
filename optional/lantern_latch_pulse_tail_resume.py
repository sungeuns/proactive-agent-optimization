"""Replay on-demand recovery after irregular gaps on the same public prices."""

import argparse
import json
import sys

from tools import lantern_latch_pulse_pace_direct as sparse
from tools import lantern_latch_pulse_pace_hint as hint
from tools import lantern_latch_pulse_tail as tail
from tools import lantern_latch_pulse_tail_resume as resume
from tools.sale_times import require, unique

from . import lantern_latch_pulse_tail_field as field

q = field.q
STEM = "lantern-latch-pulse-tail-resume"
FILE = q.BASE / f"{STEM}.json"
PLAN = q.ROOT / "research" / f"{STEM}-plan.ko.md"
PLAN_SHA = "53787e8f7739ac9af8b052742baa73b6a1e105b134012a975292aebb0a73fd3c"
PIN = "619588236d0199cf1e2c46c6250c3c3bbd48b03a1bf22861a333596399d3e19a"
PANELS = field.PANELS
CREDIT = field.CREDIT | {
    "changes": "Replayed simulated on-demand responses to irregular contacts over previously studied synchronized price series. No personal data, actual deadlines or notifications."
}
SCHEDULES = field.SCHEDULES | {"mixed": (7, 17, 18, 22, 25)}
ARMS = ("current", "tail4", "tail32", "rewind", "resume")
METRICS = (*field.METRICS, "request_bytes", "reply_bytes")
KEYS = field.KEYS


def rewind(seq, rows):
    """Absolute current prices followed by one backward edit list per step."""
    require(2 <= len(rows) <= 21 and all(len(r) == len(KEYS) for r in rows))
    out = bytearray(sparse.totals(seq, rows[-1]))
    out[0] = ord("H")
    for j in range(len(rows) - 1, 0, -1):
        updates = [(i, v) for i, v in enumerate(rows[j - 1]) if v != rows[j][i]]
        hint._put(out, len(updates))
        for i, v in updates:
            hint._put(out, i)
            hint._put(out, v)
    return bytes(out)


def restore(seq, after, body):
    require(1 <= seq - after <= 20 and after > 0 and body[:1] == b"H")
    t, pos = hint._take(body, 1)
    require(t == seq)
    now = []
    for _ in KEYS:
        price, pos = hint._take(body, pos)
        require(price > 0)
        now.append(price)
    rows = [tuple(now)]
    for _ in range(seq - after):
        count, pos = hint._take(body, pos)
        require(count <= len(KEYS))
        last = -1
        for _ in range(count):
            i, pos = hint._take(body, pos)
            price, pos = hint._take(body, pos)
            require(last < i < len(KEYS) and price > 0 and price != now[i])
            now[i] = price
            last = i
        rows.append(tuple(now))
    require(pos == len(body))
    return rows[::-1]


def contact(seq, after, rows, frames, caps):
    """Only the common cursor is sent. Private thresholds are used after receipt."""
    query = resume.request(after)
    header = sparse.stamp(seq, seq + 1)
    window = rows[after - 1 : seq]
    bodies = {
        "current": sparse.totals(seq, window[-1]),
        "rewind": rewind(seq, window),
        "resume": resume.offer(seq, 10, after, frames[32]),
    }
    for depth in (4, 32):
        bodies[f"tail{depth}"] = frames[depth] or bytes(
            resume._header(seq, 10, depth, 0)
        )
    require(all(bodies.values()))
    current = tuple(sparse.unpack(seq, KEYS, bodies["current"]).values())
    require(current == window[-1])
    hits = {
        "current": {
            i: (seq if seq == after + 1 else None, current[i])
            for i, cap in enumerate(caps)
            if current[i] <= cap < window[0][i]
        }
    }
    decoded = restore(seq, after, bodies["rewind"])
    require(decoded == window)
    hits["rewind"] = {}
    for i, cap in enumerate(caps):
        if decoded[-1][i] <= cap:
            for age, row in enumerate(reversed(decoded[:-1]), 1):
                if row[i] > cap:
                    hits["rewind"][i] = (seq - age + 1, decoded[-1][i])
                    break
    for depth in (4, 32):
        name = f"tail{depth}"
        body = bodies[name]
        if body == bytes(resume._header(seq, 10, depth, 0)):
            body = b""
        hits[name] = tail.match(seq, depth, caps, body, after)
    hits["resume"] = resume.match(seq, caps, bodies["resume"], after)
    require(hits["resume"] == hits["tail32"] == hits["rewind"])
    require(len(bodies["resume"]) <= len(bodies["tail32"]))
    return len(query), {
        name: (len(header) + len(body), hits[name]) for name, body in bodies.items()
    }


def blank():
    return dict.fromkeys(field.COUNTS, 0) | {
        "arms": {arm: dict.fromkeys(METRICS, 0) for arm in ARMS}
    }


def score(results, block):
    caps = field.single.limits("all", 0, block)
    rows = list(zip(*block, strict=True))
    require(len(rows) == 25)
    windows = {d: tail.Window(10, d) for d in (4, 32)}
    frames = {
        t: {d: w.push(t, row) for d, w in windows.items()}
        for t, row in enumerate(rows, 1)
    }
    episodes, active = field.truth(block, caps)
    cache = {}
    for name, times in SCHEDULES.items():
        result = results[name]
        reachable = {
            e for e, end in episodes.items() if any(e[1] <= t < end for t in times)
        }
        result["groups"] += 1
        result["episodes"] += len(episodes)
        result["ceiling"] += len(reachable)
        for e, end in episodes.items():
            if e not in reachable:
                result["vanished" if end <= 25 else "no_arrival"] += 1
        after = 5
        seen = {arm: set() for arm in ARMS}
        for seq in times:
            if (seq, after) not in cache:
                cache[seq, after] = contact(seq, after, rows, frames[seq], caps)
            request, answers = cache[seq, after]
            for arm, (size, hits) in answers.items():
                out = result["arms"][arm]
                out["messages"] += 1
                out["received"] += 1
                out["request_bytes"] += request
                out["reply_bytes"] += size
                out["bytes"] += request + size
                out["with64"] += request + size + 64
                for i, (start, value) in hits.items():
                    actual = active.get((i, seq))
                    event = (i, actual)
                    require(event in reachable and event not in seen[arm])
                    require(after < actual <= seq and value == rows[seq - 1][i])
                    require(start == actual or (arm == "current" and start is None))
                    seen[arm].add(event)
                    out["found"] += 1
                    out["early"] += actual == seq
                    if start is None:
                        out[
                            "guessed_correct" if actual == seq else "guessed_wrong"
                        ] += 1
                    else:
                        out["exact"] += 1
            after = seq
        require(seen["resume"] == reachable)
        for out in result["arms"].values():
            out["missed"] = result["episodes"] - out["found"]
            out["avoidable"] = result["ceiling"] - out["found"]


def measure():
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA)
    doc = {"plan": PLAN_SHA, "credit": CREDIT, "panels": {}}
    for name, (month, sha) in PANELS.items():
        print(name, file=sys.stderr, flush=True)
        source = field.field.d.daily(month, sha, 31)
        support, paths = field.field.panel.cohorts(source, 25)
        results = {key: blank() for key in SCHEDULES}
        for rows in paths.values():
            for start in range(0, len(rows) - 9, 10):
                score(results, [tuple(row) for row in rows[start : start + 10]])
        doc["panels"][name] = {
            "support": support | {"groups": results["mixed"]["groups"]},
            "results": results,
        }
    return doc


def totals(doc, schedule="mixed", keys=tuple(PANELS)):
    result = blank()
    for name in keys:
        data = doc["panels"][name]["results"][schedule]
        for k in field.COUNTS:
            result[k] += data[k]
        for arm, metrics in data["arms"].items():
            for k, v in metrics.items():
                result["arms"][arm][k] += v
    return result


def check(doc):
    require(q.digest(PLAN.read_bytes()) == PLAN_SHA == doc["plan"])
    require(doc["credit"] == CREDIT and doc["panels"].keys() == PANELS.keys())
    prior = field.read()["panels"]
    for name, panel in doc["panels"].items():
        require(panel["support"] == prior[name]["support"])
        require(panel["results"].keys() == SCHEDULES.keys())
        reference = prior[name]["results"]["all"]
        for schedule, data in panel["results"].items():
            require(set(data) == {*field.COUNTS, "arms"})
            require(all(type(data[k]) is int and data[k] >= 0 for k in field.COUNTS))
            require(
                data["groups"] == panel["support"]["groups"]
                and data["episodes"] == reference["every"]["episodes"]
            )
            require(
                data["episodes"]
                == data["ceiling"] + data["vanished"] + data["no_arrival"]
            )
            if schedule in reference:
                require(all(data[k] == reference[schedule][k] for k in field.COUNTS))
                for arm in ("current", "tail4"):
                    require(
                        all(
                            data["arms"][arm][k] == reference[schedule]["arms"][arm][k]
                            for k in (
                                "found",
                                "missed",
                                "early",
                                "exact",
                                "guessed_correct",
                                "guessed_wrong",
                            )
                        )
                    )
            times = SCHEDULES[schedule]
            if 25 in times:
                require(data["no_arrival"] == 0)
            contacts = len(times) * data["groups"]
            arms = data["arms"]
            require(set(arms) == set(ARMS))
            require(arms["resume"]["bytes"] <= arms["tail32"]["bytes"])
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
                    row["early"] <= row["found"]
                    and row["wrong"] == row["duplicates"] == 0
                )
                require(
                    row["messages"]
                    == row["received"]
                    == row["request_bytes"]
                    == contacts
                )
                require(row["bytes"] == row["request_bytes"] + row["reply_bytes"])
                require(
                    row["reply_bytes"] >= 21 * contacts
                    and row["with64"] == row["bytes"] + 64 * contacts
                )
                if arm == "current":
                    require(row["early"] == row["exact"] + row["guessed_correct"])
                else:
                    require(
                        row["found"] == row["exact"]
                        and row["early"] == arms["resume"]["early"]
                    )
                if arm in ("tail32", "rewind", "resume"):
                    require(row["avoidable"] == 0)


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
    print(totals(saved))
