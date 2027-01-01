"""Exercise the private device at CLI, SQLite commit and delivery boundaries."""

import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import lantern_flash as device

CLI = Path(device.__file__).resolve()
HEAD = {"series": "ShopTrial", "item": 10, "sku": "LOC01"}
WATCHES = [
    {"slot": "inside", "code": "04524", "cap": 100000},
    {"slot": "outside", "code": "04525", "cap": 100000},
    {"slot": "start", "code": "04520", "cap": 100001},
    {"slot": "too-low", "code": "04523", "cap": 99999},
    {"slot": "prior-limit", "code": "04522", "cap": 103000},
]
INIT = dict(HEAD, seq=1, watches=WATCHES)


def notice(seq, **changes):
    return (
        dict(
            HEAD,
            seq=seq,
            profile="kr-guest-drop-1",
            at=300,
            checked=310,
            expires=2310,
            unit=95000,
            drops=[["04520", "04524", 103000, 100000]],
        )
        | changes
    )


def ready(*slots):
    return [
        {"slot": slot, "sku": "LOC01", "sample_krw": 100000, "use_before_ms": 2310}
        for slot in slots
    ]


# Each child executes the real CLI with a fixed clock. Terminate the child
# without unwinding Python either in the transaction or just after commit.
CHILD = """
import os, sys
from pathlib import Path
sys.path.insert(0, str(Path(sys.argv[1]).parent))
import lantern_flash as device
_, file, clock, cut, *args = sys.argv
sys.argv = [file, *args]
device.now = lambda: int(clock)
if cut:
    key = {'before':'update', 'after':'handle'}[cut]
    operation = getattr(device, key)
    def die(*args):
        operation(*args)
        os._exit(73)
    setattr(device, key, die)
device.main()
"""


