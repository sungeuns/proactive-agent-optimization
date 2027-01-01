"""Offline audit of the isolated many-SKU WP-CLI and Cart Checks trials."""

import hashlib
import json
import statistics
from pathlib import Path

from tools import offerwatch_renew_roster as roster
from tools import offerwatch_renew_shelfstart_batch as seller

from . import catch_renew_roster_kit as kit

ROOT = Path(__file__).resolve().parents[1]
PREFIX = "catch-renew-shelfstart-batch"
PLAN = ROOT / "research" / (PREFIX + "-plan.ko.md")
PLAN_SCALE = PLAN.with_name(PREFIX + "-scale-plan.ko.md")
OUT = ROOT / "results/measured" / (PREFIX + ".json")
SCALE = OUT.with_name(PREFIX + "-scale.json")
PINS = {
    PLAN: "6430ac0204ac5a007a0cadc8052b804fd26d347b5573f1cee656756ff6bf5441",
    PLAN_SCALE: "3f907a10df0aaa83e8a2400e7abfd085fd4f0a88a9010e6acf5fd8a85ac6c50e",
    OUT: "31ef3dcd17c6ced94dfe02d1862b4488dbf4ac1b4673b3415e022d19019e3e3f",
    SCALE: "42f40e057550568e338a2d1b4ea090ab5ee4ded7cad05e9d73967d8f34b20e14",
    ROOT
    / "tools/offerwatch_renew_shelfstart_batch.py": "c0b2531c690fc0c0ad525065fe4ec5ab563af1c89c96c189fc4c0ae15e3c5b5a",
    ROOT
    / "tools/offerwatch_renew_shelfstart_batch.php": "fc6488c6899b23f493cd60a471ac19ca8d2cb14d0027723c560e00bc67c98a71",
    ROOT
    / "optional/catch_renew_shelfstart_batch_live.py": "10507b28ce42b33526d25fff38df04882ac0e37a91b57dae6263edb6ce3d9267",
    ROOT
    / "optional/catch_renew_shelfstart_batch_scale_live.py": "e214308e89f2671db9daddcf3b0bcbb86e6a39caf5a5733c22c04e1e6ba7107d",
    ROOT
    / "optional/catch_renew_shelfstart_batch_lab.php": "9bf6e3b8cceb613713719e29a32b6be153d7562136116981725e9cb2305638df",
    ROOT
    / "optional/catch_renew_shelfstart_batch_loop.php": "7e6b6741e34197ae1da0bafaef9e6a5daa10ed0f53e22305690f443feb8c0d64",
    ROOT
    / "optional/catch_renew_shelfstart_batch_run.sh": "726c7d435e269561c4dc8baa09bd86fd55f84938f0dafd7e461cc759107932d6",
    ROOT
    / "optional/catch_renew_shelfstart_batch_scale_run.sh": "19831b40b4958acc0148210c65a907e17c42a31cc9396494beea301a3412d405",
    ROOT
    / "tools/offerwatch_renew_clerk.php": "7ba86c47a85c314309a7e8b95f14d4d884f64522ab3047cb20d39ad5ec565b57",
    ROOT
    / "optional/catch_renew_clerk.php": "8ec7f56b53ed7b6dbd7681bb30be1e0d75e2c225569686cbf2f683ad5ff5e2c1",
    ROOT
    / "optional/catch_renew_clerk_live.py": "338f786323624b4e5696dabf3a36d9cc61a09bc8a21d16fad8e74700224baf3e",
}
APP = "b85518132224b3976dec3df91a33bb22c821de8b6de39ab2b8bb90e86d2dee6e"
METHODS = ["serial", "loop", "shared"]
PRICE = [
    [95000, 100000, 96000],
    [96000, 96000, 96000],
    [95000, 95000, 95000],
    [100000, 96000, 96000],
    [95000, 98000, 97000],
]
need = seller.need


def keys(data, n):
    need(
        data["versions"]
        == {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        }
    )
    need(data["end"] == [0, 0, 0])
    ids = data["ids"]
    need([sku for sku, _ in ids] == ["CL-101"] + [f"SKU-{i:03d}" for i in range(1, n)])
    raw = (
        seller.APPROVAL
        + "\n"
        + "".join(f"CartLab,{sku},63122,{pk}\n" for sku, pk in ids)
    )
    return seller.approval(raw.encode())


