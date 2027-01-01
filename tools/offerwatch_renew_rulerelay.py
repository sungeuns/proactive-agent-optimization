"""One consented channel. The host owns time, storage, transport and price checks."""

import sys

from .offerwatch_renew_dailywatch import decode, fields, number, require, tag
from .offerwatch_renew_offercheck import encode
from .offerwatch_renew_quotepulse import BAD, timestamp


def validate(row, channel, now, max_age):
    fields(row, "channel issued until changed windows")
    require(row["channel"] == channel)
    issued = timestamp(row["issued"])
    require(timestamp(row["changed"]) <= issued <= now)
    require(1000 <= timestamp(row["until"]) - issued <= max_age)
    spans = row["windows"]
    require(type(spans) is list and len(spans) <= 256)
    for span in spans:
        require(type(span) is list and len(span) == 2)
        require(timestamp(span[0]) < timestamp(span[1]))
    require(spans == sorted(spans))
    return issued


class Watch:
    """Replace the full set, age the source independently and retain old times as hints."""

    def __init__(self, channel, max_age=6000, retry=2000):
        self.channel = tag(channel)
        self.max_age = number(max_age, 1000, 86400000)
        self.retry = number(retry, 0, 86400000)
        require(not retry or retry >= 1000)
        self.now = 0
        self.feed = None
        self.next_probe = 0
        self.active = ()
        self.fault = False

    def step(self, now, packet=None):
        require(timestamp(now) >= self.now)
        old = self.feed
        status = "timer"
        healed = False
        if packet is not None:
            try:
                stamp = validate(packet, self.channel, now, self.max_age)
                if old and stamp < old["issued"]:
                    status = "older"
                elif old and stamp == old["issued"]:
                    require(packet == old)
                    status = "repeat"
                else:
                    if old:
                        require(
                            packet["changed"] == old["changed"]
                            or packet["changed"] > old["issued"]
                        )
                        require(
                            packet["changed"] != old["changed"]
                            or packet["windows"] == old["windows"]
                        )
                    self.feed = decode(encode(packet))
                    status = "replace"
                    healed = self.fault
                    self.fault = False
            except BAD:
                status = "invalid"
                self.fault = True
        feed = self.feed
        stale = self.fault or not feed or now >= feed["until"]
        spans = feed["windows"] if feed else []
        active = tuple((a, b) for a, b in spans if a <= now < b)
        nexts = [v for span in spans for v in span if v > now]
        if not stale:
            nexts.append(feed["until"])
        revised = old and feed and old["changed"] != feed["changed"]
        reason = None
        if not self.now:
            reason = "register"
        elif active != self.active:
            reason = "boundary"
        elif active and revised:
            reason = "change"
        elif self.retry and (
            healed or (old and self.now >= old["until"] and not stale)
        ):
            reason = "resume"
        elif stale and self.retry and now >= self.next_probe:
            reason = "gap"
        if stale and self.retry:
            if reason:
                self.next_probe = now + self.retry
            nexts.append(self.next_probe)
        else:
            self.next_probe = 0
        self.active = active
        self.now = now
        return {
            "status": status,
            "stale": bool(stale),
            "why": reason,
            "next": min(nexts, default=None),
        }


def replay(channel, reader, max_age=6000, retry=2000):
    watch = Watch(channel, max_age, retry)
    total = 0
    while line := reader.readline(65537):
        total += len(line)
        require(total <= 64 * 1024 * 1024)
        event = decode(line)
        fields(event, "now packet")
        yield encode(watch.step(event["now"], event["packet"]))
    require(total > 0)


def run():
    try:
        require(len(sys.argv) == 2)
        for line in replay(sys.argv[1], sys.stdin.buffer):
            sys.stdout.buffer.write(line + b"\n")
            sys.stdout.buffer.flush()
    except (*BAD, OSError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    run()
