"""Check the short entry pages and their long-form indexes offline."""

import re
import unittest

from optional import launch_paths as paths


def navigation(name):
    """Read the page and its links in Markdown source order."""
    body = (paths.ROOT / name).read_bytes()
    links = [url for url, _, _ in paths.refs(name, body)]
    return body, links


class LatchEntry(unittest.TestCase):
    def test_seller_and_agent_routes_before_the_archive(self):
        for name in (paths.EN, paths.KO):
            with self.subTest(name=name):
                body, _ = navigation(name)
                intro, disclosure, _ = body.partition(b"<details>")
                self.assertTrue(disclosure)
                exercises = [
                    url for url, _, _ in paths.refs(name, intro)
                    if url.startswith(("docs/", "pilot/")) and url != paths.WEB
                ]
                self.assertEqual(exercises, [
                    "docs/renew-roundtrip.ko.html#shop",
                    "docs/renew-roundtrip.ko.html",
                    "pilot/renew-roundtrip.ko.md",
                ])

    def test_first_steps_in_both_languages(self):
        for name, other in ((paths.EN, paths.KO), (paths.KO, paths.EN)):
            with self.subTest(name=name):
                body, links = navigation(name)
                first_steps = {
                    other,
                    name.replace("README", "RESEARCH"),
                    paths.WEB,
                    paths.LAUNCH,
                    "docs/lantern-latch.ko.html",
                    "docs/lantern-latch-feed.ko.html",
                    "research/lantern-latch-feed.ko.md",
                }
                site = "https://sungeuns.github.io/proactive-agent-optimization/"
                lang = "en" if name == paths.EN else "ko"
                profile = site + "spec/0.2/?lang=" + lang
                guides = {
                    site + ("?lang=en" if lang == "en" else ""),
                    site + "?lang=" + lang + "#quickstart",
                    site + "sdk.html?lang=" + lang,
                    site + "push.html?lang=" + lang,
                    site + "downloads/OfferWatch-0.2.0.zip",
                    *(
                        profile + "#" + section
                        for section in ("merchant", "agent", "check", "contract", "loopback")
                    ),
                }
                self.assertFalse(guides.difference(links[:13]))
                offline = [link for link in links if link not in guides]
                self.assertFalse(first_steps.difference(offline[:10]))
                self.assertLessEqual(len(body.splitlines()), 65)
                intro, _, exercises = body.decode().partition("<details>")
                commands = re.compile(r"```sh\n(.*?)\n```", re.DOTALL)
                self.assertEqual(commands.findall(intro), [
                    "python3 -B -S offerwatch.py < example.json",
                    "node offerwatch.js < example.json",
                ])
                for item in (
                    "cd docs/spec/0.2", "cd OfferWatch-0.2.0", "Python 3.12", "Node.js 20",
                    "offer.changed", "GET /offers/{sku}", "quote.total", "700001",
                    '{"decision":"candidate","reason":"eligible"}',
                    '{"decision":"silent","reason":"over-budget"}',
                ):
                    self.assertIn(item, intro)
                before_demo = exercises.partition("```sh")[0]
                self.assertIn("Linux", before_demo)
                self.assertIn("Python 3.11", before_demo)
                demos = commands.findall(exercises)
                self.assertEqual(demos[0], "python3 -I -B OfferWatch-Latch.zip demo")
                self.assertIn(
                    "python3 -B -m optional.lantern_latch_kit --write\n"
                    "python3 -I -B artifacts/OfferWatch-Latch.zip demo",
                    demos,
                )

    def test_navigation_against_original_pages(self):
        for name, other in ((paths.EN, paths.KO), (paths.KO, paths.EN)):
            with self.subTest(name=name):
                original, old = navigation(name.replace("README", "RESEARCH"))
                current, new = navigation(name)
                self.assertLess(len(current) * 10, len(original))
                self.assertLess(len(set(new)) * 10, len(set(old)))
                for target in (other, paths.WEB):
                    self.assertLess((new.index(target) + 1) * 10, old.index(target) + 1)

    def test_indexes_keep_legacy_links_and_recent_experiments(self):
        historical = paths.baseline()["sources"]
        for name, minimum in ((paths.EN, 832), (paths.KO, 857)):
            archive = name.replace("README", "RESEARCH")
            with self.subTest(archive=archive):
                body = (paths.ROOT / archive).read_bytes()
                links = {url for url, _, _ in paths.refs(archive, body)}
                previous = {url for url, _, _ in historical[name]["refs"]}
                self.assertFalse(previous - links)
                self.assertGreaterEqual(len(links), minimum)
                self.assertIn("research/lantern-latch-recovery.ko.md", links)
                for url in links:
                    if "#" in url:
                        result = paths.status(
                            paths.targets(archive, url), paths.local_read
                        )
                        self.assertIn(
                            result, {"id", "heading", "script", "external"}, url
                        )
