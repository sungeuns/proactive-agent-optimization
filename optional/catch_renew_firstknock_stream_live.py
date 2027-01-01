"""Wall-clock comparison after finding costly repeated reads in the initial trial."""

import sys
from concurrent.futures import ThreadPoolExecutor

from . import catch_renew_firstknock_station as network

live = network.live
lab = live.lab
agent = live.agent
now = live.now
wait = live.wait
need = live.need
MODES = ("page", "file", "stream", "backup3", "backup1")
PUSH = MODES[2:]
CASES = {
    "early": 810,
    "late": 4330,
    "stale": 1200,
    "lost": 1200,
    "miss": 4230,
    "other": 1500,
    "fee": 1600,
    "idle": None,
}


def test(shop, listener, name, index, pool):
    t = (now() // 1000 + 3) * 1000
    stop = t + 6000

    def change(amount):
        return shop.call(
            "sale",
            "set",
            amount=amount,
            stock=True,
            start=t // 1000 - 10,
            stop=stop // 1000,
        )

    setup = change(118000)
    baseline = listener.until(shop.stamp())
    first = baseline["body"]
    before = live.page(shop)
    need(before["price"] == 118000)
    watch = {
        "enabled": True,
        "id": 10,
        "sku": "OW-D",
        "prior": 118000,
        "cap": 110000,
        "seen": False,
    }
    live.emit({"start": name})
    need(sys.stdin.readline() == "ok\n" and now() < t)

    def save():
        if name == "idle":
            return None
        wait(t + CASES[name])
        at = now()
        result = (
            shop.call("knock", "move", price=90150 + index, other=True)
            if name == "other"
            else change(105000)
        )
        return {"at": at, "result": result, "body": shop.stamp(), "end": now()}

    def examine(keys):
        start = now()
        old = name == "stale" and start < t + 2200
        page = before if old else live.page(shop)
        verdict = live.check(watch, page)
        item = {"begin": start, "keys": keys, "old": old, "page": page, "read": verdict}
        if verdict["action"] == "quote":
            q = shop.call("sale", "quote", fee=5001 if name == "fee" else 5000)
            item["quote"] = q | {"currency": "KRW", "quantity": 1, "sku": "OW-D"}
            item["decision"] = live.check(watch, page, item["quote"])
        item["end"] = now()
        return item

    wait(t)
    writer = pool.submit(save)
    tag0 = agent.tag(first, 10)
    tags = dict.fromkeys(MODES, tag0)
    retired = set()
    tasks = {}
    checks = []
    actions = []
    retry = {}

    def process():
        for f in list(tasks):
            if f.done():
                visit = f.result()
                checks.append(visit)
                decision = visit.get("decision", visit["read"])["action"]
                active = visit["keys"]
                for k in active:
                    tags[k] = tasks[f] or tags[k]
                    if decision == "quiet" and k in PUSH and k not in retry:
                        retry[k] = visit["end"] + 1000
                    elif decision == "quiet" and k == "file" and k not in retry:
                        retry[k] = 0
                    elif decision in ("candidate", "over", "unavailable"):
                        retired.add(k)
                if decision == "candidate" and now() < stop:
                    live.emit(
                        {
                            "cards": active,
                            "amount": visit["quote"]["result"]["total"],
                            "stop": stop,
                        }
                    )
                del tasks[f]

    busy = {}

    def act(typ, body, keys, when):
        value = agent.tag(body, 10) if body else None
        eligible = [
            k
            for k in keys
            if k not in retired and (k not in busy or busy[k] not in tasks)
        ]
        selected = []
        for k in eligible:
            if (
                k == "page"
                or typ == "retry"
                or (k == "file" and retry.get(k) == 0)
                or tags[k] != value
            ):
                selected.append(k)
                if k in retry:
                    retry[k] = -1
        actions.append(
            {
                "kind": typ,
                "at": when,
                "eligible": eligible,
                "selected": selected,
                "body": body,
            }
        )
        if selected:
            job = pool.submit(examine, selected)
            tasks[job] = value
            for k in selected:
                busy[k] = job

    target = 1
    while now() < stop:
        process()
        tick = now()
        if target < 6 and tick >= t + target * 1000:
            keys = ["page", "file", "backup1"]
            if target == 3:
                keys.append("backup3")

            def due(k):
                return k not in retired and (k not in busy or busy[k] not in tasks)

            raw = shop.stamp() if any(due(k) for k in keys[1:]) else None
            act("tick", raw, keys, tick)
            target += 1
        due_retries = [k for k in PUSH if 0 < retry.get(k, -1) <= now()]
        if due_retries:
            act("retry", None, due_retries, now())
        event = listener.next(0.008)
        if event:
            if name in ("lost", "miss"):
                actions.append(
                    {
                        "kind": "lost",
                        "at": now(),
                        "body": event["body"],
                        "eligible": [],
                        "selected": [],
                    }
                )
            else:
                act("push", event["body"], PUSH, now())
    saved = writer.result()
    while tasks:
        process()
        wait(now() + 2)
    wait(stop + 1030)
    closed = shop.call("sale", "close")
    restored = listener.until(shop.stamp())
    normal = shop.call("sale", "quote", fee=0)
    return {
        "name": name,
        "start": t,
        "stop": stop,
        "watch": watch,
        "setup": setup,
        "before": before,
        "first": first,
        "saved": saved,
        "events": actions,
        "checks": checks,
        "closed": closed,
        "restored": restored["body"],
        "cart": normal,
    }


def run():
    for zone in ("UTC", "Asia/Seoul"):
        with lab.shop(zone) as shop, ThreadPoolExecutor(max_workers=8) as pool:
            need(shop.call("auto", "activate")["active"])
            for other in (False, True):
                need(shop.call("auto", "edit", state="enable", other=other)["saved"])
            live.emit({"versions": shop.versions})
            with network.stream(shop) as (reader, sent):
                for i, name in enumerate(CASES if zone == "UTC" else reversed(CASES)):
                    live.emit({"finished": test(shop, reader, name, i, pool)})
                    need(sys.stdin.readline() == "ok\n")
            live.emit({"traffic": sent, "received": reader.messages})


if __name__ == "__main__":
    lab.isolated()
    run()
