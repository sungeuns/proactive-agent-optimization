"""No account, network, Git changes, real clock waits, or tokens are used."""

import io
import json
import subprocess
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from tools import publish_pages as p

SHA = "a" * 40
OTHER = "b" * 40
REPO = {
    "full_name": p.REPO,
    "private": False,
    "visibility": "public",
    "has_pages": False,
    "default_branch": "main",
}
HEAD = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": SHA}}
SITE = {
    "source": p.SOURCE,
    "public": True,
    "html_url": p.SITE,
    "build_type": "legacy",
    "status": "built",
}
BUILD = {"commit": SHA, "status": "built"}
FILES = {"index.html": b"Home", "lab.html": b"Lab"}


def result(code=0, data=b""):
    return subprocess.CompletedProcess([], code, data, b"untrusted output")


class Publish(unittest.TestCase):
    def setUp(self):
        # Even new code paths must not spawn a child or open a socket.
        self.run_cmd = self.patch(p, "run")
        self.run_cmd.side_effect = AssertionError("unexpected command")
        self.connect = self.patch(p, "HTTPSConnection")
        self.sleep = self.patch(p.time, "sleep")
        self.enterContext(redirect_stdout(io.StringIO()))

    def patch(self, module, attr, **kw):
        return self.enterContext(patch.object(module, attr, **kw))

    def test_check_or_default_never_publishes(self):
        local = self.patch(p, "local", return_value=(SHA, FILES))
        remote = self.patch(p, "publish")
        for args in ([], ["--check"]):
            self.assertEqual(p.main(args), 0)
            local.assert_called_with(False)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            p.main(["--p"])
        remote.assert_not_called()
        self.connect.assert_not_called()

    def test_real_archives_offline(self):
        files = p.documents()
        self.assertEqual(tuple(files), p.FILES)
        self.assertIn(b"offerwatch.json", files["index.html"])
        self.assertIn(b"spec/0.2/index.html#merchant", files["index.html"])
        self.assertIn(b"spec/0.2/index.html#agent", files["index.html"])
        self.assertIn(b"spec/0.2/index.html#check", files["index.html"])
        for key in p.offerwatch_profile.PAGES:
            self.assertTrue(files[key])
        for key in (*p.offerwatch_sdk.PAGES, "sdk.html", "sdk.js", "sdk.css"):
            self.assertTrue(files[key])
        for key in (*p.offerwatch_push.PAGES, "push.html", "push.js", "push.css", "push.openapi.json"):
            self.assertTrue(files[key])
        self.assertIn(b"caret.svg", files["home.css"])
        self.assertIn(b"renew-margin.ko.html", files["index.html"])
        self.assertIn(b"renew-correct.ko.html", files["index.html"])
        self.assertIn(b"renew-fold.ko.html", files["index.html"])
        self.assertIn(b"markup.ko.html", files["index.html"])
        self.assertIn(b"markup-channel.ko.html#check", files["index.html"])
        self.assertIn(b"markup-shape.ko.html#themes", files["index.html"])
        self.assertIn(b"markup-origin.ko.html", files["index.html"])
        self.assertIn(b"markup-origin.ko.html", files["markup-shape.ko.html"])
        for entry in ("index.html", "markup-origin.ko.html"):
            self.assertIn(b"markup-flight.ko.html", files[entry])
        for asset in (
            "markup-flight.css",
            "markup-flight.js",
            "markup-flight-data.js",
            "markup-flight-arrivals.js",
            "markup-queue.css",
            "markup-queue.js",
            "markup-queue-data.js",
            "downloads/offerwatch_flight.js",
        ):
            self.assertIn(asset.encode(), files["markup-flight.ko.html"])
            self.assertTrue(files[asset])
        for part in ("markup-origin.css", "markup-origin.js", "markup-origin-data.js"):
            self.assertIn(part.encode(), files["markup-origin.ko.html"])
            self.assertTrue(files[part])
        for part in (
            "markup.js",
            "markup-rate.js",
            "markup-live.js",
            "markup-channel.ko.html",
            "markup.css",
            "markup-trial.js",
            "downloads/offerwatch_compare.js",
            "downloads/offerwatch_rate.py",
        ):
            self.assertIn(part.encode(), files["markup.ko.html"])
            self.assertTrue(files[part])
        for part in (
            "markup-channel.css",
            "markup-channel.js",
            "markup-channel-data.js",
            "markup-shape.ko.html",
        ):
            self.assertIn(part.encode(), files["markup-channel.ko.html"])
            self.assertTrue(files[part])
        for part in (
            "markup-shape.css",
            "markup-shape.js",
            "markup-shape-data.js",
            "markup-theme.css",
            "markup-theme.js",
            "markup-theme-data.js",
            "markup-wire.css",
            "markup-wire.js",
            "markup-wire-data.js",
        ):
            self.assertIn(part.encode(), files["markup-shape.ko.html"])
            self.assertTrue(files[part])
        for part in (
            "renew-fold.js",
            "renew-fold.css",
            "downloads/OfferWatch-Fold.zip",
            "renew-proof.js",
            "renew-proof-records.js",
            "renew-proof.css",
            "downloads/offerwatch_proof.py",
        ):
            self.assertIn(part.encode(), files["renew-fold.ko.html"])
        self.assertTrue(files["downloads/OfferWatch-Fold.zip"].startswith(b"PK"))
        for part in (
            "renew-correct.js",
            "renew-correct-records.js",
            "renew-correct.css",
            "downloads/offerwatch_clear.py",
        ):
            self.assertIn(part.encode(), files["renew-correct.ko.html"])
            self.assertTrue(files[part])
        for part in (
            "renew-margin.js",
            "renew-margin.css",
            "downloads/offerwatch_margin.py",
        ):
            self.assertIn(part.encode(), files["renew-margin.ko.html"])
            self.assertTrue(files[part])
        for name in ("OfferWatch-Sift.zip", "offerwatch-sift-skill.zip"):
            self.assertIn(("downloads/" + name).encode(), files["renew-sift.ko.html"])
            self.assertTrue(files["downloads/" + name].startswith(b"PK"))
        for key in ("caret.svg", "site.css", "page.js", "engine.js", "panels.js"):
            self.assertTrue(files[key])

    def test_dirty_or_wrong_branch_fails_before_access(self):
        self.patch(p, "check_origin", return_value=True)
        git = self.patch(p, "git")
        for state in ([b"dev"], [b"main", SHA.encode(), b" M index.html"]):
            git.side_effect = state
            with self.assertRaises(p.PublishError):
                p.local(True)

    def test_exact_commit_matches_downloads(self):
        self.patch(p, "check_origin", return_value=True)
        self.patch(p, "documents", return_value=FILES)
        git = self.patch(p, "git")
        tree = b"100644 blob test\tdocs/.nojekyll\0"
        git.side_effect = [b"main", SHA.encode(), b"", tree, *FILES.values()]
        self.assertEqual(p.local(True), (SHA, FILES))
        for blob, data in (
            (tree, b"different"),
            (tree + b"120000 blob test\tdocs/link\0", b""),
            (tree + b"100644 blob test\tprivate/test\0", b""),
        ):
            git.side_effect = [b"main", SHA.encode(), b"", blob, data]
            with self.assertRaises(p.PublishError):
                p.local(True)

    def test_origin_and_rewrites(self):
        git = self.patch(p, "git")
        url = p.REMOTE.encode()
        self.run_cmd.side_effect = None
        self.run_cmd.return_value = result(1)
        git.side_effect = [b"origin", url, url]
        self.assertTrue(p.check_origin())
        for wrong in (b"other.git", url + b"\n" + url):
            git.side_effect = [b"origin", url, wrong]
            with self.assertRaises(p.PublishError):
                p.check_origin()
        self.run_cmd.return_value = result(
            0, b"url.other.pushinsteadof\nhttps://github.com/\0"
        )
        with self.assertRaises(p.PublishError):
            p.check_origin()

    def test_repo_read_failures_never_write(self):
        account = result(0, b'HTTP/2.0 200 OK\n\n{"login":"sungeuns"}')
        for status in (401, 403, 404, 422, 503):
            self.run_cmd.reset_mock()
            self.run_cmd.side_effect = [
                account,
                result(1, f"HTTP/2.0 {status} Error\n\nuntrusted output".encode()),
            ]
            with self.assertRaises(p.PublishError) as exc:
                p.publish(SHA, FILES)
            self.assertNotIn("untrusted", str(exc.exception))
            self.assertEqual(self.run_cmd.call_count, 2)
            self.assertTrue(all("GET" in c.args for c in self.run_cmd.call_args_list))
            self.sleep.assert_not_called()

    def test_api_only_accepts_pages_write(self):
        for path, body in (
            (p.API, {"private": False}),
            ("user/repos", {"name": p.NAME}),
            (p.PAGES, {"source": {"branch": "main", "path": "/"}}),
        ):
            with self.assertRaises(p.PublishError):
                p.api(path, body)
        self.run_cmd.assert_not_called()
        self.run_cmd.side_effect = None
        self.run_cmd.return_value = result(
            0, b'HTTP/2.0 201 Created\r\nHeader: x\r\n\r\n{"id":1}'
        )
        self.assertEqual(p.api(p.PAGES, p.CONFIG), {"id": 1})
        self.assertEqual(json.loads(self.run_cmd.call_args.kwargs["data"]), p.CONFIG)
        self.assertIn("POST", self.run_cmd.call_args.args)

    def test_user_mismatch_or_wrong_repository(self):
        api = self.patch(p, "api")
        api.return_value = {"login": "elsewhere"}
        with self.assertRaises(p.PublishError):
            p.publish(SHA, FILES)
        for invalid in (
            {"private": True},
            {"visibility": "private"},
            {"visibility": "internal"},
            {"default_branch": "other"},
            {"full_name": "elsewhere/repo"},
            {"fork": True},
            {"archived": True},
            {"has_pages": None},
        ):
            api.reset_mock()
            api.side_effect = [{"login": p.OWNER}, REPO | invalid]
            with self.assertRaises(p.PublishError):
                p.publish(SHA, FILES)
            self.assertEqual(api.call_count, 2)
            self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))

    def test_first_pages_publication_only(self):
        api = self.patch(p, "api", side_effect=[{"login": p.OWNER}, REPO, HEAD, SITE])
        wait = self.patch(p, "wait_for_site")
        p.publish(SHA, FILES)
        self.assertEqual(
            [c.args for c in api.call_args_list],
            [
                ("user",),
                (p.API,),
                (p.MAIN,),
                (
                    p.PAGES,
                    {
                        "source": {"branch": "main", "path": "/docs"},
                        "build_type": "legacy",
                    },
                ),
            ],
        )
        wait.assert_called_once_with(SHA, FILES)
        self.run_cmd.assert_not_called()

    def test_completed_rerun_only_verifies(self):
        api = self.patch(
            p,
            "api",
            side_effect=[{"login": p.OWNER}, REPO | {"has_pages": True}, HEAD, SITE],
        )
        wait = self.patch(p, "wait_for_site")
        p.publish(SHA, FILES)
        self.assertTrue(all(len(q.args) == 1 for q in api.call_args_list))
        wait.assert_called_once_with(SHA, FILES)

    def test_unrelated_unknown_or_missing_main_stops(self):
        api = self.patch(p, "api")
        for head in (
            HEAD | {"ref": "refs/heads/other"},
            {},
            p.Temporary(),
            HEAD | {"object": {"type": "commit", "sha": OTHER}},
        ):
            api.reset_mock()
            api.side_effect = [{"login": p.OWNER}, REPO, head]
            with self.assertRaises(p.PublishError):
                p.publish(SHA, FILES)
            self.assertEqual(api.call_count, 3)
            self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))

    def test_unknown_or_other_pages_source_is_preserved(self):
        api = self.patch(p, "api")
        for invalid in (
            p.PublishError(),
            SITE | {"source": {"branch": "other", "path": "/"}},
            SITE | {"build_type": "workflow"},
            SITE | {"cname": "custom.example"},
            SITE | {"public": False},
        ):
            api.reset_mock()
            api.side_effect = [
                {"login": p.OWNER},
                REPO | {"has_pages": True},
                HEAD,
                invalid,
            ]
            with self.assertRaises(p.PublishError):
                p.publish(SHA, FILES)
            self.assertEqual(api.call_count, 4)
            self.assertTrue(all(len(c.args) == 1 for c in api.call_args_list))

    def test_visibility_change_or_repo_read_error_never_reports_success(self):
        api = self.patch(p, "api")
        self.patch(p, "visible", return_value=True)
        for invalid in (
            p.Temporary(),
            REPO | {"private": True},
            REPO | {"visibility": "private"},
        ):
            api.side_effect = [BUILD, SITE, invalid]
            with self.assertRaises(p.PublishError):
                p.wait_for_site(SHA, FILES, attempts=2)
            self.sleep.assert_not_called()

    def test_pending_pages_status_retried(self):
        self.patch(p, "remote_tip", return_value=SHA)
        self.patch(
            p,
            "api",
            side_effect=[
                BUILD,
                SITE | {"status": "building"},
                BUILD,
                SITE,
                REPO | {"has_pages": True},
            ],
        )
        visible = self.patch(p, "visible", return_value=True)
        p.wait_for_site(SHA, FILES, attempts=2)
        self.sleep.assert_called_once_with(15)
        visible.assert_called_once()

    def test_https_content_and_http_status(self):
        conn = self.connect.return_value
        resp = conn.getresponse.return_value
        for status, payload in (
            (302, b"Home"),
            (404, b"Home"),
            (200, b"stale"),
            (200, b"Home!"),
        ):
            resp.status = status
            resp.read.return_value = payload
            self.assertFalse(p.visible(SHA, FILES))
        resp.read.side_effect = list(FILES.values())
        self.assertTrue(p.visible(SHA, FILES))
        self.assertEqual(
            conn.request.call_args.args[:2],
            ("GET", f"/{p.NAME}/lab.html?revision={SHA}"),
        )
        self.assertEqual(conn.close.call_count, 6)

    def test_wait_retries_old_build_and_cache(self):
        self.patch(p, "remote_tip", return_value=SHA)
        self.patch(
            p,
            "api",
            side_effect=[
                p.Temporary(),
                None,
                BUILD | {"commit": OTHER},
                BUILD | {"status": "building"},
                BUILD,
                SITE,
                BUILD,
                SITE,
                REPO | {"has_pages": True},
            ],
        )
        seen = self.patch(p, "visible", side_effect=[False, True])
        p.wait_for_site(SHA, FILES, attempts=6)
        self.assertEqual(self.sleep.call_count, 5)
        self.assertEqual(seen.call_count, 2)

    def test_wrong_sha_stale_or_failed_build_never_succeeds(self):
        api = self.patch(p, "api")
        self.patch(p, "remote_tip", return_value=OTHER)
        self.patch(p, "visible", return_value=True)
        for events in (
            [BUILD | {"commit": OTHER}],
            [BUILD | {"status": "errored"}],
            [BUILD, SITE, REPO | {"has_pages": True}],
        ):
            api.side_effect = events
            with self.assertRaises(p.PublishError):
                p.wait_for_site(SHA, FILES, attempts=1)
