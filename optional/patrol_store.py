"""Compare successive seller CLI samples with fresh unit carts in two shops."""

import argparse
import json
import shutil
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from unittest.mock import patch

from tools.sale_times import require, unique

from . import switch_store as shop
from .fold import clock, digest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools/patrol_capture.cjs"
PLAN = ROOT / "research/patrol-store-plan.ko.md"
OUT = ROOT / "results/measured/patrol-store.json"
PIN = "d86ee15befcbc8a628897d8c60cc9e3774d7b57aa2a0869a6358360b0c38d00d"
CODES = ("04524", "63122")
SKUS = tuple(f"X{i}" for i in range(34, 42))
LIMIT = 10000

# Each frame is self-contained so that running in reverse tests the very same
# settings. The first and last frames restore the fixture's original terms.
DEFAULT = {
    "member": 38,
    "special": 0,
    "base": 301,
    "price": 9740,
    "missing": 0,
    "localMin": 20000,
    "remoteMin": 20000,
    "outside": False,
}
STEPS = {
    "initial": {"member": 37},
    "repeat": {"member": 37},
    "outside": {"member": 37, "outside": True},
    "move": {},
    "repeatMove": {},
    "feeOff": {"special": 301},
    "feeExact": {"special": 262},
    "feeOver": {"special": 263},
    "feeReturn": {},
    "out38": {"missing": 38},
    "in38": {},
    "unitExact": {"price": 9699},
    "unitOver": {"price": 9700},
    "unitUnder": {"price": 9698},
    "out40": {"price": 9698, "missing": 40},
    "in40": {"price": 9698},
    "unitReturn": {},
    "freeRemote": {"remoteMin": 9739},
    "freeTighter": {"remoteMin": 9740},
    "freeBoth": {"remoteMin": 9740, "localMin": 9740},
    "freeLocal": {"localMin": 9740},
    "freeReturn": {},
    "base263": {"base": 263},
    "base262": {"base": 262},
    "baseReturn": {},
    "restore": {"member": 37},
}


@contextmanager
def store():
    # Install two private lab actions only in this disposable PHP bootstrap.
    lab = shop.sparse.zone_store.fold_store.tray.bounds_store.lab
    _, marker, body = shop._hook().partition("],true))")
    include = (
        "require " + json.dumps(str(Path(shop.__file__).with_suffix(".php"))) + ";"
    )
    require(marker and body.count(include) == 1)
    own = "require " + json.dumps(str(Path(__file__).with_suffix(".php"))) + ";"
    hook = (
        "if (in_array($role,['patrol_edit','patrol_cart'"
        + marker
        + body.replace(include, own)
    )
    with (
        patch.object(lab, "HOOK", hook + lab.HOOK),
        shop.store() as (ask, _, ids, runtime),
    ):
        yield ask, ids[34:42], runtime


