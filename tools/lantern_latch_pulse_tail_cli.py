"""Compare missing price observations privately. Local files only, no sends."""

import argparse
import json
import re
import sqlite3
from pathlib import Path

from . import lantern_latch_pulse as p
from . import lantern_latch_pulse_pace_cli as pace
from . import lantern_latch_pulse_pace_direct as direct
from . import lantern_latch_pulse_tail as tail
from . import lantern_latch_pulse_tail_resume as resume
from . import lantern_latch_pulse_tail_session as session

DEPTHS = (2, 4, 8, 32)
MODES = ("current", "direct", *(f"tail{k}" for k in DEPTHS))
EXAMPLE_CAPS = dict.fromkeys(("BOOK", "TEA", "BAG", "MUG"), 100000)
EXAMPLE_SKIP = (2, 3)


def examples():
    # A return to the enrollment price, an ended opportunity, a longer gap,
    # and a final unmissed drop. Totals below include shipping.
    paths = {
        "BOOK": (99, 110, 99, 99, 99),
        "TEA": (110, 99, 99, 110, 110),
        "BAG": (110, 99, 99, 99, 99),
        "MUG": (110, 110, 110, 110, 99),
    }
    for day in range(1, 6):
        when = f"2025-01-{day:02}T09:00:00+09:00"
        yield (
            "id,price,shipping,availability,observed_at\n"
            + "".join(
                f"{key},{values[day - 1] * 1000 - 4000} KRW,KR:::4000 KRW,in_stock,{when}\n"
                for key, values in paths.items()
            )
        ).encode()


def frames(rows, keys, times):
    """Public publisher. No private budgets or loss schedule are inputs."""
    windows = {k: tail.Window(len(keys), k) for k in DEPTHS}
    for window in windows.values():
        p.need(window.push(1, rows[0]) == b"")
    previous = dict(zip(keys, rows[0], strict=True))
    for seq, values in enumerate(rows[1:], 2):
        current = dict(zip(keys, values, strict=True))
        at = times[seq - 1]
        header = direct.stamp(at, at + 1)
        packet = {
            "current": header + direct.totals(seq, values),
            "direct": direct.encode(seq, at, at + 1, previous, current),
        }
        for depth, window in windows.items():
            body = window.push(seq, values)
            packet[f"tail{depth}"] = header + body if body else b""
        yield seq, packet
        previous = current


def _empty():
    return dict.fromkeys(
        (
            "frames",
            "dropped_frames",
            "payload_bytes",
            "bytes",
            "dropped_bytes",
            "with64",
        ),
        0,
    )


def receive(rows, keys, times, budgets, caps, skipped):
    """Replay only received bytes. An unknown start in the current arm is None."""
    stats = {mode: _empty() for mode in MODES}
    hits = {mode: [] for mode in MODES}
    after = dict.fromkeys(MODES, 1)
    previous = dict(zip(keys, rows[0], strict=True))
    index = {key: i for i, key in enumerate(keys)}
    # Separate pull comparison. The last confirmed observation goes upstream.
    stats["auto"] = _empty()
    hits["auto"] = []
    cursor = 1
    for seq, packet in frames(rows, keys, times):
        for mode, frame in packet.items():
            if not frame:
                continue
            arm = stats[mode]
            arm["frames"] += 1
            arm["payload_bytes"] += len(frame) - 16
            arm["bytes"] += len(frame)
            arm["with64"] += len(frame) + 64
            if seq in skipped:
                arm["dropped_frames"] += 1
                arm["dropped_bytes"] += len(frame)
                continue
            if mode == "current":
                current = direct.unpack(seq, keys, frame[16:])
                onset = seq if after[mode] + 1 == seq else None
                found = {
                    index[key]: (onset, current[key])
                    for key, cap in budgets.items()
                    if current[key] <= cap < previous[key]
                }
                previous = current
            elif mode == "direct":
                _, _, items = direct.candidates(keys, budgets, seq, frame)
                found = {
                    index[key]: (item["origin"], item["total"])
                    for key, item in items.items()
                }
            else:
                found = tail.match(seq, int(mode[4:]), caps, frame[16:], after[mode])
            hits[mode].extend(
                (seq, i, start, amount) for i, (start, amount) in found.items()
            )
            after[mode] = seq
        if seq in skipped:
            continue
        full = packet["tail32"][16:]
        reply = resume.offer(seq, len(keys), cursor, full)
        received = resume.match(seq, caps, reply, cursor)
        hits["auto"].extend(
            (seq, i, start, amount) for i, (start, amount) in received.items()
        )
        size = len(resume.request(cursor)) + len(reply)
        stats["auto"]["frames"] += 1
        stats["auto"]["payload_bytes"] += size
        stats["auto"]["bytes"] += size + 16
        stats["auto"]["with64"] += size + 16 + 64
        cursor = seq
    return stats, hits


