"""Simulated day inputs. The policies may see only snapshots made from them."""

ZONES = ("63122", "04524")
SKUS = ("CL-101", *(f"SKU-{i:03d}" for i in range(1, 8)))
LOW = [
    {8, 10, 12, 16, 22, 24, 26},
    {9, 11, 15, 17, 23},
    set(range(8, 29, 2)),
    {2, 4, 6, 16, 18, 20, 24},
    {10, 12, 14, 18, 22, 24},
    {10, 19, 24, 26},
    {8, 9, 10, 14, 15, 16, 20, 21, 22, 23, 24, 25, 27, 28},
]


def inputs(day, settled):
    if not 0 <= day <= 28:
        raise ValueError("invalid date")
    prices = [96000 if day in arm else 98000 for arm in LOW] + [95000]
    if day == 0:
        prices = [96000] * 8
    if settled and day in (11, 17, 25):
        prices[1] = {11: 98000, 17: 95000, 25: 96000}[day]
    if settled and day == 26:
        prices[6] = 96000
    held = int(settled and day in (8, 24))
    fee = 5000 if settled and day == 10 else 4000
    return {"prices": prices, "hold": held, "fees": [fee, 4000]}
