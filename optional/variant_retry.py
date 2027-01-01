"""Replay a bounded second quote against recorded independent guest carts."""

import json
from copy import deepcopy

from tools.variants import candidates, parse

from .variant_evidence import load
from .variant_panel import RESULT, ROOT, K, Q

OUT = ROOT / "results/variant-retry.json"
METHODS = ("one", "retry", "probe", "all")
CHANGES = (
    "rule",
    "queen_stock",
    "king_stock",
    "queen_price",
    "king_price",
    "both_price",
)


def change(doc, key):
    out = deepcopy(doc)
    if key == "rule":
        out["terms"]["before_coupon"] = not doc["terms"]["before_coupon"]
    for v in out["items"]:
        if v["sku"] not in (Q, K):
            continue
        prefix = v["size"].lower()
        if key == prefix + "_stock":
            v["stock"] = not v["stock"]
        if key in (prefix + "_price", "both_price"):
            v["price"] = 150000
    return out


def recheck(local, doc, cart, method, revoked):
    hints = candidates(local, doc)
    if revoked:
        return [], None
    order = local["allowed"]
    prices = {v["sku"]: v["price"] for v in doc["items"]}
    rank = lambda sku: (prices[sku], order.index(sku))
    approved = sorted((s for s in order if s in prices), key=rank)

    def accepts(sku):
        q = cart[sku]
        return (
            q["status"] == "ready"
            and q["sku"] == sku
            and q["total"] <= local["ceiling"]
        )

    if method == "all":
        matches = [s for s in approved if accepts(s)]
        return approved, min(
            matches, key=lambda s: (cart[s]["total"], order.index(s)), default=None
        )
    checks = hints[:1]
    if not checks and method == "probe":
        checks = [
            s for s in approved if prices[s] - local["coupon"] <= local["ceiling"]
        ][:1]
    if not checks:
        return [], None
    if accepts(checks[0]):
        return checks, checks[0]
    if method in ("probe", "retry"):
        rest = [s for s in approved if s not in checks]
        if rest:
            checks.append(rest[0])
            if accepts(rest[0]):
                return checks, rest[0]
    return checks, None


def report():
    rows = load()
    raw = json.loads(RESULT.read_bytes())["rows"]
    out = {}
    for condition in ("normal", "extra", *CHANGES):
        selections = []
        for r, observed in zip(rows, raw, strict=True):
            if (r["case"][0] != "normal") != (condition == "extra"):
                continue
            doc = change(parse(observed["read"]["terms"]["body"]), condition)
            cart = {c["sku"]: c["quote"] for c in observed["control"]}
            choices = {}
            for method in METHODS:
                checks, sku = recheck(
                    observed["local"],
                    doc,
                    cart,
                    method,
                    observed["revoked"] is not None,
                )
                choices[method] = {"checks": checks, "sku": sku}
            selections.append(
                {"n": observed["n"], "best": r["winner"], "choices": choices}
            )
        out[condition] = {
            "rows": selections,
            "eligible": sum(bool(item["best"]) for item in selections),
            "by": {},
        }
        for method in METHODS:
            checks = found = best = 0
            for item in selections:
                choice = item["choices"][method]
                checks += len(choice["checks"])
                found += choice["sku"] is not None
                best += choice["sku"] is not None and choice["sku"] == item["best"]
            out[condition]["by"][method] = [checks, found, best]
    return out


if __name__ == "__main__":
    data = report()
    if data != json.loads(OUT.read_bytes()):
        raise ValueError("Inconsistent replay")
    for name, r in data.items():
        print(name, r["eligible"], r["by"])
