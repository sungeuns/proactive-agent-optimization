"""Batch comparison on synthetic feed clones. Inputs and outputs stay local."""

import argparse
import gzip
import hashlib
import json
import statistics
import subprocess
import sys
import zlib
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns as clock

from tools import sale_times as old

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "results/launch-woo-pair.json"
SCRIPT = ROOT / "optional/launch_batch.cjs"
OUT = ROOT / "results/launch-batch.json"
ORIGIN = "https://offerwatch.invalid"
SIZES = (1, 10, 100, 1000)
PATTERNS = ("shared", "staggered")


def require(ok):
    if not ok:
        raise ValueError("Inconsistent batch record")


def raw(doc):
    return json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()


def digest(body):
    return hashlib.sha256(body).hexdigest()


def panel(n, pattern):
    require(n in SIZES and pattern in PATTERNS)
    fixture = json.loads(SOURCE.read_bytes())
    item = next(x for x in fixture["products"] if x["offerId"] == "gla_10")
    product = next(x for x in fixture["admin"] if x["id"] == 10)
    items, admin = [], []
    for i in range(n):
        pid = i + 10
        url = f"{ORIGIN}/product/lamp-{i:04d}/"
        delta = timedelta(minutes=i if pattern == "staggered" else 0)
        t1 = datetime.fromisoformat(product["date_on_sale_from_gmt"]) + delta
        t2 = datetime.fromisoformat(product["date_on_sale_to_gmt"]) + delta
        span = {"startTime": t1.isoformat() + "Z", "endTime": t2.isoformat() + "Z"}
        attrs = item["productAttributes"] | {
            "link": url,
            "salePriceEffectiveDate": span,
        }
        items.append(item | {"offerId": f"gla_{pid}", "productAttributes": attrs})
        admin.append(
            product
            | {
                "id": pid,
                "permalink": url,
                "sku": f"LAMP-{i:04d}",
                "date_on_sale_from_gmt": t1.isoformat(),
                "date_on_sale_to_gmt": t2.isoformat(),
            }
        )
    return {"at": fixture["at"], "products": items, "admin": admin[::-1]}


def binding(row):
    return raw(
        {
            "offerId": f"gla_{row['id']}",
            "sku": row["sku"],
            "feedLabel": "KR",
            "contentLanguage": "en",
            "link": row["permalink"],
            "savedStart": row["date_on_sale_from_gmt"] + "Z",
            "publishStart": True,
        }
    )


def schedule(inputs):
    return [(r["sku"], r["date_on_sale_from_gmt"] + "Z") for r in inputs["admin"]]


def repeat(source, bindings, at):
    records = [old.approved(source, "merchant", b, at) for _, b in bindings]
    return [(r["sku"], r["validFrom"]) for r in records]


def indexed(source, bindings, at):
    parsed = json.loads(source, object_pairs_hook=old.unique)["products"]
    lookup = {r["offerId"]: r for r in parsed}
    require(len(lookup) == len(parsed))
    records = [old.approved(raw(lookup[key]), "merchant", b, at) for key, b in bindings]
    return [(r["sku"], r["validFrom"]) for r in records]


def light(source, saved):
    # Lower bound for this clean fixture only. It cannot replace full validation.
    lookup = {
        p["offerId"]: p["productAttributes"] for p in json.loads(source)["products"]
    }
    rows = []
    for p in json.loads(saved):
        rec = lookup[f"gla_{p['id']}"]
        start = rec["salePriceEffectiveDate"]["startTime"]
        require(
            rec["link"] == p["permalink"] and start == p["date_on_sale_from_gmt"] + "Z"
        )
        rows.append((p["sku"], start))
    return rows


def js(inputs, samples=0):
    request = raw({"data": inputs, "samples": samples})
    t = clock()
    completed = subprocess.run(
        ["node", str(SCRIPT)],
        input=request,
        capture_output=True,
        check=True,
        timeout=20,
    )
    elapsed = clock() - t
    return elapsed, json.loads(completed.stdout)


