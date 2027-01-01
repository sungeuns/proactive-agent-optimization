"""Offline checks for a metadata-only Codex exchange and an independent CLI demo."""

import io
import json
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from optional import skill_codex as lab


def entry():
    return {
        "name": lab.NAME,
        "scope": "repo",
        "enabled": True,
        "path": "/example/SKILL.md",
        "description": "가격 알림",
    }


def response():
    return {
        "data": [
            {"cwd": cwd, "skills": [entry()] if label == "root" else [], "errors": []}
            for label, cwd in lab.CWD.items()
        ]
    }


class SkillCodex(unittest.TestCase):
    def test_target_only(self):
        data = response()
        data["data"][0]["skills"].append({"name": "other-skill"})
        data["data"][1]["errors"].append({"path": "private input"})
        result = lab.summarize(data, Path("/example/SKILL.md"), "가격 알림")
        self.assertEqual(result["root"], {"enabled_repo": True, "errors": 0})
        self.assertEqual(result["nested"], {"enabled_repo": False, "errors": 1})
        self.assertNotIn("/", json.dumps(result))
        self.assertNotIn("other-skill", json.dumps(result))
        self.assertNotIn("private input", json.dumps(result))

    def test_bad_discovery_is_not_counted(self):
        for changes in (
            {"enabled": False},
            {"scope": "user"},
            {"description": "wrong"},
            {"path": "other"},
        ):
            data = response()
            data["data"][0]["skills"][0].update(changes)
            with self.assertRaises(ValueError):
                lab.summarize(data, Path("/example/SKILL.md"), "가격 알림")
        data = response()
        data["data"][0]["skills"].append(entry())
        with self.assertRaises(ValueError):
            lab.summarize(data, Path("/example/SKILL.md"), "가격 알림")
        with self.assertRaises(ValueError):
            lab.summarize({"data": []}, Path("/example/SKILL.md"), "가격 알림")

    def test_ignore_notifications_and_reject_other_methods(self):
        process = SimpleNamespace(
            stdin=io.StringIO(),
            stdout=io.StringIO(
                '{"method":"skills/changed"}\n{"id":1,"result":{"data":[]}}\n'
            ),
        )
        result = lab.exchange(process, "skills/list", 1, forceReload=True)
        self.assertEqual(result, {"data": []})
        self.assertTrue(json.loads(process.stdin.getvalue())["params"]["forceReload"])
        for method in ("thread/start", "turn/start", "skills/config/write"):
            with self.assertRaises(ValueError):
                lab.exchange(process, method, 2)
        self.assertEqual(len(process.stdin.getvalue().splitlines()), 1)
        process.stdout = io.StringIO('{"id":2,"error":{}}\n')
        with self.assertRaises(ValueError):
            lab.exchange(process, "skills/list", 2)

    def test_namespace_is_required(self):
        command = lab.command("/usr/bin/bwrap", "/fixture/codex")
        for option in (
            "--clearenv",
            "--unshare-net",
            "--unshare-ipc",
            "--unshare-pid",
            "--die-with-parent",
        ):
            self.assertIn(option, command)
        self.assertNotIn("--bind", command)
        self.assertEqual(command.count("--ro-bind"), 3 + len(lab.FILES))
        with (
            patch.object(lab.shutil, "which", return_value=None),
            self.assertRaises(ValueError),
        ):
            lab.measure()

    def test_saved_matrix_and_rejected_corruption(self):
        raw = lab.REPORT.read_bytes()
        self.assertNotIn(b"/", raw)
        saved = json.loads(raw)
        lab.verify(saved)
        self.assertEqual(len(saved["phases"]), 6)
        self.assertEqual(
            sum(
                row["enabled_repo"]
                for phase in saved["phases"].values()
                for row in phase.values()
            ),
            3,
        )
        for path, value in (
            (("phases", "ordinary", "root", "enabled_repo"), True),
            (("phases", "invalid", "nested", "errors"), 0),
            (("phases", "installed", "other", "enabled_repo"), True),
            (("manual_demo", "sent"), 1),
            (("manual_demo", "total_krw"), 80000),
        ):
            data = target = json.loads(raw)
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
            with self.assertRaises(ValueError):
                lab.verify(data)


if __name__ == "__main__":
    unittest.main()
