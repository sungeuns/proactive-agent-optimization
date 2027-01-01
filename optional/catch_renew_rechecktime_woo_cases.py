"""Artificial stock holds for two isolated Woo stores. Durations in minutes."""

HOLDS = {
    "OW-A": [[1, 1], [2, 2]],
    "OW-B": [[2, 1], [1, 2]],
    "OW-C": [[1, 1], [1, 2]],
    "OW-D": [[1, 1], [1, 1], [1, 2]],
    "OW-E": [[3, 1]],
    "OW-F": [[1, 1], [2, 2]],
}
SKUS = tuple("OW-" + letter for letter in "ABCDEFGH")
QUANTITIES = (1, 2, 3)
ZONES = ("04524", "63122")
PHASES = ("initial", "extend", "rebook", "first", "renewed", "new", "last")
DUE = {"first": 60, "renewed": 85, "new": 103, "last": 120}
