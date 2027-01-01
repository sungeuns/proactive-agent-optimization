"""Optional local display owner. Leave time for address, quote and delivery before releasing."""

from tools import notice


def pause(available_ms):
    notice.require(type(available_ms) is int and 1 <= available_ms <= 15000)
    return min(1000, max(0, available_ms - 450))


class Slack(notice.Gate):
    """Same owner contract as Notice. The host must recheck the handoff deadline."""

    def __init__(self, watch, display, **times):
        super().__init__(watch, display, "plain", **times)

    def ready(self, ready_at, until):
        notice.require(type(ready_at) is int and type(until) is int)
        return super().ready(ready_at + pause(until - ready_at), until)
