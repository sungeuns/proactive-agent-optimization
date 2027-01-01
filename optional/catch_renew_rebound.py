"""Audit stock snapshots, every private cart and all eight displays independently."""

import base64
import json
import zlib
from collections import Counter

from tools import offerwatch_renew_interval as iv
from tools import offerwatch_renew_rebound as policy

from . import catch_renew_headroom as h

ROOT, sha, w, need = h.ROOT, h.sha, h.w, h.need
OUT = h.FILE.with_name("catch-renew-rebound.json")
PIN = "1b7db0016050e52c2995c0dc96f49084828356524063ad834384462f32bd7071"
ARMS = policy.ARMS
PATTERNS = (
    "11111",
    "00000",
    "10000",
    "11000",
    "01111",
    "00111",
    "10111",
    "11100",
    "11110",
    "00011",
    "00001",
    "11101",
    "11111",
    "11111",
    "01011",
    "01000",
)


def sources():
    files = [
        "optional/catch_renew_rebound_live.py",
        "optional/catch_renew_rebound_run.sh",
        "tools/offerwatch_renew_rebound.py",
        "research/catch-renew-rebound-plan.ko.md",
    ]
    return {**h.sources(), **{k: sha((ROOT / k).read_bytes()) for k in files}}


def collect(folder):
    d = json.loads((folder / "trial.json").read_bytes())
    pixels = {}
    for c in d["cases"]:
        need(c == json.loads((folder / f"{c['j']}.json").read_bytes()))
        for runs in c["samples"].values():
            for digest, _ in runs:
                if digest not in pixels and digest != d["blank"]:
                    raw = (folder / (digest + ".bgra")).read_bytes()
                    need(sha(raw) == digest and len(raw) == 620 * 170 * 4)
                    pixels[digest] = base64.b64encode(zlib.compress(raw, 9)).decode()
    return {"main": d, "pixels": pixels}


def capture(folder):
    return {"sources": sources(), **collect(folder)}


def verify_images(record):
    d = record["main"]
    need(
        d["versions"]["woocommerce"] == "11.4.1"
        and d["seed"][2:] == [h.ZERO, []]
        and d["after"] == 0
    )
    need(set(d["references"]) == set(w.KEYS))
    all_images = {d["blank"]}
    for actual, other, wrong in d["references"].values():
        need(len({actual, other, wrong, d["blank"]}) == 4 and actual not in all_images)
        all_images.add(actual)
    used = {
        digest
        for c in d["cases"]
        for runs in c["samples"].values()
        for digest, _ in runs
    }
    need(used == {d["blank"], *record["pixels"]})
    for k, v in record["pixels"].items():
        raw = zlib.decompress(base64.b64decode(v, validate=True))
        need(len(raw) == 620 * 170 * 4 and sha(raw) == k)


def sale(d):
    n, v = d["normal"], d["active"]
    need(n[0] <= n[1] <= v[0] <= v[1] < d["end"])
    for i, (k, x, y) in enumerate(zip(w.KEYS, n[2], v[2], strict=True)):
        need(x == [k, 120000, False, 0, 0, x[5], 120000] and n[0] <= x[5] <= n[1])
        need(
            y == [k, 95000 - i * 100, True, y[3], d["end"], x[5], 120000]
            and y[3] <= v[1]
        )
    return v[1]


def cart(q, k, yes, t):
    price = 95000 - 100 * w.KEYS.index(k)
    need(q[0] == k and t <= q[1] <= q[2] < q[1] + 6500)
    want = (
        [200, [price, 4000, price + 4000], [200, 200, 201], [229, 71, 189, 84]]
        if yes
        else [502, [], [200, 200, 400], [229, 71, 198, 13]]
    )
    need(q[3:] == want)
    return q[2]


def act(row, t, held):
    need(t <= row[0] <= row[1] and row[2:] == [[1, 1, 1] if held else h.ZERO, []])
    return row[1]


def action(entry, ids, earliest, latest):
    arm, on, t, u, identifier = entry
    need(earliest <= t <= u <= latest and type(identifier) is int and identifier > 0)
    need(type(on) is bool and on == (arm not in ids))
    if on:
        ids[arm] = identifier
    else:
        need(ids.pop(arm) == identifier)
    return u


def trace(d, c, arm, sku):
    ref, other, wrong = d["references"][sku]
    codes = {d["blank"]: "blank", ref: "match", other: "wrong", wrong: "wrong"}
    pixels = []
    last = None
    for digest, ts in c["samples"][arm]:
        need(last != digest and ts)
        pixels.extend([n, codes.get(digest, "unknown")] for n in ts)
        last = digest
    return pixels


def timeline(c, pixels):
    base = c["start"]
    states = [[0, "wait"]]
    for step in c["steps"][2:]:
        if states[-1][1] == "revoked":
            break
        if "revoke" in step:
            states.append([step["revoke"] - base, "revoked"])
        elif step["stage"] == "C" or "change" in step:
            if step["stage"] != "C":
                a, b = step["change"][:2]
                if b > a:
                    states.append([a - base, "changing"])
                t = b
            else:
                t = step["observed"]
            states.append([t - base, "ok" if step["oracle"][3] == 200 else "stock"])
    return {"states": states, "until": c["end"] - base, "pixels": pixels}