def truth(rows, caps, skipped):
    """An episode exists only after an observed transition from above a cap."""
    active = {}
    observed = set()
    episodes = set()
    states = [{}]
    for seq, current in enumerate(rows[1:], 2):
        for i, cap in enumerate(caps):
            if cap is None:
                continue
            if current[i] > cap:
                active.pop(i, None)
            elif rows[seq - 2][i] > cap:
                active[i] = seq
                episodes.add((i, seq))
        states.append(active.copy())
        if seq not in skipped:
            observed.update(active.items())
    return states, episodes, observed


def grade(rows, states, episodes, observed, hits):
    caught = set()
    delays = []
    exact = optimistic = 0
    for seq, i, start, total in hits:
        origin = states[seq - 1].get(i)
        token = (i, origin)
        p.need(token in observed and token not in caught)
        p.need(total == rows[seq - 1][i] and start in (origin, None))
        caught.add(token)
        delays.append(seq - origin)
        exact += start is not None
        # A guess of "now" may be right after a gap without proving the start.
        optimistic += (start if start is not None else seq) == origin
    opened = set(states[-1].items())
    return {
        "detected": len(caught),
        "exact_start": exact,
        "optimistic_start": optimistic,
        "on_start": delays.count(0),
        "missed_expired": len(episodes - opened - caught),
        "missed_open": len(opened - caught),
        "delay_ticks_sum": sum(delays),
        "delay_ticks_max": max(delays, default=None),
    }


def compare(raws, budgets, skip=()):
    rows, keys, times = pace._catalogs(raws, budgets)
    p.need(type(skip) in (tuple, list, set, frozenset))
    p.need(all(type(i) is int and 2 <= i <= len(rows) for i in skip))
    skipped = set(skip)
    p.need(len(skip) == len(skipped))
    caps = tuple(budgets.get(k) for k in keys)
    stats, hits = receive(rows, keys, times, budgets, caps, skipped)
    states, episodes, observed = truth(rows, caps, skipped)
    opened = set(states[-1].items())
    for mode, arm in stats.items():
        arm.update(grade(rows, states, episodes, observed, hits[mode]))
        if mode != "current":
            p.need(arm["detected"] == arm["exact_start"])
    # 32 earlier observations cover every entry in a 33-export replay.
    p.need(
        stats["tail32"]["exact_start"] == stats["auto"]["exact_start"] == len(observed)
    )
    return {
        "observations": len(rows),
        "products": len(keys),
        "watched": len(budgets),
        "skip": sorted(skipped),
        "episodes": len(episodes),
        "ended": len(episodes - opened),
        "vanished_before_arrival": len(episodes - opened - observed),
        "open_without_arrival": len(opened - observed),
        "arms": stats,
        "synthetic_deadline_for_size_only": True,
        "may_display": False,
        "sent": False,
    }


def demo():
    return compare(examples(), EXAMPLE_CAPS, EXAMPLE_SKIP)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(
            2,
            "Hold. Check --help, private limits, KRW catalog order and skipped numbers.\n",
        )


def main():
    parser = _Parser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="mode", required=True)
    commands.add_parser(
        "demo", help="Five synthetic catalogs. Skip observations 2 and 3."
    )
    run = commands.add_parser(
        "compare", allow_abbrev=False, help="Use local complete CSV or TSV exports"
    )
    run.add_argument(
        "--skip",
        metavar="2,3",
        help="Comma-separated missing observations, numbered from 2",
    )
    run.add_argument(
        "budgets",
        type=Path,
        help="Private JSON object mapping watched IDs to KRW totals",
    )
    run.add_argument(
        "files", type=Path, nargs="+", help="2 to 33 full exports, oldest first"
    )
    session.options(commands)
    args = parser.parse_args()
    try:
        if args.mode == "demo":
            result = demo()
        elif args.mode != "compare":
            result = session.execute(args)
        else:
            p.need(2 <= len(args.files) <= 33)
            skip = ()
            if args.skip is not None:
                p.need(re.fullmatch(r"[1-9][0-9]?(?:,[1-9][0-9]?){0,31}", args.skip))
                skip = tuple(map(int, args.skip.split(",")))
            caps = p.parse(pace.load(args.budgets, pace.CAP_BYTES))
            rows = (pace.load(path, p.importer.LIMIT) for path in args.files)
            result = compare(rows, caps, skip)
        print(json.dumps(result, indent=2))
    except (
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        OSError,
        sqlite3.Error,
        OverflowError,
        RecursionError,
    ):
        parser.error("Invalid replay")


if __name__ == "__main__":
    main()
