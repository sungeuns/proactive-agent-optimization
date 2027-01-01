"""Measure the price of rechecking one consenting synthetic inbox at reconnect."""

import argparse
import json
import smtplib
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from statistics import median
from time import monotonic_ns

from pao.core import require

from . import inbox_lab_trial as run

REPORT = run.REPORT.with_name("inbox-lab-follow.json")
MODES = ("always", "skip", "range")


def count(case, i):
    if i == 20:
        return 4
    return int(case == "busy" or i in (10, 30))


def query(mode, prior, epoch, cursor, nxt):
    require(mode in MODES and epoch > 0 and prior == epoch)
    require(0 <= cursor < 4294967295)
    if mode == "always" or nxt is None:
        return "search"
    require(cursor < nxt <= 4294967295)
    if nxt == cursor + 1:
        return "skip"
    return "search" if mode == "skip" else "range"


def collect(box, mode, index, prior, cursor):
    begin = monotonic_ns()
    with box.connect(index) as m:
        total, epoch = run.select_inbox(m)
        nxt = int(m.response("UIDNEXT")[1][0])
        step = query(mode, prior, epoch, cursor, nxt)
        ready = monotonic_ns()
        if step == "skip":
            pairs = []
        elif step == "range":
            pairs = run.fetch(m, f"{cursor + 1}:{nxt - 1}", index)
        else:
            pairs = run.proof(m, run.search(m, cursor), index)
        done = monotonic_ns()
        require(m.uid("SEARCH", None, "SEEN") == ("OK", [b""]))
    return {
        "total": total,
        "next": nxt,
        "step": step,
        "pairs": pairs,
        "select_us": (ready - begin) // 1000,
        "read_us": (done - ready) // 1000,
    }


def measure():
    result = {}
    label = 1
    with (
        run.lab() as box,
        smtplib.SMTP(run.HOST, box.smtp, local_hostname="localhost", timeout=5) as smtp,
        ThreadPoolExecutor(3) as pool,
    ):
        for index, case in enumerate(("sparse", "busy")):
            with box.connect(index) as m:
                initial, prior = run.select_inbox(m)
                require(initial == 0 and m.response("UIDNEXT")[1] == [b"1"])
            cursor = 0
            data = []
            for i in range(1, 31):
                for _ in range(count(case, i)):
                    run.send(smtp, index, label)
                    label += 1
                jobs = {
                    mode: pool.submit(collect, box, mode, index, prior, cursor)
                    for mode in MODES[i % 3 :] + MODES[: i % 3]
                }
                outcomes = {mode: job.result(timeout=6) for mode, job in jobs.items()}
                if outcomes["always"]["pairs"]:
                    cursor = outcomes["always"]["pairs"][-1][0]
                data.append(outcomes)
            result[case] = data
            print(case, "complete", flush=True)
    return result


def verify(result):
    require(set(result) == {"sparse", "busy"})
    summary = {}
    label = 1
    for case in ("sparse", "busy"):
        stats = {mode: Counter() for mode in MODES}
        durations = {mode: [] for mode in MODES}
        total = 0
        require(len(result[case]) == 30)
        for i, outcomes in enumerate(result[case], 1):
            require(set(outcomes) == set(MODES))
            n = count(case, i)
            pairs = [[total + j + 1, label + j] for j in range(n)]
            for mode, arm in outcomes.items():
                require(arm["pairs"] == pairs and arm["total"] == total + n)
                require(arm["next"] == total + n + 1)
                step = arm["step"]
                require(step == query(mode, 1, 1, total, arm["next"]))
                require(arm["select_us"] > 0 and arm["read_us"] >= 0)
                stats[mode].update(search=step == "search", fetch=bool(n), read=n)
                durations[mode].append(arm["select_us"] + arm["read_us"])
            label += n
            total += n
        summary[case] = {
            k: dict(v) | {"median_us": median(durations[k])} for k, v in stats.items()
        }
    return summary


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    args = cli.parse_args()
    if args.measure:
        require(not REPORT.exists())
    data = measure() if args.measure else json.loads(REPORT.read_bytes())
    summary = verify(data)
    if args.measure:
        with REPORT.open("xb") as f:
            f.write(run.canonical(data))
    require(run.canonical(data) == REPORT.read_bytes())
    print(summary)