def cli(source, bindings, at, expected):
    with TemporaryDirectory() as tmp:
        folder = Path(tmp)
        path = folder / "products.json"
        path.write_bytes(source)
        commands = []
        for key, b in bindings:
            f = folder / (key + ".json")
            f.write_bytes(b)
            commands.append(
                [
                    sys.executable,
                    "-I",
                    "-B",
                    str(ROOT / "tools/sale_times.py"),
                    str(path),
                    "--input",
                    "merchant",
                    "--at",
                    at,
                    "--binding",
                    str(f),
                    "--preview",
                    "json",
                ]
            )
        t = clock()
        outs = [
            subprocess.run(cmd, capture_output=True, check=True, timeout=10).stdout
            for cmd in commands
        ]
        elapsed = clock() - t
        rows = [json.loads(x) for x in outs]
        require([(x["sku"], x["validFrom"]) for x in rows] == expected)
        return elapsed


def public(inputs):
    ordered = sorted(
        inputs["admin"], key=lambda p: (p["date_on_sale_from_gmt"], p["id"])
    )
    groups = {}
    for row in ordered:
        at = int(old.parse_time(row["date_on_sale_from_gmt"] + "Z").timestamp())
        groups.setdefault(at, []).append([row["id"], row["sku"]])
    first = int(old.parse_time(inputs["at"]).timestamp())
    meta = {"format": "offerwatch-starts-1", "origin": ORIGIN, "created": first}
    flat = [[stamp, i, sku] for stamp, items in groups.items() for i, sku in items]
    head = (
        '<!doctype html><html lang="ko"><meta charset="utf-8"><title>상품 확인 일정</title>\n'
        + f"<p>{ORIGIN} · 작성 {inputs['at']}</p>\n"
    )
    html = "".join(
        f"<p>{p['id']} · {p['sku']} · 다음 확인 {p['date_on_sale_from_gmt']}Z</p>\n"
        for p in ordered
    )
    brief = "".join(
        f"<p>{stamp} " + " ".join(f"{i} {sku}" for i, sku in items) + "</p>\n"
        for stamp, items in groups.items()
    )
    return {
        "json": raw(meta | {"checks": list(groups.items())}) + b"\n",
        "html": (head + html + "</html>\n").encode(),
        "compact_html": (head + brief + "</html>\n").encode(),
        "flat_json": raw(meta | {"rows": flat}) + b"\n",
    }


def sizes(inputs):
    return {
        k: [len(data), len(gzip.compress(data, compresslevel=9, mtime=0))]
        for k, data in public(inputs).items()
    }


def measure(n, pattern):
    t = clock()
    inputs = panel(n, pattern)
    fixture_time = clock() - t
    t = clock()
    source = raw({"products": inputs["products"]})
    saved = raw(inputs["admin"])
    serialization = clock() - t
    t = clock()
    bindings = [(f"gla_{p['id']}", binding(p)) for p in inputs["admin"]]
    setup = clock() - t
    expected = schedule(inputs)
    at = inputs["at"]
    cold = []
    for _ in range(3):
        elapsed, meta = js(inputs)
        cold.append(elapsed)
    _, bench = js(inputs, 11)
    wanted = public(inputs)
    for data in (meta, bench):
        require(all(wanted[k] == data["result"][k].encode() for k in ("html", "json")))
    timers = {"indexed": [], "light": [], "js": bench["times"], "cold_js": cold}
    funcs = {
        "indexed": lambda: indexed(source, bindings, at),
        "light": lambda: light(source, saved),
    }
    if n <= 100:
        funcs["repeat"] = lambda: repeat(source, bindings, at)
        timers["repeat"] = []
        timers["cold_cli"] = [cli(source, bindings, at, expected)]
    for r in range(-1, 11):
        order = list(funcs)
        offset = r % len(order)
        for key in order[offset:] + order[:offset]:
            if key == "repeat" and n == 100 and r >= 5:
                continue
            t = clock()
            items = funcs[key]()
            elapsed = clock() - t
            require(expected == items)
            if r >= 0:
                timers[key].append(elapsed)
    return {
        "node": bench["version"],
        "n": n,
        "pattern": pattern,
        "sizes": sizes(inputs),
        "source_bytes": len(source),
        "admin_bytes": len(saved),
        "binding_bytes": sum(len(b) for _, b in bindings),
        "preparation_ns": [fixture_time, serialization, setup],
        "timers_ns": timers,
        "js_passes": bench["passes"],
        "json_sha256": digest(wanted["json"]),
        "html_sha256": digest(wanted["html"]),
    }


