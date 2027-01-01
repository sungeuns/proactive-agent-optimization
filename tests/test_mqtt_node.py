import json
import unittest

from optional import mqtt_node as lab


class NodeRedTest(unittest.TestCase):
    def test_measured(self):
        trials = lab.check()
        counts = [row for trial in trials.values() for row in trial.values()]
        self.assertEqual([v["rechecks"] for v in counts], [6, 8, 4, 2])
        for field, total in [("subscriptions", 24), ("publishes", 62), ("outputs", 54)]:
            self.assertEqual(sum(v[field] for v in counts), total)

    def test_no_silent_trace_change(self):
        path = lab.ROOT / "results/mqtt-node-checkpoint.json"
        for mutation in ("digest", "type", "flush", "extra", "missing"):
            with self.subTest(mutation=mutation):
                data = json.loads(path.read_bytes())
                arm = data["arms"]["checkpoint"]
                if mutation == "digest":
                    data["flow_sha256"] = "0" * 64
                elif mutation == "type":
                    arm["events"][1][1]["retained"] = 1
                elif mutation == "flush":
                    arm["disk"][1]["lastRev"] = 1
                elif mutation == "extra":
                    arm["events"][9][1] = lab.candidate(3, 91000)
                else:
                    arm["events"].pop()
                with self.assertRaises(ValueError):
                    lab.verify(data, "-checkpoint")

    def test_only_local_debug(self):
        for name in ("flow", "checkpoint"):
            nodes = json.loads(
                (lab.ROOT / f"examples/mqtt-node/{name}.json").read_bytes()
            )
            self.assertCountEqual(
                [n["type"] for n in nodes],
                ["tab", "mqtt-broker", "mqtt in", "function", "debug"],
            )
            config = {n["type"]: n for n in nodes}
            self.assertTrue(config["tab"]["disabled"])
            self.assertEqual(config["mqtt-broker"]["broker"], "127.0.0.1")
            self.assertTrue(config["mqtt-broker"]["cleansession"])
            self.assertEqual(config["mqtt in"]["topic"], "offerwatch/demo/LAMP")
            self.assertEqual(config["mqtt in"]["qos"], "1")
            self.assertFalse(config["debug"]["wires"])
            self.assertFalse(config["function"]["libs"])
            for src, dest in [("mqtt in", "function"), ("function", "debug")]:
                self.assertEqual(config[src]["wires"], [[config[dest]["id"]]])
