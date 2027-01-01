"""Offline checks for selecting a single installed theme per lab store."""

import io
import json
import unittest
from unittest.mock import Mock

from optional import markup_live_woo as lab
from tests import test_markup_live_woo as base


def launch(theme, ask):
    commands = (base.SET, base.PAGE, base.CART, base.PAGE, base.STOP)
    wire = b"".join(json.dumps(c).encode() + b"\n" for c in commands)
    output = io.BytesIO()
    lab.serve(ask, io.BytesIO(wire), output, theme)
    return [json.loads(line) for line in output.getvalue().splitlines()]


class ThemeTests(unittest.TestCase):
    def test_only_allow_a_single_pinned_theme_at_startup(self):
        self.assertEqual(lab.theme_arg([]), "ipsum")
        for name in lab.THEMES:
            self.assertEqual(lab.theme_arg([name]), name)
        for args in ([""], ["unknown"], ["../ipsum"], ["ipsum", "ipsum"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                lab.theme_arg(args)
        ask = Mock()
        with self.assertRaises(ValueError):
            launch("unknown", ask)
        ask.assert_not_called()
        with self.assertRaises(ValueError):
            lab.command(b'{"op":"theme","theme":"twentytwentythree"}\n')

    def test_switch_once_and_keep_existing_protocol(self):
        original = launch("ipsum", base.TestShop())
        for name in ("twentytwentythree", "twentytwentyfour", "twentytwentyfive"):
            backend = base.TestShop()
            switched = []

            def ask(role, *, backend=backend, switched=switched, **params):
                if params.get("op") == "theme":
                    self.assertFalse(backend.calls)
                    self.assertEqual(role, "markup_live")
                    switched.append(params["theme"])
                    return {"theme": params["theme"]}
                reply = backend(role, **params)
                return (
                    reply | {"theme": switched[0]} if role == "counter_woo" else reply
                )

            with self.subTest(name=name):
                initial, before, cart, after, final = launch(name, ask)
                self.assertEqual(switched, [name])
                self.assertEqual(before, after)
                self.assertEqual(set(before), set(original[1]))
                self.assertEqual(before["version"], initial["version"])
                self.assertEqual(before["pages"], original[1]["pages"])
                self.assertEqual(cart, original[2])
                self.assertEqual(final, {"orders": 0, "cartCount": 1})

    def test_switch_failure_and_later_fallback_are_rejected(self):
        name = "twentytwentyfive"
        bad = Mock(return_value={"theme": "ipsum"})
        with self.assertRaises(ValueError):
            launch(name, bad)
        bad.assert_called_once_with("markup_live", op="theme", theme=name)

        backend = base.TestShop()

        def fallback(role, **params):
            if params.get("op") == "theme":
                return {"theme": name}
            reply = backend(role, **params)
            if role == "counter_woo" and len(backend.calls) == 2:
                reply["theme"] = name
            return reply

        with self.assertRaises(ValueError):
            launch(name, fallback)
        self.assertEqual(backend.calls[-1][0], "counter_woo")
        self.assertEqual(len(backend.calls), 4)
