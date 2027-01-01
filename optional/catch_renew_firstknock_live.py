"""Concurrent writes, file reads and independent cold checks in a disposable store."""

import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor

from tools import offerwatch_renew_firstknock as agent

from . import catch_renew_firstknock_store as lab

now = lab.prior.now
wait = lab.prior.wait
need = lab.need
CASES = {
    "early": 690,
    "second": 1690,
    "later": 3690,
    "short": 4690,
    "cache": 1300,
    "fee": 1300,
    "stock": 1300,
    "off": 1300,
    "other": 1300,
}
MODES = {
    "page3": (15, False),
    "hint3": (15, True),
    "page1": (5, False),
    "hint1": (5, True),
    "fast": (1, True),
    "repair": (1, True),
}
CAP = 110000


def emit(row):
    print(json.dumps(row, ensure_ascii=False), flush=True)


def check(watch, page, cart=None):
    tick = now()
    raw = json.dumps(
        {"op": "review", "watch": watch, "page": page, "now": tick, "cart": cart}
    )
    p = subprocess.run(
        [sys.executable, "-B", "-S", agent.__file__],
        input=raw.encode(),
        stdout=subprocess.PIPE,
        timeout=6,
        check=True,
    )
    return {"at": tick, "returned": now(), "action": json.loads(p.stdout)["action"]}


def page(shop):
    return shop.offer() | {"sku": "OW-D", "id": shop.seed["id"]}


def trial(shop, name, index, pool):
    start = (now() // 1000 + 3) * 1000
    stop = start + 6000

    def write(amount, stock=True):
        return shop.call(
            "sale",
            "set",
            amount=amount,
            stock=stock,
            start=start // 1000 - 8,
            stop=stop // 1000,
        )

    setup = write(118000)
    before = page(shop)
    need(
        before["price"] == 118000
        and agent.epoch(before["offer"]["validThrough"]) == stop
    )
    watch = {
        "enabled": name != "off",
        "prior": 118000,
        "sku": "OW-D",
        "id": shop.seed["id"],
        "cap": CAP,
        "seen": False,
    }
    first = shop.stamp()
    markers = [first]
    tag = agent.tag(first, watch["id"])
    state = {
        key: {"busy": False, "done": False, "tag": tag, "retry": 0} for key in MODES
    }
    timing = []
    visits = []
    lock = threading.Lock()
    jobs = []
    emit({"start": name})
    need(sys.stdin.readline() == "ok\n" and now() < start)

    def save():
        wait(start + CASES[name])
        begin = now()
        if name == "other":
            result = shop.call("knock", "move", price=89100 + index, other=True)
        else:
            result = write(105000, name != "stock")
        return {"begin": begin, "end": now(), "result": result, "stamp": shop.stamp()}

    def visit(i, arms, raw):
        begin = now()
        stale = name == "cache" and begin < start + 2200
        current = before if stale else page(shop)
        checked = check(watch, current)
        data = {
            "i": i,
            "arms": arms,
            "begin": begin,
            "cached": stale,
            "page": current,
            "result": checked,
        }
        action = checked["action"]
        if action == "quote":
            cart = shop.call("sale", "quote", fee=5001 if name == "fee" else 5000)
            # CLI quote validates guest, item id, exact SKU, KRW and quantity one.
            cart |= {"sku": "OW-D", "quantity": 1, "currency": "KRW"}
            data["cart"] = cart
            data["confirm"] = check(watch, current, cart)
            action = data["confirm"]["action"]
        with lock:
            end = now()
            data["end"] = end
            for key in arms:
                item = state[key]
                item["busy"] = False
                if action not in ("hold", "expired"):
                    item["tag"] = agent.tag(raw, watch["id"])
                if key == "repair" and action == "quiet":
                    item["retry"] = 0 if item["retry"] else end + 700
                if action in ("over", "unavailable", "candidate"):
                    item["done"] = True
            visits.append(data)
            if action == "candidate" and end < stop:
                emit(
                    {
                        "cards": arms,
                        "amount": data["cart"]["result"]["total"],
                        "stop": stop,
                    }
                )

    writer = pool.submit(save)
    for i in range(1, 30):
        wait(start + 200 * i)
        with lock:
            tick = now()
            if tick >= stop:
                break
            due = [
                k
                for k, (stride, _) in MODES.items()
                if watch["enabled"]
                and not i % stride
                and not state[k]["done"]
                and not state[k]["busy"]
            ]
            read = any(MODES[k][1] for k in due)
            raw = shop.stamp() if read else first
            if raw not in markers:
                markers.append(raw)
            arms = []
            for key in due:
                task = state[key]
                if MODES[key][1]:
                    force = bool(task["retry"] and task["retry"] <= tick)
                    if (
                        agent.wake(raw, watch["id"], task["tag"], True, force)["action"]
                        == "wait"
                    ):
                        continue
                arms.append(key)
                task["busy"] = True
            timing.append([i, tick, due, markers.index(raw) if read else None, arms])
            if arms:
                jobs.append(pool.submit(visit, i, arms, raw))
    for j in jobs:
        j.result()
    saved = writer.result()
    wait(stop + 1040)
    closed = shop.call("sale", "close")
    ended = shop.stamp()
    if name == "stock":
        shop.call("auto", "stock", yes=True)
    regular = shop.call("sale", "quote", fee=0)
    return {
        "name": name,
        "start": start,
        "stop": stop,
        "before": before,
        "watch": watch,
        "setup": setup,
        "markers": markers,
        "timing": timing,
        "saved": saved,
        "visits": sorted(visits, key=lambda r: r["i"]),
        "close": closed,
        "closedMarker": ended,
        "normalCart": regular,
    }


def run():
    for zone in ("Asia/Seoul", "UTC"):
        with lab.shop(zone) as shop, ThreadPoolExecutor(max_workers=8) as pool:
            need(shop.call("auto", "activate")["active"])
            for other in (False, True):
                need(shop.call("auto", "edit", state="enable", other=other)["saved"])
            emit({"versions": shop.versions, "seed": shop.seed, "other": shop.other})
            for index, name in enumerate(
                CASES if zone == "Asia/Seoul" else reversed(CASES)
            ):
                emit({"finished": trial(shop, name, index, pool)})
                need(sys.stdin.readline() == "ok\n")


if __name__ == "__main__":
    lab.isolated()
    run()
