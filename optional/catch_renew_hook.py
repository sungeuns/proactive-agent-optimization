"""Audit the offline WooCommerce product.updated study. No live calls by default."""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

from .woo import runtime

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OUT = ROOT / "results/measured/catch-renew-hook.json"
PIN = "de35e4857dcbf97e7b8dba6fab7f74fcdd3d2d524ace051f9fea5f154277e2f9"
REPEAT = "442cd3a6b5dd692cac5e22bbee8ea2dcdd6bce8cf08182645fad4a186c560e54"
INITIAL = "366ffdc0f9df6f6e5fcae3760f293951dddb3ff4490d471625368101d7b9b4db"
ARMS = ("native", "proof")
STORES = ("batched", "drained")
SKUS = [f"WX-{i}" for i in range(101, 109)]
SCHEMA = {
    "updates": ["sku", "stored", "at_ms"],
    "eligible": ["arm", "sku"],
    "pending": ["arm", "sku", "due_ms"],
    "jobs": ["start_ms", "end_ms", "elapsed_us"],
    "responses": ["arm", "sku", "code", "body_bytes", "at_ms", "failures"],
    "state": [
        "sku",
        "price",
        "regular",
        "sale",
        "on_sale",
        "from_ms",
        "to_ms",
        "modified_ms",
        "stored_history",
    ],
    "packets": [
        "arm",
        "received_ms",
        "body_bytes",
        "has_meta_key",
        "sku",
        "price",
        "regular",
        "sale",
        "on_sale",
        "from_ms",
        "to_ms",
        "modified_ms",
        "ow_regular",
    ],
    "followup_packet_suffix": ["metadata_history", "paired_difference_classes"],
}


def need(ok):
    if not ok:
        raise ValueError("Invalid WooCommerce webhook audit")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encode(doc):
    return (json.dumps(doc, separators=(",", ":")) + "\n").encode()


def sources():
    names = (
        [
            HERE / f"catch_renew_{s}"
            for s in (
                "hook.php",
                "hook_live.py",
                "hook_run.sh",
                "hook_repeat.py",
                "hook_repeat.sh",
                "saves.php",
            )
        ]
        + [
            HERE / "woo" / name
            for name in (
                "nativequeue.php",
                "bootstrap.php",
                "patch.php",
                "hooks.php",
                "runtime.py",
            )
        ]
        + [
            ROOT / "research" / f"catch-renew-hook{s}-plan.ko.md"
            for s in ("", "-repeat")
        ]
    )
    return {
        str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in names
    } | runtime.PACKAGES


def state_after(step, inspect, prior):
    state = inspect["state"]
    need([r[0] for r in state] == SKUS)
    saved = {u[0]: u[2] for u in step["updates"]}
    op = step["op"]
    for row in state:
        sku, price, regular, sale, on, start, end, modified, proof = row
        need(regular == 120000 and modified <= step["end"])
        if op == "normal" and sku not in saved:
            need(row == prior[sku])
            continue
        if op == "normal":
            need([price, sale, on, start, end] == [120000, 0, False, 0, 0])
            need(proof[1] == 120000 and saved[sku] <= proof[0] <= step["end"])
        else:
            need([price, sale, on] == [95000, 95000, True])
            need(start <= step["start"] < inspect["end"] < end)
            need(proof == ([0, 0] if op == "seed" else prior[sku][-1]))
            if op == "again":
                need(end - start == 181000)
    return {r[0]: r for r in state}


def decide(consumer, packets, now, history, last):
    """Use only deliveries, local enrollment/selection times and the capacity."""
    current = {}
    for p in packets:
        arm, received, _, _, sku, price, regular, sale, on, start, end, _, proof = p[
            :13
        ]
        need(arm == ("proof" if consumer == "proof" else "native") and received <= now)
        if not on and not sale and not start and not end and price == regular:
            history[sku] = (received, price)
        pair = (
            proof if consumer == "proof" else p[13] if consumer == "metadata" else None
        )
        if pair and pair[0] > history.get(sku, (0, 0))[0]:
            need(0 < pair[0] <= received and pair[1] > 0)
            history[sku] = tuple(pair)
        current[sku] = p
    selected = []
    for sku, p in sorted(current.items()):
        price, regular, sale, on, start, end = p[5:11]
        stamp, amount = history.get(sku, (0, 0))
        if (
            on
            and 0 < price == sale < regular
            and start <= now < end
            and last[sku] < stamp <= now
            and amount > price
        ):
            selected.append(sku)
    for sku in selected[:5]:
        last[sku] = now
    return selected[:5]


