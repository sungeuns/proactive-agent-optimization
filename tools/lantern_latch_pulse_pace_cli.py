"""Replay one local KRW catalog. Counts only, no network or notifications."""

import argparse
import json
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_local as local
from . import lantern_latch_pulse_pace as pace
from . import lantern_latch_pulse_pace_direct as direct
from . import lantern_latch_pulse_pace_hint as hint
from . import lantern_latch_pulse_pool as pool
from .lantern_latch_pulse_pool_cli import load

MAX_BYTES = 16 * 1024 * 1024
CAP_BYTES = 144000
MODES = ("clock", "bell", "items", "band", "range")
EXAMPLE_CAPS = {"BOOK": 100000}


def examples():
    """Six synthetic totals with one short crossing after three distractions."""
    for day, total in enumerate((120000, 120000, 114000, 103000, 99000, 120000), 1):
        stamp = f"2025-01-{day:02}T09:00:00+09:00"
        tea = 120000 if day == 1 else 119000
        yield (
            "id,price,shipping,availability,observed_at\n"
            f"BOOK,{total - 4000} KRW,KR:::4000 KRW,in_stock,{stamp}\n"
            f"TEA,{tea - 4000} KRW,KR:::4000 KRW,in_stock,{stamp}\n"
        ).encode()


def _catalogs(raws, budgets):
    p.totals(budgets)
    last = size = 0
    rows = []
    times = []
    for raw in raws:
        size += len(raw)
        p.need(len(rows) < 33 and size <= MAX_BYTES)
        at, prices, _, stamp = local._read(raw)
        if not rows:
            keys, identity = sorted(prices), stamp
            p.need(budgets.keys() <= prices.keys())
        p.need(last < at and stamp == identity and sorted(prices) == keys)
        rows.append(tuple(prices[k] for k in keys))
        times.append(at)
        last = at
    p.need(len(rows) >= 2)
    return rows, keys, times


def cost(raws, budgets):
    """Instant receipt of price frames, omitting common enrollment and carts."""
    rows, keys, times = _catalogs(raws, budgets)
    arms = {
        name: {"frames": 0, "bytes": 0, "with64": 0, "found": 0}
        for name in ("full", "changed", "direct")
    }
    prior = dict(zip(keys, rows[0], strict=True))
    episodes = 0
    for step, values in enumerate(rows[1:], 2):
        # The synthetic deadline is strictly a fixed-width size placeholder.
        at = times[step - 1]
        current = dict(zip(keys, values, strict=True))
        full = direct.stamp(at, at + 1) + direct.totals(step, values)
        decoded = direct.unpack(step, keys, full[16:])
        p.need(decoded == current)
        expected = {
            k: decoded[k] for k, cap in budgets.items() if decoded[k] <= cap < prior[k]
        }
        episodes += len(expected)
        sparse = direct.encode(step, at, at + 1, prior, current)
        exact = {}
        if sparse:
            start, end, items = direct.candidates(keys, budgets, step, sparse)
            p.need((start, end) == (at, at + 1))
            for k, item in items.items():
                p.need(item["origin"] == item["through"] == step)
                exact[k] = item["total"]
        p.need(exact == expected)
        for name, body, found in (
            ("full", full, expected),
            ("changed", full if current != prior else b"", expected),
            ("direct", sparse, exact),
        ):
            if body:
                arm = arms[name]
                arm["frames"] += 1
                arm["bytes"] += len(body)
                arm["with64"] += len(body) + 64
                arm["found"] += len(found)
        prior = current
    return {
        "observations": len(rows),
        "products": len(keys),
        "watched": len(budgets),
        "episodes": episodes,
        "arms": arms,
        "assume_instant_delivery": True,
        "synthetic_deadline_for_size_only": True,
        "may_display": False,
        "sent": False,
    }


