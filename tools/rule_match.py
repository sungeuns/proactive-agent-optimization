"""Offline shipping-rule comparison within one approved snapshot of one zone."""

import argparse
import json
from bisect import bisect_left
from pathlib import Path

from .basket_choice import money, unique

MAX_MONEY = 999_999_999
MAX_WATCHES = 1_000_000
MAX_FILE = 8 * 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("Invalid watch snapshot or shipping rule")


def validate(watches):
    """Check one prepared group. Identical rows are distinct watches."""
    if not hasattr(watches, "__iter__") or isinstance(
        watches, (str, bytes, dict, set, frozenset)
    ):
        raise ValueError("Expected an ordered collection of watches")
    prices, nets, room = [], [], []
    for row in watches:
        require(len(prices) < MAX_WATCHES)
        require(type(row) in (list, tuple) and len(row) == 3)
        price, discount, cap = row
        require(money(price, 1) > money(discount, 1))
        net = price - discount
        prices.append(price)
        nets.append(net)
        room.append(money(cap) - net)
    return prices, nets, room


def rule_values(rule, prices, nets):
    require(type(rule) is dict and set(rule) == {"before_coupon", "minimum", "fee"})
    require(type(rule["before_coupon"]) is bool)
    minimum = money(rule["minimum"])
    fee = money(rule["fee"])
    # basket_choice validates both no-coupon and coupon totals. In the rare
    # overflow range also check ineligible rows so skipped rows cannot hide errors.
    if minimum - 1 + fee > MAX_MONEY:
        lower = MAX_MONEY - fee
        require(not any(lower < p < minimum for p in prices))
        if not rule["before_coupon"]:
            require(not any(lower < n < minimum for n in nets))
    return rule["before_coupon"], minimum, fee


class _Column:
    """Original positions sorted by an integer value, ties preserved."""

    def __init__(self, values, eligible):
        self.values = values
        self.positions = sorted(eligible, key=values.__getitem__)
        self.keys = list(map(values.__getitem__, self.positions))

    def cut(self, value):
        return bisect_left(self.keys, value)


class Index:
    """Static local snapshot. Rebuild after any price, coupon, cap or grant change."""

    def __init__(self, watches):
        prices, nets, room = validate(watches)
        eligible = [i for i, r in enumerate(room) if r >= 0]
        self._gross = _Column(prices, eligible)
        self._net = _Column(nets, eligible)
        self._room = _Column(room, eligible)

    def _rule(self, rule):
        before, minimum, fee = rule_values(rule, self._gross.values, self._net.values)
        return self._gross if before else self._net, minimum, fee

    def match(self, rule):
        """Return all candidate positions. No confirmation, ordering or notification."""
        basis, minimum, fee = self._rule(rule)
        paid = self._room
        left, right = basis.cut(minimum), paid.cut(fee)
        if not left or not right:
            return set(basis.positions)
        out = set(basis.positions[left:])
        out.update(paid.positions[right:])
        return out

    def entered(self, previous, current):
        """Return match(current) minus match(previous) without visiting all survivors."""
        old, floor, charge = self._rule(previous)
        new, minimum, fee = self._rule(current)
        paid = self._room
        left, right = new.cut(minimum), old.cut(floor)
        # Previously missed means BOTH old thresholds failed. Report crossings
        # on either axis and deduplicate watches crossing both in one edit.
        if new is old:
            free = new.positions[left:right]
        elif len(new.positions) - left < right:
            free = new.positions[left:]
        else:
            free = old.positions[:right]
        out = {
            i
            for i in free
            if new.values[i] >= minimum
            and old.values[i] < floor
            and paid.values[i] < charge
        }
        if fee < charge:
            out.update(
                i
                for i in paid.positions[paid.cut(fee) : paid.cut(charge)]
                if old.values[i] < floor
            )
        return out


class Edits:
    """A small local change set on a fixed group. Retired positions stay retired."""

    def __init__(self, watches):
        self._base = Index(watches)
        self._edits = {}

    def replace(self, position, row):
        """Use the latest local row. None cancels this position irreversibly here."""
        require(type(position) is int and 0 <= position < len(self._base._net.values))
        require(
            position not in self._edits
            or self._edits[position] is not None
            or row is None
        )
        if row is None:
            self._edits[position] = None
        else:
            p, n, r = validate([row])
            self._edits[position] = (p[0], n[0], r[0])

    def match(self, rule):
        # Validate the immutable base too. Rebuild if a retired price would overflow.
        result = self._base.match(rule)
        before, minimum, fee = rule["before_coupon"], rule["minimum"], rule["fee"]
        for position, row in self._edits.items():
            if row is not None:
                p, n, room = row
                basis = p if before else n
                if minimum - 1 + fee > MAX_MONEY:
                    money(p if p >= minimum else p + fee)
                    money(n if basis >= minimum else n + fee)
                if room >= 0 and (basis >= minimum or room >= fee):
                    result.add(position)
                    continue
            result.discard(position)
        return result


def replay(data):
    """Exercise a synthetic fixed cohort, with bounded aggregate output only."""
    require(
        type(data) is dict
        and set(data) == {"synthetic_approved", "active_rule", "watches", "rules"}
    )
    require(data["synthetic_approved"] is True and data["active_rule"] is True)
    watches, rules = data["watches"], data["rules"]
    require(type(watches) is list and 1 <= len(watches) <= 200000)
    require(type(rules) is list and 1 <= len(rules) <= 512)
    require(len(watches) * len(rules) <= 2000000)
    idx = Index(watches)
    previous = set()
    out = []
    for step, rule in enumerate(rules):
        current = idx.match(rule)
        if step:
            require(idx.entered(rules[step - 1], rule) == current - previous)
        out.append(
            {
                "step": step,
                "candidates": len(current),
                "entered": len(current - previous) if step else None,
                "left": len(previous - current) if step else None,
                "retained": len(previous & current) if step else None,
            }
        )
        previous = current
    return {"watches": len(watches), "snapshots": out}


def main():
    cli = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    cli.add_argument("input", type=Path)
    args = cli.parse_args()
    try:
        with args.input.open("rb") as stream:
            doc = stream.read(MAX_FILE + 1)
        require(len(doc) <= MAX_FILE)
        result = replay(json.loads(doc.decode("utf-8"), object_pairs_hook=unique))
    except (OSError, ValueError, RecursionError):
        cli.error("Check one approved synthetic zone as in examples/rules/match.json")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