def score(consumer, phases, registered):
    arm = "proof" if consumer == "proof" else "native"
    history = {}
    last = dict.fromkeys(SKUS, registered)
    rounds = []
    received = []
    latency = []
    queue = []
    work_us = 0
    eligible = 0
    for phase, target in phases:
        packets = []
        latest = {}
        for step in phase:
            eligible += sum(a == arm for a, _ in step["eligible"])
            for sku, _, when in step["updates"]:
                latest[sku] = when
            if step["op"] != "run":
                pending = step["pending"]
                continue
            for packet, job, q in zip(
                step["packets"], step["jobs"], pending, strict=True
            ):
                if packet[0] != arm:
                    continue
                packets.append(packet)
                latency.append(packet[1] - latest[packet[4]])
                queue.append(job[0] - q[2])
                work_us += job[2]
        received.extend(packets)
        now = phase[-1]["end"]
        chosen = decide(consumer, packets, now, history, last)
        rounds.append(
            {
                "at": now,
                "target": target,
                "selected": chosen,
                "requests": len(packets),
                "bytes": sum(p[2] for p in packets),
                "normal": sum(not p[8] for p in packets),
                "hit": len(set(chosen) & set(target)),
                "miss": len(set(target) - set(chosen)),
                "outside": len(set(chosen) - set(target)),
            }
        )
    return {
        "arm": arm,
        "eligible": eligible,
        "coalesced": eligible - len(received),
        "requests": len(received),
        "bytes": sum(p[2] for p in received),
        "normal": sum(not p[8] for p in received),
        "has_meta_key": sum(p[3] for p in received),
        "success": len(received),
        "failures": 0,
        "hit": sum(r["hit"] for r in rounds),
        "miss": sum(r["miss"] for r in rounds),
        "outside": sum(r["outside"] for r in rounds),
        "rounds": rounds,
        "latest_update_to_receive_ms": [min(latency), max(latency)],
        "due_to_worker_ms": [min(queue), max(queue)],
        "action_us": work_us,
    }


def audit_store(store, kind, name):
    need(store["pings"] == list(ARMS) and name in STORES)
    versions = store["versions"]
    need(versions["wordpress"] == "7.2" and versions["woocommerce"] == "11.4.1")
    steps = store["steps"]
    need(steps[2]["registration"] == {a: [201, "wp_api_v3"] for a in ARMS})
    seq = (
        ["normal", "inspect"]
        + (["run"] if name == "drained" else [])
        + ["again", "inspect", "run"]
    )
    need(
        [(s["op"], s["round"]) for s in steps]
        == [(x, 0) for x in ("seed", "inspect", "register")]
        + [(x, i) for i in (1, 2) for x in seq]
    )
    state = {}
    pending = []
    last = 0
    phases = []
    for i, s in enumerate(steps):
        op = s["op"]
        need(last <= s["start"] <= s["end"] and s["orders"] == 0)
        last = s["end"]
        if op in ("normal", "again"):
            keys = SKUS if op == "again" else SKUS[2:7] if s["round"] == 1 else SKUS[:5]
            need(
                [u[:2] for u in s["updates"]]
                == [[k, 120000 if op == "normal" else 95000] for k in keys]
            )
            need(all(s["start"] <= u[2] <= s["end"] for u in s["updates"]))
            need(sorted(s["eligible"]) == sorted([a, k] for a in ARMS for k in keys))
            expected = {tuple(q[:2]) for q in pending} | {
                tuple(q) for q in s["eligible"]
            }
            need(
                len(s["pending"]) == len(expected)
                and {tuple(q[:2]) for q in s["pending"]} == expected
            )
            need(s["pending"][: len(pending)] == pending)
            need(
                all(
                    s["start"] - 999 <= q[2] <= s["end"] and q[2] % 1000 == 0
                    for q in s["pending"][len(pending) :]
                )
            )
            pending = s["pending"]
        else:
            need(not s["updates"] and not s["eligible"])
        if op == "inspect":
            state = state_after(steps[i - 1], s, state)
        if op != "run":
            need(
                not s["packets"]
                and not s["jobs"]
                and not s["responses"]
                and s["pending"] == pending
            )
            continue
        need(not s["pending"])
        for q, job, response, p in zip(
            pending, s["jobs"], s["responses"], s["packets"], strict=True
        ):
            arm, sku, due = q
            start, end, us = job
            need(
                s["start"] <= start <= p[1] <= response[4] <= end <= s["end"]
                and due <= start
                and us > 0
            )
            need(response == [arm, sku, 204, p[2], response[4], 0] and p[2] > 0)
            need(p[0] == arm and p[4:12] == state[sku][:-1] and type(p[3]) is bool)
            proof = state[sku][-1]
            need(p[12] == (proof if arm == "proof" else None))
            need(len(p) == (13 if kind == "primary" else 15))
            if kind != "primary":
                expected = proof if kind == "metadata" else [0, 0]
                need(p[13] == expected and p[3] == bool(expected[0]))
        pending = []
    for i in (1, 2):
        phase = [s for s in steps if s["round"] == i]
        normal, again = [s["state"] for s in phase if s["op"] == "inspect"]
        target = [
            a[0]
            for a, b in zip(normal, again, strict=True)
            if a[1] == a[2] and not a[4] and b[4] and b[1] < a[1]
        ]
        need(target == (SKUS[2:7] if i == 1 else SKUS[:5]))
        phases.append((phase, target))
    consumers = ARMS if kind == "primary" else (*ARMS, "metadata")
    metrics = {a: score(a, phases, steps[2]["end"]) for a in consumers}
    extra = sum(
        len(encode(p[12])) - 1 + len(',"ow_regular":')
        for s in steps
        for p in s["packets"]
        if p[0] == "proof"
    )
    return metrics | {
        "body_difference": metrics["proof"]["bytes"] - metrics["native"]["bytes"],
        "field_bytes": extra,
        "equal_after_strip": all(s["equal"] for s in steps),
        "orders": 0,
    }


