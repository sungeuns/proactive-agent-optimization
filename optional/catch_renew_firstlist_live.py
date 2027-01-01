"""Same real product, same reconnect, same guest quote. Only local display is allowed."""

import json
import sys

from tools import offerwatch_renew_firstlist as agent

from . import catch_renew_firstknock_live as base
from . import catch_renew_firstlist_store as lab

now, wait, need, emit = base.now, base.wait, lab.need, base.emit
CASES = {
    **{f"first{x}": x for x in (0, 63, 64, 65, 128)},
    "last": 128,
    "missing": 128,
    **{f"other{x}": x for x in (1, 63, 64, 65, 128)},
    "fee": 65,
    "stock": 65,
    "off": 65,
}
MODES = ("page", "buckets", "recent", "tail", "head", "hybrid")


def plans(watch, old, files, prior, marker):
    item = watch["id"]
    if not watch["enabled"]:
        return {m: {"check": [], "reads": []} for m in MODES}
    selected = {
        "page": {"check": [item], "reads": []},
        "buckets": {
            "check": [item]
            if base.agent.tag(marker, item) != base.agent.tag(prior, item)
            else [],
            "reads": ["changed.txt"],
        },
        "recent": {
            "check": [item] if item in json.loads(files["tail.json"])["ids"] else [],
            "reads": ["tail.json"],
        },
    }
    for mode in MODES[3:]:
        reads = []

        def read(name, reads=reads):
            reads.append(name)
            return files[name]

        selected[mode] = agent.choose([item], old, read, mode) | {"reads": reads}
    return selected


def trial(shop, name):
    stop = (now() // 1000 + 8) * 1000
    start = stop - 18000

    def write(amount, stock=True):
        return shop.call(
            "sale",
            "set",
            amount=amount,
            stock=stock,
            start=start // 1000,
            stop=stop // 1000,
        )

    setup = write(118000)
    before = base.page(shop)
    need(
        before["price"] == 118000
        and base.agent.epoch(before["offer"]["validThrough"]) == stop
    )
    pid = shop.seed["id"]
    watch = {
        "enabled": name != "off",
        "id": pid,
        "prior": 118000,
        "sku": "OW-D",
        "cap": 110000,
        "seen": False,
    }
    old = json.loads((shop.path / "head.json").read_text())
    prior = shop.marker.read_text()
    emit({"start": name})
    need(sys.stdin.readline() == "ok\n")
    began = now()
    changed = None
    if name != "last" and not name.startswith("other"):
        changed = write(105000, name != "stock")
    count = CASES[name]
    saves = shop.call("knock", "repeat", count=count, other=True, raw=False)
    if name == "last":
        changed = write(105000)
    end = now()
    files = shop.files()
    expected = old["end"] + count + int(changed is not None)
    need(json.loads(files["tail.json"])["end"] == expected)
    # Capture only the files which span the gap, not previous unrelated history.
    files = {
        k: v
        for k, v in files.items()
        if k in ("head.json", "tail.json") or int(k[17:-5]) >= old["end"] // 64
    }
    if name == "missing":
        del files[f"{old['run']}-{old['end'] // 64}.json"]
    marker = shop.marker.read_text()
    selected = plans(watch, old, files, prior, marker)
    arms = [mode for mode, row in selected.items() if row["check"]]
    visit = None
    if arms:
        t0 = now()
        page = base.page(shop)
        first = base.check(watch, page)
        visit = {"start": t0, "page": page, "review": first}
        if first["action"] == "quote":
            cart = shop.call("sale", "quote", fee=5001 if name == "fee" else 5000)
            cart |= {"sku": "OW-D", "currency": "KRW", "quantity": 1}
            last = base.check(watch, page, cart)
            visit.update(cart=cart, confirm=last)
            if last["action"] == "candidate" and now() < stop:
                emit({"cards": arms, "amount": cart["result"]["total"], "stop": stop})
    wait(stop + 1030)
    closed = shop.call("sale", "close")
    if name == "stock":
        shop.call("auto", "stock", yes=True)
    regular = shop.call("sale", "quote", fee=0)
    return {
        "name": name,
        "start": began,
        "stop": stop,
        "setup": setup,
        "before": before,
        "old": old,
        "watch": watch,
        "prior": prior,
        "saves": saves,
        "saved": {"end": end, "changed": changed},
        "files": files,
        "marker": marker,
        "selection": selected,
        "visit": visit,
        "close": closed,
        "normalCart": regular,
    }


def run():
    for zone in ("Asia/Seoul", "UTC"):
        with lab.shop(zone) as shop:
            need(shop.call("auto", "activate")["active"])
            for other in (False, True):
                need(shop.call("auto", "edit", state="enable", other=other)["saved"])
            emit({"versions": shop.versions, "seed": shop.seed, "other": shop.other})
            for name in CASES if zone == "Asia/Seoul" else reversed(CASES):
                emit({"finished": trial(shop, name)})
                need(sys.stdin.readline() == "ok\n")


if __name__ == "__main__":
    lab.isolated()
    run()
