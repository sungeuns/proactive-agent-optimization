"""One seller reply applied concurrently on two separate private devices."""

import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from optional import lantern_latch_pulse_tail_kit as kit


class Pair(unittest.TestCase):
    def test_separate_catalog_and_private_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / kit.NAME
            binary.write_bytes(kit.build())
            store, one, two = folders = [root / x for x in ("store", "one", "two")]
            for directory in folders:
                directory.mkdir()

            def run(folder, *args):
                return subprocess.check_output(
                    [sys.executable, "-I", "-B", str(binary), *args],
                    cwd=folder,
                    timeout=10,
                    stdin=subprocess.DEVNULL,
                )

            with zipfile.ZipFile(binary) as z:
                for n in range(1, 6):
                    name = f"day{n}.csv"
                    (store / name).write_bytes(z.read("example/" + name))
                (one / "budgets.json").write_bytes(z.read("example/budgets.json"))
                (two / "budgets.json").write_bytes(b'{"BOOK":98000,"TEA":105000}')
            for agent in (one, two):
                (agent / "day1.csv").write_bytes((store / "day1.csv").read_bytes())
                msg = run(
                    agent,
                    "enroll",
                    "--series",
                    "Example",
                    "--seq",
                    "1",
                    "device.db",
                    "budgets.json",
                    "day1.csv",
                )
                self.assertEqual(json.loads(msg)["status"], "enrolled")
            for after, t, size in ((1, 4, 421), (4, 5, 413)):
                files = [f"day{n}.csv" for n in range(after, t + 1)]
                raw = run(
                    store,
                    "answer",
                    "--series",
                    "Example",
                    "--after",
                    str(after),
                    *files,
                )
                self.assertEqual(len(raw), size)
                for agent in (one, two):
                    (agent / "reply.json").write_bytes(raw)

                    def apply_reply(_, agent=agent, t=t):
                        return json.loads(
                            run(
                                agent,
                                "review",
                                "--through",
                                str(t),
                                "device.db",
                                "reply.json",
                            )
                        )

                    with concurrent.futures.ThreadPoolExecutor(4) as pool:
                        replies = list(pool.map(apply_reply, range(4)))
                    self.assertEqual(
                        sorted(r["status"] for r in replies),
                        ["duplicate"] * 3 + ["updated"],
                    )
                    status = json.loads(run(agent, "status", "device.db"))
                    wanted = (
                        ({"BAG": 2, "BOOK": 3} if t == 4 else {"MUG": 5})
                        if agent == one
                        else {}
                    )
                    self.assertEqual(
                        {key: v["origin"] for key, v in status["pending"].items()},
                        wanted,
                    )
                    self.assertFalse(status["may_display"] or status["sent"])
            self.assertEqual(
                sorted(p.name for p in store.iterdir()),
                [f"day{n}.csv" for n in range(1, 6)],
            )
            for agent in (one, two):
                self.assertEqual(
                    json.loads(run(agent, "withdraw", "device.db"))["status"],
                    "withdrawn",
                )
