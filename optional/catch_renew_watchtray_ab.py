"""Same item and reads, different seller evidence. Offline study, not a wire API."""

import json
import struct
import sys
from collections import Counter
from functools import lru_cache
from hashlib import sha256

from . import catch_renew_watchtray_prior as prior

OUT = prior.OUT.with_name("catch-renew-watchtray-ab.json")
PIN = "4f58446fba33805ee6d7349b8acc6963681b46d7013c43020ecdb89aaa8dc9ae"
PERIODS = (1, 3, 7, 14)
AREAS = ("colesDaily", "2026-02", "2026-12")
ARMS = ("current", "changed", "barrier", "one", "two", "compressed", "raw")
HEAD = struct.Struct(">BiBI")
PAIR = struct.Struct(">Bi")
AMOUNT = struct.Struct(">i")
need = prior.need


def pack(day, current, terms, past):
    """One offer day. No reader cursor, eligibility threshold or trigger input."""
    need(0 <= len(past) <= 13 and day >= len(past))
    base = HEAD.pack(day, current, *(terms or (0, 0)))
    if current <= 0:
        past = ()
    high = []
    barrier = []
    ceiling = current
    for distance, x in enumerate(past, 1):
        if x <= 0:
            barrier = [PAIR.pack(distance, x)]
            break
        if x > ceiling:
            high.append(PAIR.pack(distance, x))
            ceiling = x
    versions = tuple(base + b"".join(high[:n] + barrier) for n in (0, 1, 2, 13))
    raw = base + b"".join(AMOUNT.pack(v) for v in past)
    return (base, base, *versions, raw)


def unpack(mode, data):
    day, current, special, limit = HEAD.unpack_from(data)
    body = data[HEAD.size :]
    need(special in (0, 1) and current >= -1 and (current > 0 or not body))
    if mode == "raw":
        pairs = tuple((i, x) for i, (x,) in enumerate(AMOUNT.iter_unpack(body), 1))
    else:
        pairs = tuple(PAIR.iter_unpack(body))
        highest = current
        last = 0
        for i, (age, p) in enumerate(pairs):
            need(last < age and (p > highest or (p in (-1, 0) and i + 1 == len(pairs))))
            last, highest = age, p
        need(
            sum(x > 0 for _, x in pairs)
            <= {
                "current": 0,
                "changed": 0,
                "barrier": 0,
                "one": 1,
                "two": 2,
                "compressed": 13,
            }[mode]
        )
        if mode in ("current", "changed"):
            need(not pairs)
    need(not pairs or pairs[-1][0] <= min(13, day))
    return (day, current, special, limit), pairs


@lru_cache(maxsize=16384)
def messages(day, current, terms, past):
    frames = pack(day, current, terms, past)
    data = [unpack(k, b) for k, b in zip(ARMS, frames, strict=True)]
    need(all(x[0] == data[0][0] for x in data))
    return data[0][0], tuple(x[1] for x in data), tuple(len(b) for b in frames)


def offered(path):
    prices = [x[1] for x in path]
    for day, (_, value, terms) in enumerate(path):
        yield messages(
            day,
            value,
            terms,
            tuple(reversed(prices[max(0, day - 13) : day])) if value > 0 else (),
        )


def gate(last, current, cap, history):
    if not 0 < current[1] <= cap:
        return False
    elapsed = current[0] - last[0]
    for distance, amount in history:
        if distance >= elapsed:
            break
        if amount <= 0:
            return False
        if amount > cap:
            return True
    return last[1] > cap


def blank():
    return {
        str(p): [
            {"counts": Counter(), "policies": {m: Counter() for m in ARMS}}
            for _ in range(p)
        ]
        for p in PERIODS
    }


def case(seq, packets, cap, step, phase, entry_count, book):
    stats = book["counts"]
    arms = list(book["policies"].values())
    first = seq[0][0]
    previous = packets[first][0]
    visited = first
    sent = [first] * len(ARMS)
    possible = starts = 0
    totals = [0] * len(ARMS)
    stats["paths"] += 1
    stats["eligible"] += entry_count
    sample = seq[phase::step]
    stats["reads"] += len(sample)
    for i, _, _, _, episode in sample:
        current, records, sizes = packets[i]
        totals = [a + b for a, b in zip(totals, sizes)]
        if 0 < current[1] <= cap:
            if episode > 0 and visited != episode:
                possible += 1
                starts += episode == i
                visited = episode
            for idx, h in enumerate(records):
                active = (
                    current[1:] != previous[1:]
                    if idx == 1
                    else gate(previous, current, cap, h)
                )
                if not active:
                    continue
                z = arms[idx]
                if episode <= 0:
                    z["off" if episode < 0 else "gap"] += 1
                elif sent[idx] == episode:
                    z["duplicate"] += 1
                else:
                    z["hit"] += 1
                    z["late"] += i != episode
                sent[idx] = episode
        previous = current
    stats["possible"] += possible
    stats["starts"] += starts
    for arm, total in zip(arms, totals):
        arm["bytes"] += total