class FlashDevice(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name).resolve() / "device.db"

    def go(self, op, data, stamp=500, *, shop="demo", path=None):
        with patch.object(device, "now", return_value=stamp):
            return device.handle(path or self.path, shop, op, data)

    def cli(self, op, body, stamp=500, *, cut="", fail=False):
        raw = body if type(body) is bytes else device.encode(body)
        proc = subprocess.run(
            [
                sys.executable,
                "-I",
                "-B",
                "-c",
                CHILD,
                CLI,
                str(stamp),
                cut,
                op,
                self.path,
                "demo",
            ],
            input=raw,
            env={},
            capture_output=True,
            check=False,
            timeout=10,
        )
        if cut or fail:
            self.assertEqual(proc.returncode, 73 if cut else 2, proc.stderr)
            self.assertFalse(proc.stdout)
            self.assertNotIn(b"Traceback", proc.stderr)
            self.assertNotIn(b"04524", proc.stderr)
            return None
        self.assertEqual((proc.returncode, proc.stderr), (0, b""))
        result = json.loads(proc.stdout)
        self.assertEqual(proc.stdout, device.encode(result) + b"\n")
        return result

    def register(self):
        self.assertEqual(self.go("init", INIT, 100), {"active": 5, "seq": 1})

    def store(self, seq=2):
        self.register()
        self.assertEqual(
            self.go("accept", notice(seq), 320), {"seq": seq, "status": "stored"}
        )

    def check_pending(self, seq, *slots, stamp=500):
        self.assertEqual(
            self.go("pending", dict(HEAD, seq=seq), stamp),
            {"seq": seq, "ready": ready(*slots)},
        )

    def test_cli_crash_before_commit_retry_after_commit_reopen(self):
        self.assertEqual(self.cli("init", INIT, 100), {"active": 5, "seq": 1})
        self.cli("accept", notice(2), 320, cut="before")
        self.assertEqual(
            self.cli("pending", dict(HEAD, seq=1), 321), {"seq": 1, "ready": []}
        )
        self.cli("accept", notice(2), 330, cut="after")
        self.assertEqual(
            self.cli("accept", notice(2), 331), {"seq": 2, "status": "duplicate"}
        )
        approval = dict(HEAD, seq=2)
        repeated = {"seq": 2, "ready": ready("inside", "start")}
        self.assertEqual(self.cli("pending", approval, 350), repeated)
        # Delivering without a durable acknowledgement can display twice.
        self.assertEqual(self.cli("pending", approval, 351), repeated)
        ack = {"seq": 2, "slots": ["inside", "start"]}
        self.cli("ack", ack, 355, cut="after")
        self.assertEqual(self.cli("ack", ack, 356), {"seq": 2, "removed": 0})
        self.assertEqual(self.cli("accept", notice(2), 370)["status"], "duplicate")
        self.assertEqual(self.cli("pending", approval, 380), {"seq": 2, "ready": []})

    def test_malformed_stdin_never_creates_a_partial_registration(self):
        valid = device.encode(INIT)
        for raw in (
            b"",
            b"\xff",
            b"\x00",
            b"null",
            b"{" * 1400,
            valid + b" {}",
            valid + b" " * device.MAX,
            valid.replace(b'"code":"04524"', b'"code":"04524","code":"04524"'),
            valid.replace(b'"seq":1', b'"seq":1,"seq":1'),
            valid.replace(b'"seq":1', b'"seq":NaN'),
        ):
            with self.subTest(size=len(raw)):
                self.cli("init", raw, 100, fail=True)
                self.assertFalse(self.path.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [])
        self.register()

    def test_registration_boundaries_no_replacement(self):
        first = WATCHES[0]
        for members in (
            [],
            [first, first],
            [first] * 1001,
            [first | {"extra": 1}],
            [first | {"slot": "x\n"}],
            [first | {"code": "4524"}],
            [first | {"code": "０４５２４"}],
            [first | {"code": 4524}],
            [first | {"cap": True}],
            [first | {"cap": 0}],
            [first | {"cap": 10**12}],
        ):
            with self.assertRaises(ValueError):
                self.go("init", INIT | {"watches": members})
            self.assertFalse(self.path.exists())
        self.store()
        with self.assertRaises((OSError, ValueError)):
            self.go("init", INIT | {"watches": [first]})
        self.check_pending(2, "inside", "start")

    def test_device_permissions_and_aliases(self):
        self.store()
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.path.chmod(0o640)
        with self.assertRaises(ValueError):
            self.go("pending", dict(HEAD, seq=2))
        self.path.chmod(0o600)
        link = self.path.with_name("other.db")
        link.symlink_to(self.path)
        with self.assertRaises(ValueError):
            self.go("withdraw", {"slot": "inside"}, path=link)
        link.unlink()
        os.link(self.path, link)
        with self.assertRaises(ValueError):
            self.go("withdraw", {"slot": "inside"})
        link.unlink()
        with (
            patch.object(device.os, "getuid", return_value=self.path.stat().st_uid + 1),
            self.assertRaises(ValueError),
        ):
            self.go("pending", dict(HEAD, seq=2))
        self.check_pending(2, "inside", "start")

    def test_bad_notices_rollback_expiry_and_clock(self):
        self.store()
        for bad in (
            {"profile": "other"},
            {"seq": True},
            {"seq": 2.0},
            {"item": True},
            {"unit": True},
            {"unit": 0},
            {"unit": 100001},
            {"extra": False},
            {"at": 100},
            {"at": 311},
            {"at": False},
            {"checked": 310.0},
            {"checked": 3001, "expires": 3300},
            {"expires": 310},
            {"expires": 2311},
            {"at": 200, "checked": 5000, "expires": 6000},
            {"drops": []},
            {"drops": [["04520", "04524", 100000, 100000]]},
            {"drops": [["04520", "04524", 99999, 100000]]},
            {"drops": [["04520", "04524", True, 100000]]},
            {"drops": [["04520", "04524", 103000, 100000, "bad"]]},
            {"drops": [["04524", "04520", 103000, 100000]]},
            {
                "drops": [
                    ["04520", "04524", 103000, 100000],
                    ["04524", "04525", 105000, 99000],
                ]
            },
            {
                "drops": [
                    ["04525", "04525", 103000, 100000],
                    ["04520", "04524", 105000, 99000],
                ]
            },
            {"drops": [["4524", "04524", 103000, 100000]]},
        ):
            with self.subTest(change=bad), self.assertRaises(ValueError):
                self.go("accept", notice(3) | bad, 3000)
        # Each failed transaction had tentatively expired the prior candidate.
        self.check_pending(2, "inside", "start")

    def test_wrong_bindings_never_advance_the_head(self):
        self.store()
        for wrong in ({"series": "NewShop"}, {"item": 11}, {"sku": "LOC02"}):
            for op, body in [("pending", dict(HEAD, seq=40)), ("accept", notice(40))]:
                with self.subTest(op=op, wrong=wrong), self.assertRaises(ValueError):
                    self.go(op, body | wrong)
        for op, body in [
            ("withdraw", {"slot": "inside"}),
            ("pending", dict(HEAD, seq=60)),
            ("ack", {"seq": 2, "slots": ["start"]}),
            ("accept", notice(60)),
        ]:
            with self.assertRaises(ValueError):
                self.go(op, body, shop="other")
        self.check_pending(2, "inside", "start")

    def test_gap_replacement_and_late_older_packet(self):
        self.store()
        next_price = notice(
            8, at=321, checked=330, drops=[["04525", "04525", 102000, 100000]]
        )
        self.assertEqual(self.go("accept", next_price), {"seq": 8, "status": "stored"})
        self.assertEqual(self.go("accept", notice(7)), {"seq": 8, "status": "older"})
        self.assertEqual(
            self.go("accept", dict(reversed(list(next_price.items())))),
            {"seq": 8, "status": "duplicate"},
        )
        with self.assertRaises(ValueError):
            self.go("accept", notice(8))
        with self.assertRaises(ValueError):
            self.go("ack", {"seq": 2, "slots": ["outside"]})
        self.check_pending(8, "outside")

    def test_newer_head_cancels_then_allows_its_own_notice(self):
        self.store()
        self.check_pending(11)
        for seq in (2, 3, 10):
            with self.assertRaises(ValueError):
                self.go("pending", dict(HEAD, seq=seq))
            self.assertEqual(
                self.go("accept", notice(seq)), {"seq": 11, "status": "older"}
            )
        self.check_pending(11)
        self.assertEqual(
            self.go("accept", notice(11, at=340, checked=344))["status"], "stored"
        )
        self.check_pending(11, "inside", "start")

    def test_seller_time_must_not_rewind_on_higher_sequence(self):
        self.store()
        self.go("ack", {"seq": 2, "slots": ["inside", "start"]})
        for start, check in ((299, 311), (301, 309), (120, 130)):
            with self.subTest(start=start, check=check), self.assertRaises(ValueError):
                self.go("accept", notice(3, at=start, checked=check, expires=2070))
        self.check_pending(2)

    def test_withdraw_even_if_device_clock_rewinds(self):
        self.store()
        with self.assertRaises(ValueError):
            self.go("pending", dict(HEAD, seq=2), 319)
        for expected in (1, 0):
            self.assertEqual(
                self.go("withdraw", {"slot": "inside"}, 310), {"withdrawn": expected}
            )
        self.check_pending(2, "start")
        self.go("accept", notice(3, at=510, checked=511), 520)
        self.check_pending(3, "start", stamp=530)

    def test_partial_ack_and_duplicate_slot_rollback(self):
        self.store()
        for slots in ([], ["inside", "inside"], ["inside", "bad/slot"]):
            with self.assertRaises(ValueError):
                self.go("ack", {"seq": 2, "slots": slots})
        self.check_pending(2, "inside", "start")
        for n in (1, 0):
            self.assertEqual(
                self.go("ack", {"seq": 2, "slots": ["inside"]}),
                {"seq": 2, "removed": n},
            )
        self.go("accept", notice(2))
        self.check_pending(2, "start")

    def test_expiry_is_exclusive_even_between_read_and_return(self):
        self.store()
        self.check_pending(2, "inside", "start", stamp=2309)
        with patch.object(device, "now", side_effect=[2309, 2310]):
            result = device.handle(self.path, "demo", "pending", dict(HEAD, seq=2))
        self.assertEqual(result, {"seq": 2, "ready": []})
        self.check_pending(2, stamp=2310)
        with self.assertRaises(ValueError):
            self.go("pending", dict(HEAD, seq=2), 2309)

    def test_rollback_after_last_expiry_check(self):
        self.store()
        with patch.object(device, "now", side_effect=[1800, 2310]):
            result = device.handle(self.path, "demo", "pending", dict(HEAD, seq=2))
        self.assertEqual(result["ready"], [])
        with self.assertRaises(ValueError):
            self.go("pending", dict(HEAD, seq=2), 2000)
        self.check_pending(2, stamp=2311)

    def test_expired_later_message_still_cancels_previous(self):
        self.store()
        self.assertEqual(
            self.go("accept", notice(5, at=330, checked=340, expires=500)),
            {"seq": 5, "status": "expired"},
        )
        self.assertEqual(self.go("accept", notice(2))["status"], "older")
        self.check_pending(5)
        with patch.object(device, "now", side_effect=[510, 520]):
            result = device.handle(
                self.path, "demo", "accept", notice(7, at=505, checked=508, expires=520)
            )
        self.assertEqual(result, {"seq": 7, "status": "expired"})
        self.check_pending(7, stamp=520)
