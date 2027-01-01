"""Round trips, independent optima, hostile response boundaries and blocked replays."""

import itertools
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path

from optional import catch_renew_firstfleet as study
from optional import catch_renew_firstfleet_scale as scale
from optional import catch_renew_firstfleet_stream as stream
from tools import offerwatch_renew_firstfleet as client
from tools import offerwatch_renew_firstfleet_replay as replay

feed, trial = replay.feed, replay.trial
public = trial.public


class Catalog(unittest.TestCase):
    def test_csv(self):
        raw = trial.example(2)
        self.assertEqual(
            trial.read(raw), trial.read(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"))
        )
        for data in [
            raw.replace(b",95000,", b",+95000,"),
            raw + b"\n",
            raw.replace(b"ITEM-001", b"ITEM-000"),
            raw.replace(b"ITEM-000", b"bad.tag"),
            raw.rsplit(b"\n", 2)[0],
            raw.replace(b"3,", b"4,"),
            raw.replace(b"1900000010", b"1900000012", 1),
            raw.replace(b"95000", b"0"),
            raw.replace(b"1900000120", b"4102444801"),
            raw.replace(b"1,", b"0,", 1),
        ]:
            with self.assertRaises(ValueError):
                trial.read(data)

    def test_immutable_disjoint(self):
        for n in (1, 10, 11, 99, 100, 101, 256, 1000):
            for pattern in trial.PATTERNS:
                indices = trial.targets(n, 256, pattern)
                for overhead in (0, 300, 4300):
                    parts = trial.plan(n, indices, overhead)
                    decoded = [
                        i for k, g in parts for i in range(g * k, min(n, (g + 1) * k))
                    ]
                    self.assertEqual(len(decoded), len(set(decoded)))
                    self.assertTrue(set(indices) <= set(decoded))

                    def cost(p, n=n, base=overhead):
                        return len(p) * base + 145 * trial.count_rows(n, p)

                    self.assertLessEqual(
                        cost(parts),
                        min(cost(trial.fixed(indices, k)) for k in (1, 10, 100, n)),
                    )

    def test_exhaustive(self):
        for n in (7, 10, 11):
            for mask in itertools.product((0, 1), repeat=n):
                keys = [i for i, k in enumerate(mask) if k]
                # Singletons, the entire catalog, or a ten-item first block.
                optimum = min(len(keys) * 445, 300 + n * 145)
                if n > 10:
                    optimum = min(optimum, 300 + 10 * 145 + mask[10] * 445)
                parts = trial.plan(n, keys)
                self.assertEqual(
                    len(parts) * 300 + 145 * trial.count_rows(n, parts), optimum
                )

    def test_render(self):
        doc = trial.read(trial.example(4))
        hints = trial.publish(doc)
        page = public.groups("shop", hints, 4)["0"]
        for mode in public.MEDIA:
            r = public.response(page, mode)
            fresh, parsed = public.checked(r, mode, None)
            same = public.response(page, mode, r["etag"])
            self.assertEqual(public.checked(same, mode, fresh), (fresh, parsed))
            if mode != "price":
                self.assertEqual(page, parsed)
            for corrupt in [
                r | {"etag": ""},
                r | {"body": "bad"},
                same | {"body": "extra"},
                same | {"etag": ""},
            ]:
                with self.assertRaises(ValueError):
                    public.checked(corrupt, mode, fresh)
        for bad in [
            page | {"lane": "other"},
            page | {"email": "bad"},
            page | {"items": [hints[0]] * 2},
            page | {"items": hints[::-1]},
        ]:
            with self.assertRaises(ValueError):
                public.text(bad, "html")
        with self.assertRaises(ValueError):
            public.parse(public.text(page, "html") + "<script>1</script>", "html")

    def test_watch(self):
        history = trial.read(trial.example(2))
        hints = trial.publish(history)
        page = public.groups("shop", hints, 2)["0"]
        sku = next(iter(history))
        row = history[sku][0]
        w = {
            "shop": "shop",
            "sku": sku,
            "limit": 100000,
            "enabled": True,
            "until": row[4],
        }
        ext = {"sku": sku, "currency": "KRW", "now": row, "after": 0, "peak": []}
        now = row[1] * 1000
        q = {
            "shop": "shop",
            "sku": sku,
            "quantity": 1,
            "price": 95000,
            "fee": 5000,
            "total": 100000,
            "currency": "KRW",
            "errors": [],
            "stock": True,
            "checked_ms": now,
            "extensions": {client.app.EXT: ext},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "db"
            client.start(path, "shop", list(history), 2, "json")
            for key in ("first", "second"):
                client.register(path, key, w, q, now)
            with self.assertRaises(ValueError):
                client.register(path, "first", w, q, now)
            client.cancel(path, "second")

            def poll(p, t=now + 12000):
                return client.tick(
                    path,
                    lambda k, g, tag: public.response(p, k, tag),
                    lambda *_: self.fail("private read"),
                    lambda: t,
                )

            for other in (page | {"shop": "other"}, page | {"items": hints[:1]}):
                self.assertEqual(poll(other), {"first": "retry"})

            def partial(end):
                return public.groups(
                    "shop",
                    trial.publish({k: rows[:end] for k, rows in history.items()}),
                    2,
                )["0"]

            self.assertEqual(poll(partial(2)), {"first": "quiet"})
            self.assertEqual(poll(partial(1)), {"first": "retry"})
            self.assertEqual(poll(page, now + 120000), {"first": "expired"})
            self.assertEqual(poll(page), {})


class Changes(unittest.TestCase):
    def test_complete(self):
        base = [[0, i, 800] for i in range(1, 250)]
        cache = feed.Mirror("s", 249)

        def send(t, mode, rows):
            pages = feed.pages("s", 249, t, mode, rows)
            return lambda i, k, p: pages[p]

        cache.sync(0, "full", send(0, "full", base))
        rows = [[200, i, None] for i in range(1, 201)] + [[250, 5, 900]]
        first = send(1, "delta", rows)
        second = send(1, "delta", rows[:-1] + [[250, 5, 800]])

        def mixed(i, k, p):
            return (first if p == 0 else second)(i, k, p)

        for bad in (
            mixed,
            lambda i, k, p: first(i, k, 0),
            lambda i, k, p: first(i, k, p)[:-1],
            lambda i, k, p: first(i, k, p).replace(b"null", b"900"),
        ):
            with self.assertRaises(ValueError):
                cache.sync(1, "delta", bad)
            self.assertEqual(cache.tick, 0)
            self.assertEqual(set(cache.latest.values()), {(0, 800)})
        cache.sync(1, "delta", first)
        self.assertEqual(cache.latest[5], (250, 900))
        self.assertEqual(cache.latest[4], (200, None))
        with self.assertRaises(ValueError):
            cache.sync(3, "delta", first)
        with self.assertRaises(ValueError):
            cache.sync(3, "full", send(3, "full", base))
        cache.sync(2, "delta", send(2, "delta", []))
        self.assertEqual(cache.tick, 2)

    def test_expiry(self):
        raw = trial.example(3)
        self.assertEqual(replay.replay(trial.read(raw), 100000)["expiredOnReturn"], 3)
        doc = trial.read(raw.replace(b"1900000120", b"1900003600"))
        self.assertEqual(replay.replay(doc, 100000, 7)["possiblePrivateChecks"], 3)
        self.assertEqual(replay.replay(doc, 100000, 8)["missedForLostHistory"], 3)
        self.assertEqual(replay.replay(doc, 100001)["eligibleBeforeDelay"], 0)

    def test_proof(self):
        lab = study.check()
        self.assertEqual(lab["total"]["json"]["shown"], 10)
        self.assertEqual(lab["total"]["price"]["shown"], 4)
        self.assertEqual(scale.check()["total"]["requests"], 3552)
        self.assertEqual(stream.check()["total"]["matched"], 53511)
        copy = deepcopy(study.frozen())
        step = next(
            r
            for r in copy["stores"][0]["checks"]
            if r["mode"] == "json" and r["step"] == "return"
        )
        show = next(c for c in step["calls"] if c["op"] == "show")
        show["card"]["text"] = "other"
        with self.assertRaises(ValueError):
            study.summarize(copy)
        self.assertNotIn("Cart-Token", json.dumps(copy))
