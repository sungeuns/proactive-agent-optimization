"""Fixed public catalog revisions. Two ordinary test destinations and no identity."""

BASE = (95000, 4000, 5000, False)
HIGH = (98000, 4000, 5000, False)
SMALL = (94000, 4000, 5000, False)
PLACE = ("63122", "04524")
CAP = 100000
KEY = "WX-101"


def scenario(j):
    if type(j) is not int or not 0 <= j < 32:
        raise ValueError("invalid round")
    a = BASE
    cases = [
        (a, a, a, a, a),
        (a, HIGH, a, a, a),
        (a, a, (95000, 5001, 5000, False), a, a),
        (a, (95000, 4000, 5001, False), a, a, a),
        (a, (97000, 3000, 3000, False), (92000, 8000, 8000, False), a, a),
        (a, (97000, 3001, 3000, False), (92000, 8000, 8000, False), a, a),
        (a, (97000, 3000, 3000, False), (92000, 8000, 8001, False), a, a),
        (a, (99000, 4000, 5000, True), a, a, a),
        (HIGH, a, a, a, a),
        (a, a, a, SMALL, SMALL),
        (a, (95000, 10000, 10000, False), a, a, SMALL),
        (a, (97000, 3000, 3000, False), (97000, 3000, 3000, False), a, a),
        (a, a, HIGH, a, (97000, 3000, 3001, False)),
        (a, HIGH, a, a, (95000, 5001, 0, False)),
        (a, HIGH, a, a, (95000, 4000, 5000, True)),
        (a, HIGH, a, a, a),
    ]
    chosen = cases[j % 16]
    if j >= 16:
        chosen = [(u, y, x, h) for u, x, y, h in chosen]
    return [list(x) for x in chosen]


def address(g):
    return ["shop-kr", KEY, PLACE[g]]


def segment(step, g):
    return [
        step["rev"],
        step["data"][1],
        step["data"][3],
        step["data"][4][g],
        *step["data"][5:7],
    ]
