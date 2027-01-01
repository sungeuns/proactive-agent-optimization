"""Offline paired-cart audit. Read only synthetic or de-identified shop snapshots."""

import json
import runpy
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

if __package__:
    from . import offerwatch_renew_twinbell_choices as choices
else:
    name = (
        "choices.py"
        if Path(__file__).name == "check.py"
        else "offerwatch_renew_twinbell_choices.py"
    )
    choices = SimpleNamespace(**runpy.run_path(str(Path(__file__).with_name(name))))

rules = choices.rules
MAX_BYTES = 8 * 1024 * 1024
KEYS = ("html", "api", "seller")


def audit(rows, skus, fee):
    """Compare independent stock maxima and a seller menu with four fresh cart totals."""
    rules.skus(skus)
    rules.number(fee, 0, rules.MAX)
    rules.check(type(rows) is list and 1 <= len(rows) <= 10000)
    stats = Counter(
        snapshots=len(rows),
        orders=0,
        eligible=0,
        review=0,
        reviewEligible=0,
        priceErrors=0,
    )
    for key in KEYS:
        stats[key + "False"] = stats[key + "Miss"] = 0
    for row in rows:
        rules.check(
            type(row) is dict
            and {"html", "api", "seller", "cart"}
            <= set(row)
            <= set(KEYS) | {"cart", "label", "rule"}
        )
        for key in ("label", "rule"):
            if key in row:
                rules.check(type(row[key]) is str and len(row[key]) <= 128)
        for key in KEYS[:2]:
            rules.check(type(row[key]) is list and len(row[key]) == 2)
            for v in row[key]:
                rules.number(v, 0, 999999)
        rules.check(type(row["cart"]) is list and len(row["cart"]) == 4)
        rules.check(type(row["seller"]) is str)
        menu = rules.parse(row["seller"].encode("utf-8"))
        for pair, total in zip(choices.PAIRS, row["cart"], strict=True):
            success = total is not None
            if success:
                rules.number(total, fee + 1, 5 * rules.MAX)
            stats["eligible"] += success
            stats["orders"] += 1
            a, b = map(int, pair)
            result = choices.choose(menu, skus, a, b, fee, 5 * rules.MAX)
            if result["enough"] is None:
                stats["review"] += 1
                stats["reviewEligible"] += success
            elif success:
                stats["priceErrors"] += result["total"] != total
            for key in KEYS:
                pred = (
                    result["enough"]
                    if key == "seller"
                    else a <= row[key][0] and b <= row[key][1]
                )
                stats[key + "False"] += pred is True and not success
                stats[key + "Miss"] += pred is False and success
    mismatch = any(stats[k] for k in ("sellerFalse", "sellerMiss", "priceErrors"))
    return {
        "next": "stop" if mismatch else "review" if stats["review"] else "shadow",
        "counts": dict(stats),
    }


def main(args):
    path, q, s, fee = args
    with open(path, "rb") as f:
        raw = f.read(MAX_BYTES + 1)
    rules.check(len(raw) <= MAX_BYTES)
    rows = json.loads(
        raw.decode("utf-8"),
        object_pairs_hook=rules.unique,
        parse_constant=rules.invalid,
        parse_float=rules.invalid,
    )
    return audit(rows, [q, s], rules.decimal(fee))


if __name__ == "__main__":
    try:
        print(json.dumps(main(sys.argv[1:]), separators=(",", ":")))
    except (OSError, ValueError, RecursionError, OverflowError, TypeError):
        sys.exit("두 옵션의 공개 상한과 조합표, 네 카트 합계, 입력 순서를 확인하세요.")
