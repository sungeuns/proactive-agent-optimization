"""Exercise the local Woo webhook queue with all WordPress HTTP calls blocked."""

import argparse
import json
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools.sale_times import require

from .woo import runtime

ROLE = "if ($role==='ack_woo') {require __DIR__.'/../ack_woo.php';exit(1);}\n"
REPORT = runtime.ROOT / "results/ack-woo.json"


@contextmanager
def shop():
    site = runtime.HERE
    source = (site / "bootstrap.php").read_text()
    marker = "if ($role==='store_return')"
    require(source.count(marker) == 1 and "pre_http_request" in source)
    source = source.replace(marker, ROLE + marker).replace(
        "__DIR__", "'" + str(site).replace("'", "\\'") + "'"
    )
    with (
        tempfile.TemporaryDirectory(dir="/tmp") as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
    ):
        (Path(tmp) / "bootstrap.php").write_text(source)
        with runtime.store(bytecode=True) as ask:
            yield ask


def measure():
    with shop() as ask:

        def run(op, **kwargs):
            return ask("ack_woo", op=op, **kwargs)

        data = {"versions": ask("versions"), "init": run("init")}
        print(data, flush=True)
        data["pings"] = [
            run("ping", code=k) for k in (301, 302, 503, "connect", 204, 202, 200)
        ]
        rows = data["cases"] = {}
        seen = set()

        def consume(label, code, store=False, *, align=False, limit=50):
            r = run("run", code=code, persist=store, align=align, limit=limit)
            rows[label] = r
            print(label, r["after"], r["jobs_before"], len(r["attempts"]), flush=True)
            return r

        def emit(*keys):
            seen.update(keys)
            return run("emit", events=keys)["enqueued"]

        def fire(label, k, code, store=False):
            n = emit(k)
            r = consume(label, code, store)
            r["enqueued"] = n
            return r

        fire("first", 1, 503)
        data["ping_with_failure"] = run("ping", code=204)
        fire("restore", 2, 204, True)
        for j, code in enumerate(
            (
                200,
                202,
                204,
                299,
                300,
                301,
                302,
                303,
                304,
                307,
                308,
                400,
                404,
                429,
                500,
                503,
                "connect",
            )
        ):
            if code in (200, 202, 204, 299, 300, 301, 302):
                fire("prime_" + str(code), 100 + j, 503)
            fire("status_" + str(code), 200 + j, code, code in (200, 204, 299))
            if code not in (200, 202, 204, 299, 300, 301, 302):
                fire("clear_" + str(code), 300 + j, 204, True)
        fire("lost", 401, "lost", True)
        data["after_loss"] = run("inspect", events=[401])
        time.sleep(1.02)
        fire("manual_repeat", 401, 204, True)
        data["coalesced"] = [emit(402, 402), emit(402)]
        consume("one_pending", 204, True)
        emit(403, 404)
        consume("two_events", 200, True, align=True)
        emit(405)
        rows["pause"] = run("state", status="paused")
        data["while_paused"] = emit(406)
        consume("queued_before_pause", 204, True)
        rows["resume"] = run("state", status="active")
        consume("after_resume", 204, True)
        fire("resumed", 407, 200, True)
        for n in range(1, 8):
            fire("fail_" + str(n), 500 + n, 503)
        fire("disabled_skip", 508, 204, True)
        rows["reactivate"] = run("state", status="active")
        fire("retry_bad", 509, 500)
        rows["again"] = run("state", status="active")
        fire("retry_ok", 510, 204, True)
        fire("fresh_failure", 511, 429)
        fire("last", 512, 204, True)
        data["burst_enqueued"] = emit(*range(601, 609))
        consume("burst_first_seven", 503, limit=7)
        consume("already_queued", 204, True)
        fire("still_disabled", 609, 204, True)
        data["final"] = run("inspect", events=sorted(seen))
        return data


def grade(data):
    require(data["init"]["threshold"] == 5)
    rows = data["cases"]
    switches = stored = lost = success = jobs = empty = 0
    recorded = set()
    for p in [*data["pings"], data["ping_with_failure"]]:
        (call,) = p["attempts"]
        code = call["code"]
        require(
            call["blocked"]
            and call["ping"]
            and p["accepted"] == (type(code) is int and 200 <= code < 300)
        )
        require(p["before"]["count"] == p["after"]["count"])
    require(data["ping_with_failure"]["after"]["count"] == 1)
    for label, r in rows.items():
        if "jobs" not in r:
            require(not r["attempts"])
            continue
        before = r["before"]
        require(r["jobs_before"] == len(r["jobs"]) + r["pending_jobs"])
        require(len(r["jobs"]) == len(r["attempts"]))
        for task, call in zip(r["jobs"], r["attempts"], strict=True):
            jobs += 1
            code = call["code"]
            require(task["status"] == "complete" and task["began"] <= task["end"])
            require(call["blocked"] and not call["ping"] and call["redirects"] == 0)
            ok = type(code) is int and 200 <= code <= 302
            count = before["count"]
            disable = not ok and count > 5
            require(
                task["state"]["count"] == (0 if ok else count if disable else count + 1)
            )
            require(
                task["state"]["status"] == ("disabled" if disable else before["status"])
            )
            require(
                call["new_entry"]
                == (call["receiver_commit"] and call["event"] not in recorded)
            )
            if call["receiver_commit"]:
                recorded.add(call["event"])
            success += int(ok)
            empty += int(ok and not call["receiver_commit"])
            stored += int(call["receiver_commit"])
            lost += int(not ok and call["receiver_commit"])
            switches += int(disable)
            before = task["state"]
        require(before == r["after"])
        require(r["pending_jobs"] == (1 if label == "burst_first_seven" else 0))
    require(data["final"]["receipts"] == sorted(recorded))
    require(data["after_loss"]["receipts"] == [401])
    require(
        rows["manual_repeat"]["attempts"][0]["delivery_group"]
        != rows["lost"]["attempts"][0]["delivery_group"]
    )
    require(data["coalesced"] == [1, 1] and rows["one_pending"]["jobs_before"] == 1)
    require(rows["two_events"]["jobs_before"] == 2)
    require(data["while_paused"] == 0 and rows["after_resume"]["jobs_before"] == 0)
    require(
        rows["queued_before_pause"]["before"]["status"] == "paused"
        and 405 in recorded
        and 406 not in recorded
    )
    require(
        rows["reactivate"]["after"]["count"] == 6
        and rows["retry_bad"]["after"]["status"] == "disabled"
    )
    require(
        rows["retry_ok"]["after"]["count"] == 0
        and rows["disabled_skip"]["enqueued"] == 0
    )
    require(
        data["burst_enqueued"] == 8
        and rows["already_queued"]["before"]["status"] == "disabled"
    )
    require(
        rows["still_disabled"]["enqueued"] == 0
        and 608 in recorded
        and 609 not in recorded
    )
    return {
        "jobs": jobs,
        "accepted": success,
        "failed": jobs - success,
        "accepted_without_commit": empty,
        "commit_without_success": lost,
        "commits_including_duplicate": stored,
        "stored_events": len(recorded),
        "disabled": switches,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    if parser.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_text(json.dumps(data, indent=1) + "\n")
    print(grade(json.loads(REPORT.read_bytes())))
