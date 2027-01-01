"""Local MQTT 5 queue overflow and retained snapshot recovery. Replay needs only Python."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

REPORT = (
    Path(__file__).resolve().parents[1] / "results/measured/lantern-persist-broker.json"
)
CAPTURE_SHA256 = "155dbdcc2b8a65ad1dc87ccf5a78c5f67a32426bd39c3620a56f15c15dca5ba2"
PREFIX = "offerwatch/demo/"
ALL = PREFIX + "+/+"
COMMON = PREFIX + "x/ALL"
TARGET = 13
COUNT = 64
ROUNDS = 8
CEILING = 100000
CASES = (("split", False), ("common", False), ("common", True))
QUIET = 0.20


def require(ok):
    if not ok:
        raise ValueError("Invalid local MQTT queue observation")


def sku(i):
    return f"A{i:02}"


def topic(i):
    return f"{PREFIX}{i // 8}/{sku(i)}"


def events(last):
    ids = list(range(COUNT))
    for turn in range(1, ROUNDS + 1):
        if last and turn == ROUNDS:
            ids.remove(TARGET)
            ids.append(TARGET)
        for i in ids:
            amount = 99000 if turn == 1 and i < 4 else 110000
            if turn == ROUNDS:
                amount = 0 if i < 4 else 99000
            yield i, turn, amount


def strategies(layout, extra=False):
    # First filter is saved before the burst. Other filters are requested on return.
    arms = {
        "resume": (ALL, []),
        "snapshot": (None, [ALL]),
    }
    if layout == "split":
        focus = topic(TARGET)
        arms.update(
            {
                "paged": (None, [f"{PREFIX}{group}/+" for group in range(COUNT // 8)]),
                "focus": (None, [focus]),
                "resume_focus": (focus, []),
                "refresh_focus": (focus, [focus]),
                "resume_then_focus": (ALL, [focus]),
            }
        )
        if extra:
            arms["bundled"] = arms["paged"]
            arms["paced"] = arms["paged"]
    return arms


def drain(reader, quiet):
    deadline = time.monotonic() + 6
    while True:
        reader.signal.clear()
        if not reader.signal.wait(quiet):
            return
        require(time.monotonic() < deadline)


def subscribe(link, filters, name, quiet):
    if name == "bundled":

        def grants(client, userdata, mid, reasons, props):
            link.reason = 0 if [r.value for r in reasons] == [1] * len(filters) else -1
            link.ready.set()

        link.client.on_subscribe = grants
        requests = [[(sub, 1) for sub in filters]]
    else:
        requests = filters
    for group, sub in enumerate(requests):
        link.ready.clear()
        require(link.client.subscribe(sub, 1)[0] == 0)
        require(link.ready.wait(4) and not link.reason)
        if name == "paced":
            start = 8 * group
            wanted = {topic(i) for i in range(start, start + 8)}
            deadline = time.monotonic() + 4
            while True:
                link.signal.clear()
                if wanted.issubset(t for _, t, _, _, _ in link.messages):
                    break
                if not link.signal.wait(max(0, deadline - time.monotonic())):
                    return
        else:
            drain(link, quiet)
    if name == "paced":
        drain(link, quiet)


def observe(layout, last, cap, extra=False):
    # mqtt_lab is mounted only in the isolated network namespace.
    import mqtt_lab as lab

    from tools.mqtt_watch import encode, notice

    class BrokerPath(type(Path())):
        def write_text(self, data, **kwargs):
            if self.name == "local.conf" and cap:
                data += f"max_queued_messages {cap}\n"
            return super().write_text(data, **kwargs)

    packets = {}
    for n, (i, rev, amount) in enumerate(events(last), 1):
        name = topic(i) if layout == "split" else COMMON
        body = encode(notice(rev, amount, 1800000000000, sku(i)))
        packets[name, body] = n
    require(len(packets) == COUNT * ROUNDS)
    arms = strategies(layout, extra)
    quiet = 0.6 if extra else QUIET
    readers = {k: {"connections": [], "queued": [], "retained": []} for k in arms}
    with (
        patch.object(lab, "Path", BrokerPath),
        lab.broker() as site,
        lab.Link(site, "provider", seller=True) as seller,
    ):
        for j, (name, (saved, _)) in enumerate(arms.items()):
            if saved:
                with lab.Link(site, f"agent{j:02}", saved, session="save") as link:
                    require(not link.messages)
                readers[name]["connections"].append(link.stats()[3:])

        acks = [seller.send(t, body, True) for t, body in packets]

        for j, (name, (saved, filters)) in enumerate(arms.items()):
            trial = readers[name]
            with lab.Link(
                site, f"agent{j:02}", session="return" if saved else "clean"
            ) as link:
                if saved:
                    drain(link, quiet)
                subscribe(link, filters, name, quiet)
            trial["connections"].append(link.stats()[3:])
            for _, t, body, retain, qos in link.messages:
                require(qos == 1)
                trial["retained" if retain else "queued"].append(packets[t, body])
    print(
        layout,
        last,
        cap,
        set(acks),
        {k: [len(x["queued"]), len(x["retained"])] for k, x in readers.items()},
        file=sys.stderr,
        flush=True,
    )
    return {
        "layout": layout,
        "last": last,
        "cap": cap,
        "acks": acks,
        "seller": seller.stats()[3:5],
        "readers": readers,
    }


def local():
    require(
        __file__ == "/lab/stream.py"
        and os.getcwd() == "/tmp/lab"
        and os.environ["HOME"] == "/tmp/home"
    )
    sys.path[:0] = ["/lab", "/lab/usr/lib/python3/dist-packages"]
    import paho.mqtt

    mos = subprocess.check_output(["mosquitto", "-h"]).decode().splitlines()[0]
    return {
        "broker": mos,
        "paho": paho.mqtt.__version__,
        "trials": [
            observe(layout, last, cap)
            for _ in range(2)
            for layout, last in CASES
            for cap in (0, 4)
        ],
        "extra": [
            observe("split", False, cap, extra=True)
            for _ in range(2)
            for cap in (4, 8, 24)
        ],
    }


def measure(usr):
    from optional import stream_bridge

    # Reuse the lab's existing read-only bindings and bwrap --unshare-net launcher.
    with patch.object(stream_bridge, "__file__", __file__):
        return stream_bridge.measure(usr)


def packet_sizes(rows):
    from tools.mqtt_watch import encode, notice

    # Fixed header 2, topic length 2, packet ID 2, property length 1.
    return {
        n: 7 + len(topic(i)) + len(encode(notice(rev, amount, 1800000000000, sku(i))))
        for n, (i, rev, amount) in enumerate(rows, 1)
    }


def expected_wire(filters, received, sizes, resumed, bundled=False):
    # Counted CONNECT + DISCONNECT, CONNACK, SUBSCRIBE/SUBACK and 4 B PUBACK.
    requests = int(bool(filters)) if bundled else len(filters)
    overhead = 5 * requests + sum(3 + len(f) for f in filters)
    if bundled:
        overhead += 1  # two-byte remaining length for eight filters
    sent = 71 + overhead + 4 * len(received)
    replies = 11 + 5 * requests + len(filters) + sum(sizes[n] for n in received)
    return [sent, replies, int(resumed)]


def score(rows, packets):
    final = {i: rev for i, rev, _ in rows}
    wanted = {i for i, rev, amount in rows if rev == final[i] and 0 < amount <= CEILING}
    observed = {}
    for n in packets:
        i, rev, amount = rows[n - 1]
        if i not in observed or observed[i][0] < rev:
            observed[i] = (rev, amount)
    latest = {i for i, (rev, _) in observed.items() if rev == final[i]}
    candidates = {i for i, (_, amount) in observed.items() if 0 < amount <= CEILING}
    return {
        "current": len(latest),
        "eligible": len(latest & candidates & wanted),
        "stale": len(candidates - wanted),
        "target": TARGET in latest & candidates,
    }


def summarize(trial, layout, last, cap, extra):
    require((trial["layout"], trial["last"], trial["cap"]) == (layout, last, cap))
    rows = list(events(last))
    sizes = packet_sizes(rows)
    require(trial["acks"] == [0] * len(rows))
    require(trial["seller"] == [72 + sum(sizes.values()), 11 + 4 * len(rows)])
    require(len(COMMON) == len(topic(TARGET)))
    arms = strategies(layout, extra)
    require(set(trial["readers"]) == set(arms))
    summary = {}
    for name, (saved, filters) in arms.items():
        reader = trial["readers"][name]
        q, r = reader["queued"], reader["retained"]
        matching = [
            n for n, (i, _, _) in enumerate(rows, 1) if saved in (ALL, topic(i))
        ]
        require(q == (matching[:cap] if cap else matching))
        latest = {
            topic(i) if layout == "split" else COMMON: n
            for n, (i, _, _) in enumerate(rows, 1)
        }
        available = {
            n
            for k, n in latest.items()
            if any(
                f == ALL or f == k or f.endswith("/+") and k.startswith(f[:-1])
                for f in filters
            )
        }
        require(len(set(r)) == len(r) and set(r) <= available)
        if name not in ("snapshot", "bundled") or not cap:
            require(set(r) == available)
        connections = []
        if saved:
            connections.append(expected_wire([saved], [], sizes, False))
        packets = q + r
        connections.append(
            expected_wire(filters, packets, sizes, bool(saved), name == "bundled")
        )
        require(reader["connections"] == connections)
        summary[name] = {
            "bytes": sum(a + b for a, b, _ in reader["connections"]),
            "queued": len(q),
            "retained": len(r),
            **score(rows, packets),
        }
    return {
        "acks": len(trial["acks"]),
        "seller_bytes": sum(trial["seller"]),
        "readers": summary,
    }


def digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def report(capture):
    require(
        capture["broker"] == "mosquitto version 2.0.22" and capture["paho"] == "2.1.0"
    )
    summary = {}
    for key, cases in (
        ("trials", [(layout, last, cap) for layout, last in CASES for cap in (0, 4)]),
        ("extra", [("split", False, cap) for cap in (4, 8, 24)]),
    ):
        trials = capture[key]
        n = len(cases)
        require(len(trials) == 2 * n and trials[:n] == trials[n:])
        for (layout, last, cap), trial in zip(cases, trials[:n], strict=True):
            label = f"{key}_{layout}{'_last' if last else ''}_{cap or 'default'}"
            summary[label] = summarize(trial, layout, last, cap, key == "extra")
    return {"capture": capture, "summary": summary}


def verify(data):
    require(digest(data["capture"]) == CAPTURE_SHA256)
    require(digest(data) == digest(report(data["capture"])))


def render(data):
    capture = data["capture"]
    head = {"broker": capture["broker"], "paho": capture["paho"]}
    groups = [json.dumps(head)[:-1]]
    for key in ("trials", "extra"):
        trials = ",\n".join(json.dumps(t, separators=(",", ":")) for t in capture[key])
        groups.append(f'"{key}":[\n{trials}\n]')
    return (
        '{"capture":'
        + ",\n".join(groups)
        + '},\n"summary":'
        + json.dumps(data["summary"], indent=2)
        + "}"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--measure", type=Path, metavar="USR")
    args = parser.parse_args()
    if args.local:
        print(json.dumps(local()))
    elif args.measure:
        print(render(report(measure(args.measure))))
    else:
        data = json.loads(REPORT.read_bytes())
        verify(data)
        print(f"Verified {len(data['summary']) * 2} local MQTT broker trials")
