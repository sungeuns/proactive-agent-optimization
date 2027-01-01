"""Offline differential test of a frozen weekly snapshot, without live alerts."""

import argparse
import gzip
import hashlib
import json
import os
import random
import subprocess
import tempfile
from pathlib import Path

from tools import lantern_latch_pulse_gap_window_resume as w
from tools.sale_times import require, unique

p = w.p
ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples/resume"
STEM = "lantern-latch-pulse-gap-window-exchange"
PLAN = ROOT / "research" / (STEM + "-plan.ko.md")
FILE = ROOT / "results/measured" / (STEM + ".json")
SAMPLE = EXAMPLE / "vectors.json"
E = 1700000000000
H = 10800000
W = 604800000
LIMIT = 999999999999
KEYS = ("catalog", "series", "epoch", "width", "scope")
REJECT = {"status": "reject"}
STEPS = [0, 1, 10, 100, 1000, 10000, 149999]
PIN = "a28f177ebc1a48d211c30eb42526f0065a453b4df482bbec9db66c68e7ecdac3"


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return (
        json.dumps(value, ensure_ascii=True, indent=2, sort_keys=True).encode() + b"\n"
    )


def sample():
    return json.loads(
        (EXAMPLE / "CONTRACT.md").read_text().split("```json\n")[1].splitlines()[0]
    )


def original(c):
    ledger = [w.csv.CHANGES]
    counts = {}
    for sku, t, price in c["ledger"]:
        counts[sku] = counts.get(sku, 0) + 1
        ledger.append(f"{sku},{counts[sku]},{t},{price},1")
    items = {k: (a, b) for k, a, b in c["catalog"]}
    return w.snapshot(
        c["series"],
        c["epoch"],
        items,
        "\n".join(ledger).encode(),
        c["width"],
        c["scope"],
        c["at"],
        c["firm"],
        c["sale"],
    )