def capture(row, names, expected, method, rev, last):
    start, stop = row["start"], row["end"]
    need(last <= start < stop and row["kind"] == method)
    need(abs((stop - start) * 10**6 - row["ns"]) < 2 * 10**6)
    rows, sizes = [seller.HEADER], []
    for key, sample, values in zip(names, row["samples"], expected, strict=True):
        need(all(type(v) is int for v in sample))
        t, u, f, available, end = sample
        need(start <= t <= stop and end == t + 30000 and [u, f, available] == values)
        start = t
        rows.append(",".join(map(str, [*key, rev, *sample])))
        sizes.append(len(json.dumps([*key, *sample], separators=(",", ":"))) + 1)
    packet = ("\n".join(rows) + "\n").encode()
    need(row["sizes"] == (sizes if method == "serial" else [len(packet)]))
    return packet


def guest(oracle, values, counts, last):
    unit, fee, stock = values
    need(last <= oracle["begin"] <= oracle["start"] <= oracle["finish"])
    need(oracle["counts"] == counts and oracle["public"] == [unit, True, True])
    need(oracle["cart"] == ([201, unit, fee, unit + fee] if stock else [400]))
    return oracle["finish"]


def audit(data):
    names = keys(data, 16)
    need(data["cli"] == "WP-CLI 3.0.1" and data["app"] == APP)
    need(
        data["denied"]
        == {
            "empty": [2, 2, 0],
            "issues": [
                [tag, 1, 0, True]
                for tag in ("id", "sku", "duplicate", "zone", "hide_last", "formula")
            ],
        }
    )
    need(len(data["frames"]) == 3)
    devices = {}
    history = None
    last = 0
    totals = []
    hits = {}
    latency = {}
    timed = {"one": {}, "batch": {}}
    for j, frame in enumerate(data["frames"]):
        r = j + 1
        edit = frame["edit"]
        need(edit["counts"] == [1, 1, int(r == 2)] and edit["at"] > last)
        last = edit["at"]
        expected = [
            [x[j], 4000 + int(r == 2), int(i != 0 or r != 2)]
            for i, x in enumerate(PRICE[:1] + PRICE * 3)
        ]
        order = METHODS[j:] + METHODS[:j]
        carts = frame["carts"]
        need(len(carts) == 16)
        totals.append([x["cart"][-1] if x["cart"][0] == 201 else None for x in carts])
        for group, n in [("one", 1), ("batch", 16)]:
            for row, method in zip(frame[group], order, strict=True):
                packet = capture(row, names[:n], expected[:n], method, r, last)
                timed[group].setdefault(method, []).append(row["ns"])
                last = row["end"]
                if group != "batch" or method != "shared":
                    continue
                d = frame["device"]
                need(last <= d["before"] <= d["published"])
                history = seller.combine(names, history, packet, d["before"])
                need(len(history) == d["bytes"])
                last = d["published"]
                channels = ["direct"] if r == 2 else ["history", "direct", "latest"]
                need(set(d["results"]) == set(channels))
                for channel in channels:
                    answer, done = d["results"][channel]
                    need(last <= done)
                    region, items = roster.parse(
                        (history if channel == "history" else packet).decode()
                    )
                    need(all(done + 1000 < rows[-1][-1] for rows in items.values()))
                    if r == 1:
                        devices[channel] = {
                            "region": region,
                            "watches": {
                                sku: [100000, rows] for sku, rows in items.items()
                            },
                        }
                        need(answer == {"count": 16, "status": "watching"})
                    else:
                        checks = roster.project(devices[channel], region, items, done)
                        need(
                            answer
                            == {
                                "items": checks,
                                "status": "check" if checks else "empty",
                            }
                        )
                        # Eligibility oracle uses only the guest cart, never seller flags.
                        seen = totals[:1] if channel == "latest" else totals[:-1]
                        wanted = [
                            (key[1], current)
                            for i, (key, current) in enumerate(
                                zip(names, totals[-1], strict=True)
                            )
                            if current is not None
                            and current <= 100000
                            and any(
                                previous[i] is not None and previous[i] > 100000
                                for previous in seen
                            )
                        ]
                        need([(x["sku"], x["total"]) for x in checks] == wanted)
                        if r == 3:
                            hits[channel] = len(wanted)
                            # The three CLI invocations are sequential. Add common capture and publication once.
                            latency[channel] = (
                                done - last + d["published"] - row["start"]
                            )
                    last = done
        for oracle, values in zip(carts, expected, strict=True):
            last = guest(oracle, values, edit["counts"], last)
    need(hits == {"history": 9, "latest": 3, "direct": 9})
    med = {
        group: {k: round(statistics.median(v) / 1e6, 3) for k, v in methods.items()}
        for group, methods in timed.items()
    }
    return {
        "candidates": hits,
        "median_ms": med,
        "batch_mean_ms": {
            k: round(statistics.mean(v) / 1e6, 3) for k, v in timed["batch"].items()
        },
        "cart_span_ms": [
            f["carts"][-1]["finish"] - f["carts"][0]["begin"] for f in data["frames"]
        ],
        "cart_inner_ms": sum(
            x["finish"] - x["begin"] for f in data["frames"] for x in f["carts"]
        ),
        "carts": 48,
        "round3_including_save_and_device_ms": latency,
        "write_ms": [
            f["device"]["published"] - f["device"]["before"] for f in data["frames"]
        ],
    }


