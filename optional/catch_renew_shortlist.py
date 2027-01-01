"""Verify sale boundaries, per-interest costs, retained choices and actual screen traces."""

import base64
import json
import zlib
from collections import Counter

from tools import offerwatch_renew_shortlist as s

from . import catch_renew_extend as ext

h = ext.h
need, sha, KEYS, ROOT = h.need, h.sha, h.w.KEYS, h.ROOT
OUT = h.FILE.with_name("catch-renew-shortlist.json")
PIN = "2c24bba964e4e760a5edc5ab61285a0c07ed6b3e04767543049b64594502c446"
LANES = tuple(str(g) + "-" + a for g in range(2) for a in s.ARMS)


def sources():
    paths = [
        "optional/catch_renew_shortlist" + k for k in (".php", "_live.py", "_run.sh")
    ] + [
        "research/catch-renew-shortlist-plan.ko.md",
        "tools/offerwatch_renew_shortlist.py",
    ]
    return {**ext.sources(), **{k: sha((ROOT / k).read_bytes()) for k in paths}}


def capture(folder):
    d = json.loads((folder / "trial.json").read_bytes())
    pixels = {}
    for c in d["cases"]:
        j = c["j"]
        need(c == json.loads((folder / f"{j}.json").read_bytes()))
        if j in (0, 1, 17):
            for k, f in c["frames"].items():
                raw = (folder / f"{j}-{k}.bgra").read_bytes()
                need(sha(raw) == f[1][-1][0])
                pixels[sha(raw)] = base64.b64encode(zlib.compress(raw, 9)).decode()
    return {"sources": sources(), "main": d, "pixels": pixels}


def free(mask):
    return {k for i, k in enumerate(KEYS) if mask & (1 << i)}


def reserve(obj, mask, t):
    a, b, counts, rows = obj
    need(t <= a <= b and counts == h.orders(free(mask)) and not rows)
    return b


