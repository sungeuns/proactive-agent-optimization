"""Recheck final-only choices, per-route costs and sharing assumptions."""

import base64
import json
import zlib
from collections import Counter

from . import catch_renew_shortlist as a

s, need, sha, ROOT = a.s, a.need, a.sha, a.ROOT
OUT = a.OUT.with_name("catch-renew-lastcall.json")
PIN = "f5ddbd302ae2e16fb130e46d32c1ba56ed64ebc4ffe8f617bc03020316f7fb21"
ARMS = ("plain", "public", "lean", "batch", "chunk")
LANES = tuple(str(g) + "-" + m for g in range(2) for m in ARMS)


def sources():
    names = [
        "optional/catch_renew_lastcall_live.py",
        "optional/catch_renew_lastcall_run.sh",
        "research/catch-renew-lastcall-plan.ko.md",
    ]
    return {**a.sources(), **{k: sha((ROOT / k).read_bytes()) for k in names}}


def capture(folder):
    data = a.capture(folder)
    data["sources"] = sources()
    return data


def rowcheck(c, d):
    j, end = c["j"], c["end"]
    x, y, z = s.states(j)
    t = a.sale(c, x, 8500)
    need((x == y) == (c["b"] is None) and (y == z) == (c["c"] is None))
    if x != y:
        t = a.reserve(c["b"], y, t)
    if y != z:
        t = a.reserve(c["c"], z, t)
    active = j != 19
    costs = {}
    if active:
        need(c["revoked"] is None)
        t, full, costs["public"] = a.public(c["full"], z, t)
        t, lean, m = a.ext.unpack(c["lean"], "one", None, t, c["full"][7])
        need(len(lean) == 16 and {r["sku"] for r in lean} == set(s.KEYS))
        for r in lean:
            k = r["sku"]
            need(
                set(r) == {"sku", "extensions"}
                and r["extensions"]["ow_lab"]["can_add_one"] is (k in a.free(z))
            )
        costs["lean"] = [m["wire"], m["sql"], m["cpu_us"]]
    else:
        need(c["full"] is c["lean"] is None and t <= c["revoked"] <= c["shown"])
    lanes = LANES[j % 10 :] + LANES[: j % 10]
    need(tuple(c["q"]) == lanes)
    valid = set()
    result = {}
    for k in lanes:
        g, arm = k.split("-")
        mask, cap = s.watch(j, int(g))
        candidates = s.commands(c["source"], j, int(g), end)["html"] if active else []
        need(
            candidates
            == (
                sorted(
                    (i for i in a.free(mask) if 99000 - 100 * s.KEYS.index(i) <= cap),
                    reverse=True,
                )
                if active
                else []
            )
        )
        goal = max(set(candidates) & a.free(z), default=None)
        if candidates and arm == "public":
            need(s.fresh(full, mask, cap)[:1] == ([goal] if goal else []))
        if arm in ("public", "lean"):
            groups = [[goal]] if goal else []
        elif arm == "plain":
            groups = [candidates[:1]] if candidates else []
        elif arm == "chunk":
            groups = [candidates[i : i + 4] for i in range(0, len(candidates), 4)]
        else:
            groups = [candidates] if candidates else []
        chosen = None
        rows = c["q"][k]
        attempts = 0
        for keys in groups:
            t, pick = a.guest(
                rows[attempts], keys, arm in ("chunk", "batch"), a.free(z), t, end
            )
            attempts += 1
            if pick:
                chosen = pick[0]
                valid.add(k)
                break
        need(attempts == len(rows))
        duration = a.verify_display(d, c, k, chosen) if chosen else 0
        if chosen:
            need(goal == chosen)
        result[k] = [
            goal,
            chosen,
            duration,
            len(rows),
            sum(len(r[0]) for r in rows),
            sum(sum(r[7]) for r in rows),
            sum(r[6][2] for r in rows),
            sum(r[6][3] for r in rows),
        ]
    need(valid == set(c["frames"]))
    for k, r in zip(s.KEYS if active else [], c["oracle"], strict=True):
        need(k == r[0] and t <= r[1] <= r[2] < end - 1400)
        p = 95000 - 100 * s.KEYS.index(k)
        need(
            r[3:6]
            == (
                [200, [p, 4000, p + 4000], [200, 200, 201]]
                if k in a.free(z)
                else [502, [], [200, 200, 400]]
            )
        )
        t = r[2]
    need(t <= c["shown"] < end - 1500)
    return {"rows": result, "shared": costs}


def totals(cases):
    out = {}
    for arm in ARMS:
        row = Counter()
        for c in cases:
            cost = c["shared"].get(arm, [0, 0, 0])
            row["public"] += int(cost[0] > 0)
            for i, key in enumerate(("wire", "sql", "cpu")):
                row["common_" + key] += cost[i]
            for g in "01":
                goal, pick, ms, n, listed, wire, sql, cpu = c["rows"][g + "-" + arm]
                row.update(
                    opportunities=int(bool(goal)),
                    hit=int(bool(pick) and ms >= 1000),
                    quotes=n,
                    listed=listed,
                    wire=wire,
                    sql=sql,
                    cpu=cpu,
                )
        out[arm] = dict(row)
    return out


def scaled(row, pairs, share=True):
    need(type(pairs) is int and 1 <= pairs <= 64 and type(share) is bool)
    return {
        k: row[k] * pairs + row["common_" + k] * (1 if share else 2 * pairs)
        for k in ("wire", "sql", "cpu")
    }


def audit(record):
    d = record["main"]
    need(sources() == record["sources"] and d["versions"]["woocommerce"] == "11.4.1")
    need(d["seed"][2:] == [a.h.ZERO, []] and len(d["cases"]) == 20 and d["after"] == 0)
    need(
        set(d["references"]) == set(s.KEYS)
        and len({r[0] for r in d["references"].values()}) == 16
    )
    cases = []
    t = d["seed"][1]
    for j, c in enumerate(d["cases"]):
        need(c["j"] == j and c["start"] >= t)
        cases.append(rowcheck(c, d))
        t = c["reset"][1]
    need(d["count"] == 3 + 38 + 304 + sum(v["quotes"] for v in totals(cases).values()))
    need(
        set(record["pixels"])
        == {f[1][-1][0] for j in (0, 1, 17) for f in d["cases"][j]["frames"].values()}
    )
    for k, v in record["pixels"].items():
        raw = zlib.decompress(base64.b64decode(v, validate=True))
        need(sha(raw) == k and len(raw) == 620 * 170 * 4)
    return cases


def verify():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return totals(audit(json.loads(raw)))


if __name__ == "__main__":
    for name, values in verify().items():
        print(name, values)
