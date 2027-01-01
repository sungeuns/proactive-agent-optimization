"""Validate shipped files and isolated host evidence without a local OpenClaw service."""

import json
import sys
import tempfile
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from optional import catch_renew_sift_skill as skill


class SiftSkill(TestCase):
    def test_only_two_workspace_files(self):
        self.assertEqual(skill.OUT.read_bytes(), skill.bundle())
        with ZipFile(skill.OUT) as z:
            self.assertIsNone(z.testzip())
            self.assertEqual(
                z.namelist(),
                ["offerwatch-sift/OfferWatch-Sift.zip", "offerwatch-sift/SKILL.md"],
            )
            self.assertEqual(
                z.read("offerwatch-sift/SKILL.md"), skill.SKILL.read_bytes()
            )
            self.assertEqual(
                z.read("offerwatch-sift/OfferWatch-Sift.zip"),
                skill.kit.OUT.read_bytes(),
            )

    def test_default_is_offline(self):
        self.assertEqual(sha256(skill.REPORT.read_bytes()).hexdigest(), skill.PIN)
        with (
            patch.object(skill, "installed", side_effect=AssertionError),
            patch.object(skill.subprocess, "run", side_effect=AssertionError),
            patch.object(sys, "argv", ["sift-skill"]),
            redirect_stdout(StringIO()),
        ):
            skill.main()

    def test_incorrect_measurement_rejected(self):
        for change in (
            lambda r: r.update(model_calls=1),
            lambda r: r.update(live_gateway=True),
            lambda r: r["interfaces"].append("eth0"),
            lambda r: r["discovery"].update(dispatch=True),
            lambda r: r["execution"].update(tool_sha256="0" * 64),
            lambda r: r["execution"]["observed"].update(shown=False),
            lambda r: r["controls"].update(missing_zip_exit=0),
            lambda r: r["controls"].update(disabled_selection_blocked=False),
        ):
            record = json.loads(skill.REPORT.read_bytes())
            change(record)
            with self.assertRaises(ValueError):
                skill.verify(record)

    def test_only_readonly_inputs_and_disposable_home(self):
        with tempfile.TemporaryDirectory() as folder:
            package = Path(folder)
            (package / "package.json").write_text(
                json.dumps({"name": "openclaw", "version": skill.VERSION})
            )
            with (
                patch.object(
                    skill, "installed", side_effect=lambda name: package / name
                ),
                patch.object(skill.subprocess, "run") as run,
            ):
                run.return_value.stdout = skill.REPORT.read_bytes()
                skill.measure()
                args = run.call_args.args[0]
                self.assertIn("--unshare-all", args)
                self.assertIn("--clearenv", args)
                self.assertNotIn("--bind", args)
                self.assertEqual(run.call_args.kwargs["env"], {})
                mounts = {
                    args[i + 2]: args[i + 1]
                    for i, v in enumerate(args)
                    if v == "--ro-bind"
                }
                self.assertEqual(
                    mounts,
                    {
                        "/usr": "/usr",
                        "/lab/node": package / "node",
                        "/lab/openclaw": package,
                        "/lab/worker.cjs": skill.WORKER,
                        "/lab/skill.zip": skill.OUT,
                    },
                )
                env = {
                    args[i + 1]: args[i + 2]
                    for i, v in enumerate(args)
                    if v == "--setenv"
                }
                self.assertEqual(env["HOME"], "/tmp/home")
                self.assertEqual(env["OPENCLAW_STATE_DIR"], "/tmp/state")
                self.assertEqual(env["OPENCLAW_CONFIG_PATH"], "/tmp/config.json")
