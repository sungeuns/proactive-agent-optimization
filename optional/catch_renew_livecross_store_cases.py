"""Fixed synthetic variable product. A row is exactly one publicly observed revision."""

ZONES = ("04524", "63122")
IDS = {"OW-Q": "queen", "OW-S": "single"}
CAP = 100000
# Queen and single list prices before shipping, condition, wake.
CASES = (
    (95000, 94000, "plain", 1),  # 1 register under both caps
    (96001, 94000, "plain", 0),
    (95999, 94000, "plain", 0),
    (95000, 94000, "plain", 1),  # 4 live at a new price
    (95000, 94000, "plain", 1),  # 5 no repeat
    (97000, 97000, "plain", 0),
    (95999, 97000, "plain", 0),
    (97000, 97000, "plain", 1),  # 8 canceled
    (95000, 97000, "plain", 0),
    (96000, 97000, "plain", 1),  # 10 close in just one zone
    (96000, 97000, "plain", 0),
    (96000, 97000, "fee", 0),
    (96000, 97000, "plain", 1),  # 13 only the packing fee changed
    (97000, 97000, "plain", 0),
    (95999, 97000, "held", 0),
    (95999, 97000, "plain", 1),  # 16 stock reservation breaks continuity
    (97000, 97000, "plain", 0),
    (95999, 97000, "out", 0),
    (95999, 97000, "plain", 1),  # 19 cannot bridge stockout
    (97000, 97000, "plain", 0),
    (95000, 97000, "swap", 1),  # 21 same variation id and SKU now point to single
    (95000, 97000, "plain", 1),
    (97000, 97000, "plain", 1),
    (95000, 97000, "plain", 0),
    (97000, 97000, "plain", 0),
    (95999, 97000, "plain", 0),
    (95998, 97000, "plain", 1),  # 27 only latest crossing
    (97000, 97000, "plain", 0),
    (96000, 97000, "fee", 1),  # 29 1 won beyond the target
    (95999, 97000, "plain", 1),
    (97000, 97000, "plain", 0),
    (97000, 95000, "plain", 1),  # 32 sibling alone falls
    (96000, 95000, "freight", 0),
    (96000, 95000, "plain", 1),  # 34 one postcode falls on freight only
    (97000, 95000, "plain", 0),
    (95999, 95000, "held", 1),  # 36 held at wake
    (95999, 95000, "plain", 1),
    (97000, 95000, "plain", 0),
    (95999, 95000, "plain", 0),
    (97000, 95000, "plain", 0),
    (95999, 95000, "plain", 1),  # 41 fresh opportunity after cancellation
    (95999, 95000, "plain", 1),  # 42 duplicate content
)
