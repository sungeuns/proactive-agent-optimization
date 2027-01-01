"""Re-score actual foreground reads against the opposite cart insertion order."""

import json
from collections import Counter

from . import catch_renew_offercheck_woo as shop
from .catch_renew_offercheck_prices import FILE, digest, need

RECORD = FILE.with_name("catch-renew-offercheck-display.json")
PIN = "36513dea6c04a39f9fbf4dce47ee1056feff5394366a258c09d180868ea38064"
NAMES = ("unit", "words", "copy", "shared", "precise", "confirm")


def amounts(row):
    label = shop.display_total(row)
    a, b = row["units"]
    cart = row["carts"][0]
    return {
        "unit": 2 * a + b,
        "words": label,
        "copy": label,
        "shared": sum(line[2] for line in cart["lines"]),
        "precise": shop.precise(cart),
        "confirm": label,
    }


def score(rows, measurements, initial=False):
    prev = {}
    totals = {name: Counter() for name in NAMES}
    truth = None
    for row, m in zip(rows, measurements, strict=True):
        reference = row["carts"][1]["total"]
        due = truth is not None and truth > shop.CAP >= reference
        truth = reference
        current = amounts(row)
        if initial and row["text"]:
            current["copy"] = (
                int("".join(c for c in row["text"] if c.isdigit())) + row["units"][1]
            )
        need(current == m["totals"])
        need(0 <= m["at"] <= m["sample"] <= m["post"])
        need(m["foreground"] == "visible" and not m["after"])
        attempted = {}
        for name, value in current.items():
            hit = prev.get(name, 0) > shop.CAP >= value
            if hit and (name != "confirm" or current["shared"] <= shop.CAP):
                attempted[name] = current["shared"] if name == "confirm" else value
            shown = m["seen"].get(name)
            now = shown is not None and m["sample"] <= 390
            success = now and due and shown == truth
            c = totals[name]
            c["due"] += due
            c["hit"] += success
            c["false"] += now and not success
            c["miss"] += due and not success
            c["late"] += shown is not None and not now
        need(attempted == m["attempted"])
        need(all(attempted.get(k) == v for k, v in m["seen"].items()))
        prev = current
    return {k: dict(v) for k, v in totals.items()}


CHECKED_PIN = "d55f34a84e6699fd569b3f48a03aaaf4c413a447b225a940b870daaa56369f99"


def check(initial=False):
    raw = (
        RECORD
        if initial
        else RECORD.with_name("catch-renew-offercheck-display-checked.json")
    ).read_bytes()
    need(digest(raw) == (PIN if initial else CHECKED_PIN))
    data = json.loads(raw)
    need(data["source"] == shop.PIN and data["cap"] == shop.CAP)
    code = shop.ROOT.joinpath("optional/catch_renew_offercheck_display.cjs").read_text()
    if initial:
        # The first run accidentally included the quantity digit in the amount.
        a = code.index("      row.text === null")
        b = code.index("    const cart = row.carts[0];", a)
        code = (
            code[:a]
            + '      row.text === null ? null : Number(row.text.replace(/[^0-9]/g, ""));\n'
            + code[b:]
        )
        code = code.replace('file("display-checked")', 'file("display")')
    need(digest(code.encode()) == data["script"])
    public = shop.frozen()
    shop.check(public)
    reports = []
    for run, (ix, lag) in zip(
        data["runs"], [(0, 0), (0, 300), (1, 300), (1, 0)], strict=True
    ):
        need((run["index"], run["delay"]) == (ix, lag))
        rows = public["shops"][ix]["rows"]
        log = run["log"]
        result = [score(rows[:k], log[:k], initial) for k in (10, 16)]
        need(len(log) == 16)
        reports.append((result, max(x["sample"] for x in log)))
    return reports


if __name__ == "__main__":
    for result, when in check(True) + check():
        print(
            round(when, 1),
            [
                [[s[k]["hit"], s[k]["false"], s[k]["late"]] for k in NAMES]
                for s in result
            ],
        )
