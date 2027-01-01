"""Compare three IMAP consumers of the same local GreenMail SMTP deliveries."""

import argparse
import json
import re
import smtplib
import sys
import threading
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from email import policy
from email.parser import BytesParser
from time import monotonic_ns

from pao.core import require

from .inbox_lab import HOST, PIN, ROOT, lab

REPORT = ROOT / "results/inbox-lab.json"
CASES = {
    "listening": (0, 0, 1),
    "away": (1, 0, 0),
    "before_idle": (0, 1, 0),
    "burst": (0, 0, 4),
    "split": (1, 0, 2),
    "quiet": (0, 0, 0),
}
ARMS = ("latest", "backlog", "resume")
RUNS = 6


def select_inbox(m):
    ok, values = m.select(readonly=True)
    require(ok == "OK" and len(values) == 1)
    validity = m.response("UIDVALIDITY")[1]
    require(len(validity) == 1 and validity[0].isdigit())
    return int(values[0]), int(validity[0])


def search(m, cursor):
    ok, data = m.uid("SEARCH", None, "UID", f"{cursor + 1}:*")
    require(ok == "OK" and len(data) == 1)
    ids = [int(i) for i in data[0].split() if int(i) > cursor]
    require(ids == sorted(set(ids)))
    return ids


def fetch(m, selector, index):
    ok, rows = m.uid("FETCH", selector, "(UID FLAGS BODY.PEEK[])")
    require(ok == "OK")
    obtained = []
    for row in rows:
        if not isinstance(row, tuple):
            require(row == b")")
            continue
        h, body = row
        match = re.search(rb"UID ([0-9]+) ", h)
        require(match and b"\\Seen" not in h)
        uid = int(match[1])
        msg = BytesParser(policy=policy.default).parsebytes(body)
        require(msg["To"] == f"buyer{index}@example.invalid")
        require(
            msg["Subject"] == "OfferWatch fixture"
            and msg["From"] == "store@example.invalid"
        )
        label = int(msg["X-Trial-Label"])
        require(msg.get_payload().strip() == f"synthetic notice {label}")
        obtained.append([uid, label])
    return obtained


def proof(m, ids, index):
    if not ids:
        return []
    obtained = fetch(m, ",".join(map(str, ids)), index)
    require([v[0] for v in obtained] == ids)
    return obtained


def send(smtp, index, label):
    sender = "store@example.invalid"
    receiver = f"buyer{index}@example.invalid"
    raw = (
        f"From: {sender}\r\nTo: {receiver}\r\nSubject: OfferWatch fixture\r\n"
        f"X-Trial-Label: {label}\r\n\r\nsynthetic notice {label}\r\n"
    )
    require(not smtp.sendmail(sender, receiver, raw))


def receive(channel, arm, cursor, index, stamp, gate):
    selected, validity = select_inbox(channel)
    rounds = []

    def catch_up():
        nonlocal cursor
        t = stamp()
        ids = search(channel, cursor)
        if arm == "latest":
            ids = ids[-1:]
        checked = proof(channel, ids, index)
        if ids:
            cursor = ids[-1]
        rounds.append([t, stamp(), checked])

    if arm == "resume":
        catch_up()
    gate.wait()
    gate.wait()
    with channel.idle(duration=0.5) as it:
        gate.wait()
        gate.wait()
        signal = next((int(data[0]) for typ, data in it if typ == "EXISTS"), None)
        when = stamp()
    if signal is not None:
        catch_up()
    return {
        "selected": selected,
        "validity": validity,
        "wake": signal,
        "observed": when,
        "reads": rounds,
    }


def trial(box, smtp, pool, index, kind, cursor, start_label):
    begin = monotonic_ns()

    def stamp():
        return (monotonic_ns() - begin) // 1000

    out = []
    a, b, c = CASES[kind]

    def deliver(n):
        for _ in range(n):
            label = start_label + len(out)
            t = stamp()
            send(smtp, index, label)
            out.append([label, t, stamp()])

    deliver(a)
    with ExitStack() as sessions:
        views = [sessions.enter_context(box.connect(index)) for _ in ARMS]
        gate = threading.Barrier(len(ARMS) + 1, timeout=4)
        jobs = {
            k: pool.submit(receive, m, k, cursor, index, stamp, gate)
            for k, m in zip(ARMS, views, strict=True)
        }
        gate.wait()
        deliver(b)
        gate.wait()
        gate.wait()
        deliver(c)
        gate.wait()
        clients = {k: j.result(timeout=5) for k, j in jobs.items()}
    with box.connect(index) as check:
        total, validity = select_inbox(check)
        pairs = proof(check, search(check, cursor), index)
        require(check.uid("SEARCH", None, "SEEN") == ("OK", [b""]))
        require(all(arm.pop("validity") == validity for arm in clients.values()))
    return {
        "case": kind,
        "index": index,
        "before": cursor,
        "mail": out,
        "audit": pairs,
        "total": total,
        "arms": clients,
    }, validity


