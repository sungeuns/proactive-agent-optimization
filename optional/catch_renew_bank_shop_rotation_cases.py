"""Controlled shift in which two products get a one-day discount."""


def inputs(day, settled, zone):
    prices = [96000] * 8
    if day:
        prices = [98000] * 7 + [95000]
        if day >= 2:
            wave, offset = divmod(day - 2, 5)
            short = {(i + 2 * zone * wave) % 7 for i in (1, 5)}
            for i in range(7):
                if offset < (1 if i in short else 4):
                    prices[i] = 96000
    return {"prices": prices, "fees": [4000, 4000], "hold": 0}