def run():
    snapshots = {
        key: (ROOT / "tools" / key).read_text()
        for key in ("launch.js", "launch_agent.py")
    }
    cells = []
    for pattern in PATTERNS:
        for n in SIZES:
            row = measure(n, pattern)
            cells.append(row)
            print(
                n,
                pattern,
                [
                    (k, round(statistics.median(t) / 1e6, 4))
                    for k, t in row["timers_ns"].items()
                ],
                flush=True,
            )
    return {
        "python": sys.version.split()[0],
        "zlib": zlib.ZLIB_RUNTIME_VERSION,
        "fixture": digest(SOURCE.read_bytes()),
        "launch": digest((ROOT / "tools/launch.js").read_bytes()),
        "legacy": digest((ROOT / "tools/sale_times.py").read_bytes()),
        "measured_sources": snapshots,
        "cells": cells,
    }


def grants(data):
    from tools import launch_agent

    now = int(old.parse_time(data["at"]).timestamp())
    target = data["admin"][0]
    grant = launch_agent.policy() | {
        "origin": ORIGIN,
        "until": now + 3 * 86400,
        "item": [target["id"], target["sku"], 100000],
    }
    when = int(old.parse_time(target["date_on_sale_from_gmt"] + "Z").timestamp())
    return grant, now, when


def reader(data):
    from tools import launch_agent

    grant, now, expected = grants(data)
    public_files = public(data)
    timers = {"read_html": [], "read_json": []}
    for i in range(-1, 11):
        for name in ("html", "json") if i % 2 else ("json", "html"):
            t = clock()
            match = launch_agent.match(public_files[name], grant, now)
            elapsed = clock() - t
            require(match == expected)
            if i >= 0:
                timers["read_" + name].append(elapsed)
    return timers


def metrics(cell):
    timings = cell["timers_ns"]
    med = {k: statistics.median(raw) for k, raw in timings.items()}
    compare = {
        "index_to_js": med["indexed"] / med["js"],
        "light_to_js": med["light"] / med["js"],
        "html_to_json": cell["sizes"]["html"][0] / cell["sizes"]["json"][0],
        "gzip_html_to_json": cell["sizes"]["html"][1] / cell["sizes"]["json"][1],
        "read_html_to_json": med["read_html"] / med["read_json"],
    }
    if "repeat" in timings:
        compare.update(
            repeat_to_js=med["repeat"] / med["js"],
            repeat_to_index=med["repeat"] / med["indexed"],
            cold_to_cold=med["cold_cli"] / med["cold_js"],
        )
    limit = {}
    for name, prior, current in (
        ("warm", "repeat", "js"),
        ("indexed", "indexed", "js"),
        ("startup", "cold_cli", "cold_js"),
    ):
        if prior in med:
            budget = (med[prior] - 10 * med[current]) / 9
            limit[name] = round(budget / 1e6, 5) if budget >= 0 else None
    return {
        "median_ms": {k: round(v / 1e6, 5) for k, v in med.items()},
        "ratios": {k: round(v, 4) for k, v in compare.items()},
        "common_ms_for_10x": limit,
    }


