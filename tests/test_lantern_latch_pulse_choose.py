"""Confirm denominators, order reversal, and the exact published tool surface."""

import io
import itertools
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from optional import lantern_latch_pulse_assistant_kit as kit
from optional import lantern_latch_pulse_assistant_trial as trial
from optional import lantern_latch_pulse_choose as q
from optional import lantern_latch_pulse_native as native
from tests.test_lantern_latch_pulse_local import CAPS, LOW, SHOP, START, A, export
from tools import lantern_latch_pulse as p
from tools import lantern_latch_pulse_assistant as a
from tools import lantern_latch_pulse_continuous as live


class Selection(unittest.TestCase):
    def test_complete_counterbalance_and_english_control(self):
        rows = q.rows()
        inputs = list(q.tasks())
        self.assertEqual(len(rows), 72)
        self.assertEqual(len(inputs), 432)
        self.assertEqual(
            {(arm, rev, i) for arm, rev, i, _ in inputs},
            set(itertools.product(q.ARMS, (False, True), range(72))),
        )
        by_key = {(arm, rev, i): messages for arm, rev, i, messages in inputs}
        for arm, rev, i, [prompt, body, grammar] in inputs:
            self.assertEqual(body, rows[i]["text"])
            self.assertEqual(grammar, q.GRAMMAR)
            if rows[i]["lang"] == "en" and arm == "specific":
                self.assertEqual(by_key[("local", rev, i)][0], prompt)
        scored = q.summary(q.read()["outputs"])
        self.assertEqual(scored["english_disagreements"], 1)
        self.assertEqual(
            (scored["local"]["both_hits"], scored["local"]["either_false"]), (8, 15)
        )

    def test_perfect_oracle_is_a_scoring_control_only(self):
        rows = q.rows()
        answers = []
        for arm, rev, i, _ in q.tasks():
            kind = rows[i]["kind"]
            if kind == "none":
                answers.append("N")
            else:
                card = q.cards(arm, rows[i]["lang"])[q.KINDS.index(kind)]
                answers.append("ABCDE"[q.cards(arm, rows[i]["lang"], rev).index(card)])
        report = q.summary(answers)
        for arm in q.ARMS:
            entry = report[arm]
            self.assertEqual(
                (entry["both_hits"], entry["either_false"], entry["changed"]),
                (12, 0, 0),
            )
            for order in ("forward", "reverse"):
                self.assertEqual(entry[order]["correct"], 72)
        for broken in (answers[:-1], answers + ["E"], ["AB"] + answers[1:]):
            with self.assertRaises(ValueError):
                q.summary(broken)

    def test_prompt_requests_and_malformed_clients_never_read_the_watch(self):
        reader = Mock()
        for lang in q.LANGS:
            session = a.Session(reader, lang)

            def rpc(method, session=session, **args):
                meta = {
                    a.KEY + "protocolVersion": a.MODERN,
                    a.KEY + "clientCapabilities": {},
                }
                return session.handle(
                    {
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": method,
                        "params": {"_meta": meta, **args},
                    }
                )

            (menu,) = rpc("prompts/list")["result"]["prompts"]
            self.assertEqual(menu["name"], a.SHORTCUT)
            (msg,) = rpc("prompts/get", name=a.SHORTCUT)["result"]["messages"]
            self.assertEqual(msg["content"]["text"], trial.PLAIN[lang])
            for args in ({"path": "private"}, {"approve": True}, None):
                self.assertEqual(
                    rpc("prompts/get", name=a.SHORTCUT, arguments=args)["error"][
                        "code"
                    ],
                    -32602,
                )
            for client in (None, {}, False, {"name": "ok", "version": 1}):
                meta = {
                    a.KEY + "protocolVersion": a.MODERN,
                    a.KEY + "clientCapabilities": {},
                    a.KEY + "clientInfo": client,
                }
                self.assertIn("error", rpc("tools/call", name=q.TITLE, _meta=meta))
                self.assertIn(
                    "error",
                    rpc(
                        "initialize",
                        _meta={},
                        protocolVersion=a.LEGACY,
                        clientInfo=client,
                        capabilities={},
                    ),
                )
            self.assertIn("error", rpc("tools/call", name=q.TITLE, _meta={}))
            self.assertIn(
                "error",
                rpc(
                    "tools/call",
                    name=q.TITLE,
                    _meta={
                        a.KEY + "protocolVersion": "private",
                        a.KEY + "clientCapabilities": {},
                    },
                ),
            )
            self.assertIn(
                "error",
                rpc(
                    "tools/call",
                    name=q.TITLE,
                    _meta={
                        a.KEY + "protocolVersion": "2029-01-01",
                        a.KEY + "clientCapabilities": {},
                    },
                ),
            )
        reader.check.assert_not_called()

    def test_caps_cannot_change_during_session(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(p.f, "now", return_value=START + 2000),
        ):
            src, dev = Path(tmp).resolve() / "shop", Path(tmp).resolve() / "device"
            live.capture(src, SHOP, export(START))
            live.enroll(dev, src, SHOP, CAPS)
            reader = a.Reader(src, dev, SHOP)
            self.assertEqual(reader.check(), a.reply("no_match"))
            live.capture(src, SHOP, export(START + 1000, LOW))
            self.assertEqual(reader.check(), a.reply("needs_verification"))
            with p.locked(dev, "agent") as watch:
                watch["caps"][A] -= 10
            self.assertEqual(reader.check(), a.reply("unavailable"))

    def test_current_archive_record_and_cli_are_consistent(self):
        raw = kit.baseline()
        self.assertEqual(q.digest(raw), trial.REVISED_ZIP)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertIsNone(z.testzip())
            self.assertTrue(all(n.endswith((".py", ".md")) for n in z.namelist()))
        for source in ("client", "host"):
            doc = json.loads(
                (q.BASE / (trial.STEM + "-" + source + ".json")).read_bytes()
            )
            self.assertEqual(doc["sha256"], trial.REVISED_ZIP)
            if source == "client":
                self.assertEqual(len(doc["sessions"]), 9)
                self.assertEqual(
                    sum(x["reads"] for x in doc["sessions"]) + doc["device"]["reads"],
                    22,
                )
                self.assertEqual(sum(x["rejected"] for x in doc["sessions"]), 27)
            else:
                self.assertEqual(
                    [doc["tools"], doc["explicit_calls"], doc["model_turns"]], [1, 1, 0]
                )
                self.assertEqual({k: doc[k] for k in trial.EXPECTED}, trial.EXPECTED)
        with tempfile.TemporaryDirectory() as d:
            cwd = Path(d).resolve()
            file = cwd / "공백 + quote ' test.zip"
            file.write_bytes(raw)

            def cli(*args):
                return subprocess.run(
                    [sys.executable, "-I", "-B", str(file), *args],
                    cwd=cwd,
                    check=False,
                    capture_output=True,
                    timeout=10,
                )

            for lang in q.LANGS:
                profile = json.loads(cli("config", "--sample", "--lang", lang).stdout)
                self.assertEqual(
                    profile["mcpServers"]["offerwatch"]["args"],
                    ["-I", "-B", str(file), "serve", "--sample", "--lang", lang],
                )
            self.assertEqual(json.loads(cli("demo").stdout), trial.EXPECTED)
            for argv in (
                ("serve",),
                ("demo", "--source", "shop.db"),
                ("check", "--sample", "--device", "agent.db"),
                ("config", "--source", "s", "--device", "d", "--series", "Cafe"),
            ):
                self.assertNotEqual(cli(*argv).returncode, 0)
            self.assertEqual(list(cwd.iterdir()), [file])

    def test_current_tool_surface_matches_all_native_choices(self):
        corpus = q.rows()
        for arm, rev, i, request in native.tasks():
            if arm != "local":
                continue
            lang = corpus[i]["lang"]
            rpc = a.tool(lang)
            actual = request["tools"][3 if rev else 1]["function"]
            self.assertEqual(
                actual,
                {
                    "name": rpc["name"],
                    "description": rpc["description"],
                    "parameters": rpc["inputSchema"],
                },
            )

    def test_shortcuts_never_execute_the_quoted_arm(self):
        out = {
            "calls": [{"name": q.TITLE, "valid": True}],
            "text": False,
            "stop": "tool_calls",
        }
        with patch.object(
            trial, "dispatch", side_effect=lambda lang, count: count
        ) as dispatch:
            entry = trial.run([out] * 18, revised=True)
        self.assertEqual(
            entry["summary"]["quoted"],
            {"attempted": 9, "any_tool": 9, "responses": 0, "selected": 9},
        )
        self.assertEqual(
            [call.args for call in dispatch.call_args_list],
            [(lang, 3) for lang in q.LANGS],
        )
