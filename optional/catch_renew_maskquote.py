"""Rebuild both request bodies and check SKU selection independently."""

import json
from collections import Counter

from . import catch_renew_shortlist as a

s, need, sha, ROOT = a.s, a.need, a.sha, a.ROOT
OUT = a.OUT.with_name("catch-renew-maskquote.json")
PIN = "c942baeb2fb1665474b199d910d7d2a6c5df43ed83b9079e51ced937a27bdf70"


def sources():
    names = [
        "optional/catch_renew_maskquote_live.py",
        "optional/catch_renew_maskquote_run.sh",
        "research/catch-renew-maskquote-plan.ko.md",
    ]
    return {**a.sources(), **{k: sha((ROOT / k).read_bytes()) for k in names}}


def capture(folder):
    return {
        "sources": sources(),
        "main": json.loads((folder / "trial.json").read_bytes()),
    }


def measure(r, keys, compact, live, t, end):
    # The request is the only semantic difference. Validate it before applying the
    # shared response validator, which expects a list-shaped request.
    code = sum(1 << s.KEYS.index(k) for k in keys)
    need([k for k in reversed(s.KEYS) if k in a.free(code)] == keys)

    def size(value):
        return len(s.w.pack(["q2", value, "KR", "63122", 1, "0" * 24, r[2] + 6000]))

    wire = r[7]
    need(wire[1] == size(code if compact else keys))
    need(wire[0] == 227 + len(str(wire[1])))
    standard = [wire[0], size(keys), *wire[2:]]
    stop, chosen = a.guest([*r[:7], standard], keys, True, live, t, end)
    return stop, chosen, sum(wire)


def audit(record):
    d = record["main"]
    need(sources() == record["sources"] and d["versions"]["woocommerce"] == "11.4.1")
    need(d["seed"][2:] == [a.h.ZERO, []] and d["after"] == 0 and len(d["cases"]) == 20)
    end = d["end"]
    normal, active = d["normal"], d["active"]
    need(d["seed"][1] <= normal[0] <= normal[1] <= active[0] <= active[1] < end)
    t = active[1]
    for i, (k, x, y) in enumerate(zip(s.KEYS, normal[2], active[2], strict=True)):
        need(x == [k, 120000, False, 0, 0, x[5], 120000])
        need(y == [k, 95000 - i * 100, True, y[3], end, x[5], 120000])
    totals = {n: Counter() for n in (2, 4, 6, 8)}
    for j, c in enumerate(d["cases"]):
        z = s.states(j)[-1]
        live = a.free(z)
        t = a.reserve(c["hold"], z, t)
        start, done, counts, items = c["source"]
        need(t <= start <= done and counts == a.h.orders(live))
        for i, (k, x) in enumerate(zip(s.KEYS, items, strict=True)):
            need(x[:6] == [k, 95000 - i * 100, True, 1, int(k not in live), k in live])
            need(start <= x[10] <= done)
        t = done
        for i, pair in zip(range(8), c["queries"], strict=True):
            mask, cap = s.watch(j, i % 2)
            keys = [
                k
                for k in reversed(s.KEYS)
                if k in a.free(mask) and 99000 - 100 * s.KEYS.index(k) <= cap
            ]
            need(keys == s.commands(c["source"], j, i % 2, end)["offers"])
            if j == 19 or not keys:
                need(pair == [])
                continue
            expected = [k for k in keys if k in live][:1]
            delta = Counter(quotes=1, listed=len(keys), correct=len(expected))
            for p, r in zip(range(2), pair, strict=True):
                compact = bool((i + j + p) % 2)
                t, chosen, total = measure(r, keys, compact, live, t, end)
                need(chosen == expected)
                delta["compact" if compact else "batch"] = total
            for n, counts_for_n in totals.items():
                if i < n:
                    counts_for_n.update(delta)
        need(
            t <= c["reset"][0] <= c["reset"][1] < end
            and c["reset"][2:] == [a.h.ZERO, []]
        )
        t = c["reset"][1]
    need(d["count"] == 1 + 2 * totals[8]["quotes"])
    return {n: dict(count) for n, count in totals.items()}


def verify():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(verify())