def _schedule(mode, rows, caps, reads):
    horizon = len(rows) - 1
    timed = mode == "clock"
    times = tuple(i * horizon // reads for i in range(1, reads + 1)) if timed else ()
    router = pace.Router(
        [rows[0]],
        [caps],
        "bell" if timed else mode,
        horizon,
        reads,
        "clock" if timed else "first",
        start=1,
        clock=times,
    )
    visits = []
    size = 0
    for step, current in enumerate(rows[1:], 2):
        raw = (
            b"" if timed else hint.encode(mode, step, rows[0], rows[step - 2], current)
        )
        size += len(raw)
        if router.receive(step, [raw]):
            visits.append(step)
    p.need(len(visits) == reads)
    return {"reads": visits, "hint_bytes": size}


def compare(raws, budgets, reads=1):
    rows, keys, _ = _catalogs(raws, budgets)
    caps = tuple(budgets.get(k) for k in keys)
    p.need(type(reads) is int and 1 <= reads < len(rows))
    # Freeze every decision before constructing ground truth.
    arms = {mode: _schedule(mode, rows, caps, reads) for mode in MODES}
    watched = {i: cap for i, cap in enumerate(caps) if cap is not None}
    book = pool.Book(len(caps), 4, "shared")
    book.push(rows[0])
    active = {}
    episodes = 0
    anchors = dict.fromkeys(MODES, 1)
    caught = {mode: {} for mode in MODES}
    for arm in arms.values():
        arm["unknown_queries"] = 0
    for step, current in enumerate(rows[1:], 2):
        book.push(current)
        for i, cap in watched.items():
            if current[i] > cap:
                active.pop(i, None)
            elif rows[step - 2][i] > cap:
                episodes += 1
                active[i] = step
        for mode, arm in arms.items():
            if step not in arm["reads"]:
                continue
            for i, cap in watched.items():
                start = book.query(i, cap, anchors[mode])
                if start == pool.UNKNOWN:
                    arm["unknown_queries"] += 1
                elif start is not None:
                    p.need(active.get(i) == start and (i, start) not in caught[mode])
                    caught[mode][i, start] = step - start
            anchors[mode] = step
    for mode, arm in arms.items():
        delays = caught[mode]
        open_misses = len(set(active.items()) - delays.keys())
        arm.update(
            caught=len(delays),
            missed_expired=episodes - len(delays) - open_misses,
            missed_open=open_misses,
            on_start=sum(n == 0 for n in delays.values()),
            delay_ticks_sum=sum(delays.values()),
            delay_ticks_max=max(delays.values(), default=None),
        )
    return {
        "observations": len(rows),
        "products": len(caps),
        "watched": len(watched),
        "reads_per_policy": reads,
        "episodes": episodes,
        "ended": episodes - len(active),
        "policies": arms,
        "may_display": False,
        "sent": False,
    }


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally echoes invalid arguments, which may include local paths.
        self.exit(
            2, "Hold. Check --help, local limits, complete KRW files and date order.\n"
        )


def main():
    parser = _Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser("demo", help="Two synthetic products, one read")
    commands.add_parser(
        "cost-demo", help="Price payload sizes on the synthetic example"
    )
    run = commands.add_parser("compare", allow_abbrev=False)
    run.add_argument(
        "--reads", type=int, default=1, help="1 to file count minus 1 (default 1)"
    )
    sizes = commands.add_parser(
        "cost",
        allow_abbrev=False,
        help="Compare payload sizes assuming instant delivery",
    )
    for command in (run, sizes):
        command.add_argument(
            "budgets", type=Path, help="Local JSON map of IDs to KRW limits"
        )
        command.add_argument(
            "files", type=Path, nargs="+", help="2 to 33 exports, oldest first"
        )
    opts = parser.parse_args()
    try:
        if opts.mode == "demo":
            report = compare(examples(), EXAMPLE_CAPS)
        elif opts.mode == "cost-demo":
            report = cost(examples(), EXAMPLE_CAPS)
        else:
            p.need(2 <= len(opts.files) <= 33)
            if opts.mode == "compare":
                p.need(1 <= opts.reads < len(opts.files))
            budgets = p.parse(load(opts.budgets, CAP_BYTES))
            rows = (load(path, p.importer.LIMIT) for path in opts.files)
            report = (
                cost(rows, budgets)
                if opts.mode == "cost"
                else compare(rows, budgets, opts.reads)
            )
        print(json.dumps(report, indent=2))
    except (
        ValueError,
        TypeError,
        IndexError,
        KeyError,
        OSError,
        OverflowError,
        RecursionError,
    ):
        parser.error("Invalid replay")


if __name__ == "__main__":
    main()
