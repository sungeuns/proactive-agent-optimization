"""Replay the saved price extractions without a server or model weights."""

import json
import re
import subprocess
import unittest
from unittest.mock import patch

from optional import markup_model as lab


class MarkupModelTests(unittest.TestCase):
    def test_matched_pages_have_identical_visible_facts(self):
        self.assertEqual(len(lab.PAGES), 24)
        self.assertEqual(lab.PAGES.keys(), lab.CHECKOUT.keys())
        self.assertEqual(len(lab.MATCHED), 16)
        for key, item in lab.PAGES.items():
            plain, structured, extra = [lab.page(item, arm) for arm in lab.ARMS]
            script = re.search(
                r'<script type="application/ld\+json">(.+)</script>', structured
            )
            self.assertEqual(structured.replace(script[0], ""), plain)
            self.assertEqual(extra.split("</main>")[0], structured.split("</main>")[0])
            product = json.loads(script[1])
            offer = product["offers"]
            self.assertEqual(product["sku"], item.sku)
            self.assertEqual(offer["priceCurrency"], item.currency)
            self.assertEqual(offer["availability"].endswith("/InStock"), item.stock)
            self.assertEqual(int(offer["price"]), item.price)
            if item.shipping is None:
                self.assertNotIn("shippingDetails", offer)
            else:
                self.assertEqual(
                    offer["shippingDetails"]["shippingRate"]["value"], item.shipping
                )
            if key in lab.MATCHED:
                self.assertEqual(lab.typed_total(item), lab.CHECKOUT[key])

    def test_only_page_and_fixed_instructions_reach_model(self):
        model = next(iter(lab.MODELS))
        html = lab.page(lab.PAGES["both_stale"], "markup")
        with patch.object(lab, "infer", return_value=("SKIP", "stop", "test")) as infer:
            self.assertEqual(lab.extract(model, html), (None, "test"))
            self.assertEqual(
                infer.call_args.args[2],
                [
                    {"role": "system", "content": lab.PROMPT},
                    {"role": "user", "content": html},
                ],
            )
            self.assertNotIn(str(lab.CHECKOUT["both_stale"]), repr(infer.call_args))
            self.assertNotIn(str(lab.LIMIT), repr(infer.call_args))
            for reply in [("0", "stop"), ("42", "length"), ("USD", "stop")]:
                infer.return_value = (*reply, "test")
                with self.assertRaises(ValueError):
                    lab.extract(model, html)

    def test_checkout_wins_over_shared_error(self):
        rows = {"both_stale": 630000, "wrong_total": 640000, "sum_boundary": 700000}
        self.assertEqual(
            lab.score(rows, rows),
            {
                "eligible": 2,
                "hit": 1,
                "invalid": 2,
                "miss": 1,
                "abstained": 0,
            },
        )

    def test_replay_matches_snapshot_counts(self):
        for model in lab.MODELS:
            output = subprocess.check_output(
                ["node", "tools/replay.cjs", "-"],
                cwd=lab.ROOT,
                text=True,
                input=json.dumps(lab.replay(model)),
            )
            report = json.loads(output)
            self.assertEqual((report["eligible"], report["negative"]), (12, 12))
            path = lab.ROOT / "results" / f"markup-model-{model}.json"
            metrics = json.loads(path.read_text(encoding="utf8"))["metrics"]
            for side, arm in [("before", "html"), ("after", "markup")]:
                for measure in ["hit", "miss", "invalid"]:
                    self.assertEqual(
                        report[side][measure],
                        sum(panel[arm][measure] for panel in metrics.values()),
                    )

    def test_all_saved_runs(self):
        for model in lab.MODELS:
            path = lab.ROOT / "results" / f"markup-model-{model}.json"
            run = json.loads(path.read_text(encoding="utf8"))
            self.assertTrue(run["synthetic"])
            self.assertTrue(run["runtime"])
            self.assertEqual(run["model"], model)
            self.assertEqual(run["fixture_sha256"], lab.fingerprint())
            predictions = run["predictions"]
            self.assertEqual(run["metrics"], lab.summarize(predictions))
            for key in ["html", "markup", "total_line"]:
                del predictions[key]["plain"]
                with self.assertRaises(ValueError):
                    lab.summarize(predictions)
                predictions[key]["plain"] = True
                with self.assertRaises(ValueError):
                    lab.summarize(predictions)
                predictions[key]["plain"] = None