def describe(data):
    from tools import launch_agent

    data["agent"] = digest(Path(launch_agent.__file__).read_bytes())
    for cell in data["cells"]:
        cell["timers_ns"].update(reader(panel(cell["n"], cell["pattern"])))
        cell["summary"] = metrics(cell)
    return data


def verify(data):
    from tools import launch_agent

    if "prior" in data:
        before = data["prior"]
        require("prior" not in before)
        verify(before)
        require(before["launch"] != data["launch"])
        for prior_row, row in zip(before["cells"], data["cells"], strict=True):
            require(
                all(
                    prior_row[key] == row[key] for key in ("json_sha256", "html_sha256")
                )
            )
    require(data["fixture"] == digest(SOURCE.read_bytes()))
    require(data["legacy"] == digest(Path(old.__file__).read_bytes()))
    for key, path in (("launch", "launch.js"), ("agent", "launch_agent.py")):
        require(digest(data["measured_sources"][path].encode()) == data[key])
    require(
        [(r["pattern"], r["n"]) for r in data["cells"]]
        == [(p, n) for p in PATTERNS for n in SIZES]
    )
    for cell in data["cells"]:
        n = cell["n"]
        payload = panel(n, cell["pattern"])
        docs = public(payload)
        for key in ("html", "json"):
            require(cell[key + "_sha256"] == digest(docs[key]))
        computed = sizes(payload)
        require(set(computed) == set(cell["sizes"]))
        for key, pair in computed.items():
            actual = cell["sizes"][key]
            require(len(actual) == 2 and pair[0] == actual[0] and actual[1] > 0)
            if data["zlib"] == zlib.ZLIB_RUNTIME_VERSION:
                require(actual == pair)
        require(cell["js_passes"] == {1: 40, 10: 10, 100: 2, 1000: 1}[n])
        require(cell["source_bytes"] == len(raw({"products": payload["products"]})))
        require(cell["admin_bytes"] == len(raw(payload["admin"])))
        require(cell["binding_bytes"] == sum(len(binding(r)) for r in payload["admin"]))
        expected = {
            "light": 11,
            "js": 11,
            "indexed": 11,
            "cold_js": 3,
            "read_html": 11,
            "read_json": 11,
        }
        if n <= 100:
            expected.update(repeat=5 if n == 100 else 11, cold_cli=1)
        timers = cell["timers_ns"]
        require({k: len(v) for k, v in timers.items()} == expected)
        require(len(cell["preparation_ns"]) == 3)
        for ts in [*timers.values(), cell["preparation_ns"]]:
            require(all(type(t) is int and t > 0 for t in ts))
        require(cell["summary"] == metrics(cell))
        grant, now, when = grants(payload)
        require(
            launch_agent.match(docs["html"], grant, now)
            == launch_agent.match(docs["json"], grant, now)
            == when
        )
    return [c["summary"] for c in data["cells"]]


def save(data):
    verify(data)
    OUT.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def check_current(data):
    """Read the current implementation. Archived source strings are never executed."""
    verify(data)
    versions = {
        name: digest((ROOT / "tools" / name).read_bytes())
        for name in data["measured_sources"]
    }
    for row in data["cells"]:
        _, observed = js(panel(row["n"], row["pattern"]))
        for key in ("html", "json"):
            require(digest(observed["result"][key].encode()) == row[key + "_sha256"])
    return versions


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    cli.add_argument(
        "--current",
        action="store_true",
        help="Compare new HTML and JSON with archived output digests.",
    )
    args = cli.parse_args()
    if args.measure:
        fresh = describe(run())
        if OUT.exists():
            existing = json.loads(OUT.read_bytes())
            before = existing.get("prior", existing)
            if before["launch"] != fresh["launch"]:
                fresh["prior"] = before
        save(fresh)
    data = json.loads(OUT.read_bytes())
    if args.current:
        print("Matched 8 HTML and 8 JSON outputs", check_current(data))
        return
    verify(data)
    for c in data["cells"]:
        print(c["pattern"], c["n"], c["summary"])


if __name__ == "__main__":
    main()