def schedule():
    kinds = list(CASES)
    for i in range(RUNS):
        for j, k in enumerate(kinds[i:] + kinds[:i]):
            yield k, j % 2


def measure():
    require(sys.version_info[:2] == (3, 14))
    with (
        lab() as box,
        smtplib.SMTP(HOST, box.smtp, local_hostname="localhost", timeout=5) as smtp,
        ThreadPoolExecutor(3) as pool,
    ):
        current = [0, 0]
        validity = {}
        label = 1
        data = []
        for kind, index in schedule():
            row, v = trial(box, smtp, pool, index, kind, current[index], label)
            require(validity.setdefault(index, v) == v)
            label += len(row["mail"])
            if row["audit"]:
                current[index] = row["audit"][-1][0]
            data.append(row)
            print(
                kind,
                index,
                row["total"],
                [r["wake"] for r in row["arms"].values()],
                flush=True,
            )
    return {"pin": PIN, "python": sys.version.split()[0], "trials": data}


def verify(data):
    require(data["pin"] == PIN and data["python"].startswith("3.14."))
    current = [0, 0]
    total = [0, 0]
    label = 1
    scores = {k: Counter() for k in CASES}
    for row, (kind, index) in zip(data["trials"], schedule(), strict=True):
        stats = scores[kind]
        require(row["case"] == kind and row["index"] == index)
        require(row["before"] == current[index] and set(row["arms"]) == set(ARMS))
        a, b, c = CASES[kind]
        count = a + b + c
        mail = row["mail"]
        pairs = row["audit"]
        require(len(pairs) == len(mail) == count)
        last = 0
        for (uid, entry), (n, t, u) in zip(pairs, mail, strict=True):
            require(n == entry == label and uid > current[index] and last <= t < u)
            last = u
            current[index] = uid
            label += 1
        stats["sent"] += count
        stats["rounds"] += 1
        for key, arm in row["arms"].items():
            require(arm["selected"] == total[index] + a and arm["observed"] >= last)
            wake = arm["wake"]
            require(
                wake is None
                or (type(wake) is int and total[index] < wake <= total[index] + count)
            )
            start = key == "resume"
            require(len(arm["reads"]) == int(start) + int(wake is not None))
            seen = []
            for j, (t, u, found) in enumerate(arm["reads"]):
                require(0 < t < u)
                if start and j == 0:
                    require(
                        u <= arm["observed"]
                        and t >= max([x[2] for x in mail[:a]] + [0])
                    )
                    require(not mail[a:] or u <= mail[a][1])
                    require(found == pairs[:a])
                else:
                    require(arm["observed"] <= t)
                    require(
                        found == (pairs[-1:] if key == "latest" else pairs[len(seen) :])
                    )
                seen.extend(found)
                stats[key + "_searches"] += 1
                stats[key + "_fetches"] += bool(found)
            require(len(seen) == len({n for _, n in seen}))
            stats[key + "_wakes"] += wake is not None
            stats[key + "_read"] += len(seen)
        total[index] += count
        require(row["total"] == total[index])
    return {k: dict(r) for k, r in scores.items()}


def canonical(data):
    return (json.dumps(data, sort_keys=True, indent=2) + "\n").encode()


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    a = cli.parse_args()
    if a.measure:
        require(not REPORT.exists())
    dataset = measure() if a.measure else json.loads(REPORT.read_bytes())
    summary = verify(dataset)
    if a.measure:
        with REPORT.open("xb") as f:
            f.write(canonical(dataset))
    require(canonical(dataset) == REPORT.read_bytes())
    for k, v in summary.items():
        print(k, v)
