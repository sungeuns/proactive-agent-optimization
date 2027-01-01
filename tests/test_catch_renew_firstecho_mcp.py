"""Handoffs and tamper checks for the FirstEcho MCP reader, without an SDK install."""

import copy
import json
import subprocess
import time
import unittest

from optional import catch_renew_firstecho_mcp as study
from tools import offerwatch_renew_firstecho_public as public


def node(code, data):
    run = subprocess.run(
        [
            "node",
            "-e",
            """
const input=JSON.parse(require("node:fs").readFileSync(0,"utf8"));
const api=require("./tools/offerwatch_renew_firstecho_mcp.cjs");
"""
            + code,
        ],
        input=json.dumps(data).encode(),
        cwd=study.ROOT,
        stdout=subprocess.PIPE,
        timeout=8,
        check=True,
    )
    return json.loads(run.stdout)


class EchoMCP(unittest.TestCase):
    def test_public_200_then_304(self):
        now = int(time.time()) - 5
        hints = []
        for count in [1, 2, 16, 17, 18, 19, 65]:
            rows = [[i, now, 95000, 5010 - i, now + 86400] for i in range(1, count + 1)]
            raw = {"sku": "INBOX-0", "currency": "KRW", "rows": rows}
            hints.append(public.signal.publish(raw))
        replies = node(
            """
console.log(JSON.stringify(input.map(h=>{
 const a=api.publicResponse(h);
 return [a,api.publicResponse(h,a.etag)];
})))
""",
            json.loads(json.dumps(hints, sort_keys=True)),
        )
        for h, (new, cached) in zip(hints, replies, strict=True):
            self.assertEqual(new, public.response(h, "json"))
            self.assertEqual(cached, public.response(h, "json", new["etag"]))
            self.assertEqual(public.checked(cached, "json", new), (new, h))

    def test_malformed_or_out_of_date(self):
        doc = public.app.sample()
        row = int(time.time()) - 50
        doc["rows"] = [[i, row, 95000, 5100 - i, row + 86400] for i in range(1, 21)]
        valid = public.signal.publish(doc)
        stale = copy.deepcopy(valid)
        stale["now"][4] = row + 2
        future = copy.deepcopy(valid)
        future["now"][1] += 3600
        cases = [
            valid,
            valid | {"cart": {}},
            valid | {"sku": "OTHER"},
            valid | {"currency": "USD"},
            valid | {"ends": [[True, 101000]]},
            valid | {"recent": [valid["recent"][-1]]},
            public.signal.publish(doc, 17),
            valid | {"recent": [[20, 99999]], "ends": []},
            stale,
            future,
        ]
        answers = node(
            """
console.log(JSON.stringify(input.map(h=>{
 try{api.publicResponse(h);return true;}catch{return false;}
})))
""",
            json.loads(json.dumps(cases, sort_keys=True)),
        )
        self.assertEqual(answers, [True] + [False] * (len(cases) - 1))

    def test_trace_pins(self):
        r = study.check()
        self.assertEqual(list(r["trials"]), study.VERSIONS)
        for trial in r["trials"].values():
            self.assertEqual(trial["events"]["seq"], [1, 3])
            self.assertEqual(trial["periodic"]["seq"], [1, 3, 4])

    def test_scripted_omissions(self):
        data = study.load()["cases"][0]["trials"]
        for index, patch in [
            (0, {"lost": [1, 2]}),
            (1, {"delayMs": 0}),
            (1, {"serverReads": 0}),
            (1, {"observedUntilMs": 1}),
            (2, {"statuses": [200, 200, 304]}),
            (3, {"maxActive": 2}),
            (4, {"interrupted": False}),
        ]:
            with self.subTest(index=index, patch=patch), self.assertRaises(ValueError):
                study.audit(data[index] | patch)

    def test_unaccepted_and_overlap(self):
        data = study.load()["cases"][0]["trials"]
        for index, key in [
            (1, "duplicates"),
            (2, "retries"),
            (3, "errors"),
            (4, "coalesced"),
        ]:
            edited = copy.deepcopy(data[index])
            edited["stats"][key] = 0
            with self.subTest(key=key), self.assertRaises(ValueError):
                study.audit(edited)
