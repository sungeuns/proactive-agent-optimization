"""Exact occupancy of fixed 100-ID groups for uniformly distributed distinct watches."""

from fractions import Fraction
from math import comb


def groups(products, watches):
    if (
        not 0 < watches <= products
        or products % 100
        or max(products, watches) > 10**7
        or watches > 10000
    ):
        raise ValueError("Use complete blocks and a nonempty subset")
    return Fraction(products // 100) * (
        1 - Fraction(comb(products - 100, watches), comb(products, watches))
    )


def estimate(products, watches, sales):
    if not 0 <= sales <= products:
        raise ValueError("Impossible sale count")
    average = groups(products, watches)
    return {
        "public": max(1, (sales + 99) // 100),
        "direct": (watches + 99) // 100,
        "average": round(float(average), 3),
        "max": min(watches, products // 100),
    }


if __name__ == "__main__":
    for case in [
        (300, 25, 180),
        (10000, 25, 500),
        (100000, 25, 30000),
        (1000000, 25, 300000),
        (1000000, 1000, 300000),
    ]:
        print(case, estimate(*case))
