"""Test byte counts on standard authenticated memory streams without networking."""

import shutil
import ssl
from unittest import TestCase, skipUnless
from unittest.mock import patch

from optional import catch_signal_meter as meter


@skipUnless(shutil.which("openssl"), "temporary certificate needs openssl")
class Meter(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ctx = cls.enterClassContext(meter.contexts())

    def test_setup_and_shutdown_count_both_directions_without_sockets(self):
        with patch("socket.socket", side_effect=AssertionError("network access")):
            hello = meter.failed_hello(self.ctx)
            channel = meter.Channel(self.ctx)
            self.assertGreater(hello, 0)
            self.assertGreater(channel.rx, hello)
            self.assertGreater(channel.tx, 0)
            self.assertEqual(channel.client.tls.version(), channel.server.tls.version())
            self.assertTrue(channel.client.tls.getpeercert())
            for side in (channel.client, channel.server):
                self.assertEqual((side.incoming.pending, side.outgoing.pending), (0, 0))
            rx, tx = channel.rx, channel.tx
            channel.close()
            self.assertGreater(channel.rx, rx)
            self.assertGreater(channel.tx, tx)
            closed = (channel.rx, channel.tx)
            channel.close()
            with self.assertRaises(ValueError):
                channel.send(True, b"a")
            self.assertEqual((channel.rx, channel.tx), closed)

    def test_exact_recovery_and_direction_on_independent_channels(self):
        primary, separate = meter.Channel(self.ctx), meter.Channel(self.ctx)
        untouched = separate.rx, separate.tx
        for to_merchant in (True, False, False, True):
            for data in (b"\x00", b"\n\xff\x00" * 91, bytes(range(256)) * 64):
                before = primary.rx, primary.tx
                actual = primary.send(to_merchant=to_merchant, payload=data)
                self.assertIs(type(actual), bytes)
                self.assertEqual(actual, data)
                delta = (primary.rx - before[0], primary.tx - before[1])
                self.assertGreater(delta[0 if to_merchant else 1], len(data))
                self.assertEqual(delta[1 if to_merchant else 0], 0)
        primary.close()
        self.assertEqual(untouched, (separate.rx, separate.tx))
        # The separate connection is deliberately dropped without a shutdown.

    def test_rejects_invalid_arguments_without_advancing_channel(self):
        chan = meter.Channel(self.ctx)
        before = chan.rx, chan.tx
        for flag, data in (
            (1, b"x"),
            (None, b"x"),
            (True, "abc"),
            (False, bytearray(b"x")),
            (True, b""),
            (True, b"0" * (meter.LIMIT + 1)),
        ):
            with (
                self.subTest(direction=flag, size=len(data)),
                self.assertRaises(ValueError),
            ):
                chan.send(flag, data)
            self.assertEqual((chan.rx, chan.tx), before)
        self.assertEqual(chan.send(False, b"ok"), b"ok")
        chan.close()

    def test_untrusted_certificate_is_rejected(self):
        self.assertEqual(self.ctx.client.verify_mode, ssl.CERT_REQUIRED)
        self.assertTrue(self.ctx.client.check_hostname)
        with meter.contexts() as other, self.assertRaises(ssl.SSLCertVerificationError):
            meter.Channel(meter.Contexts(self.ctx.client, other.server))
