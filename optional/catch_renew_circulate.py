"""Verify every group, local packet, cart, and observed display in the capture."""

import base64
import json
import zlib
from collections import Counter

from tools import offerwatch_renew_circulate as f

from . import catch_renew_shortlist as a

s, need, sha, ROOT = a.s, a.need, a.sha, a.ROOT
OUT = a.OUT.with_name("catch-renew-circulate.json")
PIN = "e5e5705bbe694caa6e3800d12586ef434b35826e724436c1894fd35c843161bd"
GROUPS = tuple((arm, n) for n in (2, 4, 6, 8) for arm in ("batch", "bits")) + (
    ("gzip", 6),
    ("html", 6),
    ("offers", 6),
)


def sources():
    names = [
        "optional/catch_renew_circulate_live.py",
        "optional/catch_renew_circulate_run.sh",
        "research/catch-renew-circulate-plan.ko.md",
        "tools/offerwatch_renew_circulate.py",
    ]
    return {**a.sources(), **{k: sha((ROOT / k).read_bytes()) for k in names}}


def capture(folder):
    data = a.capture(folder)
    data["sources"] = sources()
    return data


def check(c, d):
    j, end = c["j"], c["end"]
    x, y, z = s.states(j)
    active = j != 19
    t = a.sale(c, x, 13500)
    need((x == y) == (c["b"] is None) and (y == z) == (c["c"] is None))
    if x != y:
        t = a.reserve(c["b"], y, t)
    if y != z:
        t = a.reserve(c["c"], z, t)
    if active:
        need(c["revoked"] is None)
    else:
        need(t <= c["revoked"] <= c["shown"])
        t = c["revoked"]
    raw = s.w.publish(c["source"], "html")
    tag = f.binding(j, end, s.w.rows(raw, "html", end))
    candidates = []
    for g in range(2):
        ranks = s.commands(c["source"], j, g, end)
        m, cap = s.watch(j, g)
        allowed = [
            k
            for k in reversed(s.KEYS)
            if k in a.free(m) and 99000 - 100 * s.KEYS.index(k) <= cap
        ]
        need(ranks["html"] == allowed == ranks["offers"])
        candidates.append(allowed if active else [])
    alive = a.free(z)
    offset = j % len(GROUPS)
    results = {}
    visible = set()
    last = [0] * 8
    stamp = None
    for expected, row in zip(
        GROUPS[offset:] + GROUPS[:offset], c["groups"], strict=True
    ):
        arm, n, start, entry, users, finish = row
        need((arm, n) == expected and t <= start <= finish <= c["shown"])
        t = start
        stats = Counter(public=0, shared=0, sql=0, cpu=0, elapsed=finish - start)
        payload = None
        if active and arm in ("bits", "gzip"):
            if stamp is None:
                stamp = entry[7]
                need(type(stamp) is str and stamp.endswith(" GMT"))
            t, rows, measure = a.ext.unpack(entry, "one", None, t, stamp)
            need(f.flags(rows) == z)
            payload = f.message(
                tag, entry[1], base64.b64decode(entry[5], validate=True), arm
            )
            stats.update(
                public=1,
                shared=measure["wire"],
                sql=measure["sql"],
                cpu=measure["cpu_us"],
            )
        else:
            need(entry is None)
        details = []
        screen = n == 6 and arm != "gzip"
        for index, client in zip(range(n), users, strict=True):
            i, ipc, begin, q, done = client
            need(i == index and t <= begin <= done <= finish)
            all_keys = candidates[i % 2]
            aim = next((k for k in all_keys if k in alive), None)
            if payload:
                need(ipc == 4 + len(payload))
                last[i], keys = f.choose(payload, tag, last[i], begin, end, all_keys)
                need(keys == ([aim] if aim else []))
            else:
                need(ipc == 0)
                keys = all_keys if arm == "batch" else all_keys[:1]
            pick = None
            if keys:
                need(q is not None)
                stop, chosen = a.guest(q, keys, arm == "batch", alive, begin, end)
                need(stop <= done)
                pick = chosen[0] if chosen else None
                stats.update(
                    quotes=1, listed=len(keys), wire=sum(q[7]), sql=q[6][2], cpu=q[6][3]
                )
            else:
                need(q is None)
            need(
                pick
                == (
                    (keys[0] if keys and keys[0] in alive else None)
                    if arm in ("html", "offers")
                    else aim
                )
            )
            ms = None
            if screen:
                k = str(i) + "-" + arm
                if pick:
                    visible.add(k)
                ms = a.verify_display(d, c, k, pick) if pick else 0
                stats.update(hit=int(bool(aim) and pick == aim and ms >= 1000))
            stats.update(
                internal=ipc,
                opportunities=int(bool(aim)),
                correct=int(bool(pick) and pick == aim),
            )
            details.append([aim, pick, ms])
        t = finish
        for key in ("quotes", "listed", "wire"):
            stats[key] += 0
        stats["http"] = stats["shared"] + stats["wire"]
        stats["total"] = stats["http"] + stats["internal"]
        results[arm + str(n)] = [dict(stats), details]
    need(set(c["frames"]) == visible)
    for k, r in zip(s.KEYS if active else [], c["oracle"], strict=True):
        need(r[0] == k and t <= r[1] <= r[2] < end - 1400)
        p = 95000 - 100 * s.KEYS.index(k)
        need(
            r[3:6]
            == (
                [200, [p, 4000, p + 4000], [200, 200, 201]]
                if k in alive
                else [502, [], [200, 200, 400]]
            )
        )
        t = r[2]
    need(t <= c["shown"] < end - 1500)
    return results


def totals(cases):
    out = {}
    for arm, n in GROUPS:
        key = arm + str(n)
        counts = Counter()
        for row in cases:
            counts.update(row[key][0])
        out[key] = dict(counts)
    return out


def audit(record):
    d = record["main"]
    need(record["sources"] == sources() and d["versions"]["woocommerce"] == "11.4.1")
    need(d["seed"][2:] == [a.h.ZERO, []] and d["after"] == 0 and len(d["cases"]) == 20)
    need(
        set(d["references"]) == set(s.KEYS)
        and len({r[0] for r in d["references"].values()}) == 16
    )
    t = d["seed"][1]
    cases = []
    for j, c in enumerate(d["cases"]):
        need(j == c["j"] and t <= c["start"])
        cases.append(check(c, d))
        t = c["reset"][1]
    need(
        d["count"]
        == 3 + 304 + sum(v["quotes"] + v["public"] for v in totals(cases).values())
    )
    need(
        set(record["pixels"])
        == {r[1][-1][0] for j in (0, 1, 17) for r in d["cases"][j]["frames"].values()}
    )
    for k, v in record["pixels"].items():
        raw = zlib.decompress(base64.b64decode(v, validate=True))
        need(sha(raw) == k and len(raw) == 620 * 170 * 4)
    return cases


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    for k, v in totals(verified()).items():
        print(k, v)
