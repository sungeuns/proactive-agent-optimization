"""Use only synthetic data to test the optional FCM-to-evidence adapter."""

import json
import re
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from optional import catch_renew_evidence_join as adapter

SCRIPT = Path(adapter.__file__)
SCORER = SCRIPT.parents[1] / "tools" / "offerwatch_renew_evidence.cjs"
KEY = b"project_number,app_name,sdk_platform,message_id,instance_id"
FCM = KEY + b",event\n"
MAP = b"run,id,attempt," + KEY + b"\n"
ONE = b"123456,shop.first,ANDROID,0:secret,secret-instance"
TWO = ONE.replace(b"shop.first", b"shop.second")
ENTRY = b"PILOT001,UNIT0001,SEND0001," + ONE + b"\n"
OTHER = b"PILOT001,UNIT0002,SEND0002," + TWO + b"\n"
ACCEPT = ONE + b",MESSAGE_ACCEPTED\n"
DELIVER = ONE + b",MESSAGE_DELIVERED\n"
TEMPLATE = (
    b'[1,"PILOT001",[["UNIT0001",null,0,[],[]],'
    b'["UNIT0002",[0,98000],50,[[-50,0],[0,null],[100,98000]],[]]]]'
)


class JoinTests(unittest.TestCase):
    def test_fold_order_and_no_invented_attempts(self):
        for events in (DELIVER * 4 + ACCEPT, ACCEPT + DELIVER, ACCEPT * 2 + DELIVER):
            result = adapter.join(FCM + events, MAP + OTHER + ENTRY, TEMPLATE)
            expected = json.loads(TEMPLATE)
            expected[2][0][4] = [
                ["SEND0001", "MESSAGE_ACCEPTED"],
                ["SEND0001", "MESSAGE_DELIVERED"],
            ]
            self.assertEqual(json.loads(result), expected)
            for raw in ONE.split(b","):
                self.assertNotIn(raw, result)
        for mapping in (MAP, MAP + ENTRY + OTHER):
            self.assertEqual(adapter.join(FCM, mapping, TEMPLATE).strip(), TEMPLATE)

    def test_delivery_without_acceptance_and_other_app_same_message(self):
        result = adapter.join(
            FCM + DELIVER + ACCEPT.replace(ONE, TWO), MAP + OTHER + ENTRY, TEMPLATE
        )
        first, second = json.loads(result)[2]
        self.assertEqual(first[4], [["SEND0001", "MESSAGE_DELIVERED"]])
        self.assertEqual(second[4], [["SEND0002", "MESSAGE_ACCEPTED"]])

    def test_device_clock_tag_is_preserved(self):
        tagged = TEMPLATE.replace(b"[0,98000]", b'[0,98000,"DEVICE"]')
        output = adapter.join(FCM + DELIVER, MAP + ENTRY, tagged)
        self.assertEqual(json.loads(output)[2][1], json.loads(tagged)[2][1])
        for invalid in (b'"device"', b'"DEVICE",null', b"false"):
            with self.assertRaises(ValueError):
                adapter.join(FCM, MAP, tagged.replace(b'"DEVICE"', invalid))

    def test_never_fallback_on_incomplete_or_foreign_key(self):
        for index, substitute in enumerate(
            (b"123", b"shop.second", b"IOS", b"0:b", b"other")
        ):
            for value in (b"", substitute, b" ", b"\x00"):
                fields = ONE.split(b",")
                fields[index] = value
                with (
                    self.subTest(index=index, value=value),
                    self.assertRaises(ValueError),
                ):
                    adapter.join(
                        FCM + DELIVER.replace(ONE, b",".join(fields)),
                        MAP + ENTRY,
                        TEMPLATE,
                    )

    def test_invalid_mapping(self):
        for mapping in (
            b"",
            ENTRY,
            MAP,
            MAP + ENTRY * 2,
            MAP + ENTRY + OTHER.replace(TWO, ONE),
            MAP + ENTRY + OTHER.replace(b"SEND0002", b"SEND0001"),
            MAP + ENTRY.replace(b"UNIT0001", b"UNIT9999"),
            MAP + ENTRY.replace(b"PILOT001", b"PILOT999"),
            MAP + ENTRY.replace(b"SEND0001", b"bad"),
            MAP + ENTRY + OTHER.replace(b"secret-instance", b""),
            MAP + ENTRY + OTHER.replace(b"secret-instance", b"SEND0001"),
        ):
            with self.subTest(mapping=mapping), self.assertRaises(ValueError):
                adapter.join(FCM + DELIVER, mapping, TEMPLATE)

    def test_invalid_template(self):
        for value in (
            b"",
            b'[1,"PILOT001",[]]',
            b"\xff",
            b"[" * 30,
            TEMPLATE.replace(b"UNIT0001", b"UNIT0002"),
            TEMPLATE.replace(b"UNIT0001", b"\\u0055NIT0001"),
            TEMPLATE.replace(b"null,0", b"true,0"),
            TEMPLATE.replace(b"0,98000", b"0,0"),
            TEMPLATE.replace(b"50,[", b"501,["),
            TEMPLATE.replace(b"50,[", b"5e1,["),
            TEMPLATE.replace(b"50,[", b"false,["),
            TEMPLATE.replace(b"[0,null]", b"[-50,null]"),
            TEMPLATE.replace(b"[0,null]", b"[0,true]"),
            TEMPLATE.replace(b"[0,null]", b"[0,0,10,20]"),
            TEMPLATE.replace(b"[],[]", b'[],[["SEND0001","MESSAGE_ACCEPTED"]]'),
            TEMPLATE + b" " * adapter.LIMIT,
        ):
            with self.assertRaises(ValueError):
                adapter.join(FCM, MAP, value)

    def test_synthetic_full_cohort_with_retries(self):
        rows, receipts, links = [], [], []
        for i in range(2000):
            unit = f"UNIT{i:04d}"
            rows.append([unit, False, 500, [], []])
            key = ONE + str(i).encode()
            for retry in range(2):
                unique = key + f"-{retry}".encode()
                links.append(
                    f"PILOT001,{unit},SEND{i:04d}{retry},".encode() + unique + b"\n"
                )
                receipts.append((unique + b",MESSAGE_DELIVERED\n") * 3)
        payload = json.dumps([1, "PILOT001", rows]).encode()
        result = adapter.join(
            FCM + b"".join(reversed(receipts)), MAP + b"".join(links), payload
        )
        output = json.loads(result)[2]
        self.assertEqual(len(output), 2000)
        self.assertTrue(all(len(row[4]) == 2 for row in output))

    def test_cli_without_sensitive_diagnostics_or_partial_output(self):
        def run(*args):
            return subprocess.run(
                [sys.executable, SCRIPT, *args], capture_output=True, check=False
            )

        self.assertEqual(run("--self-test").stdout, b"ok\n")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            source, mapping, template = [
                root / n for n in ("secret.csv", "map.csv", "e.json")
            ]
            mapping.write_bytes(MAP + ENTRY)
            template.write_bytes(TEMPLATE)
            checks = [
                run(root, mapping, template),
                run(source, mapping, template),
                run("secret"),
            ]
            for bad in (
                b"\xff",
                FCM + DELIVER + b"secret",
                FCM + DELIVER + b"\n",
                FCM + DELIVER + ACCEPT.replace(b"ACCEPTED", b"OPEN"),
                FCM.replace(b"event", b"event,token") + DELIVER + b",secret",
            ):
                source.write_bytes(bad)
                checks.append(run(source, mapping, template))
            for process in checks:
                self.assertEqual(
                    (process.returncode, process.stdout, process.stderr),
                    (2, b"", adapter.ERROR.encode()),
                )

    def test_cli_to_real_scorer_preserves_screen_unknown(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            files = [root / name for name in ("fcm.csv", "map.csv", "evidence.json")]
            for path, data in zip(files, (FCM + DELIVER * 3, MAP + ENTRY, TEMPLATE)):
                path.write_bytes(data)
            linked = subprocess.run(
                [sys.executable, SCRIPT, *files], capture_output=True, check=True
            )
            self.assertEqual(linked.stderr, b"")
            self.assertEqual(set(root.iterdir()), set(files))
            output, store = root / "out.json", root / "store.json"
            output.write_bytes(linked.stdout)
            store.write_bytes(
                b'[1,"PILOT001",[["UNIT0001","A",2000,null,98000],'
                b'["UNIT0002","B",2000,null,98000]]]'
            )
            result = json.loads(
                subprocess.check_output(["node", SCORER, store, output])
            )
            self.assertEqual(result["A"]["attempts"], 1)
            self.assertEqual(result["A"]["delivered"], {"s": 0, "miss": 0, "u": 1})
            self.assertEqual(result["B"]["stages"]["none"], 1)

    def test_documented_files_run_together(self):
        guide = SCRIPT.parents[1] / "pilot" / "renew-evidence-join.ko.md"
        blocks = re.findall(
            r"```(?:csv|json)\n(.*?)```", guide.read_text(encoding="utf-8"), re.DOTALL
        )
        fcm, mapping, evidence, store = (block.encode() for block in blocks)
        with TemporaryDirectory() as directory:
            store_path = Path(directory) / "store.json"
            output_path = Path(directory) / "linked.json"
            store_path.write_bytes(store)
            output_path.write_bytes(adapter.join(fcm, mapping, evidence))
            report = json.loads(
                subprocess.check_output(["node", SCORER, store_path, output_path])
            )
            for arm, stage in (("A", "delivered"), ("B", "accepted")):
                self.assertEqual(report[arm]["stages"][stage], 1)
                self.assertEqual(report[arm]["attempts"], 1)
                self.assertEqual(report[arm]["u"], 1)
