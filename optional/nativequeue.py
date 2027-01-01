"""Exercise registered Woo product.updated jobs in an isolated CLI-only shop."""

import argparse
import importlib.util
import json
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory

from .woo import runtime

REPORT = runtime.ROOT / "results/nativequeue.json"
WORKERS = ("worker", "duplicate", "fail")
EDGES = ("start", "end")


@contextmanager
def lab():
    spec = importlib.util.spec_from_file_location("nq_lab", runtime.__file__)
    private = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(private)
    with TemporaryDirectory(prefix="native-queue-", dir="/tmp") as folder:
        files = Path(folder)
        for name in ("hooks.php", "patch.php", "nativequeue.php"):
            shutil.copyfile(runtime.HERE / name, files / name)
        template = (runtime.HERE / "bootstrap.php").read_text()
        marker = "if ($role==='discovery') {"
        if template.count(marker) != 1:
            raise ValueError("Unexpected lab bootstrap")
        route = """if ($role==='nativequeue') {
    require __DIR__.'/nativequeue.php';
    nq_request($input);
}
"""
        (files / "bootstrap.php").write_text(template.replace(marker, route + marker))
        private.HERE = files
        with private.store(bytecode=True) as ask:
            yield ask


def step(ask, op, items="A", at=None, unit=90000):
    before = time.perf_counter_ns()
    row = ask("nativequeue", op=op, items=items, at=at, unit=unit)
    row["elapsed_us"] = (time.perf_counter_ns() - before) // 1000
    return row


# Rows sharing a product are distinct PHP requests unless the row is "description".
# Date offsets are relative to one wall clock. The last schedule is timed for real.
CASES = [
    ("seed", "ABCD"),
    ("description", "A"),
    ("register", "A"),
    ("description", "A"),
    ("worker", "A"),
    ("regular", "A"),
    ("worker", "A"),
    ("schedule", "A", 75, 94000),
    ("worker", "A"),
    ("schedule", "A", 90, 93000),
    ("schedule", "A", 120, 92000),
    ("schedule", "A", 150, 91000),
    ("duplicate", "A"),
    ("cancel", "A"),
    ("worker", "A"),
    ("schedule", "A", 180, 97000),
    ("cancel", "A"),
    ("worker", "A"),
    ("immediate", "A", None, 95000),
    ("worker", "A"),
    ("cancel", "A"),
    ("worker", "A"),
    ("immediate", "A", None, 96000),
    ("immediate", "A", None, 98000),
    ("cancel", "A"),
    ("worker", "A"),
    ("resave", "A"),
    ("worker", "A"),
    ("schedule", "ABCD", 0, 87000),
    ("worker", "A"),
    ("worker", "D", 0),  # inside the sale, before the start job
    ("start", "ABCD"),
    ("worker", "AB"),
    ("worker", "D", 8),  # outside the sale, before the end job
    ("end", "ABCD"),
    ("worker", "ABCD"),
    ("immediate", "ABCD", None, 82000),
    ("worker", "ABCD"),
    ("resave", "ABCD"),
    ("worker", "ABCD"),
    ("cancel", "ABCD"),
    ("worker", "ABCD"),
    ("immediate", "A", None, 79000),
    ("fail", "A"),
    ("worker", "A"),
    ("resave", "A"),
    ("worker", "A"),
]


def observe():
    rows = []
    start = time.perf_counter_ns()
    with lab() as ask:
        versions = ask("versions")
        boot = (time.perf_counter_ns() - start) // 1000
        base = int(time.time())
        for op, items, *params in CASES:
            unit = params[1] if len(params) == 2 else 0
            at = None
            if op == "schedule":
                if items == "ABCD":
                    sale = int(time.time()) + 5
                    at = sale
                else:
                    at = base + params[0]
            elif op == "worker" and params:
                due = sale + params[0]
                time.sleep(max(0, due + 0.12 - time.time()))
            row = step(ask, op, items, at=at, unit=unit)
            rows.append(row)
    return {
        "engine": versions,
        "boot_us": boot,
        "base": base,
        "sale": sale,
        "rows": rows,
    }


def check(condition, why):
    if not condition:
        raise ValueError(why)


