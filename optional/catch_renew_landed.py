"""Replay delivered-cost evidence, guest cart checks and desktop observations."""

import base64
import json
import zlib

from tools import offerwatch_renew_landed as p

from . import catch_renew_headroom as h
from . import catch_renew_landed_cases as fixed
from . import catch_renew_shortlist as earlier

ROOT, sha, need = h.ROOT, h.sha, h.need
OUT = ROOT / "results/measured/catch-renew-landed.json"
PIN = "fe44353c2708d25533a26fa26a4d6f0176c2a32a57268f48321a25ea73f057a2"
LANES = [f"{g}-{m}" for g in range(2) for m in p.MODES]


def sources():
    paths = [
        "optional/catch_renew_landed" + tail
        for tail in (".php", "_store.py", "_cases.py", "_live.py", "_run.sh")
    ]
    paths += [
        "tools/offerwatch_renew_landed.py",
        "research/catch-renew-landed-plan.ko.md",
    ]
    return {**h.sources(), **{s: sha((ROOT / s).read_bytes()) for s in paths}}


def capture(folder):
    return {**h.capture(folder), "inputs": sources()}


def sale(c):
    t, end = c["start"], c["end"]
    need(end == (t + 10500) // 1000 * 1000)
    n, a, z = c["regular"], c["deal"], c["post"]
    need(t <= n[0] <= n[1] <= a[0] <= a[1] < end)
    need(
        end + 1080 <= z[0] <= z[1] <= c["reset"][0] <= c["reset"][1]
        and c["reset"][2:] == [h.ZERO, []]
    )
    for i, (sku, x, y, w) in enumerate(zip(h.w.KEYS, n[2], a[2], z[2], strict=True)):
        need(x == [sku, 120000, False, 0, 0, x[5], 120000] and n[0] <= x[5] <= n[1])
        need(
            y == [sku, 95000 - 100 * i, True, y[3], end, x[5], 120000] and y[3] <= a[1]
        )
        need(w == [sku, 120000, False, *y[3:]])
    return a[1]


def cart(row, g, terms, earliest, end):
    marker, t, u, code, amounts, status, wire = row
    unit, a, b, held = terms
    fee = (a, b)[g]
    need(marker == g and earliest <= t <= u < min(end, t + 6500))
    if held:
        need([code, amounts, status] == [502, [], [200, 200, 400]])
        need(wire == [229, 71, 198, 13])
    else:
        need([code, amounts, status] == [200, [unit, fee, unit + fee], [200, 200, 201]])
        body = p.pack(["q1", fixed.KEY, "KRW", *amounts, True, t, "0" * 24])
        need(wire == [229, 71, 189, len(body)])
    return u


def verify_case(d, c):
    j, end = c["j"], c["end"]
    terms = fixed.scenario(j)
    t = sale(c)
    result = {"j": j, "by": []}
    for i, (x, r) in enumerate(zip(c["steps"], terms, strict=True)):
        u, v = x["data"][:2]
        price, a, b, held = r
        need(t <= u <= v < end and x["rev"] == 5 * j + i + 1)
        need(
            x["data"][2:]
            == [fixed.KEY, price, [a, b], not held, end, [1] * 3 if held else h.ZERO]
        )
        need(len(x["carts"]) == 2)
        t = v
        for g, q in enumerate(x["carts"]):
            t = cart(q, g, r, t, end)
        if i == 0:
            need(t <= c["stopped"])
            t = c["stopped"]
        if i == 3:
            need(t <= c["wake"] <= c["resumed"] < end)
            t = c["resumed"]
            need(("revoked" in c) == (j % 16 == 15))
            if "revoked" in c:
                need(t <= c["revoked"])
                t = c["revoked"]
    consent = "revoked" not in c
    need(len(c["decisions"]) == len(c["lengths"]) == len(c["audit"]) == 2)
    for g in range(2):
        key = fixed.address(g)
        before = [fixed.segment(x, g) for x in c["steps"][:4]]
        docs = p.pages(key, before)
        need(c["lengths"][g] == {m: len(raw.encode()) for m, raw in docs.items()})
        decisions = p.resume(
            key, before[0], *before[-1][:2], docs, fixed.CAP, c["wake"]
        )
        need(p.pack(c["decisions"][g]) == p.pack(decisions))
        rows = [x["carts"][g][4] for x in c["steps"]]
        wanted = (
            consent
            and any(len(r) > 0 and r[-1] > fixed.CAP for r in rows[:3])
            and all(len(r) > 0 and r[-1] <= fixed.CAP for r in rows[3:])
        )
        result["by"].append(
            {"rows": rows, "wanted": wanted, "consent": consent, "lanes": {}}
        )
    ix = j % len(LANES)
    expected = [
        k
        for k in LANES[ix:] + LANES[:ix]
        if consent and c["decisions"][int(k[0])][k[2:]]
    ]
    need(list(c["quotes"]) == expected)
    frames = set()
    for k in LANES:
        g, m = int(k[0]), k[2:]
        q = c["quotes"].get(k)
        visible = bool(q and q[4] and q[4][-1] <= fixed.CAP)
        ms = 0
        if visible:
            frames.add(k)
            ms = earlier.verify_display(d, c, k, str(q[4][-1]))
            need(ms >= 1000 and c["frames"][k][-1] <= c["cleared"])
        result["by"][g]["lanes"][m] = {
            "candidate": c["decisions"][g][m],
            "cart": int(bool(q)),
            "ms": ms,
            "bytes": sum(q[6]) if q else 0,
            "doc": c["lengths"][g][m],
        }
    need(set(c["frames"]) == frames)
    for k, q in c["quotes"].items():
        t = cart(q, int(k[0]), terms[-1], t, end)
    for g, q in enumerate(c["audit"]):
        t = cart(q, g, terms[-1], t, end)
    need(t <= c["shown"] < end - 1750 and end - 85 <= c["cleared"] < end)
    return result


def audit(record):
    d = record["main"]
    need(record["inputs"] == sources())
    need(
        d["versions"]["woocommerce"] == "11.4.1" and d["versions"]["wordpress"] == "7.2"
    )
    need(d["seed"][2:] == [h.ZERO, []] and d["after"] == 0 and len(d["cases"]) == 32)
    need(d["count"] == 1 + 32 * 12 + sum(len(c["quotes"]) for c in d["cases"]))
    cases = []
    t = d["seed"][1]
    expect = set()
    keys = set()
    for j, c in enumerate(d["cases"]):
        need(c["j"] == j and t <= c["start"])
        cases.append(verify_case(d, c))
        t = c["reset"][1]
        for k, x in c["frames"].items():
            keys.add(str(c["quotes"][k][4][-1]))
            if j in (0, 1, 17, 21):
                expect.add(x[1][-1][0])
    need(
        set(d["references"]) == keys
        and len({v[0] for v in d["references"].values()}) == len(keys)
    )
    need(set(record["pixels"]) == expect)
    for code, s in record["pixels"].items():
        img = zlib.decompress(base64.b64decode(s, validate=True))
        need(len(img) == 620 * 170 * 4 and sha(img) == code)
    return cases


def totals(cases):
    allrows = [row for trial in cases for row in trial["by"]]
    result = {}
    for mode in p.MODES:
        rows = [r["lanes"][mode] for r in allrows]
        hit = sum(
            r["wanted"] and obs["ms"] >= 1000
            for r, obs in zip(allrows, rows, strict=True)
        )
        result[mode] = {
            "hit": hit,
            "miss": sum(r["wanted"] for r in allrows) - hit,
            "false": sum(bool(x["ms"]) for x in rows) - hit,
            **{
                key: sum(x[key] for x in rows)
                for key in ("candidate", "cart", "bytes", "doc")
            },
        }
    return result


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(json.dumps(totals(verified())))
