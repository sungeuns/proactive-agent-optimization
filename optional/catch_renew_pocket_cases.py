"""Predefined WooCommerce interventions and delivery masks."""

from . import catch_renew_landed_cases as f


def scenario(j):
    a = f.BASE
    b = (97000, 3001, 3000, False)
    c = (92000, 8000, 8001, False)
    one = (97000, 3000, 3000, False)
    two = (92000, 8000, 8000, False)
    up = f.HIGH
    states = [
        (a, up, a, a, a),
        (a, b, two, a, a),
        (a, one, c, a, a),
        (a, one, two, a, a),
        (a, up, up, a, a),
        (a, up, a, a, (95000, 5001, 5000, False)),
        (a, a, up, a, a),
        (a, a, a, a, a),
    ][j % 8]
    return [[u, y, x, h] if j >= 8 else [u, x, y, h] for u, x, y, h in states]


def feed(key, observations, indices):
    from tools.offerwatch_renew_postage import HEADER

    return (
        HEADER
        + "\n"
        + "".join(
            ",".join(
                map(
                    str,
                    [
                        *key,
                        i + 1,
                        observations[i][0],
                        *observations[i][1:3],
                        1,
                        observations[i][4],
                    ],
                )
            )
            + "\n"
            for i in indices
        )
    )
