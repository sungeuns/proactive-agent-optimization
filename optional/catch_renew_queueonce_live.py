"""Process death, new guest carts and calibrated isolated Dunst displays."""

import base64
import json
import subprocess
import sys
import zlib
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from threading import Event
from unittest.mock import patch

from tools import offerwatch_renew_onecheck_offer as offer
from tools import offerwatch_renew_queueonce as queue

from . import catch_renew_clock_cases as seller
from . import catch_renew_rechecktime_live as old
from .catch_renew_wave_live import MS, NS, need, query, sleep_until, stamp

CASES = (
    "normal",
    "before",
    "after",
    "spent",
    "take",
    "stock",
    "fee",
    "price",
    "lower",
    "revoke",
    "replace",
    "edge",
)
ARMS = list(product(("html", "json"), ("direct", "repeat", "fresh", "queue")))


def capture(start, desks, stop):
    frames = []
    for i in range(500):
        sleep_until(start + i * 25 * MS)
        frames.append([[NS(), s.state()] for s in desks])
        if stop.is_set():
            break
    return frames


def child(command):
    start = NS()
    result = subprocess.run(
        [sys.executable, "-B", "-m", "optional.catch_renew_queueonce_worker"],
        input=json.dumps(command).encode(),
        stdout=subprocess.PIPE,
        check=False,
        timeout=10,
    )
    need(result.returncode in (0, 73, 74, 75, 76))
    return {
        **json.loads(result.stdout),
        "start": start,
        "closed": NS(),
        "code": result.returncode,
    }


def batch(pool, desks, commands, role, indices):
    start = NS()
    need(all(s.state() == "blank" for s in desks))
    stop = Event()
    frames = pool.submit(capture, start, desks, stop)
    try:
        jobs = {
            str(i): pool.submit(child, dict(commands[i], role=role)) for i in indices
        }
        results = {k: f.result() for k, f in jobs.items()}
        last = NS()
        if any("issue" in item for item in results.values()):
            sleep_until(last + 915 * MS)
        else:
            sleep_until(last + 100 * MS)
    finally:
        stop.set()
    samples = frames.result()
    need(all(s.state() == "blank" for s in desks))
    return {
        "role": role,
        "start": start,
        "jobs": results,
        "last": last,
        "frames": samples,
    }


def experiment(ctx, desks, root, rep, pool, scene, config):
    ask = ctx[0]
    arms = ARMS[:: -1 if rep else 1]
    sku = {"stock": "OW-C", "fee": "OW-F"}.get(scene, "OW-A")
    sale = ask(
        "shelf",
        op="clock",
        **config,
        ends=dict.fromkeys(seller.SKUS, 2 if scene == "edge" else 30),
    )
    until = sale["catalog"][sku]["until"]
    now = stamp()
    doc = queue.agent.example(now)
    row = doc["watches"][0]
    row.update(sku=sku, until=until, cost=125)
    doc["watches"] = [row]
    jobs = []
    payload = {}
    paths = []
    for i, (fmt, method) in enumerate(arms):
        file = root / (scene + str(i) + ".json")
        file.write_text(json.dumps(doc))
        paths.append(file)
        raw = offer.encode(seller.document(sale["catalog"][sku], fmt, True), fmt, "H7")
        payload[fmt] = raw
        jobs.append(
            {
                "role": "",
                "ctx": ctx[2:4],
                "method": method,
                "format": fmt,
                "sku": sku,
                "event": "H7",
                "raw": raw,
                "scene": scene,
                "path": str(file),
                "binding": queue.lease.ticket(file, sku),
                "bus": desks[i].env["DBUS_SESSION_BUS_ADDRESS"],
            }
        )
    rec = {
        "scene": scene,
        "sale": sale,
        "raw": payload,
        "row": row.copy(),
        "arms": arms,
    }
    rounds = [batch(pool, desks, jobs, "stage", range(len(jobs)))]
    queue_ids = [i for i, a in enumerate(arms) if a[1] == "queue"]
    if scene in ("normal", "after", "spent", "take"):
        render = batch(pool, desks, jobs, "render", queue_ids)
        rounds.append(render)
        if scene == "take":
            sleep_until((max(q["expires"] for q in render["jobs"].values()) + 3) * MS)
    if scene in ("stock", "fee", "price", "lower"):
        change = config.copy()
        if scene == "stock":
            change["reserve"] = "OW-C"
        if scene == "fee":
            change["extra"] = "OW-F"
        if scene == "price":
            change["prices"] = {**change["prices"], sku: 96001}
        if scene == "lower":
            change["prices"] = {**change["prices"], sku: 95000}
        rec["change"] = ask("shelf", op="change", **change)
    if scene in ("revoke", "replace"):
        if scene == "revoke":
            row["state"] = "revoked"
        else:
            newer = stamp()
            row.update(receivedAt=newer, hint={"reviewAt": newer})
        for p in paths:
            p.write_text(json.dumps(doc))
        rec["replacement"] = row
    if scene != "normal":
        rec["reference"] = query(ctx, "cart", [sku])[0]
        if scene == "edge":
            sleep_until((until - 900) * MS)
        indices = [i for i, a in enumerate(arms) if a[1] != "direct"]
        rounds.append(batch(pool, desks, jobs, "retry", indices))
    rec["rounds"] = rounds
    print(
        scene,
        [
            [
                len(b["jobs"]),
                sum("cart" in j for j in b["jobs"].values()),
                sum("issue" in j for j in b["jobs"].values()),
            ]
            for b in rounds
        ],
        file=sys.stderr,
        flush=True,
    )
    return rec


def run(ctx, desks, root, rep):
    sample = desks[0]
    blank = sample.stable()
    old.nd.PANEL["lower"] = ("OfferWatch   /   OW-A", "배송비 포함 99,000원")
    tag = sample.send("lower")
    label = sample.stable(blank)
    need(label not in sample.templates)
    lower = base64.b64encode(zlib.compress(sample.pixels())).decode()
    sample.close(tag)
    need(sample.stable() == blank)
    for desk in desks:
        desk.templates = {**desk.templates, label: "lower"}
    config = {
        "rates": {"04524": 4000, "63122": 4001},
        "out": None,
        "reserve": None,
        "extra": "",
        "prices": dict.fromkeys(seller.SKUS, 97000),
    }
    setup = ctx[0]("shelf", op="change", **config)
    baseline = [query(ctx, "cart", [k])[0] for k in seller.SKUS]
    config.update(prices=dict.fromkeys(seller.SKUS, 96000))
    cases = CASES[:: -1 if rep else 1]
    if sys.argv[1] == "smoke":
        cases = ("normal", "after", "stock", "edge")
    with ThreadPoolExecutor(max_workers=10) as pool:
        results = [
            experiment(ctx, desks, root, rep, pool, scene, config) for scene in cases
        ]
    return {
        "setup": setup,
        "baseline": baseline,
        "scenes": results,
        "lower": [label, lower],
    }


if __name__ == "__main__":
    with (
        patch.object(old.base, "study", old.study),
        patch.object(old.d, "LANES", range(len(ARMS))),
        patch.object(old, "run", run),
    ):
        old.base.main(sys.argv[1])
