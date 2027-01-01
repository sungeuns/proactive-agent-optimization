"""Local seller evidence converter and a private MCP exercise. No network access."""

import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

if __package__:
    from . import offerwatch_renew_reprice as bridge
    from .offerwatch_renew_reprice_duration import duration
else:
    import offerwatch_renew_reprice as bridge
    from offerwatch_renew_reprice_duration import duration

WATCH = "shop,sku,zone,cap_krw,min_drop_krw,last_seen,consent"


def check(packet, fmt, watch, cart, at):
    """Simulate one private reminder decision using a separately verified bill."""
    rows = bridge.unpack(packet, fmt)
    latest = rows[-1]
    bridge.require(type(at) is int and at >= 0 and 0 < len(watch) <= 4096)
    header, local = (
        watch.decode("ascii").replace("\r\n", "\n").removesuffix("\n").split("\n")
    )
    fields = local.split(",")
    bridge.require(header == WATCH and len(fields) == 7 and fields[:3] == latest[:3])
    nums = fields[3:]
    bridge.require(
        all(1 <= len(x) <= 15 and x.isdigit() and x == str(int(x)) for x in nums)
    )
    cap, minimum, seen, consent = map(int, nums)
    bridge.require(min(cap, minimum, seen) > 0 and consent in (0, 1))

    def reject(reason):
        return {"candidate": False, "reason": reason}

    if not consent:
        return reject("revoked")
    if len(rows) < 2:
        return reject("no_history")
    if not bridge.proof(*rows, cap, seen, at, consent=True):
        return reject("no_new_crossing")
    if sum(rows[0][5:7]) - sum(latest[5:7]) < minimum:
        return reject("small_change")
    (bill,) = read_csv(cart)
    if (
        bill[:4] != latest[:4]
        or bill[5:8] != latest[5:8]
        or not latest[4] <= bill[4] <= at < bill[8]
    ):
        return reject("cart_mismatch")
    ms = duration(min(latest[8], bill[8], latest[4] + 30001), at)
    if ms is None:
        return reject("not_enough_time")
    return {"candidate": True, "revision": latest[3], "timeoutMs": ms}


def read_csv(raw):
    bridge.require(type(raw) is bytes and 0 < len(raw) <= 4096)
    header, *rest = raw.decode("ascii").splitlines()
    bridge.require(header == bridge.HEADER and len(rest) in (1, 2))
    rows = []
    for line in rest:
        col = line.split(",")
        bridge.require(
            len(col) == 9 and all(v.isdigit() and len(v) <= 15 for v in col[3:])
        )
        rows.append([*col[:3], *map(int, col[3:])])
    bridge.require(
        bridge.csv(rows).rstrip(b"\n")
        == raw.replace(b"\r\n", b"\n").removesuffix(b"\n")
    )
    return rows


def convert(op, raw, fmt):
    if op == "publish":
        return bridge.pack(read_csv(raw), fmt)
    bridge.require(op == "convert")
    return bridge.csv(bridge.unpack(raw, fmt))


def local_app():
    home = Path(__file__).resolve().parent
    paths = [home.parent / "artifacts", home.parent] if __package__ else [home]
    for path in paths:
        app = path / "OfferWatch-CartChecks.pyz"
        if app.is_file():
            return app
    raise FileNotFoundError("OfferWatch-CartChecks.pyz")


def demo():
    app = local_app()
    with tempfile.TemporaryDirectory() as temp:
        db, terms, caps = [
            Path(temp) / n for n in ("watch.db", "terms.csv", "allow.csv")
        ]

        def run(*args):
            return json.loads(
                subprocess.check_output(bridge.cli(app, *args), timeout=10)
            )

        t = time.time_ns() // 10**6
        public = ["Demo", "RP-01", "63122"]
        base = [*public, 1, t - 3000, 96000, 4000, 1, t + 25000]
        rows = [
            [*public, 2, t - 2000, 96000, 4001, 1, t - 1000],
            [*public, 3, t - 1000, 96000, 4000, 1, t + 24000],
        ]
        bridge.update(terms, bridge.csv([base]))
        bridge.update(caps, b"sku,budget_krw\nRP-01,100000\n")
        bridge.require(run("enroll", db, terms, caps, "--consent")["count"] == 1)
        for fmt in ("html", "json"):
            for r in (rows, rows[1:]):
                raw = bridge.csv(r)
                bridge.require(
                    convert("convert", convert("publish", raw, fmt), fmt) == raw
                )
        with bridge.listen(app, db, terms) as host:
            bridge.require(host.items() == [])
            bridge.update(terms, bridge.csv(rows[1:]))
            bridge.require(host.items() == [])
            bridge.update(terms, bridge.csv(rows))
            bridge.require(host.wake(4))
            items = host.items()
            bridge.require(
                items
                == [
                    {"sku": "RP-01", "revision": 3, "total": 100000, "until": t + 24000}
                ]
            )
        with bridge.listen(app, db, terms) as host:
            bridge.require(host.items() == items)
            bridge.require(bridge.proof(*rows, 100000, 1, t, consent=True))
            bridge.require(not bridge.proof(*rows, 100000, 3, t, consent=True))
            bridge.require(run("revoke", db, "RP-01")["status"] == "revoked")
            bridge.require(host.items() == [])
        return {
            "currentOnly": 0,
            "withHistory": len(items),
            "afterRestart": 1,
            "alreadyHandled": 0,
            "afterRevoke": 0,
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    subs = parser.add_subparsers(dest="op")
    for op in ("publish", "convert", "check"):
        p = subs.add_parser(op)
        p.add_argument("file", type=Path)
        p.add_argument("--format", choices=["html", "json"], required=True)
        if op == "check":
            p.add_argument("--watch", type=Path, required=True)
            p.add_argument("--cart", type=Path, required=True)
            p.add_argument("--replay-ms", type=int, required=True)
    args = parser.parse_args()
    if args.self_test and not args.op:
        print(json.dumps(demo()))
    elif args.op and not args.self_test:
        try:

            def sample(path):
                with path.open("rb") as f:
                    return f.read(4097)

            if args.op == "check":
                print(
                    json.dumps(
                        check(
                            sample(args.file),
                            args.format,
                            sample(args.watch),
                            sample(args.cart),
                            args.replay_ms,
                        )
                    )
                )
                return
            output = convert(args.op, sample(args.file), args.format)
        except (OSError, ValueError, RecursionError):
            parser.error(
                "Check the file, size, format and chronological order of the public rows."
            )
        sys.stdout.buffer.write(output)
    else:
        parser.error("Choose --self-test, publish, or convert.")


if __name__ == "__main__":
    main()
