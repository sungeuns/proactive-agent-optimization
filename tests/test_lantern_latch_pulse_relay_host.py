"""Verify aggregate receipts, isolation wiring and active runtime without launching a host."""

import io
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from optional import lantern_latch_pulse_relay_host as lab


def modify(name):
    buf = io.BytesIO()
    with ZipFile(io.BytesIO(lab.kit.build())) as source, ZipFile(buf, "w") as target:
        for path in source.namelist():
            target.writestr(path, source.read(path) + (b"\n" if path == name else b""))
    return buf.getvalue()


class RelayHost(unittest.TestCase):
    def test_quiet_and_targeted_without_retaining_private_fields(self):
        doc = lab.read()
        self.assertEqual(doc["command_count"], 6)
        self.assertEqual(doc["output_bytes"], 0)
        self.assertEqual(
            [row["stage"] for row in doc["rows"] if any(row["changed"])],
            ["exact", "withdraw_first"],
        )
        self.assertEqual(doc["rows"][-1]["closed"], 2)
        for marker in (b"ORCHID", b"CEDAR", b"97321", b"95432", b"first.db"):
            self.assertNotIn(marker, lab.OUT.read_bytes())

    def test_docs_can_change_without_masking_execution_changes(self):
        self.assertEqual(lab.runtime(modify("START.ko.md")), lab.RUNTIME)
        self.assertNotEqual(
            lab.runtime(modify("tools/lantern_latch_pulse_relay.py")), lab.RUNTIME
        )
        with self.assertRaises(ValueError):
            lab.runtime(modify("tools/lantern_latch_pulse_fresh.py"))

    def test_mounts_are_readonly_without_a_gateway_or_real_config(self):
        args = [
            "bwrap",
            "--unshare-net",
            "--unshare-pid",
            "--unshare-ipc",
            "--ro-bind",
            lab.host.WORKER,
            "/lab/worker.cjs",
            "--ro-bind",
            lab.host.CLI,
            "/tmp/workspace/tools/lantern_flash.py",
            "--remount-ro",
            "/tmp/workspace",
            "--clearenv",
            "--",
            "/lab/node",
            "/lab/worker.cjs",
        ]
        with tempfile.TemporaryDirectory() as folder:
            bundle = Path(folder).resolve() / "sample.zip"
            bundle.write_bytes(lab.kit.build())
            with patch.object(lab.host, "_sandbox", return_value=args.copy()):
                cmd = lab.sandbox(bundle)
        for path in (bundle, lab.WORKER, lab.FIXTURE):
            self.assertEqual(cmd[cmd.index(path) - 1], "--ro-bind")
        self.assertNotIn(lab.host.CLI, cmd)
        self.assertNotIn(lab.host.WORKER, cmd)
        self.assertEqual(cmd[:4], args[:4])
        self.assertEqual(cmd[-6:], args[-6:])

    def test_no_execution_if_isolation_unavailable(self):
        with (
            patch.object(
                lab.host, "_sandbox", side_effect=RuntimeError("no namespace")
            ),
            patch.object(lab.subprocess, "run") as runner,
            self.assertRaises(RuntimeError),
        ):
            lab.measure()
        runner.assert_not_called()

    def test_changed_environment_output_routes_or_pins_are_rejected(self):
        saved = lab.read()
        for key, value in (
            ("output_bytes", 1),
            ("sent", True),
            ("may_display", 0),
            ("host", saved["host"] | {"model_calls": 1}),
            ("host", saved["host"] | {"interfaces": ["lo", "eth0"]}),
            ("host", saved["host"] | {"live_gateway": True}),
            ("stdout", "unexpected"),
        ):
            with self.subTest(key=key), self.assertRaises(ValueError):
                lab.validate(saved | {key: value})
        for i in range(6):
            changed = deepcopy(saved)
            changed["rows"][i]["changed"] = [True, True]
            with self.assertRaises(ValueError):
                lab.validate(changed)
        for pin in ("PIN", "PLAN_SHA", "FRESH", "RUNTIME"):
            with patch.object(lab, pin, "0" * 64), self.assertRaises(ValueError):
                lab.read()
