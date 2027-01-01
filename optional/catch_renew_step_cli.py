"""Measure a seller that starts a new interpreter and writes a file at every update."""

import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import catch_renew_step as run

data, check = run.data, run.check
FILE = data.FILE.with_name("catch-renew-step-cli.json")
PLAN = data.PLAN.with_name("catch-renew-step-cli-plan.ko.md")
MODES = ("full", "packet")


def pins():
    return [data.cal.digest(Path(p)) for p in (PLAN, __file__, data.FILE)]


def sample(path, frame, update):
    end, whole, single = frame
    if update:
        args = ["tools.offerwatch_renew_step", str(path), str(end)]
        raw = single
    else:
        args = ["tools.offerwatch_renew_calendar", "--pack"]
        raw = whole
    start = time.perf_counter_ns()
    task = subprocess.run(
        [sys.executable, "-B", "-m", *args],
        cwd=data.cal.ROOT,
        input=raw,
        timeout=10,
        capture_output=True,
        check=True,
    )
    check(not task.stderr)
    tmp = path.with_suffix(".next")
    tmp.write_bytes(task.stdout)
    tmp.replace(path)
    return task.stdout, time.perf_counter_ns() - start


def measure():
    check(data.cal.digest(data.CACHE) == run.CACHE_HASH)
    data0 = json.loads(data.CACHE.read_bytes())
    result = {}
    with tempfile.TemporaryDirectory() as folder:
        for j, k in enumerate(run.KEYS):
            season, cc = k.split("-")
            frames = run.inputs(data0[season][cc])
            outputs = []
            times = {m: [] for m in MODES}
            for i, frame in enumerate(frames):
                order = MODES[::-1] if (i + j) % 2 else MODES
                values = []
                for mode in order:
                    output, total = sample(
                        Path(folder) / f"{k}-{mode}.json",
                        frame,
                        mode == "packet" and i > 0,
                    )
                    times[mode].append(total)
                    values.append(output)
                check(values[0] == values[1])
                outputs.append(values[0])
            result[k] = {
                "elapsed_ns": times,
                "digest": hashlib.sha256(b"\n".join(outputs)).hexdigest(),
            }
            print(k, [sum(times[m]) for m in MODES], flush=True)
    return {"sources": pins(), "results": result}


def verify(doc):
    prior = json.loads(data.FILE.read_bytes())
    run.verify(prior)
    check(doc["sources"] == pins() and set(doc["results"]) == set(run.KEYS))
    total = {m: 0 for m in MODES}
    wins = 0
    for k, group in doc["results"].items():
        check(group["digest"] == prior["digests"][k])
        times = group["elapsed_ns"]
        check(set(times) == set(MODES))
        for m, v in times.items():
            check(len(v) == 49 and all(type(x) is int and x > 0 for x in v))
            total[m] += sum(v)
        wins += sum(a > b for a, b in zip(times["full"], times["packet"], strict=True))
    return {
        "outputs": 784,
        "packet_faster": wins,
        "ms": {m: round(v / 1e6, 3) for m, v in total.items()},
        "ratio": round(total["full"] / total["packet"], 3),
    }


def main(args):
    if args == ["--measure"]:
        check(not FILE.exists())
        row = measure()
        verify(row)
        with FILE.open("xb") as f:
            f.write(data.encode(row) + b"\n")
    elif args == ["--replay"]:
        print(verify(measure()))
    else:
        check(not args)
    print(verify(json.loads(FILE.read_bytes())))


if __name__ == "__main__":
    main(sys.argv[1:])