def paths(c):
    # Forward data only. No use of the reference grouping or interval routines.
    n = len(c["catalog"])
    k = max(1, n // c["width"])
    rows = {
        sku: []
        for i, (sku, _, _) in enumerate(c["catalog"])
        if i * k // n == c["scope"]
    }
    for name, offset, price in c["ledger"]:
        if name in rows:
            rows[name].append((offset + c["epoch"], price))
    return rows


def entry(path, cap, at):
    prev = path[0][1]
    stamp = None
    for t, price in path[1:]:
        if price > cap:
            stamp = None
        elif prev > cap:
            stamp = t
        prev = price
    return stamp if stamp is not None and stamp > at - H else None


def client(c, raw, sku="BOOK", cap=100000, **extra):
    return (
        {k: c[k] for k in KEYS}
        | {
            "sku": sku,
            "cap": cap,
            "start": c["epoch"] + 500,
            "stop": c["epoch"] + W,
            "now": c["at"],
            "prior": None,
            "packet": raw.decode(),
            "pin": digest(raw),
        }
        | extra
    )


def expected(c, watched, call):
    t = entry(watched, call["cap"], c["at"])
    prior = call["prior"]
    if prior and t and t <= prior["at"] and t != prior["seen"]:
        return REJECT
    if not t or t <= call["start"] or (prior and t <= prior["claimed"]):
        return {"status": "empty", "pending": None}
    sale = min(prior["sale"], c["sale"]) if prior and t == prior["seen"] else c["sale"]
    until = min(c["firm"], sale, t + H, call["stop"])
    if call["now"] + 3630 >= until:
        return {"status": "expired", "pending": None}
    return {
        "status": "pending",
        "pending": {
            "sku": call["sku"],
            "origin": t,
            "at": c["at"],
            "until": until,
            "total": watched[-1][1],
        },
    }


def group_case(j, rng):
    n = 1 + j % 100
    width = [1, 5, 10, 20, 100][j // 100 % 5]
    scope = rng.randrange(max(1, n // width))
    names = [f"SKU{i}" for i in range(n)]
    rng.shuffle(names)
    catalog = [[k, 97, 105] for k in names]
    now = H + 6000
    ledger = []
    ticks = [0, 500, 5999, 6000, 6001, now - 3700, now - 100, now]
    for i, sku in enumerate(names):
        last = 0
        for step, offset in enumerate(ticks):
            if j % 4 == 0 and i % 100 == 0:
                price = [110, 100, 116, 97, 104, 108, 95, 100][step]
            else:
                if step and rng.randrange(3) == 0:
                    continue
                price = rng.randint(94, 110)
            if price != last:
                ledger.append([sku, offset, price])
                last = price
    return {
        "series": "Shop.A-2",
        "epoch": E,
        "catalog": catalog,
        "width": width,
        "scope": scope,
        "at": E + now,
        "firm": E + now + 5000,
        "sale": E + W,
        "ledger": ledger,
    }


def vectors():
    c = sample()
    raw = original(c)
    require(
        digest(raw)
        == "f6efa27394348715b5ee9fb90ee609f1d58310161d9aeb4a3671e7b27a4284b6"
    )
    book = paths(c)["BOOK"]
    public, private = [], []

    def seller(label, spec, ok=False):
        value = original(spec).decode() if ok else p.encode(REJECT).decode()
        public.append({"name": label, "call": spec, "line": value})

    def agent(label, args, ok=False):
        call = client(c, raw, **args)
        private.append(
            {
                "name": label,
                "call": call,
                "expect": expected(c, book, call) if ok else REJECT,
            }
        )

    seller("reentry", c, True)
    # Last group has five members here, first one has six.
    block = group_case(110, random.Random(31))
    block.update(scope=1)
    seller("uneven groups", block, True)
    for offset in (-1, 0, 1):
        seller(
            f"three hours {offset:+d}",
            dict(c, at=E + H + 2000 + offset, firm=E + H + 7000 + offset, sale=E + W),
            True,
        )
    seller("missing opening", dict(c, ledger=c["ledger"][1:]))
    seller(
        "future outside scope",
        dict(c, width=1, ledger=c["ledger"] + [["BOOK", 8001, 100010]]),
    )
    seller("duplicate sku", dict(c, catalog=c["catalog"] * 2))
    seller("boolean scope", dict(c, scope=False))
    seller("zero amount", dict(c, ledger=c["ledger"] + [["BOOK", 8000, 0]]))
    seller("extra field", dict(c, cap=20))
    seller("flat revision", dict(c, ledger=c["ledger"] + [["PEN", 8000, 90000]]))
    seller("same ms", dict(c, ledger=c["ledger"] + [["PEN", 0, 95000]]))
    seller("promise too long", dict(c, firm=c["at"] + 5001))
    seller("ended", dict(c, sale=c["at"]))
    seller("empty scope", dict(c, scope=1))
    seller("non-ascii", dict(c, series="상점"))
    seller("wrong arity", dict(c, catalog=[c["catalog"][0] + [3], c["catalog"][1]]))
    agent("new entry", {}, True)
    agent("right edge", {"cap": 101999}, True)
    agent("earlier entry", {"cap": 102000, "start": E}, True)
    agent("already low at enrollment", {"cap": 102000}, True)
    agent("cap below current", {"cap": 99999}, True)
    agent("exact enrollment", {"start": E + 2000}, True)
    agent("last ms", {"now": c["at"] + 1369}, True)
    agent("margin equality", {"now": c["at"] + 1370}, True)
    agent("watch ending", {"stop": c["at"] + 3630}, True)
    prior = {"at": E + 4000, "seen": E + 2000, "sale": E + 50000, "claimed": 0}
    agent("claimed", {"prior": dict(prior, claimed=E + 2000)}, True)
    agent("clipped", {"prior": dict(prior, sale=E + 7000)}, True)
    agent("shorter effective sale", {"prior": dict(prior, sale=E + 12000)}, True)
    agent(
        "new after claim",
        {"prior": dict(prior, at=E + 300, seen=E + 100, claimed=E + 100), "start": E},
        True,
    )
    agent("absent until now", {"prior": dict(prior, seen=None)})
    agent("replay", {"prior": dict(prior, at=c["at"])})
    agent("future", {"now": c["at"] - 1})
    agent("other pin", {"pin": "0" * 64})
    agent("binding order", {"catalog": c["catalog"][::-1]})
    agent("bad sku", {"sku": "UNKNOWN"})
    agent("bad limit", {"cap": 115001})
    agent("closed", {"stop": c["at"]})
    agent("other scope", {"scope": 1})
    agent("extra field", {"allow": True})
    agent("no prior field", {})
    del private[-1]["call"]["prior"]
    # Re-pin malformed examples to test structure independently of byte checks.
    for name, packet in (
        ("whitespace", raw + b" "),
        ("duplicate key", b'{"scope":0,' + raw[1:]),
        ("escaped ascii", raw.replace(b"BOOK", b"BOO\\u004b")),
        ("negative zero", raw.replace(b'"scope":0', b'"scope":-0')),
        ("decimal", raw.replace(b"90000", b"90000.0")),
        ("boolean", raw.replace(b"90000", b"true")),
        (
            "other row",
            raw.replace(
                b'"PEN",90000,[]', b'"PEN",90000,[[90001,90002,1700000000400]]'
            ),
        ),
        ("gap", raw.replace(b"101999", b"101998")),
        ("overlap", raw.replace(b"101999", b"102000")),
        ("below total", raw.replace(b"[100000,101999", b"[99999,101999")),
        ("equal times", raw.replace(b"1700000000100", b"1700000002000")),
        ("before opening", raw.replace(b"1700000000100", b"1700000000000")),
        ("future entry", raw.replace(b"1700000002000", b"1700000008001")),
        ("unbounded promise", raw.replace(b"1700000013000", b"1700000013001")),
        ("wrong series", raw.replace(b'"shop"', b'"other"')),
        ("truncated", raw[:-1]),
    ):
        agent(name, {"packet": packet.decode(), "pin": digest(packet)})
    return {"seller": public, "agent": private}


def run(cmd, values):
    lines = b"".join(p.encode(a) + b"\n" for a in values)
    data = subprocess.check_output(cmd, input=lines, timeout=90).splitlines()
    require(len(data) == len(values))
    return data


NODE = ["node", str(EXAMPLE / "agent.cjs")]


def inspect_all(rows, reader=NODE):
    calls = [call for call, _ in rows]
    counts = {}
    for i, (raw, (_, expect)) in enumerate(zip(run(reader, calls), rows, strict=True)):
        doc = json.loads(raw, object_pairs_hook=unique)
        if p.encode(doc) != p.encode(expect):
            raise ValueError(f"reader mismatch at {i}")
        name = doc["status"]
        counts[name] = counts.get(name, 0) + 1
    return counts


def cross(binary, data):
    pubs = data["seller"]
    got = run([binary], [item["call"] for item in pubs])
    require(got == [v["line"].encode() for v in pubs])
    return inspect_all([(v["call"], v["expect"]) for v in data["agent"]])


def differential(binary, count, reader=NODE):
    rng = random.Random(204)
    stats = {
        "caps": 0,
        "rows": 0,
        "decisions": {},
        "packets": count,
        "groups": {},
        "ledger": 0,
    }
    for start in range(0, count, 25):
        cases = [group_case(j, rng) for j in range(start, min(start + 25, count))]
        trials = []
        for c, raw in zip(cases, run([binary], cases), strict=True):
            require(raw == original(c))
            selected = paths(c)
            doc = p.parse(raw)
            require(list(selected) == [a[0] for a in doc["rows"]])
            stats["ledger"] += len(c["ledger"])
            group = str(c["width"])
            stats["groups"][group] = stats["groups"].get(group, 0) + 1
            for name, price, ranges in doc["rows"]:
                stats["rows"] += 1
                history = selected[name]
                require(price == history[-1][1])
                for cap in range(97, 106):
                    stamps = [t for a, b, t in ranges if a <= cap <= b]
                    truth = entry(history, cap, c["at"])
                    require(stamps == ([] if truth is None else [truth]))
                    stats["caps"] += 1
            sku = list(selected)[rng.randrange(len(selected))]
            cap = rng.randint(97, 105)
            history = selected[sku]
            for delay in (0, 1369, 1370):
                args = client(c, raw, sku, cap, now=c["at"] + delay)
                trials.append((args, expected(c, history, args)))
            # Reuse the same crossing, including when authorization has already
            # been consumed, or the original sale ended during an outage.
            prior_at = c["at"] - 1
            seen = entry([r for r in history if r[0] <= prior_at], cap, prior_at)
            for consumed in (False, True):
                claimed = seen if consumed and seen and seen > E + 500 else 0
                prior = {
                    "at": prior_at,
                    "seen": seen,
                    "claimed": claimed,
                    "sale": prior_at + 1 if not consumed else E + W,
                }
                args = client(c, raw, sku, cap, prior=prior)
                trials.append((args, expected(c, history, args)))
        for key, value in inspect_all(trials, reader).items():
            stats["decisions"][key] = stats["decisions"].get(key, 0) + value
    return stats


def synthetic(n, kind):
    def total(j):
        if kind == "stairs":
            return 300000 - j
        return 100000 if j % 2 == 0 else 110000

    ledger = [["A", j * 50, total(j)] for j in range(n + 1)]
    at = E + 50 * n + 300
    return {
        "series": "Speed",
        "epoch": E,
        "catalog": [["A", 1, LIMIT]],
        "width": 1,
        "scope": 0,
        "at": at,
        "firm": at + 5000,
        "sale": E + W,
        "ledger": ledger,
    }


def lengths(c, raw):
    doc = p.parse(raw)
    current, history, compact = [], [], []
    left = max(c["epoch"], c["at"] - H)
    for sku, path in paths(c).items():
        current.append([sku, path[-1][1]])
        opening = next(v for t, v in reversed(path) if t <= left)
        changes = [(t, v) for t, v in path if t > left]
        history.append([sku, opening, changes])
        prev_t, prev_price = left, opening
        diff = []
        for t, price in changes:
            diff.append([t - prev_t, price - prev_price])
            prev_t, prev_price = t, price
        compact.append([sku, opening, diff])

    def size(b):
        return [len(b), len(gzip.compress(b, compresslevel=6, mtime=0))]

    return {
        "ranges": size(raw),
        **{
            k: size(p.encode(dict(doc, rows=rows)))
            for k, rows in (
                ("current", current),
                ("absolute", history),
                ("delta", compact),
            )
        },
    }


def stress(binary, kind, n):
    c = synthetic(n, kind)
    (raw,) = run([binary], [c])
    require(raw == original(c))
    cap = 100000 if kind == "bounce" else 299999
    call = client(c, raw, "A", cap, start=E)
    path = paths(c)["A"]
    ref = expected(c, path, call)
    inspect_all([(call, ref)])
    # Successful comparison requires the same live entry, not just the same low price.
    predicted = path[0][1] > cap >= path[-1][1]
    return {
        "n": n,
        "current_only": predicted,
        "online": ref["status"] == "pending",
        "origin": entry(path, cap, c["at"]),
        "bytes": lengths(c, raw),
    }


def build(tmp):
    binary = Path(tmp) / "seller"
    env = dict(os.environ, GOPROXY="off", GOTOOLCHAIN="local")
    if not env.get("GOCACHE"):
        env["GOCACHE"] = str(Path(tmp).resolve() / "go-cache")
    subprocess.run(
        ["go", "build", "-o", str(binary), str(EXAMPLE / "seller.go")],
        check=True,
        env=env,
        timeout=180,
    )
    return binary


def meta():
    return {
        name: digest((EXAMPLE / name).read_bytes())
        for name in ("seller.go", "agent.cjs", "CONTRACT.md", "vectors.json")
    } | {
        "plan": digest(PLAN.read_bytes()),
        "reference": digest(Path(w.__file__).read_bytes()),
    }


def measure():
    data = vectors()
    require(canonical(data) == SAMPLE.read_bytes())
    with tempfile.TemporaryDirectory() as tmp:
        binary = build(tmp)
        fixed = cross(binary, data)
        return {
            "inputs": meta(),
            "fixed": fixed,
            "seller": len(data["seller"]),
            "random": differential(binary, 1000),
            "stress": {
                k: [stress(binary, k, n) for n in STEPS] for k in ("bounce", "stairs")
            },
        }


def read():
    raw = FILE.read_bytes()
    require(digest(raw) == PIN and SAMPLE.read_bytes() == canonical(vectors()))
    d = json.loads(raw, object_pairs_hook=unique)
    require(d["inputs"] == meta() and raw == canonical(d))
    r = d["random"]
    require(r["groups"] == dict.fromkeys(("1", "5", "10", "20", "100"), 200))
    require(r["caps"] == r["rows"] * 9 and r["packets"] == 1000)
    require(
        sum(r["decisions"].values()) == 5000 and r["decisions"].get("reject", 0) == 0
    )
    require(
        sum(d["fixed"].values()) == len(vectors()["agent"])
        and d["seller"] == len(vectors()["seller"])
    )
    for k in ("bounce", "stairs"):
        require([a["n"] for a in d["stress"][k]] == STEPS)
        for s in d["stress"][k]:
            require(s["current_only"] == (k == "stairs" and s["n"] > 0))
            require(s["online"] == (s["n"] > 0 and (k == "stairs" or s["n"] % 2 == 0)))
            require(all(0 < min(b) <= max(b) for b in s["bytes"].values()))
    return d


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    group = cli.add_mutually_exclusive_group()
    for flag in ("vectors", "measure", "replay"):
        group.add_argument("--" + flag, action="store_true")
    args = cli.parse_args()
    if args.vectors:
        require(SAMPLE.resolve() == SAMPLE)
        SAMPLE.write_bytes(canonical(vectors()))
    elif args.measure:
        require(FILE.resolve() == FILE)
        FILE.write_bytes(canonical(measure()))
        print(digest(FILE.read_bytes()))
    else:
        result = read()
        if args.replay:
            require(canonical(result) == canonical(measure()))
        print(STEM, result["random"])
