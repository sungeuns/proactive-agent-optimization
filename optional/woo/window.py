"""One real minute in a disposable store with an intentionally delayed scheduler."""

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zoneinfo import ZoneInfo

from pao.core import Agent
from pao.demo import offer
from tools.woo_dates import HEADER, review

from .compare import CEILING, ROOT, browser

REPORT = ROOT / "results/woo-window.json"
SKUS = ("MINUTE", "SECOND", "UTC")


def now():
    return int(time.time())


def intervals(start):
    times = [
        datetime.fromtimestamp(t, ZoneInfo("Asia/Seoul")) for t in (start, start + 60)
    ]
    minute, second = [
        [t.isoformat(timespec=spec) for t in times] for spec in ("minutes", "seconds")
    ]
    raw = ",".join(HEADER) + "\nUTC," + ",".join(minute) + "\n"
    text = review(raw.encode(), "Asia/Seoul")[1]
    return dict(
        zip(SKUS, [minute, second, text.splitlines()[1].split(",")[1:]], strict=True)
    )


def registration(path, initial, end):
    agent = Agent(path, now)
    baseline = offer(1, total=initial, sku="UTC", until=end)
    subs = {}
    for style in (0, 1):
        for reader in ("narrow", "broad"):
            for arm in ("a", "b"):
                key = f"{style}_{reader}_{arm}"
                sid = agent.propose(
                    baseline,
                    "offline",
                    approved=True,
                    ceiling=CEILING,
                    kind="price",
                    expires=end,
                )
                agent.decide(sid, baseline, 1, "setup", activate=True)
                subs[key] = sid
    return subs


def read(ask, ids, terms, path, subs, start):
    doc = ask("pages", ids=[ids["UTC"]])[0]
    terms_only = {"sku": "UTC", "coupon": 10000, "terms": terms}
    result = browser({"cases": [terms_only], "pages": [doc]})
    # The synthetic observer independently prices the same guest basket for both arms.
    quote = ask("rest", id=ids["UTC"], coupon="save10", postcode="04524")
    rows = {}
    agent = Agent(path, now)
    for item in result["rows"]:
        for reader in ("narrow", "broad"):
            for arm, value in zip(("a", "b"), item[reader], strict=True):
                key = f"{item['style']}_{reader}_{arm}"
                sid = subs[key]
                decision = "withheld"
                if (
                    quote["status"] == "ready"
                    and quote["currency"] == "KRW"
                    and quote["sku"] == "UTC"
                    and quote["count"] == 1
                    and quote["coupon_applied"]
                    and quote["total"] == value
                    and value is not None
                    and value <= CEILING
                ):
                    agent.note_change(sid, 2)
                    snapshot = offer(2, total=value, sku="UTC", until=start + 60)
                    decision = agent.decide(sid, snapshot, 2, "sale")
                rows[key] = {"guess": value, "decision": decision, "received": None}
    keys = {sid: key for key, sid in subs.items()}
    for row in Agent(path, now).receipts():
        entry = rows[keys[row["sub"]]]
        if entry["guess"] != row["total"] or row["sku"] != "UTC":
            raise RuntimeError("Mismatched receipt")
        entry["received"] = row["received"] - start
    return {"verified_total": quote["total"], "elapsed": now() - start, "cases": rows}


def run(observer=None):
    from .runtime import store

    with store() as ask, TemporaryDirectory(prefix="ow-wall-") as temp:
        versions = ask("versions")
        items = [
            {"sku": key, "price": 100000, "regular": 150000, "future": True}
            for key in SKUS
        ]
        seed = ask("seed", items=items, before_coupon=True)
        ids = seed["ids"]
        path = Path(temp) / "agent.sqlite"
        start = ((now() + 25) // 60 + 1) * 60
        windows = intervals(start)
        projection = ask("window", rows=windows)
        result = {
            "versions": versions,
            "start_epoch": start,
            "inputs": windows,
            "stored": {k: v["dates"] for k, v in projection.items()},
            "samples": {},
            "scheduler": [],
        }

        def sample(name):
            snapshot = {}
            for sku in SKUS:
                q = ask("rest", id=ids[sku], coupon="save10", postcode="04524")
                if (
                    q["status"] != "ready"
                    or q["sku"] != sku
                    or q["currency"] != "KRW"
                    or not q["coupon_applied"]
                    or q["count"] != 1
                ):
                    raise RuntimeError("Unexpected cart")
                snapshot[sku] = {"total": q["total"], "elapsed": now() - start}
            result["samples"][name] = snapshot
            print(name, snapshot, flush=True)
            return snapshot["UTC"]["total"]

        def wait(offset):
            time.sleep(max(0, start + offset - time.time()))

        def tick():
            result["scheduler"].append(ask("window", tick=True)["completed"] - start)

        subs = registration(path, sample("early"), start + 60)
        result["registered"] = now() - start
        if observer is not None:
            observer.start(start, list(subs))
        wait(2)
        sample("due")
        wait(10)
        tick()
        sample("running")
        result["inbox"] = read(ask, ids, seed["terms"], path, subs, start)
        if observer is not None:
            observer.show(result["inbox"])
        print("verified", result["inbox"], flush=True)
        wait(62)
        sample("ended")
        wait(70)
        tick()
        sample("closed")
        result["orders"] = ask("orders")["count"]
        result["final_receipts"] = len(Agent(path, now).receipts())
        if observer is not None:
            result["screens"] = observer.finish()
        return result


def expected_dates(start):
    return [
        datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        for t in (start, start + 60)
    ]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    measured = run()
    output = json.dumps(measured, sort_keys=True, indent=2) + "\n"
    if args.save:
        REPORT.write_text(output, encoding="utf8")
    else:
        print(output, end="")
