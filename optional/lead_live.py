"""One wall-clock sale per group, actual OpenClaw reads and private native panels."""

import argparse
import hashlib
import json
import select
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from pathlib import Path

from pilot.display import grade
from tools.sale_times import require

from . import lead_inputs as inp
from . import native_display as x
from . import skill_openclaw as oc
from .activation_live import observe
from .native_trials import check_drift
from .woo.screen import decode, encode

OUT = x.ROOT / "results/lead-live.json"
WORKER = Path(__file__).with_suffix(".cjs")
ARMS = inp.ARMS


def pack(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def fingerprint(text):
    return hashlib.sha256(text.encode()).hexdigest()


def read(proc):
    require(select.select([proc.stdout], [], [], 25)[0], "OpenClaw stopped responding")
    return json.loads(proc.stdout.readline())


@contextmanager
def client():
    package = oc.installed("openclaw").parent
    meta = json.loads((package / "package.json").read_bytes())
    require(meta["name"] == "openclaw" and meta["version"] == oc.VERSION)
    args = [
        oc.installed("bwrap"),
        "--die-with-parent",
        "--new-session",
        "--unshare-net",
        "--unshare-pid",
        "--unshare-ipc",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--dir",
        "/tmp/home",
        "--dir",
        "/tmp/workspace",
    ]
    for src, dest in [
        ("/usr", "/usr"),
        (oc.installed("node"), "/lab/node"),
        (package, "/lab/openclaw"),
        (WORKER, "/lab/worker.cjs"),
    ]:
        args += ["--ro-bind", src, dest]
    args += ["--chdir", "/tmp/workspace", "--clearenv"]
    for key, value in {
        "HOME": "/tmp/home",
        "PATH": "/lab:/usr/bin",
        "LANG": "C.UTF-8",
        "OPENCLAW_STATE_DIR": "/tmp/state",
        "OPENCLAW_CONFIG_PATH": "/tmp/config.json",
    }.items():
        args += ["--setenv", key, value]
    with subprocess.Popen(
        [*args, "--", "/lab/node", "/lab/worker.cjs"],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={},
    ) as proc:
        try:
            version = read(proc)

            def fetch(entries):
                proc.stdin.write((pack(entries) + "\n").encode())
                proc.stdin.flush()
                return read(proc)

            yield version, fetch
        finally:
            proc.stdin.close()
            try:
                proc.wait(timeout=6)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            require(proc.returncode == 0, "Worker exit")


def title(row, extra=0):
    return ("OfferWatch  /  " + row[1], f"배송비 포함  {inp.cost(row) + extra:,}원")


def calibrate(screens, target):
    _, current, _ = inp.sample("single", target)
    for label, n in (("exact", 0), ("wrong", 1)):
        x.PANEL["lead_" + label] = title(current[target], n)
    for screen in screens:
        require(screen.state() == "blank" or not screen.templates)
    with ThreadPoolExecutor(len(screens)) as pool:
        list(pool.map(lambda s: s.calibrate(prefix="lead_"), screens))
    return [{label: k for k, label in s.templates.items()} for s in screens]


def request(arm, body, start, limit):
    return {
        "type": "application/json" if arm.endswith("json") else "text/html",
        "start": start * 1000,
        "end": (start + 2) * 1000,
        "body": body,
        "limit": limit,
    }


def evidence(r):
    text = r["text"]
    return {k: v for k, v in r.items() if k != "text"} | {
        "digest": fingerprint(text),
        "visible": len(text),
    }


def until(t):
    time.sleep(max(0, t - inp.now()) / 1000)


def event(case, target, limit, idx, path, screens, fetch):
    previous, current, quote = inp.sample(case, target)
    names = [ARMS[(idx + j) % len(ARMS)] for j in range(len(ARMS))]
    stamp = (inp.now() + 1349) // 1000
    zero = stamp * 1000
    batch = [
        request(a, inp.page(a, previous, current, stamp), stamp, limit) for a in names
    ]
    samples = [[] for _ in names]
    wall, steady = inp.now(), x.ms()

    def watch():
        until(zero - 170)
        while inp.now() < zero + 2140:
            observe(screens, samples, zero)
            time.sleep(0.019)
        check_drift(wall, steady)

    with ThreadPoolExecutor(1) as pool:
        task = pool.submit(watch)
        until(zero + 120)
        approved = json.loads(path.read_bytes())
        require(approved == inp.grant(previous))
        first = fetch(batch)
        logs = {}
        follow = {}
        for a, r in zip(names, first, strict=True):
            hit = inp.candidate(approved, a, r["text"], stamp)
            logs[a] = {
                "list": evidence(r),
                "hit": hit,
                "confirm": None,
                "requested": None,
                "accepted": None,
            }
            if hit and case != "revoked":
                items = {hit[0]: quote[hit[0]]} if hit[0] in quote else {}
                follow[a] = request(
                    "whole", inp.page("whole", previous, items, stamp), stamp, limit
                )
        second = fetch(list(follow.values())) if follow else []
        for a, r in zip(follow, second, strict=True):
            log = logs[a]
            log["confirm"] = evidence(r)
            if inp.confirm(log["hit"], r["text"], stamp) and inp.now() < zero + 1300:
                # Render the observed SKU and total. Independent calibration is based
                # on the authorized expected offer, including a one-won decoy.
                x.PANEL["lead_observed"] = title(log["hit"])
                log["requested"] = inp.now()
                screens[names.index(a)].send("lead_observed", timeout=430)
                log["accepted"] = inp.now()
        task.result()
    for a, s in zip(names, samples, strict=True):
        logs[a]["samples"] = encode(s)
    return {
        "case": case,
        "target": target,
        "limit": limit,
        "start": stamp,
        "logs": logs,
    }


def sources():
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in [
            WORKER,
            Path(inp.__file__),
            Path(inp.reader.__file__),
            inp.board_replay.OBS,
            Path(inp.board.__file__),
        ]
    }


