"""Replay a local observational hook experiment with isolated WooCommerce stores."""

import json
import socket
import sys
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from itertools import pairwise, product
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from .woo import runtime as rt

ROOT = rt.ROOT
THIS = Path(__file__)
PHP = THIS.with_suffix(".php")
PROBE = THIS.with_name("catch_renew_relaycart_zone.php")
TOOL = ROOT / "tools/offerwatch_renew_rateshift_hooks.php"
OUT = ROOT / "results/measured/catch-renew-rateshift-hooks.json"
STEPS = [
    "denied",
    "read",
    "threshold",
    "repeat",
    "title",
    "direct",
    "show",
    "restFree",
    "restNoop",
    "disabled",
    "enabled",
    "ajaxPaid",
    "ajaxFree",
    "helperPaid",
    "hide",
    "countryFirst",
    "postcodeFirst",
    "zoneRename",
    "shipping",
    "unit",
    "unitTitle",
    "extra",
    "removeExtra",
    "deleteFree",
    "restoreFree",
    "deleteZone",
    "localized",
    "removeLocal",
]
CASES = list(product(("04524", "63122"), "ABCD"))
VERSIONS = {"wordpress": "7.2", "woocommerce": "11.4.1", "php": "8.5.4"}


def need(value):
    if not value:
        raise ValueError("Unexpected hook trial evidence")


def sources():
    producer = THIS.read_bytes().split(b"\nPIN =", 1)[0]
    return (
        rt.PACKAGES
        | {"measurementCode": sha256(producer).hexdigest()}
        | {
            str(p.relative_to(ROOT)): sha256(p.read_bytes()).hexdigest()
            for p in (
                PHP,
                PROBE,
                TOOL,
                THIS.with_suffix(".sh"),
                rt.HERE / "runtime.py",
                rt.HERE / "bootstrap.php",
            )
        }
    )


def measure():
    need(
        Path.cwd() == Path("/lab")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
    )
    base = (rt.HERE / "bootstrap.php").read_text()
    anchor = "if ($role==='store_return')"
    probe = PROBE.read_text().split("ow_reply(match($input['op'])")
    need(base.count(anchor) == 1 and len(probe) == 2)
    data = {"sources": sources(), "probes": [list(c) for c in CASES], "runs": []}
    with TemporaryDirectory() as tmp, patch.object(rt, "HERE", Path(tmp)):
        (rt.HERE / "bootstrap.php").write_text(
            base.replace(
                anchor,
                "if ($role==='change') require __DIR__.'/change.php';\n" + anchor,
            )
        )
        (rt.HERE / "trial.php").write_text(probe[0])
        (rt.HERE / "change.php").write_bytes(PHP.read_bytes())
        (rt.HERE / "observer.php").write_bytes(TOOL.read_bytes())
        for reverse in (False, True):
            rows = []
            with (
                rt.store(bytecode=True) as run,
                ThreadPoolExecutor(max_workers=4) as pool,
            ):
                versions = run("versions")
                data["runs"].append(
                    {
                        "versions": {k: versions[k] for k in VERSIONS},
                        "reverseProbes": reverse,
                        "rows": rows,
                    }
                )
                need(run("change", op="setup") == ["ok"])

                def probe_one(case, run=run):
                    zip_code, sku = case
                    row = run("change", op="cart", zip=zip_code, sku=sku)
                    need(row[:3] == [sku, zip_code, 1] and row[5] == "")
                    return [row[4], *row[7:]]

                for step in ["base", *STEPS]:
                    print(step, file=sys.stderr, flush=True)
                    row = (
                        run("change", op="edit", step=step)
                        if step != "base"
                        else {"step": "base", "events": [], "status": None}
                    )
                    row["rules"] = run("change", op="snapshot")
                    row["carts"] = list(
                        pool.map(probe_one, CASES[::-1] if reverse else CASES)
                    )
                    if reverse:
                        row["carts"].reverse()
                    print(row["events"], [c[-1] for c in row["carts"]], file=sys.stderr)
                    rows.append(row)
    return data


PIN = "fd30beadb2a3d57d986bbf37aac5e4c8197e86c7d0946db73de4cf73ccaba414"


def read():
    raw = OUT.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    return json.loads(raw)


def expected_rules(step):
    # Predict the fixture from the intended edits independently of the observed hooks.
    index = ["base", *STEPS].index(step)

    def active(name, until=None):
        return index > STEPS.index(name) and (not until or index <= STEPS.index(until))

    hide = not active("show", "hide")
    threshold = (
        90000
        if active("threshold", "direct")
        else 95000
        if active("direct", "restoreFree")
        else 100000
    )
    free_first = active("restFree", "ajaxPaid") or active("ajaxFree", "helperPaid")
    local = [["flat", 4800 if active("shipping") else 4000]]
    if not (active("disabled", "enabled") or active("deleteFree", "restoreFree")):
        local.insert(0 if free_first else 1, ["free", threshold])
    zones = [["KR", [["flat", 5900]]]]
    if not active("deleteZone"):
        zones.insert(
            1 if active("countryFirst", "postcodeFirst") else 0, ["04524", local]
        )
    return {"hide": hide, "zones": zones, "orders": 0}


