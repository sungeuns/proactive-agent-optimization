"""Serial Store API cart work and local budget checks under a shared public quote."""

import json
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_renew_offercheck_woo as lab

ROOT = lab.ROOT
FILE = ROOT / "results/measured/catch-renew-quotepulse-load.json"
PHP = Path(__file__).with_suffix(".php").resolve()
PIN = "e3f5b37c76931bbfe233be2323b80423acd575c791c1389f06e91d6b38269014"
PILOT = "39de065ef47d7b5d8ffc6c25c8c58c1bc37ea698fc2bf7073b6add2b52a7afc5"
SIZES = (1, 8, 64, 128)
CAPS = [277001, 277000, 277002, 280000, 289000, 275000, 288999, 277001] * 16
PLAN = [
    [96000, 97000, amount, text, round_first]
    for amount, text, round_first in (
        (None, None, False),
        (180001, 180001, False),
        (180001, None, False),
        (None, None, False),
        (180001, None, False),
        (180001, None, True),
        (180001, 180001, True),
        (180001, 180001, False),
    )
]


def need(condition):
    if not condition:
        raise ValueError("Invalid QuotePulse lab data")


def collect(reverse=False):
    from optional import catch_renew_clerk_live as wc
    from tests.test_catch_renew_rulebell_woo import SEED

    with tempfile.TemporaryDirectory(dir=ROOT / "artifacts", prefix="p") as root:
        folder = Path(root) / "tmp"
        folder.mkdir()
        tmp = SimpleNamespace(
            TemporaryDirectory=lambda **kw: tempfile.TemporaryDirectory(
                dir=folder, prefix=kw["prefix"]
            )
        )
        with (
            patch.object(wc.runtime, "tempfile", tmp),
            wc.store(Path(root)) as (_, call),
        ):

            def invoke(script):
                res = call("eval", script)
                if res.returncode or res.stderr:
                    raise RuntimeError("Quotation lab request failed")
                return res.stdout.strip()

            need(invoke(SEED) == b"ready")
            data = {"rows": [], "plan": PLAN, "caps": CAPS}
            for index, record in enumerate(PLAN):
                write = f'$role="write";$plan={json.dumps(record)};require {json.dumps(str(lab.FIXTURE))};'
                versions = json.loads(invoke(write))
                need(versions == data.setdefault("versions", versions))
                chunks = []
                for chunk in range(4):
                    prior = data["rows"][-1][chunk] if index else None
                    previous = prior["shared"]["amount"] if prior else None
                    own = [r[1] for r in prior["individual"]] if prior else [None] * 32
                    code = f"$first={json.dumps((chunk + index) % 2 == reverse)};$start={32 * chunk};"
                    code += f"$own={json.dumps(own)};"
                    code += (
                        f"$previous={json.dumps(previous)};$caps={json.dumps(CAPS)};"
                    )
                    code += f"require {json.dumps(str(PHP))};"
                    chunks.append(json.loads(invoke(code)))
                data["rows"].append(chunks)
                print("finished plate", index + 1, file=sys.stderr, flush=True)
            return data


def flags(previous, current, caps):
    return "".join(
        "0"
        if current > cap
        else "2"
        if previous is not None and cap < previous
        else "1"
        for cap in caps
    )


def check(data, reverse=False):
    need(set(data) == {"rows", "plan", "caps", "versions"})
    need(
        data["plan"] == PLAN
        and data["caps"] == CAPS
        and data["versions"][:2] == ["7.2", "11.4.1"]
    )
    truth = []
    previous = None
    for index, (record, parts) in enumerate(zip(PLAN, data["rows"], strict=True)):
        need(len(parts) == 4)
        total = lab.expected(record, lab.ORDERS[1])["total"]
        marks = flags(previous, total, CAPS)
        for i, part in enumerate(parts):
            need(
                set(part)
                == {"units", "text", "reference", "first", "shared", "individual"}
            )
            need(part["units"] == record[:2])
            need(part["text"] == ("2개 합계 180,001원" if record[3] else None))
            need(
                part["reference"] == total
                and part["first"] is ((i + index) % 2 == reverse)
            )
            shared = part["shared"]
            need(set(shared) == {"marks", "amount", "ns", "counts"})
            need(
                shared["amount"] == total
                and shared["marks"] == marks
                and shared["counts"] == [2, 2]
            )
            times = shared["ns"]
            need(len(times) == len(SIZES) and times == sorted(times))
            need(all(type(ns) is int and ns > 0 for ns in times))
            need(len(part["individual"]) == 32)
            for j, (ns, amount, flag, get, post) in enumerate(part["individual"]):
                need(
                    type(ns) is int
                    and ns > 0
                    and amount == total
                    and (get, post) == (2, 2)
                )
                need(flag == marks[32 * i + j])
        previous = total
        truth.append(parts[0]["reference"])
    return truth


def cached(rows, policy):
    history = {}
    previous = None
    values = []
    count = 0
    for record, parts in zip(PLAN, rows, strict=True):
        row = parts[0]
        key = tuple(row["units"]) + (row["text"],)
        if policy == "label":
            values.append(lab.display_total(row))
            continue
        if policy in ("rule", "rule_all"):
            # Hypothetical merchant notification on every relevant input change.
            key = tuple(record[:3]) + (record[4],)
        if policy in ("all", "rule_all"):
            if key not in history:
                history[key] = row["shared"]["amount"]
                count += 1
            values.append(history[key])
        else:
            need(policy in ("last", "rule"))
            if key != previous:
                count += 1
                previous = key
                values.append(row["shared"]["amount"])
            else:
                values.append(values[-1])
    return values, count