def collect(test):
    with ExitStack() as stack:
        path = (
            Path(
                stack.enter_context(
                    tempfile.TemporaryDirectory(prefix="offer-lead-", dir="/tmp")
                )
            )
            / "grant.json"
        )
        saved = int(
            subprocess.check_output(
                [sys.executable, "-B", "-m", inp.__spec__.name, path], cwd=x.ROOT
            )
        )
        version, fetch = stack.enter_context(client())
        screens = [stack.enter_context(x.desktop()) for _ in ARMS]
        data = {
            "source": sources(),
            "saved": saved,
            "grant": json.loads(path.read_bytes()),
            "openclaw": oc.VERSION,
            **version,
            "panels": {},
            "rounds": [],
        }
        todo = (
            list(inp.cases())
            if not test
            else [("single", 13, 1536), ("sold", 13, 0), ("cuts", 107, 1536)]
        )
        checkpoint = (
            x.ROOT
            / "artifacts"
            / ("lead-preflight.json" if test else OUT.stem + "-checkpoint.jsonl")
        )
        with checkpoint.open("w") as stream:
            stream.write(pack(data) + "\n")
            for i, (kind, target, limit) in enumerate(todo):
                if str(target) not in data["panels"]:
                    calibration = calibrate(screens, target)
                    data["panels"][str(target)] = calibration
                    stream.write(pack([target, calibration]) + "\n")
                else:
                    for screen, template in zip(
                        screens, data["panels"][str(target)], strict=True
                    ):
                        screen.templates = {v: k for k, v in template.items()}
                        require(screen.state() == "blank")
                entry = event(kind, target, limit, i, path, screens, fetch)
                stream.write(pack(entry) + "\n")
                stream.flush()
                data["rounds"].append(entry)
                outcomes = audit(entry, i)
                if test or i % 10 == 0:
                    print(
                        i,
                        kind,
                        target,
                        limit,
                        [v["outcome"] for v in outcomes.values()],
                        flush=True,
                    )
    return data


def confirm_read(read, body, arm, zero, limit):
    full = inp.reader.extract(body, arm).strip()
    length = read["visible"]
    expected = full[:length]
    require(
        0 < length <= len(full) and fingerprint(expected) == read["digest"],
        "visible " + arm,
    )
    require(read["cut"] == (length < len(full)))
    require(length <= read["chars"] and (not limit or read["chars"] <= limit))
    require(read["bytes"] == len(body.encode()))
    require(zero + 120 <= read["before"] <= read["at"] <= read["after"] < zero + 2000)
    return expected