def sale(c, a, span=12500):
    end = c["end"]
    need(end == (c["start"] + span) // 1000 * 1000)
    n, v, p = c["normal"], c["active"], c["post"]
    need(c["start"] <= n[0] <= n[1] <= v[0] <= v[1])
    need(
        end + 1080 <= p[0] <= p[1] <= c["reset"][0] <= c["reset"][1]
        and c["reset"][2:] == [h.ZERO, []]
    )
    t = reserve(c["a"], a, v[1])
    start, stop, counts, items = c["source"]
    need(t <= start <= stop and counts == h.orders(free(a)))
    for i, (k, x, y, z, r) in enumerate(
        zip(KEYS, n[2], v[2], p[2], items, strict=True)
    ):
        price = 95000 - i * 100
        need(x == [k, 120000, False, 0, 0, x[5], 120000] and n[0] <= x[5] <= n[1])
        need(y == [k, price, True, y[3], end, x[5], 120000] and y[3] <= v[1])
        need(z == [k, 120000, False, *y[3:]])
        need(
            r[:5] == [k, price, True, 1, int(k not in free(a))]
            and r[5] is (k in free(a))
        )
        need(start <= r[10] <= stop)
    return stop


def public(record, mask, t):
    end, rows, m = ext.unpack(record, "extra_brief", None, t, record[7])
    need(len(rows) == 16 and {r["sku"] for r in rows} == set(KEYS))
    for r in rows:
        k = r["sku"]
        need(r["extensions"] == {"ow_lab": {"can_add_one": k in free(mask)}})
        need(r["prices"]["price"] == str(95000 - 100 * KEYS.index(k)))
    return end, rows, [m["wire"], m["sql"], m["cpu_us"]]


def guest(r, keys, multi, live, t, end):
    listed, tag, begin, done, status, answer, m, wire = r
    need(t <= begin <= done < min(end - 1400, begin + 6000))
    need(keys == listed and keys and tag == ("q2" if multi else "q1"))
    need(len(wire) == 4 and all(x > 0 for x in wire))
    body = [tag, keys if multi else keys[0], "KR", "63122", 1, "0" * 24, begin + 6000]
    need(wire[1] == len(s.w.pack(body)))
    key = next((k for k in keys if k in live), None)
    if key:
        price = 95000 - 100 * KEYS.index(key)
        need(
            status == 200
            and answer == [tag, key, "KRW", price, 4000, price + 4000, True, answer[-1]]
        )
        need(m[7] == [200, 200, 201])
    elif multi:
        need(status == 200 and answer == ["q2", None, 0, answer[-1]] and m[7] == [])
    else:
        need(status == 502 and answer == ["q1", "hold"] and m[7] == [200, 200, 400])
    if status == 200:
        need(begin <= answer[-1] <= done)
    need(wire[3] == len(s.w.pack(answer + (["0" * 24] if status == 200 else []))))
    need(m[0] == len(m[7]) and 0 < m[1] < m[2] and m[3] > 0 and m[4:6] == [0, 0])
    return done, [key] if key else []


def verify_display(doc, c, k, sku):
    frame = c["frames"][k]
    start, series, clear, last = frame
    need(
        c["shown"] <= start <= c["end"] - 1400
        and clear <= last < c["end"]
        and last >= c["end"] - 130
    )
    target, alt, wrong = doc["references"][sku]
    need(len({target, alt, wrong, doc["blank"]}) == 4)
    prev = start
    full = 0
    for digest, a, b, count, gap in series:
        need(digest in (target, doc["blank"]) and prev <= a <= b < clear)
        need(count > 0 and 0 <= gap <= b - a <= gap * (count - 1))
        if digest == target and gap <= 150:
            full = max(full, b - a)
        prev = b
    return full


def verify_case(doc, c):
    j, end = c["j"], c["end"]
    a, b, z = s.states(j)
    allow = j != 19
    t = sale(c, a)
    need((c["b"] is None) == (a == b) and (c["c"] is None) == (b == z))
    if a != b:
        t = reserve(c["b"], b, t)
    t, first, cost = public(c["first"], b, t)
    reports = []
    for g in range(2):
        mask, cap = s.watch(j, g)
        ranks = s.commands(c["source"], j, g, end)
        eligible = sorted(
            (k for k in free(mask) if 99000 - 100 * KEYS.index(k) <= cap), reverse=True
        )
        need(eligible == ranks["html"] == ranks["offers"])
        need(ranks["property"] == [k for k in eligible if k in free(a)])
        reports.append(
            {
                "rank": ranks,
                "watch": mask,
                "cap": cap,
                "arms": {},
                "goal": max(set(eligible) & free(z), default=None) if allow else None,
            }
        )
    order = LANES[j % 18 :] + LANES[: j % 18]
    need(tuple(c["q"]) == order)
    for k in order:
        g, arm = k.split("-")
        user = reports[int(g)]
        live = s.fresh(first, user["watch"], user["cap"])
        need(live == [x for x in user["rank"]["html"] if x in free(b)])
        want = s.initial(arm, user["rank"], live)
        before, after = c["q"][k]
        hit = []
        if want:
            t, hit = guest(before[0], want, arm in ("bundle", "four"), free(b), t, end)
        repair = arm == "repair" and not hit
        if repair and live:
            t, hit = guest(before[-1], live[:1], False, free(b), t, end)
        need(len(before) == int(bool(want)) + int(bool(repair and live)))
        rows = before + after
        user["arms"][arm] = {
            "first": hit,
            "reads": ["B"] if repair or arm in ("refresh", "amend") else [],
            "listed": sum(len(r[0]) for r in rows),
            "distinct": len({sku for r in rows for sku in r[0]}),
            "quotes": len(rows),
            "carts": sum(bool(r[6][7]) for r in rows),
            "private": [
                sum(sum(r[7]) for r in rows),
                sum(r[6][2] for r in rows),
                sum(r[6][3] for r in rows),
            ],
        }
    need(allow == (c["revoked"] is None) == (c["second"] is not None))
    if b != z:
        t = reserve(c["c"], z, t)
    if allow:
        t, second, last_cost = public(c["second"], z, t)
    else:
        need(t <= c["revoked"] <= c["shown"])
        second, last_cost = [], [0, 0, 0]
    ready = {}
    for k in order:
        g, arm = k.split("-")
        user = reports[int(g)]
        arm_data = user["arms"][arm]
        live = s.fresh(second, user["watch"], user["cap"]) if allow else []
        need((live[0] if live else None) == user["goal"])
        want, keep = s.final(arm, arm_data["first"], live, user["rank"], allow)
        if allow and arm == "amend":
            arm_data["reads"].append("C")
        rows = c["q"][k][1]
        need(len(rows) == int(bool(want)))
        pick = arm_data["first"] if keep else []
        if want:
            t, pick = guest(rows[0], want, arm == "last", free(z), t, end)
        if pick:
            ready[k] = pick[0]
    for sku, r in zip(KEYS if allow else [], c["oracle"], strict=True):
        need(t <= r[1] <= r[2] < end - 1400 and sku == r[0])
        p = 95000 - 100 * KEYS.index(sku)
        need(
            r[3:6]
            == (
                [200, [p, 4000, p + 4000], [200, 200, 201]]
                if sku in free(z)
                else [502, [], [200, 200, 400]]
            )
        )
        t = r[2]
    need(t <= c["shown"] < end - 1500 and set(ready) == set(c["frames"]))
    for k in order:
        g, arm = k.split("-")
        user = reports[int(g)]
        goal, sku = user["goal"], ready.get(k)
        duration = verify_display(doc, c, k, sku) if sku else 0
        grade = (
            ("miss" if goal else "quiet")
            if not sku
            else (
                "unavailable"
                if sku not in free(z)
                else "costly"
                if sku != goal
                else "short"
                if duration < 1000
                else "hit"
            )
        )
        user["arms"][arm].update({"sku": sku, "ms": duration, "grade": grade})
    return {"users": reports, "B": cost, "C": last_cost, "j": j}


def totals(cases, shared=True):
    result = {}
    for arm in s.ARMS:
        row = Counter()
        for c in cases:
            reads = Counter()
            for person in c["users"]:
                cell = person["arms"][arm]
                row[cell["grade"]] += 1
                row["opportunities"] += int(bool(person["goal"]))
                for k in ("listed", "distinct", "quotes", "carts"):
                    row[k] += cell[k]
                reads.update(cell["reads"])
                for name, value in zip(
                    ("wire", "sql", "cpu"), cell["private"], strict=True
                ):
                    row[name] += value
            for key, n in reads.items():
                n = 1 if shared else n
                row["public"] += n
                for name, value in zip(("wire", "sql", "cpu"), c[key], strict=True):
                    row[name] += n * value
        result[arm] = row
    return result


def audit(record):
    need(record["sources"] == sources())
    d = record["main"]
    need(
        d["versions"]["woocommerce"] == "11.4.1" and d["versions"]["wordpress"] == "7.2"
    )
    need(d["seed"][2:] == [h.ZERO, []] and len(d["cases"]) == 20 and d["after"] == 0)
    need(
        set(d["references"]) == set(KEYS)
        and len({r[0] for r in d["references"].values()}) == 16
    )
    t = d["seed"][1]
    cases = []
    for j, c in enumerate(d["cases"]):
        need(j == c["j"] and t <= c["start"])
        cases.append(verify_case(d, c))
        t = c["reset"][1]
    need(d["count"] == 3 + 39 + 304 + sum(r["quotes"] for r in totals(cases).values()))
    pixels = {f[1][-1][0] for j in (0, 1, 17) for f in d["cases"][j]["frames"].values()}
    need(pixels == set(record["pixels"]))
    for key, b64 in record["pixels"].items():
        raw = zlib.decompress(base64.b64decode(b64, validate=True))
        need(sha(raw) == key and len(raw) == 620 * 170 * 4)
    return cases


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    cases = audit(read())
    for k, v in totals(cases).items():
        print(k, dict(v))
