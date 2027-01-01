"""At most two current offers per wake. Never replay a payment or a display."""

from tools import offerwatch_catch_beacon_flow as flow

b = flow.b


class FirstRead:
    def __init__(self, vendor):
        self.vendor = vendor
        self.initial = self.current = None

    def offer(self):
        item = self.vendor.offer()
        self.initial = b.head(item)
        return item

    def cart(self, *args):
        return self.vendor.cart(*args)

    def head(self):
        self.current = self.vendor.head()
        return self.current


def check(path, vendor, *, recheck_negative=False, clock=b.now):
    """Use only with a read-only isolated cart. Exceptions require a hold."""
    b.need(type(recheck_negative) is bool)
    probe = FirstRead(vendor)
    result = flow.check(path, probe, mode="origin", clock=clock)
    if "retire" in result or probe.initial is None:
        return result
    if recheck_negative and result["status"] in (
        "over",
        "unavailable",
        "repeat",
        "insufficient",
        "late",
    ):
        status = b.device(path, "status", clock=clock)
        if status["status"] != "watching" or "retire" in status:
            return status
        gate = b.device(path, "guard", b.envelope(probe.head()), clock=clock)
        if "retire" in gate or gate["status"] != "empty":
            return gate
    elif result["status"] != "spent":
        return result
    if probe.current is None or probe.current["revision"] <= probe.initial["revision"]:
        return result
    return flow.check(path, vendor, mode="origin", clock=clock)