def check_queue(row, selected, webhook, seen):
    before = row["before"]
    wire = row["wire"]
    sending = row["op"] in WORKERS
    take = [j for j in before if j["product"] in selected] if sending else []
    remaining = [j for j in before if j not in take]
    expected = [j["product"] for j in take]
    check(
        [w["product"] for w in wire] == expected, "Different product or delivery order"
    )
    if sending:
        repeats = 2 if row["op"] == "duplicate" else 1
        check(
            row["ignored"] == ([j["id"] for j in take] if repeats == 2 else []),
            "Duplicate execution was not ignored",
        )
        check(
            [(j["id"], j["due"]) for j in row["jobs"]]
            == [(j["id"], j["due"]) for j in take for _ in range(repeats)],
            "Wrong worker jobs",
        )
    else:
        check(not row["ignored"], "Unexpected ignored action")
    failure = row["op"] == "fail"
    check(
        row["responses"]
        == [
            {"product": pid, "code": 503 if failure else 204, "failures": int(failure)}
            for pid in expected
        ],
        "Unexpected simulated delivery outcome",
    )
    existing = {j["product"] for j in remaining}
    added = [pid for pid in row["eligible"] if pid not in existing]
    pending = row["pending"]
    check(pending[: len(remaining)] == remaining, "Lost or replaced a queued job")
    new = pending[len(remaining) :]
    check([j["product"] for j in new] == added, "Incorrect shutdown queue")
    for j in new:
        check(
            set(j) == {"id", "product", "webhook", "due"}
            and j["webhook"] == webhook
            and row["shutdown_ms"] // 1000 <= j["due"] <= row["finished_ms"] // 1000
            and j["id"] not in seen,
            "Unexpected queue metadata",
        )
        seen.add(j["id"])


def check_payload(row, state):
    last_ms = row["start_ms"]
    classes = set()
    for w in row["wire"]:
        current = state[w["product"]]
        check(
            set(w) == set(current) | {"ms", "bytes", "id_class"},
            "Unexpected payload fields",
        )
        check(
            last_ms <= w["ms"] <= row["shutdown_ms"] and 0 < w["bytes"] < 10000,
            "Impossible HTTP timing or size",
        )
        last_ms = w["ms"]
        check(1 <= w["id_class"] <= len(classes) + 1, "Invalid equality class")
        classes.add(w["id_class"])
        # REST prices followed the active interval even before the scheduled job
        # persisted the transition. Do not use stored _price as the wire oracle.
        active = current["sale"] > 0 and (
            current["from"] is None
            or current["from"] <= w["ms"] // 1000 <= current["to"]
        )
        price = current["sale"] if active else current["regular"]
        expected = current | {"price": price, "on_sale": active}
        check({k: w[k] for k in current} == expected, "Not the worker-time view")


def verify(data):
    engine = data["engine"]
    check(
        engine["wordpress"] == "7.2"
        and engine["woocommerce"] == "11.4.1"
        and engine["db_schema"] == "11.4.1"
        and engine["timezone"] == "Asia/Seoul",
        "Unsupported shop",
    )
    rows = data["rows"]
    products = rows[0]["products"]
    check(
        set(products) == set("ABCD") and len(set(products.values())) == 4,
        "Invalid fixtures",
    )
    registration = rows[2]["registration"]
    check(
        registration
        == {
            "id": 1,
            "api": "wp_api_v3",
            "status": 201,
            "hooks": [
                "woocommerce_process_product_meta",
                "woocommerce_update_product",
                "woocommerce_update_product_variation",
            ],
        },
        "Hook was not registered",
    )
    pending, seen, state, edges = [], set(), {}, {}
    last_ms = data["base"] * 1000
    sale = data["sale"]
    check(
        rows[29]["finished_ms"] < sale * 1000 <= rows[30]["start_ms"]
        and rows[32]["finished_ms"]
        < (sale + 7) * 1000
        < (sale + 8) * 1000
        <= rows[33]["start_ms"],
        "Worker missed the requested sale phases",
    )
    for i, (case, row) in enumerate(zip(CASES, rows, strict=True)):
        op, items, *params = case
        selected = [products[c] for c in items]
        check(
            (row["op"], row["items"]) == (op, items)
            and row["orders"] == 0
            and row["ping"] == int(op == "register"),
            "Unexpected request, order or ping",
        )
        check(
            last_ms <= row["start_ms"] <= row["shutdown_ms"] <= row["finished_ms"]
            and 0 <= row["operation_us"] <= row["elapsed_us"],
            "Invalid times",
        )
        last_ms = row["finished_ms"]
        check(row["before"] == pending, "Queue discontinuity across PHP requests")
        editing = op not in (*WORKERS, "seed", "register")
        check(
            row["eligible"] == (selected if editing and i > 2 else []),
            "Unexpected eligibility",
        )
        check_queue(row, selected, registration["id"], seen)
        pending = row["pending"]
        if op in EDGES:
            check(
                [(j["id"], j["due"]) for j in row["jobs"]]
                == [(edges[pid, op]["id"], edges[pid, op]["due"]) for pid in selected],
                "Unexpected sale action",
            )
        elif op not in WORKERS:
            check(not row["jobs"], "Unexpected worker")
        check(
            all(
                j["us"] >= 0 and j["due"] <= row["start_ms"] // 1000
                for j in row["jobs"]
            ),
            "Premature worker",
        )
        callbacks = []
        for pid, actual in zip(selected, row["state"], strict=True):
            expected = {
                "product": pid,
                "regular": 150000,
                "price": 150000,
                "sale": 0,
                "on_sale": False,
                "modified": None,
                "from": None,
                "to": None,
            } | state.get(pid, {})
            old_price = expected["price"]
            if op == "regular":
                expected.update(regular=140000, price=140000)
            if op in ("schedule", "cancel", "immediate"):
                for edge in EDGES:
                    edges.pop((pid, edge), None)
                expected.update(
                    {"from": None, "to": None, "sale": 0, "price": expected["regular"]}
                )
                if op == "schedule":
                    at = sale if items == "ABCD" else data["base"] + params[0]
                    expected.update({"from": at, "to": at + 7, "sale": params[1]})
                    for edge, due in zip(EDGES, (at, at + 7), strict=True):
                        (job,) = [
                            j
                            for j in row["sale_jobs"]
                            if j["product"] == pid and j["edge"] == edge
                        ]
                        check(
                            job["id"] not in seen and job["due"] == due,
                            "Sale job mismatch",
                        )
                        edges[pid, edge] = job
                        seen.add(job["id"])
                elif op == "immediate":
                    expected.update(price=params[1], sale=params[1])
            if op in EDGES:
                del edges[pid, op]
                expected["price"] = expected["sale" if op == "start" else "regular"]
            if editing:
                callbacks.extend(
                    [
                        {
                            "product": pid,
                            "object": expected["price"],
                            "stored": old_price if op in EDGES else expected["price"],
                        }
                    ]
                    * (2 if op == "description" else 1)
                )
            if editing or op == "seed":
                expected["modified"] = actual["modified"]
                check(
                    row["start_ms"] // 1000
                    <= actual["modified"]
                    <= row["shutdown_ms"] // 1000,
                    "Edit timestamp outside save",
                )
            expected["on_sale"] = expected["sale"] > 0 and (
                expected["from"] is None
                or expected["from"] <= row["shutdown_ms"] // 1000 <= expected["to"]
            )
            check(actual == expected, f"Saved values differ at {i}")
            state[pid] = expected
        check(
            sorted(edges.values(), key=lambda j: j["id"])
            == sorted(row["sale_jobs"], key=lambda j: j["id"]),
            "Stale sale action",
        )
        check(row["updates"] == callbacks, "Product hook snapshot mismatch")
        check_payload(row, state)
    check(not pending and not edges, "Unconsumed jobs")
    return rows


