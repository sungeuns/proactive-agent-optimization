"""Check the extracted trial plugin and all 3-by-3 component masks."""

import io
import shutil
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools import lantern_board_digest as digest
from tools import lantern_islands_plugin as plugin
from tools.lantern_islands import WARNING

PROBE = Path(__file__).with_name("lantern_islands_guards.php").resolve()
LOCAL = PROBE.parents[1] / "artifacts/woo/runtime/usr"


def reference(graph):
    """Transitive closure on six vertices, independent of PHP's work list."""
    reachable = [1 << i for i in range(6)]
    for edge in range(9):
        if graph & (1 << edge):
            coupon, product = divmod(edge, 3)
            product += 3
            reachable[coupon] |= 1 << product
            reachable[product] |= 1 << coupon
    for middle in range(6):
        for vertex in range(6):
            if reachable[vertex] & (1 << middle):
                reachable[vertex] |= reachable[middle]
    for failed in range(64):
        yield str(
            sum(
                1 << i
                for i in range(3)
                if reachable[i] & 0b111000 and not reachable[i] & failed
            )
        )


class IslandsPlugin(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for php, env in (
            (
                LOCAL / "bin/php8.5",
                {"LD_LIBRARY_PATH": str(LOCAL / "lib/x86_64-linux-gnu")},
            ),
            (shutil.which("php"), {}),
        ):
            if not php or not Path(php).is_file():
                continue
            cli = [str(php), "-n"]
            probe = subprocess.run(
                cli
                + [
                    "-r",
                    "exit(PHP_VERSION_ID >= 80200 && PHP_INT_SIZE === 8 ? 0 : 1);",
                ],
                capture_output=True,
                check=False,
                env=env,
                timeout=5,
            )
            if probe.returncode == 0:
                cls.cli = cli
                cls.env = env
                break
        else:
            raise unittest.SkipTest(
                "No 64-bit PHP 8.2+ CLI for isolated Islands plugin tests"
            )
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.script = Path(tmp.name) / PROBE.name
        shutil.copyfile(PROBE, cls.script)
        with zipfile.ZipFile(io.BytesIO(plugin.package())) as archive:
            if archive.testzip() or sorted(archive.namelist()) != [
                f"{plugin.NAME}/{name}"
                for name in ("base.php", plugin.NAME + ".php", "readme.txt")
            ]:
                raise ValueError("Unexpected plugin files")
            archive.extractall(tmp.name)

    def run_php(self, mode):
        result = subprocess.run(
            [*self.cli, str(self.script), mode],
            capture_output=True,
            check=False,
            encoding="utf-8",
            env=self.env,
            timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout[:1000])
        self.assertEqual(result.stderr, "")
        return result.stdout

    def test_512_graphs_times_64_failure_sets(self):
        actual = self.run_php("graphs")
        self.assertEqual(len(actual), 512 * 64)
        for graph in range(512):
            self.assertEqual(
                actual[graph * 64 : (graph + 1) * 64],
                "".join(reference(graph)),
                f"Graph {graph}",
            )

    def test_approved_positive_canonical_ids(self):
        self.assertEqual(self.run_php("members"), "")

    def test_only_anonymous_page_requests(self):
        html = self.run_php("requests")
        self.assertEqual(digest.parse(html).validate(), 3)

    def test_index_policy_site_settings_and_time(self):
        self.assertEqual(self.run_php("binding"), "")

    def test_invalid_rebuild_removes_prior_approval(self):
        self.assertEqual(self.run_php("rebuild"), "")

    def test_unknown_scope_disables_everything(self):
        self.assertEqual(self.run_php("scope"), "")

    def test_metadata_bounds_before_value_reads(self):
        self.assertEqual(self.run_php("aggregate"), "")

    def test_holds_component_and_recovers(self):
        expected = digest.Digest(
            (digest.b.Board("SALE0003", 1800000180, ((23, "TEA-3"),), True),)
        )
        self.assertEqual(
            self.run_php("partial"), WARNING + expected.render(public=True)
        )

    def test_only_unchanged_expiries_retire(self):
        self.assertEqual(self.run_php("retire"), "")


if __name__ == "__main__":
    unittest.main()
