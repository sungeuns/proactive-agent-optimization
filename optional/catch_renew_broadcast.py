"""Offline cross-check of server frames, Chromium receipts, Woo and sampled displays."""

import base64
import hashlib
import json
import zlib

from tools import offerwatch_renew_broadcast as p

from . import catch_renew_bell as bell

ROOT = bell.ROOT
FILE = ROOT / "results/measured/catch-renew-broadcast.json"
PIN = "8115a8be911985ccca6488592da70a567bb502fd4d7bc6398ae654c7567fe20f"
need = p.need
KEYS = p.html.NAMES
POLICIES = (
    ["open"] * 3
    + ["resume"] * 3
    + ["trim"] * 3
    + ["clone"] * 3
    + ["resume", "resume", "revoke", "late", "duplicate", "straggler"]
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def sources():
    names = [
        "optional/catch_renew_broadcast_" + name
        for name in ["run.sh", "browser.cjs", "live.py"]
    ] + [
        "research/catch-renew-broadcast-plan.ko.md",
        "tools/offerwatch_renew_broadcast.py",
    ]
    return {**bell.inputs(), **{k: sha((ROOT / k).read_bytes()) for k in names}}


def capture(path):
    origin = json.loads((path / "trial.json").read_bytes())
    frames = {}
    for j in (0, 1, 17):
        for channel, f in origin["cases"][j]["frames"].items():
            raw = (path / f"{j}-{channel}.bgra").read_bytes()
            key = f[1][-1][0]
            need(sha(raw) == key)
            frames[key] = base64.b64encode(zlib.compress(raw, 9)).decode()
    return {"inputs": sources(), "main": origin, "pixels": frames}


def item_state(c):
    j, s, e = c["j"], c["since"], c["end"]
    need(0 <= j < 18 and POLICIES[j] == c["policy"] and e == (s + 7500) // 1000 * 1000)
    watch = 0x5555 if j == 13 else 0xFFFF ^ (1 << ((5 * j + 4) % 16))
    mask = {12: 0, 13: 0xAAAA}.get(j, 0x9365 if j % 3 == 1 else 1 << ((5 * j + 3) % 16))
    need((c["watch"], c["mask"]) == (watch, mask))
    first, mid, last = (c["docs"][k] for k in "123")
    post = c["post"]
    need(
        s
        <= first[0]
        <= first[1]
        < mid[0]
        <= mid[1]
        < last[0]
        <= last[1]
        <= c["release"]
        <= c["at"]
        < e
    )
    need((j == 15) == (e - c["at"] < 1400))
    need(e + 1000 <= post[0] <= post[1] <= c["late"][1] <= c["late"][2] <= c["late"][3])
    need(
        c["late"][0] == KEYS[(5 * j + 3) % 16] and c["late"][4:] == [120000, 0, 120000]
    )
    need((c["revoked"] is not None) == (j == 14))
    eligible = []
    for i, (k, a, b, d, f) in enumerate(
        zip(KEYS, first[2], mid[2], last[2], post[2], strict=True)
    ):
        price = 95000 - 100 * i
        need(a[:3] == d[:3] == [k, price, True] and a[4] == d[4] == e and a[5] < s)
        if mask & (1 << i):
            need(
                b[:5] == [k, 120000, False, None, None]
                or b[:5] == [k, 120000, False, 0, 0]
            )
            need(mid[0] <= b[5] <= mid[1] and b[6] == 120000)
            if watch & (1 << i):
                eligible.append(k)
        else:
            need(a == b)
        need(d[5:] == b[5:] and f == [k, 120000, False, *d[3:]])
    return eligible


def match(body, proof):
    need([len(body), sha(body.encode("ascii"))] == proof)
    return body


def recover(c):
    logs = {}
    policy = c["policy"]
    revoked = c["revoked"]
    phases = c["docs"]
    names = set(p.ARMS) - ({"visit"} if revoked else set())
    need(set(c["logs"]) == names == {e[0] for e in c["trace"]})
    for mode, history in c["logs"].items():
        req = [r for r in c["trace"] if r[0] == mode]
        if revoked:
            need(all(r[1] <= revoked for r in req))
        rows = []
        if mode in p.CHANNELS:
            live = policy == "open"
            need(len(req) == (1 if live or revoked else 2))
            need(req[0][3] is None and all(r[2] is None for r in req))
            if len(req) == 2:
                need(req[1][3] == (None if policy == "clone" else "1"))
            mid = live or (
                mode == "journal" and policy not in ("clone", "trim", "revoke")
            )
            versions = [1] if revoked else ([1, 2, 3] if mid else [1, 3])
            if policy in ("duplicate", "straggler"):
                versions.append(2 if policy == "straggler" else 3)
            deliveries = [(r[1], t) for r in req for t in r[4]]
            for i, (entry, (arrived, sent), phase) in enumerate(
                zip(history, deliveries, versions, strict=True)
            ):
                received, ident, length, hashval = entry
                need(
                    ident
                    == (
                        "4"
                        if i == len(versions) - 1
                        and policy in ("duplicate", "straggler")
                        else str(phase)
                    )
                )
                timing = (
                    phases[str(phase)][1]
                    if phase == 1 or (phase == 2 and live)
                    else c["release"]
                )
                need(
                    max(timing, arrived) <= sent[0] <= c["at"]
                    and timing <= received <= c["at"]
                )
                data = match(
                    p.public(phase, phases[str(phase)], mode), [length, hashval]
                )
                match(f"retry: 400\nid: {ident}\ndata: " + data + "\n\n", sent[1:])
                rows.append([received, ident, data])
        else:
            steps = [2] if mode == "visit" else [1] if revoked else [1, 3]
            tag = None
            for item, request, step in zip(history, req, steps, strict=True):
                begin, finish, code, etag, size, checksum = item
                _, arrived, prior, event, packet = request
                need(
                    event is None
                    and prior == tag
                    and begin <= arrived <= finish <= c["at"]
                )
                need(
                    begin >= phases[str(step)][1]
                    and (step != 3 or begin >= c["release"])
                )
                data = match(p.public(step, phases[str(step)], mode), [size, checksum])
                need(etag == p.tag(data) and code == (304 if tag == etag else 200))
                need(len(packet) == 1 and arrived <= packet[0][0] <= c["at"])
                match("" if code == 304 else data, packet[0][1:])
                rows.append([*item[:-2], data])
                tag = etag
        logs[mode] = rows
    return logs


def shown(doc, c, k):
    q = c["quotes"][k]
    item, asked, cart, done, unit, fee, total = q
    need(c["picks"][k] == item and unit == 95000 - 100 * KEYS.index(item))
    need(fee == 4000 and total == unit + fee <= 100000)
    start, series, clear, last = c["frames"][k]
    need(c["at"] <= asked <= cart <= done <= start <= c["end"] - 1400)
    need(clear <= last < c["end"] and last >= c["end"] - 130)
    key, alt, wrong = doc["references"][item]
    need(len({key, alt, wrong, doc["blank"]}) == 4)
    full = 0
    prev = start
    for value, a, b, n, gap in series:
        need(value in (key, doc["blank"]) and prev <= a <= b < clear)
        need(n >= 1 and 0 <= gap <= b - a <= gap * (n - 1))
        prev = b
        if value == key:
            full = max(full, b - a)
    return full


def verify_case(doc, c):
    eligible = item_state(c)
    logs = recover(c)
    active = c["revoked"] is None
    need(p.decide(logs, c["since"], c["at"], c["watch"], active) == c["picks"])
    goal = eligible[-1] if eligible and active else None
    need(
        set(c["frames"]) == set(c["quotes"]) == {k for k, v in c["picks"].items() if v}
    )
    scores = {}
    for k in p.ARMS:
        q = c["picks"][k]
        strength = shown(doc, c, k) if q else 0
        allrows = [
            r for r in c["trace"] if r[0] == k or (k == "visit" and r[0] == "plain")
        ]
        status = (
            "hold"
            if not q
            else "outside"
            if goal != q
            else "short"
            if strength < 1000
            else "hit"
        )
        scores[k] = [
            status,
            strength,
            len(allrows),
            sum(s[1] for r in allrows for s in r[4]),
        ]
    return [goal, scores]


def audit(record):
    need(record["inputs"] == sources())
    d = record["main"]
    need(d["versions"]["woocommerce"] == "11.4.1" and d["browser"] == "153.0.8010.12")
    need(d["before"] == d["after"] == 0 and len(d["cases"]) == 18)
    need(d["requests"] == 19 + sum(len(c["quotes"]) for c in d["cases"]))
    need(
        set(d["references"]) == set(KEYS)
        and len({row[0] for row in d["references"].values()}) == 16
    )
    pixels = set()
    result = []
    for j, c in enumerate(d["cases"]):
        need(j == c["j"] and (not j or c["since"] >= d["cases"][j - 1]["late"][3]))
        result.append(verify_case(d, c))
        if j in (0, 1, 17):
            pixels.update(f[1][-1][0] for f in c["frames"].values())
    need(pixels == set(record["pixels"]))
    for k, v in record["pixels"].items():
        raw = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(raw) == 620 * 170 * 4 and sha(raw) == k)
    return result


def read():
    raw = FILE.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


def summary(rows):
    return {
        k: [
            sum(v[k][0] == "hit" for goal, v in rows if goal),
            sum(bool(goal) for goal, _ in rows),
            sum(v[k][2] for _, v in rows),
            sum(v[k][3] for _, v in rows),
        ]
        for k in p.ARMS
    }


if __name__ == "__main__":
    print(summary(audit(read())))
