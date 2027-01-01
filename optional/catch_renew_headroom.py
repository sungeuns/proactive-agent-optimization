"""Replay merchant holds, independent guest carts and pre-expiry desktop samples."""

import base64
import json
import zlib
from collections import Counter

from tools import offerwatch_renew_headroom as w

from . import catch_renew_bell as bell

ROOT = bell.ROOT
FILE = ROOT / "results/measured/catch-renew-headroom.json"
PIN = "1050f204fe4e993fe99d38a451c2b088bdb271ced1961fad25217ab07a1726c8"
need = w.require
sha = bell.sha
ZERO = [0, 0, 0]


def sources():
    extra = [
        "optional/catch_renew_headroom" + x for x in [".php", "_live.py", "_run.sh"]
    ] + [
        "research/catch-renew-headroom-plan.ko.md",
        "tools/offerwatch_renew_headroom.py",
    ]
    return {**bell.inputs(), **{k: sha((ROOT / k).read_bytes()) for k in extra}}


def capture(folder):
    main = json.loads((folder / "trial.json").read_bytes())
    images = {}
    for c in main["cases"]:
        j = c["j"]
        need(c == json.loads((folder / f"{j}.json").read_bytes()))
        if j in (0, 1, 17, 21):
            for key, frame in c["frames"].items():
                raw = (folder / f"{j}-{key}.bgra").read_bytes()
                need(sha(raw) == frame[1][-1][0])
                images[sha(raw)] = base64.b64encode(zlib.compress(raw, 9)).decode()
    return {"inputs": sources(), "main": main, "pixels": images}


def free_sets(j):
    if j < 16:
        first = {w.KEYS[(j * 5 + 3) % 16]}
    elif j < 21:
        first = {w.KEYS[(i * 7 + 5) % 16] for i in range(4 * (20 - j))}
    else:
        all_keys = set(w.KEYS)
        return [
            (all_keys, all_keys - {"WX-116"}),
            ({"WX-116"}, {"WX-101"}),
            (set(), {"WX-112"}),
            (all_keys, set()),
            (all_keys, all_keys),
        ][j - 21]
    return first, first


def orders(free):
    return ZERO if len(free) == 16 else [1, 1, 16 - len(free)]


