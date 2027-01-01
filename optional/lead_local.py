"""Read two complete local files before feeding any candidate to the agent tool."""

import argparse
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

from tools import lead_reader
from tools.sale_times import require

from . import lead_live as lab
from . import lead_subset as sub

OUT = lab.OUT.with_name("lead-local.json")
ARMS = ("whole", "all_json")
SCRIPT = Path(lead_reader.__file__)
CASES = [(k, t) for k, t, n in sub.cases() if n]


def grant(before, at):
    return {
        "origin": sub.base.ORIGIN,
        "until": at + 10,
        "watch": [[i, code, sub.LIMIT] for i, code in sub.grant(before)["allowed"]],
    }


def files(case, target, at):
    prior, current, cart = sub.sample(case, target)
    pages = {k: sub.page(k, prior, current, at) for k in ARMS}
    return grant(prior, at), pages, prior, cart


def read(path, args):
    before = sub.now()
    process = subprocess.run(
        [sys.executable, "-I", "-B", SCRIPT, path, args],
        stdout=subprocess.PIPE,
        check=True,
        timeout=2,
    )
    return {"before": before, "after": sub.now(), "short": process.stdout.decode()}


def run():
    with ExitStack() as stack:
        folder = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        node, fetch = stack.enter_context(lab.client())
        screens = [stack.enter_context(lab.x.desktop()) for _ in ARMS]
        data = {
            "cli": hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
            "source": sub.experiment().sources(),
            **node,
            "rounds": [],
        }
        for i, (case, target) in enumerate(CASES):
            calibration = lab.calibrate(screens, target)
            names = ARMS[:: 1 if i % 2 == 0 else -1]
            at = (sub.now() + 1399) // 1000
            zero = at * 1000
            permission, pages, prior, quote = files(case, target, at)
            (folder / "grant").write_text(lab.pack(permission))
            traces = [[], []]

            def sample(zero=zero, traces=traces):
                lab.until(zero - 150)
                while sub.now() < zero + 2110:
                    lab.observe(screens, traces, zero)
                    time.sleep(0.019)

            with ThreadPoolExecutor(3) as pool:
                observer = pool.submit(sample)
                lab.until(zero)
                for k in names:
                    (folder / k).write_text(pages[k])
                lab.until(zero + 120)
                pending = {
                    k: pool.submit(read, folder / k, folder / "grant") for k in names
                }
                events = {k: p.result() for k, p in pending.items()}
                for k, event in events.items():
                    event.update(
                        sent=None,
                        accepted=None,
                        confirm=None,
                        page=lab.fingerprint(pages[k]),
                    )
                    (hit,) = json.loads(event["short"])["needs_cart"]
                    if case != "revoked":
                        item = {hit[0]: quote[hit[0]]} if hit[0] in quote else {}
                        body = sub.page("whole", prior, item, at)
                        (reply,) = fetch([lab.request("whole", body, at, 1536)])
                        event["confirm"] = lab.evidence(reply)
                        if (
                            sub.confirm(hit, reply["text"], at)
                            and sub.now() < zero + 1300
                        ):
                            lab.x.PANEL["lead_observed"] = lab.title(hit)
                            event["sent"] = sub.now()
                            screens[names.index(k)].send("lead_observed", timeout=430)
                            event["accepted"] = sub.now()
                observer.result()
            for k, trace in zip(names, traces, strict=True):
                events[k]["frames"] = lab.encode(trace)
            record = {
                "case": case,
                "id": target,
                "at": at,
                "events": events,
                "templates": calibration,
            }
            data["rounds"].append(record)
            (lab.x.ROOT / "artifacts/lead-local-pending.json").write_text(
                lab.pack(data)
            )
            if i % 8 == 0:
                print(i, case, target, flush=True)
    return data


def verify(data):
    require(
        data["cli"] == hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
        and data["source"] == sub.experiment().sources()
        and data["node"] == "24.19.0"
    )
    summary = {
        k: {
            "hits": 0,
            "quiet": 0,
            "unknown": 0,
            "miss": 0,
            "chars": 0,
            "bytes": 0,
            "ms": [],
        }
        for k in ARMS
    }
    last = 0
    for i, ((case, target), r) in enumerate(zip(CASES, data["rounds"], strict=True)):
        require(r["case"] == case and r["id"] == target and last < r["at"])
        at = r["at"]
        last = at + 2
        zero = at * 1000
        approval, pages, prior, quote = files(case, target, at)
        require(
            len(r["templates"]) == 2
            and all(
                set(s) == {"blank", "exact", "wrong"} and len(set(s.values())) == 3
                for s in r["templates"]
            )
        )
        require(tuple(r["events"]) == ARMS[:: 1 if i % 2 == 0 else -1])
        for k, e in r["events"].items():
            stats = summary[k]
            require(zero + 120 <= e["before"] <= e["after"] < zero + 2000)
            page = pages[k].encode()
            require(lab.fingerprint(pages[k]) == e["page"])
            o = lead_reader.select(page, approval, at)
            require(e["short"] == lab.pack(o) + "\n" and not o["missing"])
            (hit,) = o["needs_cart"]
            require(hit[0] == target)
            stats["chars"] = max(stats["chars"], len(e["short"]))
            stats["bytes"] += len(page)
            stats["ms"].append(e["after"] - e["before"])
            allow = False
            confirm = e["confirm"]
            require(bool(confirm) == (case != "revoked"))
            if confirm:
                require(confirm["before"] >= e["after"])
                item = {target: quote[target]} if target in quote else {}
                body = sub.page("whole", prior, item, at)
                allow = sub.confirm(
                    hit, lab.confirm_read(confirm, body, "whole", zero, 1536), at
                )
            require(allow == (case not in sub.NEGATIVE))
            if e["sent"] is not None:
                require(
                    allow
                    and confirm["after"] <= e["sent"] <= e["accepted"] < zero + 2000
                )
            else:
                require(e["accepted"] is None)
            score = lab.grade(
                samples=lab.decode(e["frames"]), start=0, end=2000, eligible=allow
            )
            if score["outcome"] == "hit":
                require(
                    e["sent"] is not None
                    and e["sent"] <= zero + score["brackets"][0]["by"]
                )
            require(score["outcome"] in ("hit", "quiet", "unknown", "miss"))
            field = (
                "unknown"
                if score["flags"]
                else "hits"
                if score["outcome"] == "hit"
                else score["outcome"]
            )
            stats[field] += 1
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    measure = cli.parse_args().measure
    d = run() if measure else json.loads(OUT.read_bytes())
    print(verify(d))
    if measure:
        OUT.write_text(lab.pack(d) + "\n")
