"""Recheck samples, seller work, timing and measured screen pixels offline."""

import json
from collections import Counter
from io import BytesIO

from tools import lantern_sprint as calculator

from . import lantern_flash_fast as warm
from . import lantern_flash_trial as trial
from . import lantern_sprint_run as sprint
from . import lantern_sprint_scale as scale
from .lantern_flash_run import ROOT, base, canonical, need, route
from .lantern_route_trial import exact, route_for, state, terms

PINS = {
    "first": "80e19056fe6359c88ab2480ea24b39c698df331e3993dc07359a448c96d8a49a",
    "repeat": "463932d3e89fcd4a35155757b82e364effd87d4ee06f585a4fc7f688c1b9ef52",
    "scale": "27fe1892563de5d9c4b0a484ae4e669514aa560fad86ef3244692f2472d9c3f8",
}
# First complete display run preceded a cart-only stdin handshake fix. Preserve
# its actual sources. The primary repeat and the scaling run use current files.
INITIAL = {
    "optional/lantern_sprint_worker.php": "fc652e3dff7de659ce71b2ef322b90b5e98059a73b7986a210c11b1df151a4d6",
    "optional/lantern_sprint_worker.py": "772e74c22ec037dc354dfacf5d109110038623cea1714fd067686d2379252d77",
}
BUDGETS = (500, 750, 1000, 1250, 1500, 2000)


def load(key):
    data = (ROOT / f"results/measured/lantern-sprint-{key}.json").read_bytes()
    exact(base.digest(data), PINS[key])
    doc = json.loads(data)
    need(canonical(doc) == data)
    return doc


def opcodes(stats, boots):
    exact(len(stats), boots)
    last = -1
    for entry in stats:
        route.fields(entry, "hits scripts bytes")
        need(all(route.number(n) for n in entry.values()) and last < entry["hits"])
        last = entry["hits"]
    return max(entry["bytes"] for entry in stats)


def archive(record):
    return b"".join(route.encode(row["full"][1][0]) + b"\n" for row in record["rows"])


def summarize(record, grouped):
    report = trial.verify(record, True, grouped=grouped)
    rows = record["rows"]
    events = calculator.counts(BytesIO(archive(record)))
    predicted = calculator.estimate(events)
    exact([predicted["events"], predicted["drops"]], [25, 14])
    measured = Counter()
    for row in rows:
        packet, info = row["full"][1]
        need(all(route.number(q) for q in info["queries"]))
        elapsed = row["full"][2] - row["full"][0]
        measured.update(
            boots=len(info["queries"]), sql=sum(info["queries"]), all_ms=elapsed
        )
        if row["notice"][1]:
            measured.update(seller_ms=elapsed, edit_ms=row["host"][2] - row["edit"][0])
        last = packet["at"]
        for proof, cost in zip(packet["receipts"], info["checks"], strict=True):
            need(
                route.number(cost["queries"])
                and all(route.number(q) for q in cost["sizes"])
            )
            if grouped:
                need(last <= proof["at"])
                last = proof["end"]
            measured.update(
                adds=cost["adds"],
                boots=int(not grouped),
                calls=len(cost["sizes"]),
                sql=cost["queries"],
                response_bytes=sum(cost["sizes"]),
            )
    for label in ("adds", "calls", "boots"):
        exact(measured[label], predicted[label][grouped])
    exact(
        measured["edit_ms"], sum(row.get("end_to_end_ms", 0) for row in report["trace"])
    )
    screens = [p for row in report["trace"] for p in row["panels"]]
    exact(
        [
            report["counts"][k]
            for k in ("opportunities", "ready", "screens", "duplicates")
        ],
        [250, 250, 15, 10],
    )
    return {
        "work": dict(measured),
        "initial_seller_ms": rows[0]["full"][2] - rows[0]["full"][0],
        "range": report["range"],
        "first_before": {str(t): sum(p[2] < t for p in screens) for t in BUDGETS},
        "closed_before": {
            str(t): sum(
                row["full"][1][0]["expires"] - panel[4] - row["edit"][0] < t
                for row, event in zip(rows, report["trace"], strict=True)
                for panel in event["panels"]
            )
            for t in BUDGETS
        },
        "counts": report["counts"],
    }