def sample(node, ids, runtime):
    require(
        runtime["site"].is_absolute()
        and len(ids) == len(SKUS)
        and ids == sorted(set(ids))
    )
    command = [
        node,
        SCRIPT,
        "sample",
        "--allow-local",
        runtime["site"],
        ",".join(map(str, ids)),
    ]
    process = subprocess.run(
        command,
        cwd=runtime["root"],
        env=runtime["env"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=40,
        check=False,
    )
    require(
        process.returncode == 0
        and process.stdout.count(b"\n") == 1
        and not process.stderr,
        "Expected one private seller sample.",
    )
    return json.loads(process.stdout, object_pairs_hook=unique)


def observed(ask, pc):
    start = clock()
    result = ask("patrol_cart", postcode=pc)
    return start, clock(), result


def session(reverse):
    node = shutil.which("node")
    require(node and Path(node).is_absolute())
    steps = list(reversed(STEPS)) if reverse else list(STEPS)
    with store() as (ask, ids, runtime), ThreadPoolExecutor(2) as pool:
        record = {
            "reverse": reverse,
            "versions": ask("versions"),
            "node": subprocess.check_output(
                [node, "--version"], env=runtime["env"], text=True
            ).strip(),
            "steps": steps,
            "samples": [],
            "carts": [],
            "rejected": [],
            "timing": [],
        }
        for i, key in enumerate(steps):
            started = clock()
            require(ask("patrol_edit", **(DEFAULT | STEPS[key])) == {"applied": True})
            applied = clock()
            reading = sample(node, ids, runtime)
            sampled = clock()
            require(applied <= reading[0] < reading[1] <= sampled)
            record["samples"].append(reading)
            jobs = {pc: pool.submit(observed, ask, pc) for pc in CODES}
            carts = {}
            timing = {"start": started, "applied": applied, "sampled": sampled}
            for pc, job in jobs.items():
                a, b, result = job.result()
                timing[pc] = [a, b]
                carts[pc] = result["rows"]
                record["rejected"].extend(
                    [[i, pc, *error] for error in result["rejected"]]
                )
            record["carts"].append(carts)
            record["timing"].append(timing)
            print(reverse, i + 1, key, reading[1] - reading[0], flush=True)
        record["orders"] = ask("orders")["count"]
        return record


def projection(raw, pc):
    normal, special, minimum = raw["zones"].get(pc, raw["zones"]["default"])
    result = []
    for sku, price, regular, assigned in raw["items"]:
        require(type(assigned) is bool)
        if price is None:
            require(regular is None)
            result.append([sku, None, None, None])
            continue
        require(
            regular == "11000" and type(price) is str and 0 < int(price) < int(regular)
        )
        fee = 0 if int(price) >= minimum else special if assigned else normal
        result.append([sku, price, str(int(price) + fee), str(fee)])
    return result


def eligible(row):
    return row[2] is not None and int(row[2]) <= LIMIT


def flow(series):
    """Count states, first entries, subsequent entries and exits separately."""
    totals = Counter()
    for pc in CODES:
        for i in range(len(SKUS)):
            active = seen = False
            for tick, carts in enumerate(series):
                current = eligible(carts[pc][i])
                totals["hits"] += int(current)
                if current and not active:
                    totals["initial" if tick == 0 else "back" if seen else "first"] += 1
                if active and not current:
                    totals["lost"] += 1
                seen = seen or current
                active = current
            totals["never"] += int(not seen)
    return dict(totals)


def check(data):
    require(
        data["plan"] == digest(PLAN)
        and data["budget"] == LIMIT
        and len(data["stores"]) == 2
    )
    previous = 0
    durations = []
    traces = []
    for index, record in enumerate(data["stores"]):
        require(record["reverse"] is bool(index) and record["orders"] == 0)
        require(
            record["versions"]["wordpress"] == "7.2"
            and record["versions"]["woocommerce"] == "11.4.1"
        )
        require(record["steps"] == (list(reversed(STEPS)) if index else list(STEPS)))
        rejected = []
        trace = {}
        for i, (key, reading, carts, timing) in enumerate(
            zip(
                record["steps"],
                record["samples"],
                record["carts"],
                record["timing"],
                strict=True,
            )
        ):
            start, finish, raw = reading
            require(
                previous
                <= timing["start"]
                < timing["applied"]
                <= start
                < finish
                <= timing["sampled"]
            )
            durations.append(finish - start)
            require(
                set(raw) == {"items", "zones"}
                and [r[0] for r in raw["items"]] == list(SKUS)
            )
            require(
                set(raw["zones"]) == {"default", "63122"} and set(carts) == set(CODES)
            )
            for pc in CODES:
                a, b = timing[pc]
                require(timing["sampled"] <= a < b)
                previous = max(previous, b)
                require(carts[pc] == projection(raw, pc))
                rejected.extend(
                    [i, pc, sku, 400, "woocommerce_rest_product_out_of_stock"]
                    for sku, p, _, _ in carts[pc]
                    if p is None
                )
            trace[key] = (raw, carts)
        require(len(rejected) == 4 and record["rejected"] == rejected)
        require(
            trace["initial"] == trace["restore"] == trace["repeat"] == trace["outside"]
        )
        require(
            trace["move"] == trace["repeatMove"] == trace["in38"] == trace["feeReturn"]
        )
        traces.append(trace)
    require(traces[0] == traces[1])
    return {
        "samples": len(durations),
        "carts": len(durations) * len(SKUS) * len(CODES),
        "ms": [min(durations), median(durations), max(durations)],
        "flow": [flow(s["carts"]) for s in data["stores"]],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", action="store_true")
    args = parser.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = {
            "plan": digest(PLAN),
            "budget": LIMIT,
            "stores": [session(False), session(True)],
        }
        print(check(data))
        with OUT.open("x") as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    print(digest(OUT), check(json.loads(OUT.read_bytes(), object_pairs_hook=unique)))


if __name__ == "__main__":
    main()