def rowcheck(c, d):
    j = c["j"]
    n = j % 16
    i = (5 * j + 3 + 7 * (j // 16)) % 16
    sku = w.KEYS[i]
    end = c["end"]
    need(sku == c["sku"] and (c["start"] + 12000) // 1000 * 1000 == end)
    need(c["start"] <= c["normal"][0])
    t = act(c["hold"], sale(c), True)
    t = cart(c["before"], sku, False, t)
    ids = {}
    spent = set()
    alive = set()
    calls = Counter()
    shown = Counter()
    size = Counter()
    granted = True
    prior = "0"
    for idx, (step, ch, r) in enumerate(
        zip("ABCDE", PATTERNS[n], c["steps"], strict=True)
    ):
        need(
            r["stage"] == step and t + {"D": 220, "E": 1180}.get(step, 0) <= r["begin"]
        )
        t = r["begin"]
        if (n, step) in ((12, "C"), (13, "D")):
            need(t <= r["revoke"])
            t = r["revoke"]
            granted = False
        else:
            need("revoke" not in r)
        ok = ch == "1"
        if ch != prior:
            t = act(r["change"], t, not ok)
        else:
            need("change" not in r)
        prior = ch
        a, b, counts, items = r["snapshot"]
        need(t <= a <= b <= r["observed"] and counts == (h.ZERO if ok else [1, 1, 1]))
        for k, item in zip(w.KEYS, items, strict=True):
            price = 95000 - 100 * w.KEYS.index(k)
            held = k == sku and not ok
            need(
                item[:6] == [k, price, True, 1, int(held), not held]
                and a <= item[10] <= b
            )
        for mode in ARMS[:4]:
            doc = w.publish(r["snapshot"], mode)
            k = w.rows(doc, mode, end)[i]
            need(
                k
                == (95000 - 100 * i, sku, ok if mode in ("text", "property") else True)
            )
        # Reconstruct expected queries independently of the live state machine.
        want = set()
        if granted:
            if step == "A":
                want.update(("html", "offers"))
            if step == "B":
                want.add("queued")
            if step in "CDE":
                want.add("poll")
                if ok and "watch" not in alive:
                    want.add("watch")
                if step == "C":
                    want.add("gate")
            if ok:
                want.update({"text", "property"} - spent)
        if not granted:
            alive.clear()
        elif not ok:
            alive.difference_update(("text", "property", "watch", "poll"))
        t = r["observed"]
        shift = (j + idx) % len(ARMS)
        need(
            list(r["queries"]) == [k for k in ARMS[shift:] + ARMS[:shift] if k in want]
        )
        for arm, q in r["queries"].items():
            t = cart(q, sku, ok, t)
            calls[arm] += 1
            size[arm] += sum(q[6])
            spent.add(arm)
            if ok:
                alive.add(arm)
        desired = alive if step in "CDE" else set()
        need(len(r["actions"]) == len(desired ^ set(ids)))
        at = r.get("revoke", r["observed"])
        for event in r["actions"]:
            arm, on = event[:2]
            need(on == (arm in desired))
            if (on or arm == "poll") and "revoke" not in r:
                at = max(at, t)
            at = action(event, ids, at, r["oracle"][1])
            shown[arm] += int(on)
        need(set(ids) == desired)
        need(cart(r["oracle"], sku, ok, max(t, at)) <= r["finish"])
        t = r["finish"]
    need(t + 1250 <= c["closing"])
    t = c["closing"]
    for event in c["clear"]:
        need(event[1] is False)
        t = action(event, ids, t, c["cleared"])
    need(not ids and t <= c["cleared"] < end - 200 and end - 100 <= c["blank_at"] < end)
    post = c["post"]
    need(end + 1080 <= post[0] <= post[1] and set(c["samples"]) == set(ARMS))
    for k, row, active in zip(w.KEYS, post[2], c["active"][2], strict=True):
        need(row == [k, 120000, False, *active[3:]])
    act(c["reset"], post[1], False)
    result = {}
    for arm in ARMS:
        px = trace(d, c, arm, sku)
        data = timeline(c, px)
        report = iv.grade(data)
        need(
            px[0][0] + c["start"] < c["steps"][0]["begin"]
            and c["cleared"] <= px[-1][0] + c["start"] < end
        )
        need(
            report["closed"]
            and not report["wrong"]
            and report["shown"] == bool(shown[arm])
        )
        result[arm] = {
            **report,
            "calls": calls[arm],
            "shows": shown[arm],
            "bytes": size[arm],
            "samples": len(px),
        }
    return {
        "j": j,
        "sku": sku,
        "pattern": PATTERNS[n],
        "states": data["states"],
        "until": data["until"],
        "rows": result,
    }


def totals(cases):
    totals = {}
    for arm in ARMS:
        rows = [c["rows"][arm] for c in cases]
        stats = {
            k: sum(r[k] for r in rows)
            for k in (
                "opportunity",
                "hit",
                "clean",
                "shown",
                "shows",
                "stock",
                "stock_ms",
                "revoked",
                "revoked_ms",
                "calls",
                "bytes",
                "changing",
                "unknown",
                "samples",
                "gaps",
            )
        }
        stats.update(
            first_bad=sum(r["first"] == "stock" for r in rows),
            max_gap=max(r["gap_ms"] for r in rows),
        )
        totals[arm] = stats
    return totals


def audit(record):
    need(sources() == record["sources"])
    verify_images(record)
    d = record["main"]
    need(len(d["cases"]) == 32)
    t = d["seed"][1]
    cases = []
    for j, c in enumerate(d["cases"]):
        need(c["j"] == j and t <= c["start"])
        cases.append(rowcheck(c, d))
        t = c["reset"][1]
    need(d["count"] == 1 + 6 * 32 + sum(r["calls"] for r in totals(cases).values()))
    return cases


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    for k, row in totals(verified()).items():
        print(k, row)