def scale(data):
    names = keys(data, 128)
    expected = [[96000, 4000, 1]] * 128
    last = 0
    counts = [1, 1, 0]
    result = {}
    saved = {}
    need(len(data["edits"]) == 2)
    for j, state in enumerate(("normal", "hidden")):
        edit = data["edits"][j]
        need(edit["counts"] == counts and edit["at"] > last)
        last = edit["at"]
        result[state] = {}
        for trial, size in zip(data[state], (128, 32, 16), strict=True):
            rows = trial["rows"]
            need(trial["size"] == size and len(rows) * size == 128)
            read_ns = 0
            usable = 0
            for i, row in enumerate(rows):
                need(row["save_ns"] > 0 and row["ns"] > 0)
                read_ns += row["ns"]
                if j and i == len(rows) - 1:
                    need(
                        row["kind"] == "hold"
                        and row["samples"] == []
                        and row["sizes"] == [0]
                        and row["saved"] == 5
                        and row["status"] == 2
                    )
                    continue
                subset = names[i * size : (i + 1) * size]
                packet = capture(row, subset, expected[:size], "shared", j + 1, last)
                last = row["end"]
                old = saved.get((size, i))
                merged = seller.combine(subset, old, packet, last)
                saved[(size, i)] = merged
                need(len(merged) == row["saved"] and row["status"] == 0)
                usable += sum(x[-1] > trial["end"] + 1000 for x in row["samples"])
            need(trial["ns"] >= read_ns + sum(row["save_ns"] for row in rows))
            need(trial["end"] >= last)
            last = trial["end"]
            result[state][size] = {
                "read_ms": round(read_ns / 1e6, 3),
                "save_and_read_ms": round(trial["ns"] / 1e6, 3),
                "usable": usable,
            }
        if j == 0:
            need(len(data["carts"]) == 3)
            for oracle in data["carts"]:
                last = guest(oracle, expected[0], counts, last)
            for method in ("loop", "serial"):
                row = data[method]
                capture(row, names, expected, method, 1, last)
                last = row["end"]
                result[method] = {
                    "read_ms": round(row["ns"] / 1e6, 3),
                    "usable": sum(x[-1] > last + 1000 for x in row["samples"]),
                }
    return result


def verify():
    need(hashlib.sha256(kit.guarded()).hexdigest() == APP)
    for path, digest in PINS.items():
        need(hashlib.sha256(path.read_bytes()).hexdigest() == digest)
    return {
        "small": audit(json.loads(OUT.read_bytes())),
        "scale": scale(json.loads(SCALE.read_bytes())),
    }


if __name__ == "__main__":
    print(json.dumps(verify(), indent=2))
