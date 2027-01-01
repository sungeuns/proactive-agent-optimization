"""Check the packaged fixture and the exact sources used for screen observations."""

import hashlib
import io
import json
import unittest
import zipfile
from unittest.mock import patch

from optional import catch_renew_shelf_kit as kit

INPUTS = {
    "optional/catch_renew_card_run.sh": "7afc8f030539cd35e4ff4816f72a2c6475f6b4980cac84545818a5e9b8f4d039",
    "optional/catch_renew_card_live.py": "280dc4b8b26c1c39423c0da5d242401c8627f9c899fb002a42f8c5b582f57f20",
    "optional/catch_renew_card.js": "c161ded71b832c4f06e4f20e24e6691fc802039d463c2904a45661269d657e7f",
    "optional/catch_renew_wake.php": "325ec15dec2bee7031f4538183a69211ceeb8dc526afabcbd0e6616ede46318d",
    "optional/catch_renew_wake_live.py": "f1c051a202ea8e9f5af665208c5ec8d6433bcda43479dc240c1bc4d39b1d1261",
    "optional/catch_renew_shelf_live.py": "cab42de47387f01d7cf587206bc9c93d3e9f202c825c67eb94b9af483a00897a",
    "optional/catch_renew_shelf_run.sh": "878156009b8218ff8f2b409cae4d2ebe307296c30a98bbeaebc3a5b0af0e8776",
    "optional/catch_renew_native.php": "bf262aefadc0cdc1029d6ed46bf544edb10bbc6e6a9ea0e559bf0cabe939985e",
    "optional/catch_renew_native_wire.py": "2ae4e70f3230bb3059cc5a2bbe1ec150b3d5982f126e6706cf400c8d75f619b3",
    "optional/catch_renew_quote_wire.py": "9487f71da0a969d27ea734883001ae084f2f83dc99fa0472ddd8c16ab2a7baec",
    "optional/catch_renew_relabel.py": "219ef2f982b96f0608a20034fd11b657df0e5323e1514d41272ffa1887d78761",
    "optional/native_display.py": "492fbf5cb12a56a9f75cb020e924b29f588c1b632e0ccf6bee8d139f80de21e0",
    "tools/offerwatch_renew_wake.js": "b3f1657f7e902f6aa136ddd87f89803c9ea1aca65074ef325bd1f1d4aba03fd1",
    "examples/renew-shelf/render.js": "4a267a20f95bbd5fc3f197c82ac88f34ad974abe11c4b238a908d089980619e9",
    "examples/renew-shelf/worker.js": "f882aa6445d481d4f761d35edaae2476836ba5bb8d54721a0c6726c487bf3134",
    "examples/renew-shelf/manifest.json": "19b09da089cc149163536770a43f00e0a02caf1aa7ce62da74d79f9cf85b6fb7",
}


class ShelfKit(unittest.TestCase):
    def test_lab_revision(self):
        for path, digest in INPUTS.items():
            with self.subTest(source=path):
                self.assertEqual(
                    hashlib.sha256((kit.ROOT / path).read_bytes()).hexdigest(), digest
                )

    def test_offline(self):
        raw = kit.bundle()
        self.assertEqual(kit.check(raw), hashlib.sha256(raw).hexdigest())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(len(z.namelist()), 9)
            for k, src in kit.SOURCES.items():
                self.assertEqual(z.read(k), (kit.ROOT / src).read_bytes())
            manifest = json.loads(z.read("manifest.json"))
            self.assertEqual(manifest["background"]["service_worker"], "worker.js")
            self.assertEqual(manifest["action"]["default_popup"], "popup.html")
            for file in z.namelist():
                if file.endswith((".js", ".html", ".css")):
                    self.assertNotRegex(
                        z.read(file).decode(),
                        r"\b(fetch|XMLHttpRequest|WebSocket|sendBeacon|EventSource)\b|127\.0\.0\.1|onInstalled",
                    )
        with self.assertRaises(ValueError):
            kit.check(raw + b"junk")

    def test_reject_extra_network_permissions_and_duplicate(self):
        with zipfile.ZipFile(io.BytesIO(kit.bundle())) as z:
            files = {k: z.read(k) for k in z.namelist()}
        for key in ("host_permissions", "optional_permissions", "content_scripts"):
            manifest = json.loads(files["manifest.json"])
            manifest[key] = ["<all_urls>"]
            patched = kit._zip(files | {"manifest.json": json.dumps(manifest).encode()})
            with (
                patch.object(kit, "bundle", return_value=patched),
                self.assertRaises(ValueError),
            ):
                kit.check(patched)
        buf = io.BytesIO(kit.bundle())
        with self.assertWarns(UserWarning), zipfile.ZipFile(buf, "a") as z:
            z.writestr("worker.js", b"")
        with self.assertRaises(ValueError):
            kit.check(buf.getvalue())
