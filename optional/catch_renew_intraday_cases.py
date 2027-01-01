"""Comparison fixed before capturing local prices and virtual screens."""

from itertools import pairwise, product

from tools import offerwatch_renew_intraday_agent as a

D = 1200
SPAN = 4000
KEY = ["Demo", "RP-01", "63122"]
METHODS = {"current": 0, "touch": 1, "full": D, "compact": D, "retry": D}
LANES = list(product(("html", "json"), METHODS))
LOW = 100000
HIGH = 105000
WAIT = 1450
# Total, sellable, minimum time before the next save. No history of a lower price is inferred.
H = (HIGH, 1, WAIT)
L = (LOW, 1, 0)
STEPS = {
    "joined_high": [],
    "rise": [H],
    "another": [H, L, (108000, 1, WAIT)],
    "stepped": [(109000, 1, WAIT), (105000, 1, WAIT)],
    "resave": [(HIGH, 1, 710), (HIGH, 1, 710)],
    "lost": [H],
    "delayed": [H],
    "expired": [H],
    "already": [],
    "before": [],
    "flash": [(HIGH, 1, 100)],
    "split": [(104000, 1, 650), (HIGH, 1, 650)],
    "unavailable": [(HIGH, 0, WAIT)],
    "weak_week": [H],
    "withdraw": [H],
    "fee": [H],
}
LAG = {"delayed": 1650, "expired": 2750}
CAUSES = (
    "joined_high",
    "rise",
    "another",
    "stepped",
    "resave",
    "lost",
    "delayed",
    "expired",
)


def first(scene):
    return (
        [H, L]
        if scene == "before"
        else [(HIGH, 1, 0)]
        if scene == "joined_high"
        else [L]
    )


def order(n, i, repeat):
    k = (n + i) % 10
    return LANES[9 - k if repeat else k]


def history(scene, day):
    values = [HIGH] * 7 if scene != "weak_week" else [HIGH] * 4 + [103000] * 3
    return a.a.history(KEY, values, day, compact=False)


def rows(saves):
    items = [x["events"][0] for x in saves]
    day = items[-1][0] // a.a.DAY * a.a.DAY
    return [
        [u - day, v - day, total, ok] for (u, total, ok), (v, _, _) in pairwise(items)
    ]


def body(saves, fmt, method):
    tick, total, stock = saves[-1]["events"][0]
    row = KEY + [len(saves), tick, tick + SPAN, stock, total]
    if method == "current":
        return a.encode(row, [], 0, fmt)
    return a.publish(row, rows(saves), METHODS[method], fmt, compact=method != "full")