def build(data):
    data["sources"] = sources()
    data["schema"] = SCHEMA
    for kind, stores in [("primary", data["stores"]), *data["followup"].items()]:
        need(set(stores) == set(STORES))
        for name, s in stores.items():
            s["summary"] = audit_store(s, kind, name)
    return data


def comparable(doc):
    timing = {"at", "latest_update_to_receive_ms", "due_to_worker_ms", "action_us"}

    def clean(x):
        if isinstance(x, dict):
            return {k: clean(v) for k, v in x.items() if k not in timing}
        if isinstance(x, list):
            return [clean(v) for v in x]
        return x

    groups = {"primary": doc["stores"], **doc["followup"]}
    return {
        (kind, name): clean(group[name]["summary"])
        for kind, group in groups.items()
        for name in STORES
    }


def read():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    data = json.loads(raw)
    initial = {
        "stores": {
            name: {k: v for k, v in d.items() if k != "summary"}
            for name, d in data["stores"].items()
        }
    }
    need(sha(encode(initial)) == INITIAL)
    need(set(data["followup"]) == {"metadata", "options"})
    # The repeat used the same receiver with Ruff's new multiline layout.
    second = OUT.with_name("catch-renew-hook-rerun.json").read_bytes()
    need(sha(second) == REPEAT)
    repeated = build(json.loads(second))
    need(encode(repeated) == second)
    key = "optional/catch_renew_hook_live.py"
    old = data["sources"][key]
    need(old == "cf15b3b95027ca63780e9e358a95014f1357d70310c36eda8ef902ba197e3c15")
    build(data)
    data["sources"][key] = old
    need(encode(data) == raw and comparable(data) == comparable(repeated))
    return data


if __name__ == "__main__":
    if sys.argv[1:] == ["--live"]:

        def run(suffix):
            return json.loads(
                subprocess.check_output(
                    ["sh", HERE / f"catch_renew_hook_{suffix}.sh"], timeout=180
                )
            )

        print(
            encode(build({"stores": run("run"), "followup": run("repeat")})).decode(),
            end="",
        )
    else:
        need(not sys.argv[1:])
        doc = read()
        for kind, stores in [("primary", doc["stores"]), *doc["followup"].items()]:
            for name, store in stores.items():
                print(
                    kind,
                    name,
                    {
                        a: [m["requests"], m["bytes"], m["hit"], m["outside"]]
                        for a, m in store["summary"].items()
                        if a in (*ARMS, "metadata")
                    },
                )
