"""Reconnect to a public price stream. Count witnessed returns and actually sent bytes."""

import argparse
import json

from . import catch_renew_roster_history as r

ROOT, a, need = r.ROOT, r.a, r.need
PLAN = ROOT / "research/catch-renew-roster-history-rejoin-plan.ko.md"
OUT = ROOT / "results/measured/catch-renew-roster-history-rejoin.json"
PLAN_HASH = "9ab160a4a3c35b0dbac7effcbb369ac012b29e73f105c126e89bb3b3f7229b69"
PIN = "55af2b1a8d577a6c8385faf112799eb1e0a35f71714617b683f81605585e8c1c"
ARMS = ("latest", "trace", "bundle", "bits", "peaks")
SIZES = (1, 3, 5, 7)
OUTCOMES = (
    "served",
    "missing",
    "above",
    "confirmed",
    "latest",
    "unsafe",
    "unconfirmed_gap",
)


def positions():
    for size in SIZES:
        for p in range(10 - size):
            yield p, p + size + 1


def flags(frame, base, scale):
    return [p is not None and 100 * p > scale * base[i] for i, p in enumerate(frame)]


def pack(status):
    bits = sum(1 << i for i, high in enumerate(status) if high)
    return bits.to_bytes((len(status) + 7) // 8, "little").hex()


def unpack(s, width):
    bits = int.from_bytes(bytes.fromhex(s), "little")
    states = [bool(bits >> i & 1) for i in range(width)]
    need(pack(states) == s)
    return states


def outcomes(frames, higher, base, p, q):
    """Count only first opportunities not already served during the online prefix."""
    n = dict.fromkeys(OUTCOMES, 0)
    for i, price in enumerate(frames[q]):
        was_high = False
        served = False
        for t in range(p + 1):
            if higher[t][i]:
                was_high = True
            elif frames[t][i] is not None and was_high:
                served = True
        if served:
            n["served"] += 1
        elif price is None:
            n["missing"] += 1
        elif higher[q][i]:
            n["above"] += 1
        elif was_high:
            n["latest"] += 1
            n["confirmed"] += 1
        elif any(f[i] for f in higher[p + 1 : q]):
            n["confirmed"] += 1
        else:
            n["unsafe"] += int(any(f[i] for f in base[p + 1 : q]))
            n["unconfirmed_gap"] += int(any(f[i] is None for f in frames[1:q]))
    return n


def patch(before, current):
    need(len(before) == len(current))
    edits = [[i, x] for i, x in enumerate(current) if x != before[i]]
    return min((["d", edits], ["f", current]), key=lambda x: len(r.packet(x)))


def apply(before, delta):
    kind, data = delta
    if kind == "f":
        need(len(before) == len(data))
        return data
    need(kind == "d")
    result = before.copy()
    prior = -1
    for i, val in data:
        need(type(i) is int and prior < i < len(result))
        result[i] = val
        prior = i
    return result


def event(t, value):
    return f"id: {t}\ndata: ".encode() + r.packet(value) + b"\n\n"


def read_events(data):
    need(data.endswith(b"\n\n"))
    out = []
    for part in data[:-2].split(b"\n\n"):
        head, line = part.split(b"\n")
        need(head.startswith(b"id: ") and line.startswith(b"data: "))
        out.append([int(head[4:]), json.loads(line[6:])])
    return out


def payloads(frames, base, p, q):
    current = patch(frames[p], frames[q])
    timeline = [
        [t, patch(frames[t - 1], frames[t])]
        for t in range(p + 1, q + 1)
        if t == q or frames[t] != frames[t - 1]
    ]
    peaks = []
    bits = []
    for i in range(len(frames[0])):
        above = [frames[t][i] for t in range(p + 1, q) if base[t][i]]
        if above:
            peaks.append([i, max(above)])
        bits.append(bool(above))
    return {
        "latest": event(q, current),
        "trace": b"".join(event(t, v) for t, v in timeline),
        "bundle": event(q, timeline),
        "bits": event(q, [current, pack(bits)]),
        "peaks": event(q, [current, peaks]),
    }


def validate(arm, payload, frames, base, p, q, real):
    events = read_events(payload)
    need(events[-1][0] == q and (len(events) == 1 or arm == "trace"))
    value = events[-1][1]
    if arm in ("trace", "bundle"):
        records = events if arm == "trace" else value
        tape = dict(records)
        need(
            list(tape) == sorted(tape)
            and len(records) == len(tape)
            and max(tape) == q
            and min(tape) > p
        )
        last = frames[p]
        for t in range(p + 1, q + 1):
            if t in tape:
                last = apply(last, tape[t])
            need(last == frames[t])
        return
    if arm == "latest":
        delta = value
    else:
        delta, proof = value
        size = len(frames[p])
        observed = [any(flags[i] for flags in base[p + 1 : q]) for i in range(size)]
        if arm == "bits":
            need(unpack(proof, size) == observed)
        else:
            need(arm == "peaks")
            found = dict(proof)
            need(
                [i for i, high in enumerate(observed) if high] == [k for k, v in proof]
            )
            for i, cost in found.items():
                interval = [f[i] for f in frames[p + 1 : q] if f[i] is not None]
                if real:
                    need(max(interval) == cost > frames[0][i])
                    for cap in (100, 110):
                        limit = frames[0][i] * cap // 100
                        need((cost > limit) == any(x > limit for x in interval))
                else:
                    need(len(str(cost)) == max(len(str(x)) for x in interval))
    need(apply(frames[p], delta) == frames[q])


def recover(arm, payload, prefix, q, rate=100):
    """Score a verified transcript locally. Never infer a higher cap from one bit."""
    need(rate in (100, 110) and 1 <= len(prefix) < q <= 10)
    need(arm in ARMS and (arm != "bits" or rate == 100))
    segments = read_events(payload)
    need(segments[-1][0] == q)
    base = prefix[0]
    limit = [v * rate // 100 for v in base]
    high, served = set(), set()

    def observe(values):
        for i, v in enumerate(values):
            if v is not None:
                if v > limit[i]:
                    high.add(i)
                elif i in high:
                    served.add(i)

    for frame in prefix:
        observe(frame)
    new = prefix[-1]
    data = segments[-1][1]
    if arm in ("trace", "bundle"):
        for t, delta in segments if arm == "trace" else data:
            new = apply(new, delta)
            if t < q:
                # During absence a return is evidence of price, never of receipt.
                high.update(
                    i for i, v in enumerate(new) if v is not None and v > limit[i]
                )
    elif arm == "latest":
        new = apply(new, data)
    else:
        delta, proof = data
        new = apply(new, delta)
        if arm == "bits":
            high.update(
                i for i, set_bit in enumerate(unpack(proof, len(base))) if set_bit
            )
        else:
            high.update(i for i, peak in proof if peak > limit[i])
    return {i for i in high - served if new[i] is not None and new[i] <= limit[i]}


def compare(replies, frames, p, q):
    """Check actual candidate identities against a separate raw price scan."""
    for rate in (100, 110):
        over = [flags(f, frames[0], rate) for f in frames]
        expected, prefix_only = set(), set()
        for i, current in enumerate(frames[q]):
            if current is None or over[q][i]:
                continue
            first = next((t for t in range(q) if over[t][i]), None)
            if first is None or any(
                frames[t][i] is not None and not over[t][i]
                for t in range(first + 1, p + 1)
            ):
                continue
            expected.add(i)
            if first <= p:
                prefix_only.add(i)
        count = outcomes(frames, over, [flags(f, frames[0], 100) for f in frames], p, q)
        need((len(expected), len(prefix_only)) == (count["confirmed"], count["latest"]))
        for arm, reply in replies.items():
            if arm == "bits" and rate > 100:
                continue
            received = recover(arm, reply, frames[: p + 1], q, rate)
            need(received == (prefix_only if arm == "latest" else expected))


def measure(page, days, frames, base, p, q, pipe, real, public):
    stats, replies = {}, {}
    for arm, data in payloads(frames, base, p, q).items():
        request = (
            page + "/" + arm[0].upper() + str(ARMS.index(arm)),
            [("Accept", "text/event-stream"), ("Last-Event-ID", str(p))],
            "200 OK",
            [
                ("Date", r.date(days[q])),
                ("Cache-Control", "no-store"),
                ("Content-Type", "text/event-stream"),
                ("Connection", "close"),
            ],
            data,
            pipe,
        )
        hdr, body = r.talk(*request)
        validate(arm, body, frames, base, p, q, real)
        if public and pipe:
            # Same transcript on each downstream connection in a simultaneous cohort.
            for _ in range(16):
                need(r.talk(*request) == (hdr, body))
        stats[arm] = [hdr, len(body)]
        replies[arm] = body
    if real:
        compare(replies, frames, p, q)
    return stats


def references(frames):
    """First occurrence per item. Non-adjacent equality affects p-to-q patches."""
    return [
        "".join(
            "-"
            if value is None
            else format(next(j for j in range(t + 1) if frames[j][i] == value), "x")
            for i, value in enumerate(frame)
        )
        for t, frame in enumerate(frames)
    ]


def restore(code, first):
    widths, base = r.substitute(code)
    need(len(first) == len(widths) and all(len(row) == 192 for row in first))
    frames = []
    for t, row in enumerate(first):
        frame = []
        for i, token in enumerate(row):
            ref = widths[t][i]
            if ref is None:
                need(token == "-")
                frame.append(None)
                continue
            start = int(token, 16)
            need(0 <= start <= t)
            if start == t:
                # Assign a distinct proxy price within the same digit width.
                cost = 10 ** (len(str(ref)) - 1)
                while any(old[i] == cost for old in frames):
                    cost += 1
            else:
                cost = frames[start][i]
                need(base[t][i] == base[start][i])
            need(cost is not None and len(str(cost)) == len(str(ref)))
            if t:
                need((cost == frames[-1][i]) == (ref == widths[t - 1][i]))
            frame.append(cost)
        frames.append(frame)
    need(first == references(frames))
    return frames, base


def simulate(days, symbols, larger, equality, raw=None, pipe=None):
    acc = []
    for p, q in positions():
        acc.append(
            {
                "p": p,
                "q": q,
                "100": dict.fromkeys(OUTCOMES, 0),
                "110": dict.fromkeys(OUTCOMES, 0),
                "public": {arm: [0, 0] for arm in ARMS},
                "interest": {arm: [0, 0] for arm in ARMS},
            }
        )
    need(len(symbols) == len(larger) == len(equality) == 8)
    for g, (code, bonuses) in enumerate(zip(symbols, larger, strict=True)):
        frames, base = restore(code, equality[g])
        if raw is not None:
            frames = raw[g]
            need(code == r.evidence(frames) and equality[g] == references(frames))
            need(base == [flags(f, frames[0], 100) for f in frames])
            need(bonuses == [pack(flags(f, frames[0], 110)) for f in frames])
        high = [unpack(b, 192) for b in bonuses]
        need(len(high) == 11)
        for t in range(11):
            for i in r.ALL:
                need(not high[t][i] or base[t][i])
                if t and frames[t][i] == frames[t - 1][i]:
                    need(high[t][i] == high[t - 1][i])
        prefix = "/" + days[0].replace("-", "") + f"/{g}"
        for line in acc:
            p, q = line["p"], line["q"]
            for label, over in (("100", base), ("110", high)):
                for key, n in outcomes(frames, over, base, p, q).items():
                    line[label][key] += n
        for route, selections in (("public", [r.ALL]), ("interest", r.lists(0))):
            for ids in selections:
                path = prefix + (
                    "/all"
                    if route == "public"
                    else "/" + ".".join(f"{i:03}" for i in ids)
                )
                prices = [[f[i] for i in ids] for f in frames]
                states = [[f[i] for i in ids] for f in base]
                for line in acc:
                    p, q = line["p"], line["q"]
                    stats = measure(
                        path,
                        days,
                        prices,
                        states,
                        p,
                        q,
                        pipe,
                        raw is not None,
                        route == "public",
                    )
                    for arm, pair in stats.items():
                        for i, n in enumerate(pair):
                            line[route][arm][i] += n
    return acc


def capture():
    need(a.sha(PLAN.read_bytes()) == PLAN_HASH)
    first = r.verified()
    doc = {"plan": PLAN_HASH, "source": r.PIN}
    with r.Local() as pipe:
        for split, (days, groups) in r.study_data().items():
            src = first[split]
            need(src["days"] == days)
            larger = [
                [pack(flags(f, frames[0], 110)) for f in frames] for frames in groups
            ]
            equality = [references(f) for f in groups]
            doc[split] = {
                "first": equality,
                "higher": larger,
                "rows": simulate(days, src["symbols"], larger, equality, groups, pipe),
            }
    return doc


def audit(doc):
    need(
        doc["source"] == r.PIN and doc["plan"] == PLAN_HASH == a.sha(PLAN.read_bytes())
    )
    first = r.verified()
    for split in ("early", "late"):
        part = doc[split]
        src = first[split]
        rows = simulate(src["days"], src["symbols"], part["higher"], part["first"])
        need(a.encode(part["rows"]) == a.encode(rows))
    return doc


def verified():
    raw = OUT.read_bytes()
    need(a.sha(raw) == PIN)
    return audit(json.loads(raw))


def summary(rows, size=None):
    group = [line for line in rows if size is None or line["q"] - line["p"] - 1 == size]
    result = {"windows": len(group)}
    for label in ("100", "110"):
        result[label] = {k: sum(x[label][k] for x in group) for k in OUTCOMES}
    for route in ("public", "interest"):
        result[route] = {
            arm: [sum(x[route][arm][i] for x in group) for i in (0, 1)] for arm in ARMS
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Use local archive and AF_UNIX streams with Python 3.14",
    )
    doc = verified()
    if parser.parse_args().replay:
        need(a.encode(capture()) == a.encode(doc))
    for split in ("early", "late"):
        for size in (*SIZES, None):
            print(split, size, summary(doc[split]["rows"], size))


if __name__ == "__main__":
    main()