def compare(truth, values, caps, carts):
    need(len(truth) == len(values))

    def classify(amounts):
        within = {
            (i, k)
            for i, amount in enumerate(amounts)
            for k, cap in enumerate(caps)
            if amount <= cap
        }
        returns = {(i, k) for i, k in within if i and (i - 1, k) not in within}
        return within, returns

    positive, opportunities = classify(truth)
    estimated, selected = classify(values)
    accurate = {(i, k) for i, k in selected & opportunities if truth[i] == values[i]}
    return {
        "carts": carts,
        "responses": 4 * carts,
        "price_errors": sum(a != b for a, b in zip(truth, values, strict=True))
        * len(caps),
        "eligible": len(positive),
        "over_budget": len(estimated - positive),
        "missed_budget": len(positive - estimated),
        "due": len(opportunities),
        "hit": len(accurate),
        "false": len(selected - accurate),
        "miss": len(opportunities - accurate),
    }


def timings(rows, k):
    m = SIZES[k]
    individual = []
    shared = []
    pre = post = 0
    for parts in rows:
        serial = [r[0] for part in parts for r in part["individual"]]
        individual.append(sum(serial[:m]))
        shared.append(sum(part["shared"]["ns"][k] for part in parts) / len(parts))
        pre += sum(part["shared"]["ns"][k] for part in parts if part["first"]) / 2
        post += sum(part["shared"]["ns"][k] for part in parts if not part["first"]) / 2
    ratios = sorted(a / b for a, b in zip(individual, shared, strict=True))
    return {
        "serial_ns": sum(individual),
        "shared_four_ns": int(sum(shared) * 4),
        "serial_ms": round(sum(individual) / 1e6, 3),
        "shared_ms": round(sum(shared) / 1e6, 3),
        "shared_before_ms": round(pre / 1e6, 3),
        "shared_after_ms": round(post / 1e6, 3),
        "ratio": round(sum(individual) / sum(shared), 3),
        "per_scene_ratios": [round(x, 3) for x in ratios],
        "serial_faster": sum(x < 1 for x in ratios),
    }


def analyze(data, reverse=False):
    truth = check(data, reverse)
    rows = data["rows"]
    out = {
        "versions": data["versions"],
        "truth": truth,
        "collected_carts": len(rows) * 4 * (32 + 2),
        "response_count": len(rows) * 4 * (32 + 2) * 4,
    }
    individual = [[item for p in parts for item in p["individual"]] for parts in rows]
    shared = [parts[0]["shared"]["amount"] for parts in rows]
    for k, m in enumerate(SIZES):
        caps = CAPS[:m]
        methods = {
            policy: compare(truth, values, caps, count)
            for policy in ("label", "last", "all", "rule", "rule_all")
            for values, count in [cached(rows, policy)]
        }
        # Each individual cart has its own observed amount and decision.
        scores = [
            compare(truth, [plate[i][1] for plate in individual], [cap], len(rows))
            for i, cap in enumerate(caps)
        ]
        methods["serial"] = {name: sum(s[name] for s in scores) for name in scores[0]}
        methods["shared"] = compare(truth, shared, caps, len(rows))
        need(
            methods["serial"]["hit"]
            == sum(item[2] == "2" for plate in individual for item in plate[:m])
        )
        need(
            methods["shared"]["hit"]
            == sum(parts[0]["shared"]["marks"][:m].count("2") for parts in rows)
        )
        out[str(m)] = {"elapsed": timings(rows, k), "methods": methods}
    return out


def report(runs):
    one, two = (
        analyze(data, reverse)
        for data, reverse in zip(runs, (False, True), strict=True)
    )
    need(one["versions"] == two["versions"] and one["truth"] == two["truth"])
    result = {
        "versions": one["versions"],
        "truth": one["truth"],
        "carts": one["collected_carts"] + two["collected_carts"],
        "responses": one["response_count"] + two["response_count"],
    }
    for m in map(str, SIZES):
        need(one[m]["methods"] == two[m]["methods"])
        duration = [s[m]["elapsed"] for s in (one, two)]
        old = sum(s["serial_ns"] for s in duration) / 2e6
        new = sum(s["shared_four_ns"] for s in duration) / 8e6
        result[m] = {
            "methods": one[m]["methods"],
            "runs": duration,
            "serial_ms": round(old, 3),
            "shared_ms": round(new, 3),
            "ratio": round(old / new, 3),
            "extra_ms_per_scene": {
                str(gain): round((old / gain - new) / len(PLAN), 3)
                for gain in (1, 10, 100)
            },
        }
    return result


def pilot():
    raw = FILE.with_name("catch-renew-quotepulse-load-pilot.json").read_bytes()
    need(sha256(raw).hexdigest() == PILOT)
    return analyze(json.loads(raw))


def frozen():
    raw = FILE.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--live"], ["--pilot"]):
        sys.exit(
            "usage: python3 -B -S -m optional.catch_renew_quotepulse_load [--live|--pilot]"
        )
    if sys.argv[1:] == ["--pilot"]:
        result = pilot()
    else:
        data = [collect(False), collect(True)] if sys.argv[1:] else frozen()
        result = report(data)
    print(json.dumps(result, sort_keys=True, indent=2))
