"""Rehearse the small offline study on complete, synthetic, one-second frames."""

import sys

from . import offerwatch_renew_rulerelay_local as local
from .offerwatch_renew_rulerelay import (
    BAD,
    decode,
    encode,
    fields,
    number,
    require,
    validate,
)

MODES = ("hold", "fast", "slow", "paced", "quiet", "expiry", "always")


def compare(raw):
    require(type(raw) is bytes and len(raw) <= 4 * 1024 * 1024)
    rows = raw.removesuffix(b"\n").split(b"\n")
    require(len(rows) == 151)
    readers = {k: local.Reader("Demo", k, duration=151000) for k in MODES}
    reports = {k: {"reads": 0, "file_reads": 0, "entries": []} for k in MODES}
    last = dict.fromkeys(readers)
    latest = b""
    origin = None
    issued = 0
    for i, line in enumerate(rows, -1):
        r = decode(line)
        fields(r, "t now published received amount")
        require(number(r["t"], -1, 149) == i and type(r["received"]) is bool)
        now = local.timestamp(r["now"])
        if i == -1:
            origin = now // 1000 + 1
        require(now // 1000 == origin + i)
        number(r["amount"], 0, 4000000000)
        packet = r["published"]
        if packet is not None:
            require(validate(packet, "Demo", now, 6000) > issued)
            issued = packet["issued"]
            latest = encode(packet) + b"\n"
        else:
            require(not r["received"])
        require(i >= 0 or r["received"])
        for k, reader in readers.items():
            outcome = reader.step(
                now,
                packet if k != "always" and r["received"] else None,
                lambda saved=latest: saved,
            )
            require(outcome.get("status") != "invalid")
            report = reports[k]
            report["file_reads"] += int(outcome["peek"])
            if outcome["why"]:
                report["reads"] += int(i >= 0)
                low = r["amount"] <= 280000
                if low and last[k] is False:
                    report["entries"].append(i)
                last[k] = low
    return reports


def run():
    if sys.argv[1:] != ["--compare"]:
        return local.run()
    try:
        sys.stdout.buffer.write(
            encode(compare(sys.stdin.buffer.read(4 * 1024 * 1024 + 1))) + b"\n"
        )
    except (*BAD, OSError):
        print("hold", file=sys.stderr)
        raise SystemExit(2) from None
