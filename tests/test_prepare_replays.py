"""Offline fixture setup must not depend on, replace, or delete user copies."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from tools.prepare_replays import prepared


class PreparedTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.folder = self.root / "artifacts"
        self.path = self.folder / "test.zip"

    def run_with_inputs(self):
        return prepared(self.root, lambda: [("test.zip", b"sample")])

    def test_cleanup_on_failure(self):
        with self.assertRaisesRegex(RuntimeError, "abort"), self.run_with_inputs():
            self.assertEqual(self.path.read_bytes(), b"sample")
            raise RuntimeError("abort")
        self.assertFalse(self.folder.exists())

    def test_existing_inputs_preserved(self):
        self.folder.mkdir()
        self.path.write_bytes(b"sample")
        with self.run_with_inputs():
            pass
        self.assertEqual(self.path.read_bytes(), b"sample")
        self.path.write_bytes(b"local")
        with self.assertRaises(ValueError), self.run_with_inputs():
            self.fail("different input accepted")
        self.assertEqual(self.path.read_bytes(), b"local")

    def test_changed_input_preserved(self):
        with self.run_with_inputs():
            self.path.write_bytes(b"new")
        self.assertEqual(self.path.read_bytes(), b"new")

    def test_reject_symlink_and_clean_partial_build(self):
        self.folder.mkdir()
        (self.folder / "other.zip").symlink_to(self.path)
        entries = [("test.zip", b"sample"), ("other.zip", b"sample")]
        with self.assertRaises(ValueError), prepared(self.root, lambda: entries):
            self.fail("symlink accepted")
        self.assertFalse(self.path.exists())
        self.assertTrue((self.folder / "other.zip").is_symlink())

    def test_reject_symlinked_directory_and_unsafe_names(self):
        self.folder.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError), self.run_with_inputs():
            self.fail("symlinked directory accepted")
        self.folder.unlink()
        with (
            self.assertRaises(ValueError),
            prepared(self.root, lambda: [("../test.zip", b"")]),
        ):
            self.fail("unsafe name accepted")
        self.assertFalse((self.root / "test.zip").exists())
