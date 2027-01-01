"""A shared, synthetic shop. No subscriber, budget or personal cart inputs."""

STEP = 2000
COUNT = 61
ZONES = ("04524", "63122")
CODES = ("OW-Q", "OW-S")
MODES = ("full", "hooks", "guard", "timer", "journal", "probe", "fields")
# Every non-listed interval is a genuine quiet wait, except for stock expiry.
OPS = {
    1: "silentHold",
    2: "silentRelease",
    3: "feeOn",
    4: "feeOff",
    5: "hold",
    6: "queenHigh",
    7: "empty",
    8: "refill",
    9: "freightOn",
    10: "freightOff",
    11: "singleHigh",
    16: "singleLow",
    17: "singleHigh",
    18: "singleLow",
    21: "rename",
    22: "singleMiddle",
    24: "silentExtend",
    58: "queenLow",
}
LOSE_SIGNAL = (11, 16, 17)
LOSE_ALL = (18,)
