"""Measure the offline Python command boundary. Does not model a network."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns

from tools import lantern_latch_snapshot as snapshot

from . import lantern_latch_kit as kit

RESULT = kit.ROOT / "results/measured/lantern-latch-feed-cost.json"
SIZES = (1, 5, 25, 100)
MODES = ("per_item", "scan", "resident")
REPEATS = 5
need = snapshot.f.need
NODE = r"""
const feed = require("./tools/lantern_latch_feed.js");
const files = [99000,100001,98000,100000].map(x => [
  "id,price,shipping,availability",
  ...Array.from({length:100}, (_,i) =>
    "A"+String(i).padStart(3,"0")+","+x+" KRW,KR:::0 KRW,in_stock")
].join("\n"));
const all = feed.compare(files,100000,"Cost");
const doc = process.argv.slice(1).map(n=>{
  const rows = all.slice(0,Number(n));
  const watches = rows.map((r,i)=>r.id+" "+(i%2?99999:100000)).join("\n");
  return [feed.catalog(rows), feed.watches(rows,watches)];
});
process.stdout.write(JSON.stringify(doc));
"""


def inputs():
    raw = subprocess.check_output(
        ["node", "-e", NODE, *map(str, SIZES)], cwd=kit.ROOT, timeout=10
    )
    for n, (pub, private) in zip(SIZES, json.loads(raw), strict=True):
        yield n, pub.encode(), private.encode()


def trial(folder, size, public, private):
    pairs = list(zip(public.splitlines(), private.splitlines(), strict=True))
    need(len(pairs) == size)
    expected = [{"sku": f"A{i:03d}", "origin": 3} for i in range(0, size, 2)]
    (folder / "watches.jsonl").write_bytes(private)
    for i, (_, row) in enumerate(pairs):
        (folder / f"{i}.json").write_bytes(row)

    def cli(mode, name, data):
        proc = subprocess.run(
            [sys.executable, "-I", "-B", kit.ZIP.name, mode, name],
            input=data,
            capture_output=True,
            check=True,
            timeout=12,
            cwd=folder,
        )
        return json.loads(proc.stdout)

    def one(mode):
        if mode == "scan":
            result = cli("scan", "watches.jsonl", public)
            need(result["catalog"] == result["checked"] == size)
            need(result["may_display"] is False)
            return result["rechecks"]
        found = []
        for i, (data, watch) in enumerate(pairs):
            if mode == "per_item":
                match = cli("check", f"{i}.json", data)
            else:
                match = snapshot.inspect(
                    snapshot.resume.read(data), snapshot.f.parse(watch)
                )
            need(match["may_display"] is False)
            if match["origin"] is not None:
                found.append({"sku": f"A{i:03d}", "origin": match["origin"]})
        return found

    for mode in MODES:
        need(one(mode) == expected)
    samples = {m: [] for m in MODES}
    for r in range(REPEATS):
        start = r % len(MODES)
        for mode in MODES[start:] + MODES[:start]:
            before = perf_counter_ns()
            answer = one(mode)
            samples[mode].append(perf_counter_ns() - before)
            need(answer == expected)
    return samples


def verify(data, bundle):
    need(
        data["entry"]
        == hashlib.sha256(kit.read("tools/lantern_latch_entry.py")).hexdigest()
    )
    need(data["method"] == hashlib.sha256(Path(__file__).read_bytes()).hexdigest())
    need(set(data["ns"]) == set(map(str, SIZES)))
    # ZIP compression can vary. Hash the decompressed members as well.
    need(data["contents"] == contents(bundle))
    for n in SIZES:
        row = data["ns"][str(n)]
        need(set(row) == set(MODES))
        for samples in row.values():
            need(
                len(samples) == REPEATS
                and all(type(x) is int and x > 0 for x in samples)
            )
        times = [median(row[m]) / 1e6 for m in MODES]
        print(
            n,
            "median ms",
            *(round(t, 3) for t in times),
            "ratio",
            round(times[0] / times[1], 2),
        )


def contents(bundle):
    with kit.zipfile.ZipFile(kit.BytesIO(bundle)) as archive:
        return hashlib.sha256(
            b"".join(
                hashlib.sha256(archive.read(k)).digest() for k in archive.namelist()
            )
        ).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    _, bundle = kit.build()
    if args.measure:
        data = {
            "entry": hashlib.sha256(
                kit.read("tools/lantern_latch_entry.py")
            ).hexdigest(),
            "method": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "contents": contents(bundle),
            "kit": hashlib.sha256(bundle).hexdigest(),
            "python": platform.python_version(),
            "platform": [platform.system(), platform.machine()],
            "ns": {},
        }
        with TemporaryDirectory() as folder:
            path = Path(folder)
            (path / kit.ZIP.name).write_bytes(bundle)
            for n, pub, private in inputs():
                data["ns"][str(n)] = trial(path, n, pub, private)
        verify(data, bundle)
        RESULT.write_bytes(snapshot.f.encode(data))
    else:
        verify(json.loads(RESULT.read_bytes()), bundle)


if __name__ == "__main__":
    main()
