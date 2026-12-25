"""The tests never start an installed gateway or contact an external system."""

import tempfile
import unittest
from unittest.mock import patch

from optional.openclaw import MESSAGE, LocalRelay, fire
from pao.demo import offer


class RelayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.lab = LocalRelay(folder.name)
        self.lab.__enter__()
        self.addCleanup(self.lab.__exit__)
        self.lab.publish(offer(1))
        self.sid = self.lab.watch(approved=True)
        self.lab.publish(offer(2, 650000))
        self.lab.flush()
        self.assertEqual(len(self.lab.pending), 1)

    @patch("optional.openclaw.fire", return_value="local")
    def test_approved_input_only_once(self, hook):
        eid = self.lab.agent.receipts()[0]["event_id"]
        self.assertEqual(self.lab.drain(1, "local"), ["local"])
        self.assertEqual(self.lab.drain(1, "local"), [])
        hook.assert_called_once_with(1, "local", eid, MESSAGE)

    @patch("optional.openclaw.fire")
    def test_cancel_after_inbox_before_relay(self, hook):
        self.lab.revoke(self.sid)
        self.assertEqual(self.lab.drain(1, "local"), [])
        hook.assert_not_called()

    @patch("optional.openclaw.fire")
    def test_changed_after_inbox_before_relay(self, hook):
        self.lab.publish(offer(3, 950000))
        self.assertEqual(self.lab.drain(1, "local"), [])
        hook.assert_not_called()

    @patch("optional.openclaw.fire")
    def test_cancel_during_final_read(self, hook):
        def read(*args, **kwargs):
            quote = real_read(*args, **kwargs)
            self.lab.revoke(self.sid)
            return quote

        real_read = self.lab.rpc
        with patch.object(
            self.lab,
            "rpc",
            side_effect=lambda method, *a, **k: (
                read(method, *a, **k)
                if method == "tools/call"
                else real_read(method, *a, **k)
            ),
        ):
            self.assertEqual(self.lab.drain(1, "local"), [])
        hook.assert_not_called()

    def test_admission_is_not_completion(self):
        with (
            patch(
                "optional.openclaw.call",
                return_value=(200, b'{"ok":true,"runId":"example"}'),
            ),
            self.assertRaises(ValueError),
        ):
            fire(1, "local", "event", MESSAGE)