def comparison():
    reference = warm.load()
    exact(reference["sources"], warm.sources())
    baseline = summarize(reference["record"], False)
    result = {"parallel": baseline}
    for key in ("first", "repeat"):
        doc = load(key)
        exact(doc["sources"], sprint.sources() | (INITIAL if key == "first" else {}))
        record = doc["record"]
        summary = summarize(record, True)
        exact(summary["counts"], baseline["counts"])
        for old, new in zip(reference["record"]["rows"], record["rows"], strict=True):
            for k in ("state", "seq", "profile"):
                exact(old["full"][1][0][k], new["full"][1][0][k])
        summary["max_opcode_bytes"] = opcodes(
            doc["stats"], summary["work"]["boots"] + 2
        )
        result[key] = summary
    return result


def scaling(doc):
    exact(doc["sources"], scale.sources())
    exact(doc["store"], warm.load()["record"]["store"])
    exact(
        doc["collision"], {"before": 1, "checked": "99000", "after": 1, "final": 104000}
    )
    exact(doc["before"], {"orders": 0, "sessions": 1})
    exact(doc["after"], doc["before"])
    exact(doc["setup"]["ids"], list(range(1, 13)))
    exact(doc["state"], state(scale.CONFIG))
    groups = {}
    calls = 5  # collision, forced final read, and new fixture snapshot
    last = doc["setup"]["done"] - 1
    for i, (entries, (samples, order)) in enumerate(
        zip(doc["rows"], [([scale.CODES[0]], scale.MODES), *scale.order()], strict=True)
    ):
        outputs = {}
        calls += len(samples) + 1
        totals = groups.setdefault(len(samples), {k: Counter() for k in scale.MODES})
        for (label, (start, results, end)), mode in zip(entries, order, strict=True):
            exact(label, mode)
            need(last <= start < end)
            last = end
            carts = []
            if mode == "group":
                sprint.verify_costs(results, doc["state"], start, 0)
            for code, proof in zip(samples, results, strict=True):
                need(start <= proof["at"] <= proof["end"] <= end)
                zone = route_for(scale.CONFIG, code)
                fee, method = terms(scale.CONFIG, zone)
                cart = proof["cart"]
                receipt = route.tap.peak.core.cart.receipt(cart)
                exact(
                    [proof["sample"], proof["zone"], proof["series"]],
                    [code, zone, "ShopTrial"],
                )
                exact(
                    [
                        cart["id"],
                        receipt["sku"],
                        receipt["unit"],
                        receipt["shipping"],
                        cart["packages"][0]["rates"][0]["rate_id"],
                    ],
                    [10, "LOC01", 95000, fee, method],
                )
                if mode != "group":
                    sprint.verify_costs([proof], doc["state"], start, 0)
                carts.append(cart)
                if i:
                    totals[mode].update(
                        adds=proof["adds"],
                        sql=proof["queries"],
                        calls=len(proof["sizes"]),
                        response_bytes=sum(proof["sizes"]),
                    )
            if i:
                totals[mode].update(ms=end - start)
            outputs[mode] = carts
        for mode in ("separate", "group"):
            exact(outputs[mode], outputs["cli"])
    opcodes(doc["stats"], calls)
    return {str(n): {k: dict(v) for k, v in row.items()} for n, row in groups.items()}


def report():
    return {"display": comparison(), "pairs": scaling(load("scale"))}


if __name__ == "__main__":
    data = report()
    for key, val in data["display"].items():
        print(
            key,
            val["work"],
            val["initial_seller_ms"],
            val["first_before"],
            val["range"],
        )
    for n, rows in data["pairs"].items():
        print(n, rows)
