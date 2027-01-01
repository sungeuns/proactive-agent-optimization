"""Compare flat shipping, full carts, marked exceptions, stale flags and exact prices."""

from contextlib import contextmanager
from datetime import timedelta
from itertools import product
from unittest.mock import patch

from . import catch_renew_daybook_cases as plan

METHODS = ("flat", "cart", "flag", "stale", "exact")
CASES = [plan.CASES[i] for i in (0, 3, 11, 12, 13)]


def order(j, rep):
    options = ["all", "cart", "flag", "exact"]
    shift = j % 4
    output = options[shift:] + options[:shift]
    return output[::-1] if rep else output


def csv(panels, method, today):
    result = [plan.agent.book.HEADER]
    for j, p in enumerate(panels[:7]):
        stamp = today - timedelta(days=7 - j)
        for row in p["exact" if method == "exact" else "all"]["doc"]["rows"]:
            sku, price, delivery, stock = row
            total = price + delivery
            if method == "cart":
                total = p["carts"][sku][2]["bill"]["total"]
            elif method == "flag" and sku in p["checks"]:
                total = p["checks"][sku][2]["bill"]["total"]
            elif method == "stale" and sku in panels[0]["checks"]:
                first = panels[0]["checks"][sku][2]["bill"]
                total += first["shipping"] - delivery
            result.append(f"{stamp},Demo,{sku},{plan.ZONE},{total},{stock}")
    return ("\n".join(result) + "\n").encode()


@contextmanager
def configure():
    with patch.multiple(
        plan, CASES=CASES, LANES=list(product(("html", "json"), METHODS)), csv=csv
    ):
        yield
