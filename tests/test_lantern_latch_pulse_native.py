"""Regrade structured local choices without models, network access or dispatch."""

import json
import unittest
from unittest.mock import patch

from optional import lantern_latch_pulse_choose as choose
from optional import lantern_latch_pulse_native as native


def call(name="offerwatch", args="{}"):
    return {"type": "function", "function": {"name": name, "arguments": args}}


def response(calls=(), reason="tool_calls", text=None):
    return {
        "finish_reason": reason,
        "message": {"role": "assistant", "content": text, "tool_calls": list(calls)},
    }


NAMES = {"offerwatch": "resume", "compare_prices_now": "now"}


class NativeSelection(unittest.TestCase):
    def test_requires_isolated_launcher_and_only_swaps_worker(self):
        command = [
            "bwrap",
            "--unshare-net",
            "--clearenv",
            "--",
            "/usr/bin/python3",
            "-B",
            "-m",
            "optional.announcement_model",
            "--worker",
        ]

        def launch(_):
            native.model.subprocess.run(command, input=b"[]", check=True)

        with (
            patch.object(native.model, "isolate", side_effect=launch),
            patch.object(native.subprocess, "run") as run,
        ):
            native.isolate([])
            run.assert_called_once_with(
                [*command[:-2], "optional.lantern_latch_pulse_native", "--worker"],
                input=b"[]",
                check=True,
            )
            command.remove("--unshare-net")
            with self.assertRaises(ValueError):
                native.isolate([])
            run.assert_called_once()

    def test_auto_choice_uses_unlabelled_requests_and_exactly_five_tools(self):
        corpus = choose.rows()
        tasks = list(native.tasks())
        self.assertEqual(len(tasks), 288)
        self.assertEqual(len({task[:3] for task in tasks}), 288)
        for arm, reverse, index, body in tasks:
            row = corpus[index]
            self.assertEqual(body["tool_choice"], "auto")
            self.assertNotIn("grammar", body)
            self.assertNotIn("response_format", body)
            self.assertEqual(
                body["messages"],
                [
                    {"role": "system", "content": native.PROMPT},
                    {"role": "user", "content": row["text"]},
                ],
            )
            cards = choose.cards(arm, row["lang"], reverse)
            self.assertEqual(len(body["tools"]), 5)
            for tool, card in zip(body["tools"], cards, strict=True):
                self.assertEqual(tool["type"], "function")
                self.assertEqual(
                    tool["function"],
                    {
                        **card,
                        "parameters": {
                            "type": "object",
                            "properties": {},
                            "additionalProperties": False,
                        },
                    },
                )

    def test_normalize_discards_untrusted_text_names_and_arguments(self):
        output = native.normalize(
            response([call("untrusted", '{"untrusted": true}')], text="untrusted"),
            NAMES,
        )
        self.assertNotIn("untrusted", json.dumps(output))
        self.assertEqual(output["calls"], [{"name": "unknown", "valid": False}])
        self.assertEqual(native.classify(output, NAMES), ("invalid", False))

    def test_empty_object_only_and_one_complete_call(self):
        for args in ("{}", " { } "):
            output = native.normalize(response([call(args=args)]), NAMES)
            self.assertEqual(native.classify(output, NAMES), ("resume", True))
        for args in (None, {}, "", "{", "[ ]", "null", '{"limit": 5}'):
            output = native.normalize(response([call(args=args)]), NAMES)
            self.assertEqual(native.classify(output, NAMES), ("invalid", True))
        for raw in (
            response([call("compare_prices_now"), call()]),
            response([call()], reason="length"),
            response([call()], reason="stop"),
        ):
            output = native.normalize(raw, NAMES)
            self.assertEqual(native.classify(output, NAMES), ("invalid", True))

    def test_no_call_needs_text_and_clean_stop(self):
        for stop, text, expected in (
            ("stop", "text", "none"),
            ("length", "text", "invalid"),
            ("stop", " ", "invalid"),
            ("tool_calls", None, "invalid"),
        ):
            output = native.normalize(response(reason=stop, text=text), NAMES)
            self.assertEqual(native.classify(output, NAMES), (expected, False))

    def test_reject_extra_text_or_unregistered_names_in_saved_rows(self):
        output = native.normalize(response([call()]), NAMES)
        for row in (
            output | {"content": "extra"},
            output | {"calls": [{"name": "not_in_menu", "valid": True}]},
            output | {"calls": [{"name": "offerwatch", "valid": 1}]},
            output | {"stop": "missing"},
        ):
            with self.assertRaises(ValueError):
                native.classify(row, NAMES)

    def test_reversed_order_and_duplicate_invalid_attempts(self):
        corpus = choose.rows()
        outputs = []
        for arm, reverse, index, _ in native.tasks():
            row = corpus[index]
            roles = choose.cards(arm, row["lang"])
            target = roles[choose.KINDS.index("resume")]["name"]
            if row["kind"] == "none":
                result = response(reason="stop", text="ok")
            elif row["kind"] == "new" and reverse:
                result = response([call(target, "{"), call(target)])
            else:
                result = response(
                    [call(roles[choose.KINDS.index(row["kind"])]["name"])]
                )
            outputs.append(native.normalize(result, [r["name"] for r in roles]))
        for arm in native.summary(outputs).values():
            self.assertEqual(arm["both_hits"], 12)
            self.assertEqual(arm["either_false"], 12)
            self.assertEqual(arm["changed"], 12)
            self.assertEqual(arm["forward"]["correct"], 72)
            self.assertEqual(arm["reverse"]["correct"], 60)
            self.assertEqual(arm["reverse"]["false"], 12)
            self.assertEqual(arm["reverse"]["invalid"], 12)
        with self.assertRaises(ValueError):
            native.summary(outputs[:-1])

    def test_saved_inputs_and_scores_without_inference(self):
        with patch.object(native, "isolate", side_effect=AssertionError):
            doc = native.read()
        self.assertEqual(len(doc["outputs"]), 288)
        doc["summary"]["local"]["forward"]["hits"] += 1
        with self.assertRaises(ValueError):
            native.validate(doc)

    def test_plan_and_record_pins(self):
        for attr in ("PIN", "PLAN_SHA"):
            with patch.object(native, attr, "0" * 64), self.assertRaises(ValueError):
                native.read()
