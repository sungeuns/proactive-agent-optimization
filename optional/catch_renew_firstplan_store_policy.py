"""Fixed holdout watches and private next-check order. Prices are in KRW."""

PRICES = [
    65700,
    68300,
    69550,
    70400,
    71900,
    73550,
    74700,
    75500,
    76100,
    77800,
    79300,
    82500,
]
EXTRA = [0, -1000, 800, 1300, 0, 500, 2200, 1000, 700, 0, -1000, 300]
LIMITS = [p + e for p, e in zip(PRICES, EXTRA, strict=True)] * 2
SHIPPING = [
    (82000, 4800),
    (74300, 4800),
    (74300, 4800),
    (81500, 5300),
    (81500, 2100),
    (69500, 2100),
    (79900, 4700),
    (79900, 4700),
    (71900, 4700),
    (71900, 4700),
]
PHASES = (
    "start",
    "lower",
    "cancel",
    "raise",
    "cheaper",
    "surprise",
    "shorten",
    "expired",
    "lower_again",
    "steady",
)
ZONES = ("UTC", "Asia/Seoul")
TRIAL = ("near", "boundary", "lag", "fill", "plan", "search")
CONTROLS = ("order", "live")
CAP = 6


def need(ok):
    if not ok:
        raise ValueError("Unexpected FirstPlan guest store result")


def announcement(i):
    pair = {1: (68100, 4800), 4: (81500, 2100)}.get(
        i, SHIPPING[min(i + 1, len(SHIPPING) - 1)]
    )
    return [i + 1, *pair]


def empty(zone):
    need(zone in ZONES)
    ids = list(range(24))
    if zone != ZONES[0]:
        ids.reverse()
    return dict.fromkeys(ids)


def remember(state, row, i):
    slot = row[0]
    if not row[-1][-1][-1]:
        state[slot] = (i, tuple(row[-1][-1][:4]))


def predict(board, clock, slot, announced):
    free, fee, amount, through = board["terms"]
    if announced:
        _, free, fee = board["announced"]
    subtotal = board["prices"][slot % 12] - (
        amount if slot >= 12 and clock <= through else 0
    )
    return subtotal + (fee if subtotal < free else 0)


def charge(method):
    return int(method not in ("order", "near", "boundary"))


def rank(method, state, old, clock, latest=None):
    """Use only retained private quotes, a clock and the selected public edition."""
    need(method in (*TRIAL, *CONTROLS))

    def priority(slot):
        last, (item, saved, fee, total) = state[slot]
        excess = total - LIMITS[slot]
        reachable = item - saved <= LIMITS[slot] and fee > 0
        return (
            excess <= 0,
            not reachable,
            last,
            excess if method == "near" else -(item - saved),
        )

    if not charge(method):
        order = [slot for slot in state if state[slot][1][3] > LIMITS[slot]]
        if method != "order":
            order.sort(key=priority)
        return order
    signals = []
    for slot in state:
        possible = predict(
            latest if method == "live" else old,
            clock,
            slot,
            method in ("plan", "search"),
        )
        was = predict(old, old["at"], slot, False)
        before = state[slot][1][3]
        if possible <= LIMITS[slot] and (was > LIMITS[slot] or before > LIMITS[slot]):
            signals.append(slot)
    signals.sort(key=lambda slot: predict(old, old["at"], slot, False) <= LIMITS[slot])
    if method in ("search", "fill"):
        signals.extend(
            sorted(
                [
                    slot
                    for slot in state
                    if slot not in signals and state[slot][1][3] > LIMITS[slot]
                ],
                key=priority,
            )
        )
    return signals