def phase(c, old, new):
    j, begin, end = c["j"], c["start"], c["end"]
    need(end == (begin + 8500) // 1000 * 1000)
    keys = ["normal", "active", "baseline", "reserved", "first"]
    need((old != new) == (c["update"] is not None))
    if old != new:
        keys.append("update")
        need(c["update"][2:] == [orders(new), []])
    if j != 25:
        keys.append("second")
    else:
        need(c["first"] == c["second"])
    for name in keys:
        a, b = c[name][:2]
        need(begin <= a <= b)
        begin = b
    need(begin <= c["at"] < end - 1400)
    need(c["reserved"][2:] == [orders(old), []])
    post = c["post"]
    need(
        end + 1080 <= post[0] <= post[1] <= c["cleared"][0] <= c["cleared"][1]
        and c["cleared"][2:] == [ZERO, []]
    )
    n, a = c["normal"], c["active"]
    for i, (k, x, y, z) in enumerate(zip(w.KEYS, n[2], a[2], post[2], strict=True)):
        need(x == [k, 120000, False, 0, 0, x[5], 120000] and n[0] <= x[5] <= n[1])
        need(y == [k, 95000 - 100 * i, True, y[3], end, x[5], 120000] and y[3] <= a[1])
        need(z == [k, 120000, False, *y[3:]])
    for name, free in (("baseline", set(w.KEYS)), ("first", old), ("second", new)):
        start, done, counts, items = c[name]
        need(counts == orders(free))
        for i, (k, r, b) in enumerate(
            zip(w.KEYS, items, c["baseline"][3], strict=True)
        ):
            need(
                r[:5] == [k, 95000 - 100 * i, True, 1, int(k not in free)]
                and r[5] is (k in free)
            )
            need(start <= r[10] <= done and w.pack(r[6:10]) == w.pack(b[6:10]))
            need(
                r[9]["low_stock_remaining"] == 1
                and r[9]["limits"] == {"minimum": 1, "maximum": 1, "multiple_of": 1}
            )
            need(
                r[9]["stock_availability"]["text"] == "1 in stock"
                and r[9]["sold_individually"] is False
            )


def cart(row, k, free, after, end):
    sku, t, u, outer, totals, inner, wire, code = row
    need(sku == k and after <= t <= u < end - 1400)
    need(len(wire) == 4 and all(type(n) is int and n > 0 for n in wire))
    if sku in free:
        price = 95000 - 100 * w.KEYS.index(k)
        need(
            code == "ok"
            and inner == [200, 200, 201]
            and outer == 200
            and totals == [price, 4000, price + 4000]
        )
    else:
        need(
            code == "woocommerce_rest_product_partially_out_of_stock"
            and inner == [200, 200, 400]
            and outer == 502
            and totals == []
        )
    return u


def shown(doc, frame, sku, after, end):
    start, series, clear, last = frame
    need(after <= start <= end - 1400 and clear <= last < end and last >= end - 130)
    target, other, wrong = doc["references"][sku]
    need(len({target, other, wrong, doc["blank"]}) == 4)
    prev = start
    longest = 0
    for key, a, b, count, gap in series:
        need(key in (doc["blank"], target) and prev <= a <= b < clear)
        need(count > 0 and 0 <= gap <= b - a <= gap * (count - 1) and gap <= 35)
        prev = b
        if key == target:
            longest = max(longest, b - a)
    return longest


def verify_case(doc, c):
    j, t, e = c["j"], c["at"], c["end"]
    old, new = free_sets(j)
    phase(c, old, new)
    consent = j != 25
    expected = max(new) if consent and new else None
    need(all(set(c[x]) == set(w.LANES) for x in ("sizes", "candidates", "traces")))
    selected = {}
    for i in range(7):
        mode = w.LANES[(i + j) % 7]
        raw = w.publish(c["second" if mode == "refresh" else "first"], mode)
        need(len(raw) == c["sizes"][mode])
        chosen = w.rank(raw, mode, c["at"], e, consent)
        valid = (
            new
            if mode == "refresh"
            else old
            if mode in ("property", "text")
            else set(w.KEYS)
        )
        need(
            chosen
            == c["candidates"][mode]
            == (
                sorted(valid, reverse=True)[: 16 if mode == "walk" else 1]
                if consent
                else []
            )
        )
        count = 0
        for sku in chosen:
            t = cart(c["traces"][mode][count], sku, new, t, e)
            count += 1
            if sku in new:
                selected[mode] = sku
                break
        need(len(c["traces"][mode]) == count)
    for k, row in zip(w.KEYS if consent else [], c["verify"], strict=True):
        t = cart(row, k, new, t, e)
    need(set(c["frames"]) == set(selected))
    arms = {}
    for m, rows in c["traces"].items():
        pick = selected.get(m)
        duration = shown(doc, c["frames"][m], pick, t, e) if pick else 0
        status = (
            "hold"
            if not pick
            else "wrong"
            if pick != expected
            else "short"
            if duration < 1000
            else "hit"
        )
        arms[m] = [
            status,
            duration,
            len(rows),
            sum(sum(r[6]) for r in rows),
            sum(r[2] - r[1] for r in rows),
        ]
    return {
        "goal": expected,
        "before": sorted(old),
        "after": sorted(new),
        "consent": consent,
        "arms": arms,
    }


def audit(data):
    d = data["main"]
    need(data["inputs"] == sources())
    need(
        d["versions"]["woocommerce"] == "11.4.1" and d["versions"]["wordpress"] == "7.2"
    )
    need(d["seed"][2:] == [ZERO, []] and d["after"] == 0 and len(d["cases"]) == 26)
    need(
        set(d["references"]) == set(w.KEYS)
        and len({v[0] for v in d["references"].values()}) == 16
    )
    result = []
    t = d["seed"][1]
    for j, c in enumerate(d["cases"]):
        need(c["j"] == j and t <= c["start"])
        result.append(verify_case(d, c))
        t = c["cleared"][1]
    need(
        d["requests"]
        == 1 + d["codes"]
        == 401 + sum(a[2] for c in result for a in c["arms"].values())
    )
    pixels = {
        frame[1][-1][0]
        for j in (0, 1, 17, 21)
        for frame in d["cases"][j]["frames"].values()
    }
    need(set(data["pixels"]) == pixels)
    for key, image in data["pixels"].items():
        raw = zlib.decompress(base64.b64decode(image, validate=True))
        need(len(raw) == 620 * 170 * 4 and sha(raw) == key)
    return result


def summary(cases):
    output = {}
    for m in w.LANES:
        rows = [c["arms"][m] for c in cases]
        counts = Counter(x[0] for x in rows)
        output[m] = [
            counts["hit"],
            sum(bool(c["goal"]) for c in cases),
            sum(x[2] for x in rows),
            sum(x[3] for x in rows),
            sum(x[4] for x in rows),
            counts["wrong"],
            counts["short"],
        ]
    return output


def read():
    raw = FILE.read_bytes()
    need(sha(raw) == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    result = audit(read())
    for group in [result[:16], result[16:21], result[21:], result]:
        print(summary(group))
