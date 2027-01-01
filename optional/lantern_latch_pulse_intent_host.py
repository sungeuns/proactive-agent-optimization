"""Feed only permitted proposals to the real ZIP. Observe forms and SQLite opens."""

import argparse
import json

from tools.sale_times import require

from . import lantern_latch_pulse_confirm_trial as client
from . import lantern_latch_pulse_intent as study
from . import lantern_latch_pulse_intent_match as match

q = study.q
FILE = q.BASE / f"{study.STEM}-host.json"
PIN = "77067a36b30b7fcc7587e645730f83f1a698f02f2f94960d7f97c92b187c166c"


def cohorts():
    primary = study.samples(study.read()["outputs"])
    return {key: primary[key] for key in ("pooled", "stress")} | match.samples(
        match.read()["outputs"]
    )


def replay(ctx):
    # Only name and empty arguments are used in the client. The target flag
    # grades the outcome after a blanket accept/reject; no oracle in routing.
    for name, source in ctx.items():
        for policy in ("model", "saved"):
            proposals = [
                (i, r["lang"], r["kind"] == "resume")
                for i, r in enumerate(source)
                if study.route(r, policy)
            ]
            for version in (client.a.MODERN, client.a.LEGACY):
                for answer in ("approve", "reject"):
                    yield name, policy, version, answer, proposals


def measure():
    return {
        "sha256": client.SHA,
        "observed": [
            [
                name,
                policy,
                version,
                answer,
                client.apply(answer, version == client.a.MODERN, proposals),
            ]
            for name, policy, version, answer, proposals in replay(cohorts())
        ],
    }


def verify(doc):
    require(doc["sha256"] == q.digest(client.kit.build()) == client.SHA)
    groups = cohorts()
    require(len(doc["observed"]) == 32)
    for entry, (name, policy, version, answer, _) in zip(
        doc["observed"], replay(groups), strict=True
    ):
        require(entry[:4] == [name, policy, version, answer])
        good, bad = study.group(groups[name])[policy]
        forms = good + bad
        if answer == "reject":
            good = bad = 0
        reads = good + bad
        require(
            entry[4]
            == {
                "forms": forms,
                "reads": reads,
                "intended": good,
                "unrelated": bad,
                "replays": forms,
                "connections": reads * 2,
            }
        )
    return {
        key: sum(entry[-1][key] for entry in doc["observed"])
        for key in ("forms", "reads", "connections", "replays")
    }


def read():
    raw = FILE.read_bytes()
    doc = json.loads(raw)
    require(q.digest(raw) == PIN and q.canonical(doc) == raw)
    return doc


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay", action="store_true")
    report = read()
    if parser.parse_args().replay:
        require(report == measure())
    print(verify(report))