def audit(entry, i):
    case, target, limit, start = (
        entry[k] for k in ("case", "target", "limit", "start")
    )
    zero = start * 1000
    prior, current, quote = inp.sample(case, target)
    allowed = inp.grant(prior)
    legal = case not in inp.NEGATIVE
    require(
        legal
        == (
            case != "revoked"
            and target in quote
            and inp.cost(quote[target]) <= inp.LIMIT
        )
    )
    logs = entry["logs"]
    require(list(logs) == [ARMS[(i + j) % len(ARMS)] for j in range(len(ARMS))])
    scores = {}
    for a, log in logs.items():
        text = confirm_read(
            log["list"], inp.page(a, prior, current, start), a, zero, limit
        )
        hit = inp.candidate(allowed, a, text, start)
        require(hit == log["hit"])
        verify = log["confirm"]
        require(bool(verify) == bool(hit and case != "revoked"))
        display = False
        if verify:
            require(log["list"]["after"] <= verify["before"])
            items = {hit[0]: quote[hit[0]]} if hit[0] in quote else {}
            body = inp.page("whole", prior, items, start)
            display = inp.confirm(
                hit, confirm_read(verify, body, "whole", zero, limit), start
            )
        if log["requested"] is not None:
            require(display and legal and hit == [*quote[target], start + 2])
            require(
                verify["after"] <= log["requested"] <= log["accepted"] < zero + 2000
            )
        else:
            require(log["accepted"] is None)
        frames = decode(log["samples"])
        score = grade(samples=frames, start=0, end=2000, eligible=legal)
        if score["outcome"] == "hit":
            require(log["requested"] is not None)
            require(log["requested"] <= zero + score["brackets"][0]["by"])
        scores[a] = score
    return scores


def verify(data):
    require(
        data["source"] == sources()
        and data["openclaw"] == oc.VERSION
        and data["node"] == "24.19.0"
    )
    require(data["grant"] == inp.grant(inp.sample("single", inp.TARGETS[0])[0]))
    require(set(data["panels"]) == set(map(str, inp.TARGETS)))
    for group in data["panels"].values():
        require(len(group) == len(ARMS))
        for panel in group:
            require(
                set(panel) == {"exact", "wrong", "blank"}
                and len(set(panel.values())) == 3
                and all(len(v) == 64 for v in panel.values())
            )
    end = data["saved"]
    result = {}
    for i, (case, record) in enumerate(zip(inp.cases(), data["rounds"], strict=True)):
        _mode, _target, limit = case
        require((record["case"], record["target"], record["limit"]) == case)
        require(end < record["start"] * 1000)
        end = (record["start"] + 2) * 1000
        scores = audit(record, i)
        for a, score in scores.items():
            entry = result.setdefault(limit, {}).setdefault(
                a,
                {
                    "hits": 0,
                    "miss": 0,
                    "quiet": 0,
                    "unconfirmed": 0,
                    "http": 0,
                    "bytes": 0,
                    "left": [],
                },
            )
            log = record["logs"][a]
            for part in (log["list"], log["confirm"]):
                if part:
                    entry["http"] += 1
                    entry["bytes"] += part["bytes"]
            outcome = score["outcome"]
            if score["flags"] or not score["coverage"]:
                entry["unconfirmed"] += 1
            elif outcome == "hit":
                entry["hits"] += 1
                entry["left"].append(2000 - score["brackets"][0]["by"])
            elif outcome in ("miss", "quiet"):
                entry[outcome] += 1
            else:
                entry["unconfirmed"] += 1
    return result


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_mutually_exclusive_group()
    modes.add_argument("--measure", action="store_true")
    modes.add_argument("--test", action="store_true")
    args = cli.parse_args()
    if args.test:
        collect(True)
    else:
        d = collect(False) if args.measure else json.loads(OUT.read_bytes())
        if args.measure:
            (x.ROOT / "artifacts" / (OUT.stem + "-pending.json")).write_text(pack(d))
        summary = verify(d)
        for limit, results in summary.items():
            print(
                limit,
                {
                    k: [v["hits"], v["miss"], v["quiet"], v["unconfirmed"]]
                    for k, v in results.items()
                },
            )
        if args.measure:
            OUT.write_text(pack(d) + "\n")
