"""Re-evaluate timestamped receipts on the device. No new screen observations."""

import argparse
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from tools import offerwatch_catch_finish as device

from . import catch_finish_shop as shop
from .catch_kit import finish_app
from .lantern_forecast_trial import canonical, exact
from .lantern_latch_pulse_http import ROOT, digest, need

FILE = ROOT / "results/measured/catch-finish-check.json"
PLAN = ROOT / "research/catch-finish-check-plan.ko.md"
PIN = "12f6636c504f2c33f84abcd27ef9864cbeadc5830a9989dd163217f7d15ee4ac"


def bounds():
    user = {"series": "Store", "sku": "BOOK", "cap": 100000, "stop": 500}
    rows = [[90, {"BOOK": 120000}], [100, {"BOOK": 99000}]]
    first, second = [
        device.ring.pages.publish("Store", rs).decode() for rs in (rows[:1], rows)
    ]
    prior, _ = device.step(None, ["hint", 90000, 90, first], user)
    prior, _ = device.step(prior, ["hint", 100940, 100, second])
    prior, _ = device.step(prior, ["claim", 100980, 100])
    record, req = device.step(
        prior, ["verify", 101000, 100900, 106000, True, first + "\n" + second + "\n"]
    )
    data = {
        "series": "Store",
        "request": req["request"],
        "saved": 100900,
        "sale": 106000,
        "consent": True,
    }
    output = {}
    for label, start, stop in (
        ("before_save", 100000, 100900),
        ("before_verify", 100900, 101000),
        ("current", 101000, 101101),
    ):
        count = Counter(samples=stop - start, prior=0, device=0)
        for at in range(start, stop):
            q = {
                "sku": "BOOK",
                "stock": True,
                "quantity": 1,
                "currency": "KRW",
                "unit": 95000,
                "fee": 4000,
                "total": 99000,
                "at": at,
                "end": 101100,
                "until": 106000,
            }
            old = device.gate.check(
                record["ticket"],
                q,
                sku="BOOK",
                cap=100000,
                observed=100,
                sale=106000,
                firm=105900,
                now=101100,
                consent=True,
            )
            _, result = device.step(record, ["finish", 101100, data | {"cart": q}])
            count["prior"] += old == "ready"
            count["device"] += result["status"] == "local_card"
            need(
                old == "ready"
                and result["status"] == ("local_card" if at >= 101000 else "cart")
            )
        output[label] = dict(count)
    return output


def replay(row, path, mode):
    first, second = row["steps"]
    watch = row["user"]
    begin = first["edit"][1]["at"] // 1000
    edit = second["edit"][1]
    last = edit["at"] // 1000
    line, tail = first["public"][1], second["public"][1]
    now = first["public"][2]
    init = watch
    if mode == "registered":
        now = begin * 1000
    elif mode == "armed":
        exact(
            device.handle(path, ["arm", begin * 1000 - 1], watch), device.view("armed")
        )
        init = None
    else:
        need(mode == "receipt")
    exact(device.handle(path, ["hint", now, begin, line], init), device.view("waiting"))
    now = second["public"][2]
    device.handle(path, ["hint", now, last, tail])
    claim = device.handle(path, ["claim", now, last])["status"]
    if claim != "fetch":
        need(claim == "waiting")
        return claim, False
    item = row["final"]
    result = device.handle(
        path,
        [
            "verify",
            item["authorized_at"],
            edit["at"],
            edit["until"],
            item["initial_consent"],
            line + "\n" + tail + "\n",
        ],
    )
    if result["status"] != "checkout":
        return result["status"], False
    sku = watch["sku"]
    q = item["carts"][sku][1]
    need(
        item["authorized"] and sku == result["sku"] and q["at"] >= item["authorized_at"]
    )
    info = {k: result[k] for k in ("request", "series", "saved", "sale")}
    info.update(cart=q, consent=item["consent"])
    event = ["finish", item["decision"]["at"], info]
    answer = device.handle(path, event)
    if answer["status"] == "local_card":
        need(
            answer["issued_ms"] < answer["start_before_ms"]
            and answer["total"] == q["total"]
        )
        need(answer["remove_by_ms"] == item["firm"] and not answer["may_display"])
    again = device.handle(path, event)
    need(
        again["status"]
        == ("spent" if answer["status"] == "local_card" else answer["status"])
    )
    return answer["status"], True


def compare(rows, mode):
    outcomes = Counter()
    changes = []
    requests = 0
    with TemporaryDirectory() as d:
        for i, row in enumerate(rows):
            answer, requested = replay(row, Path(d).resolve() / str(i), mode)
            outcomes[answer] += 1
            requests += requested
            status = row["final"]["decision"]["status"]
            if (answer == "local_card") != (status == "ready"):
                changes.append([row["case"], row["arm"], status, answer])
    if mode != "receipt":
        need(not changes)
    return {
        "outcomes": dict(outcomes),
        "mismatches": changes,
        "requests": requests,
        "duplicates": 0,
    }


def run():
    doc = shop.read()
    shop.grade(doc)
    return dict(
        plan=digest(PLAN.read_bytes()),
        app=digest(finish_app()),
        receipts=shop.PIN,
        script=digest(Path(__file__).read_bytes().replace(PIN.encode(), b"measuring")),
        timing=bounds(),
        **{m: compare(doc["cases"], m) for m in ("registered", "receipt", "armed")},
    )


def read():
    raw = FILE.read_bytes()
    need(digest(raw) == PIN)
    current = run()
    need(raw == canonical(current))
    return current


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        doc = run()
        raw = canonical(doc)
        with FILE.open("xb") as stream:
            stream.write(raw)
        print(digest(raw))
    else:
        doc = read()
    print(
        doc["timing"],
        doc["registered"],
        doc["armed"],
        len(doc["receipt"]["mismatches"]),
    )
