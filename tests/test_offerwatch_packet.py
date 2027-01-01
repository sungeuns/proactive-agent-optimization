"""Portable OfferWatch 0.2 fixtures, strict wire parsing and decision order."""

import json
import runpy
import subprocess
import sys
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

SPEC = Path(__file__).resolve().parents[1] / "docs/spec/0.2"
RUNNER = SPEC / "offerwatch.py"
runner = runpy.run_path(str(RUNNER))
check = runner["check"]
validate = runner["validate"]
EXAMPLE = (SPEC / "example.json").read_bytes()
CASES = json.loads((SPEC / "cases.json").read_bytes())
LIMIT = 2**53 - 1


def classify(packet):
    result = check(json.dumps(packet).encode())
    return f"{result['decision']}/{result['reason']}"


class PacketTests(unittest.TestCase):
    def setUp(self):
        self.packet = json.loads(EXAMPLE)

    def test_public_vectors_cover_every_classified_result(self):
        self.assertEqual(CASES[0]["id"], "eligible")
        self.assertEqual(CASES[0]["packet"], self.packet)
        self.assertEqual(len({c["id"] for c in CASES}), len(CASES))
        reasons = set()
        for case in CASES:
            with self.subTest(case=case["id"]):
                self.assertEqual(set(case), {"id", "packet", "expected"})
                self.assertRegex(case["id"], r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*\Z")
                out = check(json.dumps(case["packet"]).encode())
                self.assertEqual(out, case["expected"])
                self.assertEqual(set(out), {"decision", "reason"})
                reasons.add(out["decision"] + "/" + out["reason"])
        self.assertEqual(
            reasons,
            {
                "reject/packet",
                "reject/hint",
                "reject/quote",
                "reject/watch",
                "reject/scope",
                "reject/time",
                "silent/revoked",
                "silent/completed",
                "silent/grant-expired",
                "silent/duplicate",
                "retry/behind",
                "silent/expired",
                "silent/sold-out",
                "silent/over-budget",
                "candidate/eligible",
            },
        )

    def test_unknown_and_missing_fields_always_rejected(self):
        for path, reason in [
            ((), "packet"),
            (("watch",), "watch"),
            (("hint",), "hint"),
            (("hint", "data"), "hint"),
            (("quote",), "quote"),
        ]:
            packet = deepcopy(self.packet)
            record = packet
            for name in path:
                record = record[name]
            for key in list(record):
                with self.subTest(path=path, key=key):
                    value = record.pop(key)
                    self.assertEqual(classify(packet), "reject/" + reason)
                    record[key] = value
            record["extra"] = True
            self.assertEqual(classify(packet), "reject/" + reason)

    def test_validate_the_entire_json_text_before_inspecting_records(self):
        bad = [
            b"",
            b"{}\n{}",
            b"\xef\xbb\xbf" + EXAMPLE,
            EXAMPLE + b"\v",
            EXAMPLE.decode().encode("utf-16"),
            b'"\xc3"',
            b'"\xed\xa0\x80"',
            rb'"\udfff"',
            rb'{"\ud800":1}',
            rb'{"ignored":["\ud800A"]}',
            rb'{"x":1,"\u0078":2}',
            rb'{"ignored":{"x":1,"x":2}}',
            EXAMPLE.replace(b'"sku": "Q"', rb'"sku":"Q","\u0073ku":"Q"', 1),
            b'{"n":-0}',
            b'{"n":-2}',
            b'{"n":1.0}',
            b'{"n":1e0}',
            b"[true,]",
            b"NaN",
            b"-Infinity",
            b"Infinity",
            b"1" * 15000,
            str(LIMIT + 1).encode(),
            b"[" * 9 + b"]" * 9,
            b"[" * 5000 + b"]" * 5000,
        ]
        for wire in bad:
            with self.subTest(wire=wire[:65]):
                self.assertEqual(check(wire), {"decision": "reject", "reason": "json"})
        for wire in [b"[" * 8 + b"]" * 8, rb'"\ud83d\udca1"', b"0", b"null", b"true"]:
            self.assertEqual(check(wire)["reason"], "packet")
        self.assertEqual(check(EXAMPLE.ljust(16384))["decision"], "candidate")
        self.assertEqual(check(EXAMPLE.ljust(16385))["reason"], "json")
        self.assertEqual(
            check(EXAMPLE.replace(b'"sku"', rb'"\u0073ku"'))["decision"], "candidate"
        )

    def test_clock_dates_and_age(self):
        hint = self.packet["hint"]
        for value in [
            "2030-01-01t00:00:00z",
            "2030-01-01T00:00:00.000Z",
            "2030-01-01T00:00:00+00:00",
            "2030-01-01T24:00:00Z",
            "2030-01-01T00:00:60Z",
            "2030-01-01T00:00:00Z\n",
            "0000-01-01T00:00:00Z",
            "2100-02-29T00:00:00Z",
            "２０３０-01-01T00:00:00Z",
            "2030-01-1T00:00:00Z",
        ]:
            hint["timestamp"] = value
            self.assertEqual(classify(self.packet), "reject/hint", value)
        for year in ["0001", "9999"]:
            hint["timestamp"] = year + "-01-01T00:00:00Z"
            self.assertEqual(classify(self.packet), "reject/time")
        hint["timestamp"] = "2000-02-29T00:00:00Z"
        for offset, accepted in [(-1, False), (0, True), (299, True), (300, False)]:
            self.packet["now"] = 951782400 + offset
            self.assertEqual(
                classify(self.packet),
                "candidate/eligible" if accepted else "reject/time",
            )

    def test_exact_types_and_token_bounds(self):
        for section, record in [
            ("hint", self.packet["hint"]["data"]),
            ("quote", self.packet["quote"]),
            ("watch", self.packet["watch"]),
            ("packet", self.packet),
        ]:
            for key, value in record.items():
                if type(value) is int:
                    invalid = (False, True, None, 0, "1")
                elif type(value) is bool:
                    invalid = (0, 1, None, "true")
                elif key in ("merchant", "sku"):
                    invalid = ("", "a" * 65, "A\n", ".", "..", "é", "a/b", 1)
                else:
                    continue
                for bad in invalid:
                    with self.subTest(section=section, key=key, bad=bad):
                        record[key] = bad
                        self.assertEqual(classify(self.packet), "reject/" + section)
                        record[key] = value
        for record in (
            self.packet["hint"]["data"],
            self.packet["quote"],
            self.packet["watch"],
        ):
            record["sku"] = "_-" + "Z" * 62
            record["merchant"] = "another.store"
        self.packet["quote"]["total"] = self.packet["watch"]["ceiling"] = LIMIT
        self.assertEqual(classify(self.packet), "candidate/eligible")

    def test_first_matching_reason_wins(self):
        worse = self.packet
        # Stack failures from the lowest priority back towards the wire envelope.
        for owner, field, bad, expected in [
            ("quote", "total", 700001, "silent/over-budget"),
            ("quote", "stock", False, "silent/sold-out"),
            ("quote", "valid_until", worse["now"], "silent/expired"),
            ("watch", "announced", 3, "retry/behind"),
            ("watch", "seen", 2, "silent/duplicate"),
            ("watch", "expires", worse["now"], "silent/grant-expired"),
            ("watch", "completed", True, "silent/completed"),
            ("watch", "active", False, "silent/revoked"),
            ("hint", "timestamp", "2030-01-01T00:00:06Z", "reject/time"),
            ("watch", "sku", "wrong", "reject/scope"),
            ("watch", "seen", False, "reject/watch"),
            ("quote", "currency", "EUR", "reject/quote"),
            ("hint", "eventId", ".", "reject/hint"),
        ]:
            worse[owner][field] = bad
            self.assertEqual(classify(worse), expected)
        worse["now"] = 0
        self.assertEqual(classify(worse), "reject/packet")

    def test_an_authenticated_higher_hint_blocks_an_older_quote(self):
        packet = self.packet
        packet["watch"]["announced"] = 5
        packet["hint"]["data"]["version"] = packet["quote"]["version"] = 4
        self.assertEqual(classify(packet), "retry/behind")
        packet["quote"]["version"] = 5
        self.assertEqual(classify(packet), "candidate/eligible")
        packet["watch"]["seen"] = 5
        self.assertEqual(classify(packet), "silent/duplicate")

    def test_single_messages_check_format_without_inferring_context(self):
        # A valid Unix epoch timestamp and an already-expired quote are
        # structurally valid. The complete observation checks freshness.
        self.packet["hint"]["timestamp"] = "1970-01-01T00:00:00Z"
        self.packet["quote"].update(merchant="another", stock=False, valid_until=1)
        for kind in ("hint", "quote"):
            raw = json.dumps(self.packet[kind]).encode()
            good = {"decision": "valid", "reason": kind}
            self.assertEqual(validate(raw, kind), good)
            self.assertEqual(validate(raw.ljust(16384), kind), good)
            for malformed in (
                raw.ljust(16385),
                raw.replace(b'"version": 2', b'"version": 2e0'),
                raw.replace(b'"sku": "Q"', rb'"sku":"Q","\u0073ku":"Q"'),
                raw + b"\xff",
            ):
                self.assertEqual(
                    validate(malformed, kind), {"decision": "reject", "reason": "json"}
                )
            for invalid in (
                EXAMPLE,
                raw.replace(b'"version": 2', b'"version": true'),
                raw.replace(b'"sku": "Q"', b'"sku": "."'),
                raw.replace(b"1970-01-01", b"1970-02-29").replace(b"KRW", b"USD"),
            ):
                self.assertEqual(
                    validate(invalid, kind), {"decision": "reject", "reason": kind}
                )
        with self.assertRaises(ValueError):
            validate(EXAMPLE, "packet")

    def test_cli_checks_separate_merchant_exports(self):
        for kind in ("hint", "quote"):
            cmd = [sys.executable, "-I", "-B", "-S", str(RUNNER), "--" + kind]
            wire = (SPEC / f"{kind}.json").read_bytes()
            for raw, status, decision, reason in [
                (wire, 0, "valid", kind),
                (EXAMPLE, 1, "reject", kind),
                (wire + b"!", 1, "reject", "json"),
            ]:
                result = subprocess.run(
                    cmd, input=raw, capture_output=True, timeout=10, check=False
                )
                self.assertEqual(result.returncode, status, result.stderr)
                self.assertEqual(result.stderr, b"")
                self.assertEqual(
                    json.loads(result.stdout), {"decision": decision, "reason": reason}
                )

    def test_cli_needs_only_the_script_and_stdin(self):
        with TemporaryDirectory() as folder:
            script = Path(folder) / RUNNER.name
            script.write_bytes(RUNNER.read_bytes())
            cmd = [sys.executable, "-I", "-B", "-S", str(script)]
            self.assertEqual(
                subprocess.check_output([*cmd, "--example"], cwd=folder), EXAMPLE
            )
            for key, wire, status in [
                ("eligible", EXAMPLE, 0),
                ("revoked", EXAMPLE.replace(b'"active": true', b'"active": false'), 0),
                ("behind", EXAMPLE.replace(b'"announced": 1', b'"announced": 3'), 0),
                ("json", EXAMPLE + b"\xff", 1),
                ("packet", b"{}", 1),
            ]:
                proc = subprocess.run(
                    cmd,
                    cwd=folder,
                    input=wire,
                    capture_output=True,
                    timeout=10,
                    check=False,
                )
                self.assertEqual(proc.returncode, status, proc.stderr)
                self.assertEqual(proc.stderr, b"")
                self.assertEqual(json.loads(proc.stdout)["reason"], key)
            self.assertEqual(list(Path(folder).iterdir()), [script])