def stats(numbers):
    return {"min": min(numbers), "median": median(numbers), "max": max(numbers)}


def summarize(data):
    rows = verify(data)
    workers = [r for r in rows if r["wire"]]
    wire = [w for r in workers for w in r["wire"]]
    groups = [r["wire"] for r in workers if len(r["wire"]) > 1]
    slot = [w for w in wire if w["from"] == data["sale"]]
    first, last = {}, {}
    ages, latest = [], []
    for r in rows:
        for product in r["eligible"]:
            first.setdefault(product, r["shutdown_ms"])
            last[product] = r["shutdown_ms"]
        for w in r["wire"]:
            ages.append(w["ms"] - first.pop(w["product"]))
            latest.append(w["ms"] - last.pop(w["product"]))
    eligible = sum(len(r["eligible"]) for r in rows)
    return {
        "requests": len(rows),
        "callbacks": sum(len(r["updates"]) for r in rows),
        "eligible": eligible,
        "merged": eligible - len(wire),
        "attempts": len(wire),
        "accepted": sum(
            reply["code"] == 204 for r in workers for reply in r["responses"]
        ),
        "ignored": sum(len(r["ignored"]) for r in rows),
        "batch_attempts": sum(map(len, groups)),
        "lost_if_id_only": sum(
            len(group) - len({w["id_class"] for w in group}) for group in groups
        ),
        "in_sale_products": len({w["product"] for w in slot if w["on_sale"]}),
        "timed_sale_payloads": len(slot),
        "wire_stored_disagree": sum(
            w["price"] != s["price"]
            for r in workers
            for w in r["wire"]
            for s in r["state"]
            if w["product"] == s["product"]
        ),
        "boot_us": data["boot_us"],
        "registration_us": rows[2]["operation_us"],
        "request_us": stats([r["elapsed_us"] for r in rows]),
        "save_us": stats(
            [r["operation_us"] for r in rows if r["eligible"] and len(r["items"]) == 1]
        ),
        "worker_us": stats(
            [j["us"] for r in workers for j in r["jobs"][: len(r["wire"])]]
        ),
        "first_to_wire_ms": stats(ages),
        "latest_to_wire_ms": stats(latest),
        "body_bytes": stats([w["bytes"] for w in wire]),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--record", type=Path, help="Create a new local observation file"
    )
    args = parser.parse_args()
    result = observe() if args.record else json.loads(REPORT.read_bytes())
    print(json.dumps(summarize(result), indent=2))
    if args.record:
        with args.record.open("x") as out:
            json.dump(result, out, separators=(",", ":"))
            out.write("\n")
