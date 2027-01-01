"""Compare targeted and anonymous streams on a fixed CC0 price panel."""

import argparse
import hashlib
import json
from collections import Counter
from contextlib import nullcontext
from datetime import datetime, timezone
from email.utils import format_datetime
from itertools import pairwise
from pathlib import Path

from . import catch_renew_attrition as a
from .catch_renew_wire import HOST, message

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/measured/catch-renew-roster-history.json"
PLAN = ROOT / "research/catch-renew-roster-history-plan.ko.md"
PLAN_HASH = "aaea5dad399c6dd12ed402064b5cdd1badf6aad7dd32a8677a52a24de77adb43"
PIN = "fc5a273e642ccd6abeb621da786ad34b20e1e936684cad9ea0e368988ff2a70e"
ALL = tuple(range(192))
ARMS = ("item", "multi", "batch", "full", "diff", "saved")
SHARED = ("item", "full", "diff")
CODES = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJ"
need = a.check


def lists(common):
    need(common in (0, 6, 12))
    private = 12 - common
    return [
        ALL[:common] + ALL[common + i * private : common + (i + 1) * private]
        for i in range(16)
    ]


def evidence(frames):
    """One symbol per slot. Expose byte widths and comparisons, never raw SKUs."""
    symbols = []
    for t, frame in enumerate(frames):
        row = []
        for k, p in enumerate(frame):
            if p is None:
                need(t > 0)
                row.append("-")
            else:
                need(type(p) is int and 0 < p < 10**9)
                above = p > frames[0][k]
                change = t > 0 and p != frames[t - 1][k]
                row.append(CODES[(len(str(p)) - 1) * 4 + 2 * above + change])
        symbols.append("".join(row))
    return symbols


def substitute(symbols):
    """Recreate the exact message lengths and changed slots with dummy integers."""
    need(len(symbols) == 11)
    frames, higher = [], []
    for t, s in enumerate(symbols):
        need(type(s) is str and len(s) == len(ALL))
        prices, above = [], []
        for i, ch in enumerate(s):
            if ch == "-":
                need(t > 0)
                prices.append(None)
                above.append(False)
                continue
            need(ch in CODES)
            width, status = divmod(CODES.index(ch), 4)
            high, changed = bool(status & 2), bool(status & 1)
            base = 10**width
            if not t:
                need(not high and not changed)
                p = base
            elif changed:
                p = base + (frames[-1][i] == base)
            else:
                p = frames[-1][i]
                need(p is not None and len(str(p)) == width + 1)
                need(high == higher[-1][i])
            if t > 0:
                first = len(str(frames[0][i]))
                need((width + 1 >= first) if high else (width + 1 <= first))
            prices.append(p)
            above.append(high)
        frames.append(prices)
        higher.append(above)
    return frames, higher


def candidates(prices):
    """Independent reference on the original data, only the first observed return."""
    found = []
    for i, cap in enumerate(prices[0]):
        high = False
        for t, frame in enumerate(prices[1:], 1):
            if frame[i] is not None:
                if frame[i] > cap:
                    high = True
                elif high:
                    found.append([i, t])
                    break
    return found


def marks(frames, higher):
    first = {}
    waiting = set()
    for t, (frame, flags) in enumerate(zip(frames, higher, strict=True)):
        for i, p in enumerate(frame):
            if flags[i]:
                waiting.add(i)
            elif p is not None and i in waiting:
                first.setdefault(i, t)
    return sorted([k, v] for k, v in first.items())


def study_data():
    raw = a.load()
    result = {}
    for split, offset in (("early", 0), ("late", 11)):
        panels = raw[offset : offset + 11]
        days = [d for d, _ in panels]

        def rank(key, day=days[0]):
            return hashlib.sha256(a.encode(["roster-history-v1", day, *key])).digest()

        keys = sorted(panels[0][1], key=rank)
        need(len(keys) >= 8 * len(ALL))
        groups = []
        for g in range(8):
            selected = keys[g * 192 : (g + 1) * 192]
            groups.append(
                [
                    [data[k][0] if k in data else None for k in selected]
                    for _, data in panels
                ]
            )
        result[split] = days, groups
    return result


def date(d):
    return format_datetime(
        datetime.fromisoformat(d).replace(tzinfo=timezone.utc), usegmt=True
    )


def packet(data):
    return json.dumps(data, separators=(",", ":")).encode("ascii")