def market(name):
    result = {str(r): blank() for r in prior.CAPS}
    for path in prior.daily_series(name):
        base = next((v for _, v, _ in path if v > 0), None)
        if not base:
            continue
        packets = None
        for rate in prior.CAPS:
            cap = base * rate // 100
            seq, counts = prior.replay(path, cap)
            if not seq:
                continue
            if packets is None:
                packets = list(offered(path))
            for step in PERIODS:
                for phase, book in enumerate(result[str(rate)][str(step)], 1):
                    case(seq, packets, cap, step, phase, counts["new"], book)
    return result


def capture():
    data = {}
    for name in AREAS:
        data[name] = market(name)
        print(name, file=sys.stderr, flush=True)
    return {
        "groups": data,
        "source": prior.PIN,
        "credit": "libre.net.au Coles CC0, KPDN and DOSM PriceCatcher CC BY 4.0. Simulated price-entry decisions and bytes. Noncommercial research.",
    }


def combine(runs):
    result = {"counts": Counter(), "policies": {m: Counter() for m in ARMS}}
    for run in runs:
        result["counts"].update(run["counts"])
        for m, x in run["policies"].items():
            result["policies"][m].update(x)
    return result


def verify(data):
    need(data["source"] == prior.PIN and set(data["groups"]) == set(AREAS))
    fixed = prior.frozen()["groups"]
    for market, results in data["groups"].items():
        need(set(results) == {"90", "98"})
        for rate, groups in results.items():
            reference = fixed[market][rate + "/1"]["events"]
            need(set(groups) == set(map(str, PERIODS)))
            for key, phases in groups.items():
                need(len(phases) == int(key))
                for j, book in enumerate(phases, 1):
                    counts = Counter(book["counts"])
                    need(
                        counts["eligible"] == reference["new"]
                        and counts["paths"] == reference["registeredDrop"]
                    )
                    need(counts["starts"] <= counts["possible"] <= counts["eligible"])
                    need(set(book["policies"]) == set(ARMS))
                    policies = {k: Counter(v) for k, v in book["policies"].items()}
                    for mode, q in policies.items():
                        need(all(type(n) is int and n >= 0 for n in q.values()))
                        need(q["late"] <= q["hit"] <= counts["possible"])
                        need(
                            q["hit"] + q["duplicate"] + q["gap"] + q["off"]
                            <= counts["reads"]
                        )
                        need(q["bytes"] >= HEAD.size * counts["reads"])
                        if mode not in ("changed", "current"):
                            need(q["gap"] + q["off"] + q["duplicate"] == 0)
                        if mode in ("compressed", "raw"):
                            need(
                                q["hit"] == counts["possible"]
                                and q["late"] == q["hit"] - counts["starts"]
                            )
                    need(policies["current"]["bytes"] == HEAD.size * counts["reads"])
                    for field in ("hit", "bytes"):
                        totals = [
                            policies[k][field]
                            for k in ("barrier", "one", "two", "compressed")
                        ]
                        need(totals == sorted(totals))
                    if key != "14" and j == int(key):
                        prev = fixed[market][rate + "/" + key]
                        need(counts["possible"] == prev["events"]["possible"])
                        z = prev["arms"]["endpoints"]
                        for old, new in (
                            ("hit", "hit"),
                            ("late", "late"),
                            ("afterGap", "gap"),
                            ("afterOff", "off"),
                        ):
                            need(z[old] == policies["current"][new])
                combined = combine(phases)
                need(combined["counts"]["reads"] == reference["reads"])
                for k, cost in combined["policies"].items():
                    need(cost["bytes"] == groups["1"][0]["policies"][k]["bytes"])
    return data


def frozen():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return verify(json.loads(raw))


def main():
    need(sys.argv[1:] in ([], ["--raw"]))
    data = frozen()
    if sys.argv[1:]:
        need(capture() == data)
    for name in AREAS:
        for p in PERIODS:
            a = combine(data["groups"][name]["90"][str(p)])
            print(
                name,
                p,
                a["counts"]["eligible"],
                a["counts"]["possible"],
                *[
                    a["policies"][k]["hit"]
                    for k in ("current", "one", "two", "compressed")
                ],
            )


if __name__ == "__main__":
    main()
