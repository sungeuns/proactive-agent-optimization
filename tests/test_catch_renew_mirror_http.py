"""In-memory checks for both formats, every route, and the HTTP receipt audit."""

import io
import json
import unittest
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import patch

from optional import catch_renew_mirror_http as net

MS = net.MS
FIRST = 10_000 * MS
RISE = [FIRST + 10 * MS, FIRST + 11 * MS]
SALE = [FIRST + 619 * MS, FIRST + 620 * MS]
UNTIL = 15000
TARGET = "RP-02"


def history():
    baseline = net.initial()
    high = net.advance(baseline, TARGET, 105000, 0, RISE[1])
    return net.advance(high, TARGET, 100000, UNTIL, SALE[1])


def fixture(blackout=0, reverse=False, offset=0):
    """Inject a deterministic wall clock and HTTP response pipe into live poll()."""
    prices = history()
    output = []
    lanes = {k: net.Reader(*k) for k in net.LANES}
    state = SimpleNamespace(
        readers=lanes, reverse=reverse, offset=offset, reads=[], client=sha256()
    )
    state.emit = lambda *args: output.append(args)

    def send(packet):
        state.loaded = state.clock + 1
        active = [r for r in prices if r[0] <= state.loaded]
        state.reader = io.BytesIO(net.response(active, blackout, state.loaded, packet))

    def clock():
        state.clock += 100
        return state.clock

    state.sock = SimpleNamespace(sendall=send)
    with patch.object(net, "NS", clock):
        for tick in range(-1, 16):
            state.clock = FIRST + (tick * net.STEP if tick >= 0 else -50 * MS)
            net.Host.poll(state, tick)
    receipt = {
        "reads": state.reads,
        "stopped": FIRST + 16 * net.STEP,
        "sha256": state.client.hexdigest(),
    }
    args = (TARGET, 105000, UNTIL, RISE, SALE, FIRST, offset, reverse, blackout)
    return json.loads(json.dumps(receipt)), args, output


class MirrorHTTP(unittest.TestCase):
    def test_cursor_only_paths_and_batch_disclosure(self):
        for fmt in net.FORMATS:
            for method in net.METHODS:
                reader = net.Reader(method, fmt)
                request = reader.packet(None)
                path = request.split(b" ")[1].decode()
                self.assertEqual(
                    [k for k in net.SKU if k in path],
                    list(net.SKU) if method == "batch" else [],
                )
                code, _, boot = reader.decode(
                    None, net.response(net.initial(), 0, FIRST, request)
                )
                self.assertEqual(code, 200)
                self.assertEqual(len(boot), 1)
                self.assertEqual(
                    [p["price"] for p in boot[0]["products"]], [100000] * 12
                )
                follow = reader.packet(TARGET)
                if method in ("batch", "full"):
                    self.assertIn(b"If-None-Match:", follow)
                else:
                    self.assertIn(b"?since=1", follow)
                status, body, items = reader.decode(
                    TARGET, net.response(net.initial(), 0, FIRST, follow)
                )
                self.assertEqual(
                    (status, body, items),
                    (304 if method in ("batch", "full") else 204, 0, []),
                )
                self.assertEqual(reader.packet(TARGET), follow)

    def test_every_lane_byte_counts_and_replay(self):
        for reverse in (True, False):
            for blackout in (0, 110, 131):
                receipt, args, expected = fixture(blackout, reverse)
                actual = []
                totals = net.audit(
                    receipt, *args, lambda *p, actual=actual: actual.append(p)
                )
                self.assertEqual(expected, actual)
                self.assertEqual(
                    sum(r["wire"] for r in totals.values()),
                    sum(x[5] + x[6] for x in receipt["reads"]),
                )
                self.assertEqual(
                    sum(r["body"] for r in totals.values()),
                    sum(x[7] for x in receipt["reads"]),
                )
                for fmt in net.FORMATS:
                    batch, full = (totals[k, fmt] for k in ("batch", "full"))
                    self.assertGreater(batch["wire"], full["wire"])
                    self.assertEqual(batch["body"], full["body"])
                    for method in net.METHODS:
                        lane = totals[method, fmt]
                        self.assertEqual(lane["gets"], 17)
                        self.assertEqual(
                            lane["errors"], {0: 0, 110: 2, 131: 3}[blackout]
                        )
                        rows = [
                            p
                            for m, f, _, snapshots in actual
                            if (m, f) == (method, fmt)
                            for p in snapshots
                        ]
                        revisions = [p["revision"] for p in rows]
                        both = not blackout or method == "journal"
                        self.assertEqual(revisions, [1, 2, 3] if both else [1, 3])
                        for p in rows:
                            self.assertEqual(len(p["products"]), 12)
                            for product in p["products"]:
                                sku = product["sku"]
                                rev = p["revision"]
                                self.assertEqual(
                                    product["price"],
                                    105000 if sku == TARGET and rev == 2 else 100000,
                                )
                                self.assertEqual(
                                    product["until"],
                                    UNTIL if sku == TARGET and rev == 3 else 0,
                                )

    def test_rotate_consults_the_selected_sku_only(self):
        for offset in range(12):
            _, _, events = fixture(offset=offset)
            for fmt in net.FORMATS:
                revisions = [
                    snap["revision"]
                    for m, f, _, pages in events
                    if m == "rotate" and f == fmt
                    for snap in pages
                ]
                selected = (1 - offset) % 12
                self.assertEqual(revisions, [1, 2, 3] if selected in (1, 2) else [1, 3])

    def test_blackout_right_edge_and_two_updates_in_one_message(self):
        for fmt in net.FORMATS:
            stream = net.Reader("journal", fmt)
            stream.decode(
                None, net.response(net.initial(), 0, FIRST, stream.packet(None))
            )
            packet = stream.packet(None)
            t = SALE[1] + 130 * MS
            blocked = net.response(history(), 130, t - 1, packet)
            self.assertEqual(stream.decode(None, blocked), (503, 0, []))
            message = net.response(history(), 130, t, packet)
            pages = net.split(message.split(b"\r\n\r\n")[1], fmt)
            self.assertEqual(
                [net.wire.parse(p, fmt)[:2] for p in pages], [(1, 2), (2, 3)]
            )
            corrupt = net.wire.reply(200, fmt, net.journal(pages[::-1], fmt))
            with self.assertRaises(ValueError):
                stream.decode(None, corrupt)
            self.assertEqual(
                [s["revision"] for s in stream.decode(None, message)[2]], [2, 3]
            )
            with self.assertRaises(ValueError):
                stream.decode(None, message)

    def test_audit_rejects_edited_bytes_schedule_and_ledger(self):
        receipt, args, _ = fixture(110)
        mutations = [
            receipt | {"reads": receipt["reads"][:-1]},
            receipt | {"sha256": "00" * 32},
            receipt | {"stopped": receipt["stopped"] + 1},
        ]
        for index in range(8):
            changed = deepcopy(receipt)
            changed["reads"][10][index] = 0 if index < 4 else 12345
            mutations.append(changed)
        for item in mutations:
            with self.assertRaises(ValueError):
                net.audit(item, *args, lambda *_: None)
        for index, replacement in (
            (0, "RP-03"),
            (1, 105001),
            (2, 15001),
            (6, 2),
            (7, True),
            (8, 0),
        ):
            changed = list(args)
            changed[index] = replacement
            with self.assertRaises(ValueError):
                net.audit(receipt, *changed, lambda *_: None)
