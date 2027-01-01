"""Replay recorded payload lengths inside Go HTTP/1.1 and HTTP/2 exchanges."""

import argparse
import gzip
import hashlib
import itertools
import json
import subprocess
import tempfile
from pathlib import Path

from tools import lantern_tag_local as reader

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/lantern-bell-wire.json"
GO = ROOT / "optional/lantern_bell_wire.go"
PLAN = ROOT / "research/lantern-bell-wire-plan.ko.md"
FOLLOW = ROOT / "research/lantern-bell-wire-follow-plan.ko.md"
CACHE = ROOT / "artifacts/bell-wire"
TAG = ROOT / "results/measured/lantern-tag.json"
RATES = ROOT / "results/measured/lantern-tag-rates.json"
PINS = (
    "3a9bc6e931b2830237ab47bb88dbded650bddfcc62d8f5ade5db79fb1fdd35bc",
    "1b01c1a39127c55d7444b14f6b6f025459aa5b56b365d254235d74de5c3ce374",
)
PIN = "98394067a0b1906d5abcc7ec057d28351e3fae7ab04d194fcaa7f950b239e11e"
SIZES = (26, 256, 1024)
WATCH = (1, 2, 5, 10, 25)
SHIFTS = ("steady", "outside", "one", "all")
MODES = ("tag", "card", "sku", "list")
PASSES = 2


def require(ok):
    if not ok:
        raise ValueError("Inconsistent Bell wire evidence")