class Local:
    """One pair of anonymous local sockets reused to transfer complete transcripts."""

    def __enter__(self):
        import socket

        self.left, self.right = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
        for s in (self.left, self.right):
            s.settimeout(3)
        return self

    def __exit__(self, *_):
        self.left.close()
        self.right.close()

    def transfer(self, up, data):
        need(0 < len(data) < 32768)
        src, dst = (self.left, self.right) if up else (self.right, self.left)
        src.sendall(data)
        result = bytearray()
        while len(result) < len(data):
            block = dst.recv(len(data) - len(result))
            need(block)
            result.extend(block)
        need(result == data)
        return bytes(result)


def talk(path, headers, status, fields, payload, pipe):
    request = message(f"GET {path} HTTP/1.1", [("Host", HOST), *headers], b"")
    reply = message("HTTP/1.1 " + status, fields, b"")
    data = reply + payload
    if pipe:
        request = pipe.transfer(True, request)
        data = pipe.transfer(False, data)
    need(data.startswith(reply))
    return len(request) + len(reply), data[len(reply) :]


def events(arm, series):
    """Emit no event for an unchanged view. IDs are relative to the selected start."""
    for t, (old, new) in enumerate(pairwise(series), 1):
        changed = [[i, val] for i, val in enumerate(new) if old[i] != val]
        if not changed:
            continue
        if arm == "multi":
            for i, val in changed:
                yield f"{t}.{i}", [i, val]
        elif arm == "item":
            yield str(t), new[0]
        elif arm == "full":
            yield str(t), new
        else:
            need(arm in ("diff", "batch"))
            yield str(t), changed


def replay(arm, initial, stream):
    received = {}
    n = 0
    if stream:
        need(stream.endswith(b"\n\n"))
        for part in stream[:-2].split(b"\n\n"):
            a_id, data = part.split(b"\n")
            need(a_id.startswith(b"id: ") and data.startswith(b"data: "))
            ident = a_id[4:].decode("ascii")
            v = json.loads(data[6:])
            t = int(ident.split(".")[0])
            need(1 <= t <= 10)
            if arm == "multi":
                need(ident == f"{t}.{v[0]}")
                v = [v]
            else:
                need(ident == str(t))
                if arm == "item":
                    v = [[0, v]]
                elif arm == "full":
                    need(len(v) == len(initial))
                    v = list(enumerate(v))
            for index, price in v:
                need(0 <= index < len(initial) and (t, index) not in received)
                received[t, index] = price
            n += 1
    series = [initial]
    for t in range(1, 11):
        series.append([received.get((t, i), p) for i, p in enumerate(series[-1])])
    return series, n


def stream_cost(arm, path, days, series, pipe):
    raw = b"".join(
        b"id: " + ident.encode() + b"\ndata: " + packet(v) + b"\n\n"
        for ident, v in events(arm, series)
    )
    headers = [("Accept", "text/event-stream")]
    fields = [
        ("Date", date(days[0])),
        ("Cache-Control", "no-store"),
        ("Content-Type", "text/event-stream"),
        ("Connection", "close"),
    ]
    start, body = talk(path + "?from=0", headers, "200 OK", fields, raw, pipe)
    history, count = replay(arm, series[0], body)
    need(history == series)
    return Counter(header=start, payload=len(body), events=count, requests=1)


def poll_cost(path, days, series, pipe):
    result = Counter(header=0, payload=0, events=0, requests=0)
    tag = '"0"'
    prior = series[0]
    for t, d in enumerate(days[1:], 1):
        same = series[t] == prior
        headers = [("If-None-Match", tag)]
        if not same:
            tag = f'"{t}"'
        fields = [
            ("Date", date(d)),
            ("Cache-Control", "private, no-cache"),
            ("ETag", tag),
        ]
        data = b""
        if not same:
            data = packet(series[t])
            fields += [
                ("Content-Type", "application/json"),
                ("Content-Length", str(len(data))),
            ]
        code = "304 Not Modified" if same else "200 OK"
        n, body = talk(path, headers, code, fields, data, pipe)
        current = json.loads(body) if body else prior
        need(current == series[t])
        prior = current
        result.update(header=n, payload=len(body), events=int(bool(body)), requests=1)
    return result


def channels(arm, scope, targets, agent):
    base = scope + "/" + arm
    if arm == "item":
        return [(base + f"/{i:03}", (i,)) for i in targets]
    if arm in ("full", "diff"):
        return [(base, ALL)]
    if arm == "saved":
        return [(base + f"/{agent:02}", targets)]
    return [(base + "/" + ".".join(f"{i:03}" for i in targets), targets)]


