"""Price, stock, tariff and ordered mixtures of direct and action-based holds."""

PATHS = {
    "price": ["raise", "lower"],
    "stock": ["zero", "refill"],
    "shipping": ["higher", "lowerRate"],
    "direct": ["hold", "release"],
    "action": ["checkout", "exception"],
    "interruptedDirect": ["raise", "lower", "hold", "release"],
    "interruptedAction": ["raise", "lower", "checkout", "exception"],
    "heldDrop": ["raise", "hold", "lower", "release"],
    "releasedHigh": ["raise", "hold", "release", "lower"],
    "laterDiscount": ["hold", "release", "raise", "lower"],
}
ZONES = ("04524", "63122")


def matrix(repeat, probe=False):
    modes = ("together",) if probe else ("split", "together")
    return [(k, m) for k in PATHS for m in modes][:: -1 if repeat else 1]