def compact(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def encode(o):
    return (json.dumps(o, sort_keys=True, separators=(",", ":")) + "\n").encode()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def call(path, kind, size, tag="", post=""):
    return {
        "Path": path,
        "Kind": kind,
        "Size": size,
        "Tag": f'"{tag}"' if tag else "",
        "Post": post,
    }


def listing(data, sku=None):
    raw = compact({"v": 1, "items": data if sku is None else {sku: data[sku]}}).encode()
    path = "/offers.json" if sku is None else f"/offers/{sku}.json"
    return call(
        path, "json", len(gzip.compress(raw, compresslevel=6, mtime=0)), sha(raw)
    )


def cart(row):
    address = {"country": "KR", "postcode": "00000", "city": "", "state": ""}
    posts = [
        "",
        compact({"shipping_address": address, "billing_address": address}),
        compact({"id": row["n"] + 9, "quantity": 1}),
    ]
    require([r[0] for r in row["sizes"]] == ["", "/update-customer", "/add-item"])
    return [
        call("/wp-json/wc/store/v1/cart" + path, "cart", size, post=body)
        for (path, _, size), body in zip(row["sizes"], posts, strict=True)
    ]


def sources():
    require((sha(TAG.read_bytes()), sha(RATES.read_bytes())) == PINS)
    reads = json.loads(TAG.read_bytes())["cases"][0]["reads"]
    rates = json.loads(RATES.read_bytes())
    initial = {}

    def read(row):
        raw = row["pages"]["card"][1]["body"].encode()
        info = reader.read_card(raw, row["sku"])
        header = row["pages"]["card"][1]
        require(
            header["gzip"] == len(gzip.compress(raw, compresslevel=6, mtime=0))
            and header["digest"] == sha(raw)
        )
        return [info["unit"], info["shipping"]]

    for row in reads[::3]:
        initial[row["sku"]] = read(row)
    require(len(initial) == 26)
    sequences = {name: [] for name in MODES}
    for i, batch in enumerate(reads):
        if not batch["pages"]:
            require(i == 11 and not batch["users"])
            continue
        sku = batch["sku"]
        current = read(batch)
        view = {**initial, sku: current}
        for k in ("tag", "card"):
            item = batch["pages"][k][1]
            sequences[k].append(
                call(item["path"], "html", item["gzip"], item["digest"])
            )
        sequences["list"].append(listing(view))
        sequences["sku"].append(listing(view, sku))
        chosen = [
            u["db"]["key"].split("-")[0]
            for u in batch["users"]
            if "cart" in u and u["view"] in ("tag", "card")
        ]
        if "attr" in chosen or "card" in chosen:
            require("attr" in chosen and "card" in chosen and i % 3 == 2)
            rate = rates["rows"][i // 3]
            item = rate["after"]
            require(
                item["sku"] == sku
                and current
                == [int(item["unit"]), int(item["totals"]["total_shipping"])]
            )
            for events in sequences.values():
                events.extend(cart(rate))
    for key, name in (("attr", "tag"), ("card", "card")):
        expected = rates["combined"][key]
        require(
            len(sequences[name]) == 137
            and sum(q["Size"] for q in sequences[name]) == expected["gzip"]
        )
    return sequences


def catalog(n):
    return {
        f"LOC{i:02d}": [100000 + 100 * ((i * 177) % 233), 3000] for i in range(1, n + 1)
    }


def matrix(n, w, pattern):
    require(0 < w < n and pattern in SHIFTS)
    data = catalog(n)
    watched = list(data)[:w]
    selected = {
        "steady": [],
        "outside": [list(data)[-1]],
        "one": watched[:1],
        "all": list(data),
    }[pattern]
    a, b = [], []
    for t in range(6):
        for key in selected:
            data[key][1] = 0 if t % 2 else 3000
        a.extend(listing(data, key) for key in watched)
        b.append(listing(data))
    return {"sku": a, "list": b}


def job(key, calls, h2, fresh, secure=True, validate=True):
    suffix = (
        f"h{2 if h2 else 1}-"
        + ("new" if fresh else "reuse")
        + ("-tls" if secure else "-clear")
        + ("-etag" if validate else "-plain")
    )
    return {
        "Name": key + "-" + suffix,
        "Calls": calls,
        "H2": h2,
        "Fresh": fresh,
        "Secure": secure,
        "Validate": validate,
    }


def versioned(events):
    prior = {}
    out = []
    for i, e in enumerate(events):
        key = e["Path"]
        if e["Tag"]:
            if key not in prior or prior[key][0] != e["Tag"]:
                prior[key] = (e["Tag"], f'"{i + 1:012d}"')
            e = {**e, "Tag": prior[key][1]}
        out.append(e)
    return out


def jobs():
    out = []
    recorded = sources()
    starts = [
        (i, r["Path"]) for i, r in enumerate(recorded["card"]) if r["Kind"] != "cart"
    ]
    groups = {
        "read": [i - 1 for i, _ in starts[1:]],
        "item": [
            i - 1
            for (_, path), (i, current) in itertools.pairwise(starts)
            if path != current
        ],
    }
    require([len(group) for group in groups.values()] == [76, 25])
    for k, events in recorded.items():
        for flags in itertools.product((False, True), repeat=4):
            out.append(job(k, events, *flags))
        for proto in (False, True):
            out.append(job("seq-" + k, versioned(events), proto, False))
            for label, breaks in groups.items():
                out.append(
                    {
                        **job(label + "-" + k, events, proto, False, validate=False),
                        "Breaks": breaks,
                    }
                )
    for n, w, pattern in itertools.product(SIZES, WATCH, SHIFTS):
        for method, calls in matrix(n, w, pattern).items():
            for h2, fresh in [(False, False), (True, False), (True, True)]:
                out.append(job(f"{n}-{w}-{pattern}-{method}", calls, h2, fresh))
    return out


def measure(samples):
    CACHE.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=CACHE) as d:
        binary = Path(d) / "wire"
        env = {
            "PATH": "/usr/bin:/bin",
            "HOME": d,
            "TMPDIR": d,
            "GOCACHE": str(CACHE / "go-cache"),
            "GOPATH": str(CACHE / "go"),
            "GOPROXY": "off",
            "CGO_ENABLED": "0",
            "GOENV": "off",
            "GOTOOLCHAIN": "local",
        }
        subprocess.run(
            ["go", "build", "-buildvcs=false", "-o", binary, GO],
            env=env,
            check=True,
            timeout=180,
        )
        version = subprocess.check_output(["go", "version"], env=env).decode().strip()
        out = []
        for _ in range(PASSES):
            out.append(
                json.loads(
                    subprocess.run(
                        [binary],
                        input=encode(samples),
                        env=env,
                        stdout=subprocess.PIPE,
                        check=True,
                        timeout=180,
                    ).stdout
                )
            )
        return {"version": version, "runs": out}


def check(job, row):
    require(
        set(row)
        == {
            "Name",
            "Calls",
            "Sockets",
            "Hits",
            "Up",
            "Down",
            "ResponseBody",
            "RequestBody",
        }
    )
    require(job["Name"] == row["Name"])
    require(all(type(n) is int and n >= 0 for k, n in row.items() if k != "Name"))
    calls = job["Calls"]
    require(len(calls) == row["Calls"])
    require(
        row["Sockets"]
        == (len(calls) if job["Fresh"] else len(job.get("Breaks", [])) + 1)
    )
    cache = {}
    hits = request = response = 0
    for q in calls:
        request += len(q["Post"].encode())
        key, tag = q["Path"], q["Tag"]
        if tag and job["Validate"] and cache.get(key) == tag:
            hits += 1
        else:
            response += q["Size"]
        cache[key] = tag
    require(
        (hits, request, response)
        == (row["Hits"], row["RequestBody"], row["ResponseBody"])
    )
    require(row["Up"] > request and row["Down"] > response)
    if job["Secure"]:
        require(row["Up"] + row["Down"] > request + response + 1000 * row["Sockets"])


def package(observations, samples):
    require(set(observations) == {"version", "runs"})
    require(observations["version"].startswith("go version go"))
    runs = observations["runs"]
    require(len(runs) == PASSES)
    totals = {}
    for job, *rows in zip(samples, *runs, strict=True):
        sizes = []
        for row in rows:
            check(job, row)
            sizes.append(row["Up"] + row["Down"])
        name = job["Name"]
        require(name not in totals)
        totals[name] = [min(sizes), max(sizes)]
    for n, w, pattern in itertools.product(SIZES, WATCH, SHIFTS):
        key = f"{n}-{w}-{pattern}"
        require(
            totals[key + "-list-h2-new-tls-etag"][0]
            > totals[key + "-list-h2-reuse-tls-etag"][1]
        )
    return {
        "evidence": observations,
        "bytes": totals,
        "inputs": {
            "plans": [sha(f.read_bytes()) for f in (PLAN, FOLLOW)],
            "go": sha(GO.read_bytes()),
            "sources": list(PINS),
            "calls": sha(encode(samples)),
        },
    }


def verify():
    require(sha(OUT.read_bytes()) == PIN)
    doc = json.loads(OUT.read_bytes())
    require(encode(package(doc["evidence"], jobs())) == OUT.read_bytes())
    return doc


def replay(old):
    samples = jobs()
    fresh = package(measure(samples), samples)
    require(old["inputs"] == fresh["inputs"])
    drift = max(
        abs(sum(fresh["bytes"][k]) / sum(pair) - 1) for k, pair in old["bytes"].items()
    )
    print(f"largest relative change in two-run means {100 * drift:.2f}%")
    return fresh


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--replay", action="store_true")
    args = p.parse_args()
    doc = verify()
    if args.replay:
        doc = replay(doc)
    print(doc["evidence"]["version"])
    for proto in ("h1", "h2"):
        for kind in ("reuse", "new"):
            key = f"-{proto}-{kind}-tls-plain"
            print(key, {mode: doc["bytes"][mode + key] for mode in MODES})