def transfer(arm, scope, days, frames, watchers, pipe):
    device, origin, common = Counter(), Counter(), Counter()
    seen = set()
    for j, targets in enumerate(watchers):
        observed = []
        for path, subset in channels(arm, scope, targets, j):
            observed.extend(subset)
            series = [[frame[i] for i in subset] for frame in frames]
            if arm == "saved":
                meter = poll_cost(path, days, series, pipe)
            else:
                meter = stream_cost(arm, path, days, series, pipe)
            device.update(meter)
            if subset not in seen:
                common.update(meter)
            if arm not in SHARED:
                origin.update(meter)
            elif subset not in seen:
                copy = stream_cost(arm, path, days, series, pipe)
                need(copy == meter)
                origin.update(copy)
            seen.add(subset)
        need(set(targets) <= set(observed))
    return {
        **device,
        "device": device["header"] + device["payload"],
        "origin": origin["header"] + origin["payload"],
        "upstream": origin["requests"],
        "all_links": device["header"]
        + device["payload"]
        + (origin["header"] + origin["payload"] if arm in SHARED else 0),
        "merge_floor": common["header"] + common["payload"],
    }


def unit(days, g, symbols, raw=None, pipe=None):
    frames, higher = substitute(symbols)
    returns = marks(frames, higher)
    if raw is not None:
        need(returns == candidates(raw) and symbols == evidence(raw))
        frames = raw
    diff = [[v != prev[i] for i, v in enumerate(cur)] for prev, cur in pairwise(frames)]
    observations = {
        "public_changes": [sum(flags) for flags in diff],
        "public_missing": [p.count(None) for p in frames],
        "public_returns": len(returns),
    }
    scope = "/" + days[0].replace("-", "") + f"/{g}"
    for k in (0, 6, 12):
        watchers = lists(k)
        targets = [i for ids in watchers for i in ids]
        changes = [sum(flags[i] for i in targets) for flags in diff]
        relevant = sum(any(flags[i] for i in ids) for flags in diff for ids in watchers)
        metrics = {
            arm: transfer(arm, scope, days, frames, watchers, pipe) for arm in ARMS
        }
        need(metrics["item"]["events"] == metrics["multi"]["events"] == sum(changes))
        need(metrics["batch"]["events"] == metrics["saved"]["events"] == relevant)
        need(
            metrics["full"]["events"]
            == metrics["diff"]["events"]
            == 16 * sum(map(any, diff))
        )
        observations[str(k)] = {
            "unique": len(set(targets)),
            "matched": sum(targets.count(i) for i, _ in returns),
            "distinct": sum(i in targets for i, _ in returns),
            "changes": changes,
            "relevant": relevant,
            "metrics": metrics,
        }
    return observations


def compute(days, codes, groups=None, pipe=None):
    need(len(days) == 11 and days == sorted(set(days)) and len(codes) == 8)
    return [
        unit(days, g, symbols, groups[g] if groups else None, pipe)
        for g, symbols in enumerate(codes)
    ]


def capture(live=True):
    need(a.sha(PLAN.read_bytes()) == PLAN_HASH)
    doc = {"plan": PLAN_HASH, "source": a.RAW}
    with Local() if live else nullcontext() as pipe:
        for split, (days, groups) in study_data().items():
            symbols = [evidence(g) for g in groups]
            doc[split] = {
                "days": days,
                "symbols": symbols,
                "rows": compute(days, symbols, groups, pipe),
            }
    return doc


def audit(doc):
    need(a.sha(PLAN.read_bytes()) == doc["plan"] == PLAN_HASH)
    need(doc["source"] == a.RAW)
    for split in ("early", "late"):
        part = doc[split]
        need(a.encode(part["rows"]) == a.encode(compute(part["days"], part["symbols"])))
    return doc


def verified():
    raw = OUT.read_bytes()
    need(a.sha(raw) == PIN)
    return audit(json.loads(raw))


def totals(rows, k, arm):
    bill = Counter()
    for row in rows:
        bill.update(row[str(k)]["metrics"][arm])
    return dict(bill)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--replay",
        action="store_true",
        help="Rebuild from local CC0 data and transfer over local sockets with Python 3.14",
    )
    args = parser.parse_args()
    doc = verified()
    if args.replay:
        need(a.encode(doc) == a.encode(capture()))
    for split in ("early", "late"):
        rows = doc[split]["rows"]
        print(
            split,
            "daily changes",
            [sum(x) for x in zip(*(r["public_changes"] for r in rows))],
        )
        for k in (0, 6, 12):
            print(
                "shared",
                k,
                "interest matches",
                sum(row[str(k)]["matched"] for row in rows),
            )
            for arm in ARMS:
                print(arm, totals(rows, k, arm))


if __name__ == "__main__":
    main()
