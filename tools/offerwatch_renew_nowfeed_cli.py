"""Compile a fixed public basket or replay local readings. No fetching or delivery."""

import io
import re
import sys
import zipfile

from . import offerwatch_renew_nowfeed as wire
from . import offerwatch_renew_nowfeed_drop as drops
from .offerwatch_renew_dailywatch import decimal, decode, fields, number, require, tag
from .offerwatch_renew_offercheck import encode

MAX = 8 * 1024 * 1024
ROWS = 4096
APPROVE = "--approve-public-history"


def lines(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX)
    rows = raw.replace(b"\r\n", b"\n").removesuffix(b"\n").split(b"\n")
    require(len(rows) <= ROWS)
    for row in rows:
        require(b"\r" not in row)
        yield decode(row)


def jsonl(rows):
    return b"".join(encode(row) + b"\n" for row in rows)


def public_base(base):
    require(type(base) is str and len(base) <= 512)
    match = re.fullmatch(
        r"(https?)://([A-Za-z0-9.-]+)(?::([1-9][0-9]{0,4}))?/(?:[A-Za-z0-9_-]+/)*",
        base,
    )
    require(match)
    scheme, domain, port = match.groups()
    if port:
        decimal(port, 1, 65535)
    if domain == "127.0.0.1":
        require(port)
    else:
        require(scheme == "https" and "." in domain and len(domain) <= 253)
        require(re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", domain.rsplit(".", 1)[1]))
        for label in domain.split("."):
            require(
                re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            )


def build(base, channel, raw, approval, *, hints=False):
    require(approval == APPROVE and type(hints) is bool)
    public_base(base)
    history = wire.History(channel)
    signals = []
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as site:

        def put(name, body):
            item = zipfile.ZipInfo(name, (2026, 12, 31, 0, 0, 0))
            item.create_system = 3
            item.external_attr = 0o100644 << 16
            site.writestr(item, body)

        for event in lines(raw):
            fields(event, "at amount")
            previous = history.head
            frame = history.record(event["at"], event["amount"])
            if frame is None:
                continue
            put(wire.link(frame, "both"), wire.article(frame))
            if hints and (note := drops.hint(previous, frame)):
                signals.append(note)
        if hints:
            put("drops.jsonl", jsonl(signals))
        put("atom.xml", wire.atom(base, history.head))
    return out.getvalue()


def select(raw, channel, cap):
    tag(channel)
    number(cap, 1, wire.LIMIT)
    at = rev = 0
    selected = []
    if raw == b"":
        return b""
    for note in lines(raw):
        include = drops.choose(note, channel, cap)
        require(note["rev"] > rev and note["at"] > at)
        at, rev = note["at"], note["rev"]
        if include:
            selected.append(note)
    return jsonl(selected)


def watch(raw, channel, cap):
    buyer = wire.Buyer(channel, cap)
    results = []
    for event in lines(raw):
        fields(event, "article confirmed")
        require(type(event["article"]) is str)
        row = wire.read(event["article"].encode("ascii"))
        total = number(event["confirmed"], 1, wire.LIMIT)
        decision = buyer.accept(row, total)
        if row["amount"] != total:
            decision = "hold"
        results.append(
            {
                "rev": row["rev"],
                "decision": decision,
                "candidate": decision in ("drop", "return"),
            }
        )
    return jsonl(results)


def run(args, raw):
    if len(args) in (4, 5) and args[0] == "build":
        require(args[4:] in ([], ["--drops"]))
        return build(args[1], args[2], raw, args[3], hints=bool(args[4:]))
    require(len(args) == 3 and args[0] in ("watch", "filter"))
    action = select if args[0] == "filter" else watch
    return action(raw, args[1], decimal(args[2], 1, wire.LIMIT))


def main():
    try:
        result = run(sys.argv[1:], sys.stdin.buffer.read(MAX + 1))
    except (TypeError, ValueError, RecursionError, OverflowError, OSError):
        print("hold", file=sys.stderr)
        return 2
    sys.stdout.buffer.write(result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
