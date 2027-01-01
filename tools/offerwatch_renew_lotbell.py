"""Bound a two-option offer to an explicit set of quantities. Offline only."""

import json
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_twinbell as base
else:
    name = (
        "compare.py"
        if Path(__file__).name == "lot.py"
        else "offerwatch_renew_twinbell.py"
    )
    base = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name(name))))

check, number = base.check, base.number
PAIRS = ("11", "12", "21", "22")
FORMAT = "OfferWatch-Lot-1"
PROFILE = {
    "id",
    "type",
    "variations",
    "min_quantity",
    "max_quantity",
    "group_of_quantity",
    "combine_variations",
}


def exact_fields(value, keys):
    check(type(value) is dict and set(value) == keys)


def identifier(value):
    return number(value, 1, 2**53 - 1)


def product_rule(product, parent, ids):
    # A deliberately limited projection. A missing field never means no rule.
    exact_fields(product, PROFILE)
    check(product["type"] == "variable" and identifier(product["id"]) == parent)
    links = product["variations"]
    check(
        type(links) is list
        and len(links) == 2
        and sorted(map(identifier, links)) == sorted(ids)
    )
    scope = product["combine_variations"]
    check(scope in ("yes", "no"))
    lo = number(product["min_quantity"], 1, 999999999)
    step = number(product["group_of_quantity"], 1, 999999999)
    hi = product["max_quantity"]
    if hi == "":
        # Explicitly unlimited. Only the four two-option requests are in scope.
        hi = max(lo, 4 * step)
    else:
        hi = number(base.decimal(hi) if type(hi) is str else hi, lo, 999999999)
    check(not lo % step and not hi % step)
    return scope, lo, hi, step


def permits(rule, a, b):
    scope, lo, hi, step = rule
    quantities = (a + b,) if scope == "yes" else (a, b)
    return all(lo <= q <= hi and q % step == 0 for q in quantities)


def publish(local, skus):
    """Merchant-side experiment. Require one parent, two siblings, no overrides."""
    base.skus(skus)
    exact_fields(local, {"product", "variations", "stock"})
    variants = local["variations"]
    check(type(variants) is list and len(variants) == 2)
    parents = []
    ids = []
    for row, sku in zip(variants, skus, strict=True):
        exact_fields(row, {"id", "parent_id", "sku"})
        check(row["sku"] == sku)
        ids.append(identifier(row["id"]))
        parents.append(identifier(row["parent_id"]))
    check(parents[0] == parents[1] and len(set(ids + parents)) == 3)
    rule = (
        None
        if local["product"] is None
        else product_rule(local["product"], parents[0], ids)
    )
    stock = local["stock"]
    first = base.evaluate(stock, 1, 1, 0, 5 * base.MAX)
    check(first["skus"] == skus)
    result = {
        "format": FORMAT,
        "skus": list(skus),
        "units": [None, None],
        "allowed": None,
    }
    if not rule or first["enough"] is None:
        return result
    result["units"] = [item["unit"] for item in stock["items"]]
    allowed = []
    for pair in PAIRS:
        a, b = map(int, pair)
        if (
            permits(rule, a, b)
            and base.evaluate(stock, a, b, 0, 5 * base.MAX)["enough"]
        ):
            allowed.append(pair)
    result["allowed"] = allowed
    return result


def choose(data, skus, a, b, fee, budget):
    exact_fields(data, {"format", "skus", "units", "allowed"})
    check(data["format"] == FORMAT and base.skus(data["skus"]) == base.skus(skus))
    number(a, 1, 2)
    number(b, 1, 2)
    number(fee, 0, base.MAX)
    number(budget, 1, 5 * base.MAX)
    allowed, units = data["allowed"], data["units"]
    if allowed is None:
        check(units == [None, None])
        return {"total": None, "enough": None, "verdict": "review"}
    check(
        type(allowed) is list
        and len(allowed) <= 4
        and allowed == [p for p in PAIRS if p in allowed]
    )
    check(type(units) is list and len(units) == 2)
    total = a * number(units[0], 1, base.MAX) + b * number(units[1], 1, base.MAX) + fee
    ok = f"{a}{b}" in allowed
    return {
        "total": total,
        "enough": ok,
        "verdict": "short" if not ok else "over" if total > budget else "possible",
    }


def audit(data, skus, fee):
    """Local comparison with a separate set of cart measurements. Never fill gaps."""
    exact_fields(data, {"local", "checks"})
    menu = publish(data["local"], skus)
    observations = data["checks"]
    exact_fields(observations, set(PAIRS))
    differences = []
    eligible = 0
    for pair in PAIRS:
        a, b = map(int, pair)
        ref = observations[pair]
        if ref is not None:
            number(ref, fee + 1, 5 * base.MAX)
            eligible += 1
        prediction = choose(menu, skus, a, b, fee, 5 * base.MAX)
        if prediction["enough"] is None:
            continue
        if prediction["enough"] != (ref is not None):
            differences.append([pair, "miss" if ref is not None else "false"])
        elif ref is not None and prediction["total"] != ref:
            differences.append([pair, "total"])
    return {
        "next": "stop"
        if differences
        else "review"
        if menu["allowed"] is None
        else "shadow",
        "differences": differences,
        "eligible": eligible,
    }


def main(args):
    action, path, q, s, *params = args
    if path == "-":
        raw = sys.stdin.buffer.read(base.LIMIT + 1)
    else:
        with open(path, "rb") as reader:
            raw = reader.read(base.LIMIT + 1)
    data = base.parse(raw)
    if action == "publish" and not params:
        return publish(data, [q, s])
    if action == "audit" and len(params) == 1:
        return audit(data, [q, s], base.decimal(params[0]))
    check(action == "choose" and len(params) == 4)
    return choose(data, [q, s], *map(base.decimal, params))


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), separators=(",", ":")))
    except (ValueError, TypeError, OSError, OverflowError, RecursionError):
        sys.exit("상품과 옵션 식별자, 수량 규칙, 조합표와 입력값을 확인하세요.")