def expected_carts(step, rules):
    amounts = {"A": 89999, "B": 90000, "C": 95000, "D": 100000}
    if step in STEPS[STEPS.index("unit") :]:
        amounts["B"] = 96000
    for zip_code, sku in CASES:
        fee = int(
            step == "extra"
            or (step == "localized" and zip_code == "63122" and sku == "B")
        )
        price = amounts[sku]
        methods = next(
            options for zone, options in rules["zones"] if zone in (zip_code, "KR")
        )
        rates = [
            0 if kind == "free" else value
            for kind, value in methods
            if kind == "flat" or price >= value
        ]
        shipping = 0 if rules["hide"] and 0 in rates else rates[0]
        yield [price, shipping, fee, price + shipping + fee]


def signature(row):
    return [row["rules"], [c[0] for c in row["carts"]]]


def crossings(rows, mode, code="04524", sku="C", limit=95000):
    """A subscriber re-arms only after observing a total above the cap."""
    position = CASES.index((code, sku))
    known = previous = rows[0]["carts"][position][-1]
    hits, missed, wrong_time = [], [], []
    for row in rows[1:]:
        total = row["carts"][position][-1]
        wake = {
            "product": "product" in row["events"],
            "signals": bool(row["events"]),
            "every": True,
        }[mode]
        candidate = wake and total <= limit < known
        if total <= limit < previous:
            (hits if candidate else missed).append(row["step"])
        elif candidate:
            wrong_time.append(row["step"])
        if wake:
            known = total
        previous = total
    return {"hits": hits, "misses": missed, "late": wrong_time}


def analyze(rows):
    """Each transition starts from the independently observed previous state."""
    scores = {}
    for before, after in pairwise(rows):
        changed = [c[-1] for c in before["carts"]] != [c[-1] for c in after["carts"]]
        events = set(after["events"])
        item = "product" in events
        options = bool(
            events & {"updated_option", "added_option", "deleted_option", "hidePaid"}
        )
        policy = signature(before) != signature(after)
        checks = {
            "product": item,
            "plusOptions": item or options,
            "plusZone": bool(events - {"restMethodWrite"}),
            "plusREST": bool(events),
            "compareAfterSignal": bool(events) and policy,
            "compareEveryStep": policy,
        }
        for i, (zip_code, sku) in enumerate(CASES):
            probe = before["carts"][i][-1] != after["carts"][i][-1]
            checks[zip_code + sku] = checks["compareAfterSignal"] or probe
        for label, wake in checks.items():
            score = scores.setdefault(
                label, {"wakes": 0, "hits": 0, "misses": [], "extra": []}
            )
            score["wakes"] += int(wake)
            score["hits"] += int(wake and changed)
            if not wake and changed:
                score["misses"].append(after["step"])
            if wake and not changed:
                score["extra"].append(after["step"])
    return scores


def validate(data):
    need(data["sources"] == sources() and data["probes"] == [list(c) for c in CASES])
    need(len(data["runs"]) == 2)
    for reverse, run in zip((False, True), data["runs"], strict=True):
        need(run["versions"] == VERSIONS and run["reverseProbes"] is reverse)
        need(run["rows"] == data["runs"][0]["rows"])
        for step, row in zip(["base", *STEPS], run["rows"], strict=True):
            need(row["step"] == step and row["events"] == sorted(set(row["events"])))
            rest = step in (
                "read",
                "threshold",
                "repeat",
                "restFree",
                "restNoop",
                "disabled",
                "enabled",
                "shipping",
            )
            need(row["status"] == (401 if step == "denied" else 200 if rest else None))
            rules = expected_rules(step)
            need(
                row["rules"] == rules
                and row["carts"] == list(expected_carts(step, rules))
            )
    return analyze(data["runs"][0]["rows"])


def main():
    if sys.argv[1:] == ["--inside"]:
        print(json.dumps(measure(), ensure_ascii=False, indent=2))
        return
    if sys.argv[1:]:
        raise SystemExit("Run with no arguments for offline validation")
    data = read()
    for label, score in validate(data).items():
        print(
            label,
            score["hits"],
            "changes detected,",
            len(score["extra"]),
            "unnecessary wakes,",
            score["misses"],
            "missed",
        )
    for mode in ("product", "signals", "every"):
        print("04524 C, 95000 KRW", mode, crossings(data["runs"][0]["rows"], mode))


if __name__ == "__main__":
    main()
