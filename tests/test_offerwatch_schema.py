"""Keep the portable schemas, OpenAPI exchange and pinned lab in agreement."""

import json
import re
import unittest
from pathlib import Path

from pao import core
from pao.cloudevents import SOURCE, decode, wrap
from pao.http import CATALOG, QUOTE_TOOL, unique_fields

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "docs" / "spec" / "0.2"
BASE = "https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/"


def load(path):
    return json.loads(path.read_bytes(), object_pairs_hook=unique_fields)


def body(operation):
    return operation["content"]["application/json"]


def shape(rule):
    return {k: v for k, v in rule.items() if k != "description"}


class ExchangeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.packet = load(SPEC / "example.json")
        cls.hint = load(SPEC / "hint.schema.json")
        cls.quote = load(SPEC / "quote.schema.json")
        cls.api = load(SPEC / "openapi.json")

    def test_both_directions_are_self_contained(self):
        self.assertEqual(self.api["openapi"], "3.1.0")
        self.assertEqual(self.api["info"]["version"], "0.2.0")
        self.assertEqual(list(self.api["paths"]), ["/offers/{sku}"])
        self.assertEqual(list(self.api["webhooks"]), [core.EVENT])
        path = self.api["paths"]["/offers/{sku}"]
        hook = self.api["webhooks"][core.EVENT]
        self.assertEqual(list(path), ["get"])
        self.assertEqual(list(hook), ["post"])
        get = path["get"]
        post = hook["post"]
        self.assertEqual(get["operationId"], "getOffer")
        self.assertTrue(post["requestBody"]["required"])
        self.assertIn("2XX", post["responses"])
        self.assertIn("404", get["responses"])
        for key, schema, name, operation in (
            ("hint", self.hint, "OfferChanged", post["requestBody"]),
            ("quote", self.quote, "OfferQuote", get["responses"]["200"]),
        ):
            with self.subTest(key=key):
                self.assertEqual(schema["$id"], BASE + key + ".schema.json")
                self.assertEqual(
                    schema["$schema"], "https://json-schema.org/draft/2020-12/schema"
                )
                self.assertEqual(body(operation)["example"], self.packet[key])
                self.assertEqual(schema["examples"], [self.packet[key]])
                self.assertEqual(
                    body(operation)["schema"], {"$ref": "#/components/schemas/" + name}
                )
                inline = {
                    k: v for k, v in schema.items() if k not in ("$id", "$schema")
                }
                self.assertEqual(self.api["components"]["schemas"][name], inline)
                self.assertNotIn('"$ref"', json.dumps(inline))
        [param] = get["parameters"]
        self.assertEqual(param["name"], "sku")
        self.assertEqual(param["in"], "path")
        self.assertTrue(param["required"])
        self.assertEqual(param["schema"], self.quote["properties"]["sku"])

    def test_preserve_lab_contract_with_portable_merchants(self):
        legacy = load(ROOT / "examples" / "openapi.json")
        read = legacy["paths"]["/offers/{sku}"]["get"]
        data = self.hint["properties"]["data"]
        self.assertEqual(self.hint["properties"]["name"]["const"], CATALOG["name"])
        for published, original in (
            (self.hint, self.packet["hint"]),
            (data, CATALOG["payloadSchema"]["properties"]),
            (self.quote, QUOTE_TOOL["outputSchema"]["properties"]),
            (self.quote, body(read["responses"]["200"])["schema"]["properties"]),
        ):
            self.assertEqual(published["type"], "object")
            self.assertIs(published["additionalProperties"], False)
            self.assertCountEqual(published["required"], original.keys())
            self.assertEqual(set(published["properties"]), set(original))
            if published is self.hint:
                continue
            self.assertEqual(original["merchant"]["const"], core.MERCHANT)
            for key, rule in original.items():
                if key not in ("merchant", "sku"):
                    self.assertEqual(shape(published["properties"][key]), shape(rule))

        # Portable aliases do not change the demo store's allowlist.
        event = self.packet["hint"]
        other = dict(event, data=dict(event["data"], merchant="other"))
        with self.assertRaises(ValueError):
            core.check_event(other, self.packet["now"])
        with self.assertRaises(ValueError):
            core.check_offer(dict(self.packet["quote"], merchant="other"))
        core.check_offer(dict(self.packet["quote"], currency="USD"))
        self.assertEqual(self.quote["properties"]["currency"]["const"], "KRW")

    def test_token_scope_and_path_boundaries(self):
        fields = self.hint["properties"]
        rule = fields["eventId"]
        for key in ("merchant", "sku"):
            self.assertEqual(shape(fields["data"]["properties"][key]), shape(rule))
            self.assertEqual(shape(self.quote["properties"][key]), shape(rule))
        for token in (
            "a",
            ".1",
            "..x",
            "...",
            "Q_7-x",
            "a" * 64,
            "",
            ".",
            "..",
            "Q\n",
            "a/b",
            "a" * 65,
            "한",
        ):
            with self.subTest(token=token):
                ok = bool(
                    re.search(rule["pattern"], token)
                    and not re.search(rule["not"]["pattern"], token)
                )
                self.assertEqual(
                    ok, bool(core.token(token) and token not in (".", ".."))
                )
                event = dict(self.packet["hint"], eventId=token)
                if ok:
                    core.check_event(event, self.packet["now"])
                else:
                    with self.assertRaises(ValueError):
                        core.check_event(event, self.packet["now"])

    def test_canonical_time_and_authenticated_adapter(self):
        event = self.packet["hint"]
        instant = 1893456000
        core.check_event(event, instant)
        core.check_event(event, instant + 299)
        for now in (instant - 1, instant + 300):
            with self.assertRaises(ValueError):
                core.check_event(event, now)
        sdk = "2030-01-01T00:00:00.000Z"
        cloud = dict(wrap(event, instant), time=sdk)
        self.assertEqual(decode(cloud, instant, authenticated_source=SOURCE), event)
        for stamp in (
            sdk,
            "2030-01-01t00:00:00Z",
            "2030-01-01T00:00:00z",
            "２０３０-01-01T00:00:00Z",
            "2030-02-29T00:00:00Z",
            "2030-01-01T00:00:60Z",
            "2030-01-01T00:00:00Z\n",
        ):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError):
                core.check_event(dict(event, timestamp=stamp), instant)
