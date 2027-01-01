"""Measure catalog, bulletin and two native alternatives on a private WooCommerce server."""

import json
import sys
import time
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_bulletin_native_live as lab
from .catch_renew_bulletin_native_live import (
    BULLETIN,
    CATALOG,
    FIELDS,
    STORE,
    base,
    need,
    request,
    shop,
)

NARROW = "id,sku,prices.price,prices.regular_price,is_in_stock"


def pins():
    return {
        str(p.relative_to(lab.ROOT)): sha256(p.read_bytes()).hexdigest()
        for p in (
            Path(__file__),
            Path(lab.__file__),
            lab.PHP,
            lab.PLUGIN,
            lab.ROOT / "research/catch-renew-bulletin-native-plan.ko.md",
            lab.HERE / "catch_renew_bulletin_native_run.sh",
            Path(base.__file__),
            base.BOOT,
            base.SERVER,
            Path(base.runtime.__file__),
        )
    }


def store_page(i=1, on_sale=False, narrow=False):
    return (
        STORE
        + f"products?per_page=100&orderby=id&order=asc&page={i}"
        + ("&on_sale=true" if on_sale else "")
        + "&_fields="
        + (NARROW if narrow else FIELDS)
    )


def extra_routes():
    src = lab.router()
    needle = "$routes[] = $query.'&on_sale=true&'.$select;"
    need(src.count(needle) == 1)
    return src.replace(
        needle,
        needle
        + """
            $routes[] = $query.'&_fields=__SMALL__';
            $routes[] = $query.'&on_sale=true&_fields=__SMALL__';
""".replace("__SMALL__", NARROW),
    )


def edge():
    with shop(4) as (run, port, key, ids):
        pid = ids[0]
        path = STORE + f"products/{pid}?_fields={FIELDS}"
        for route in [path, store_page(1, True), BULLETIN, CATALOG]:
            need(request(port, key, route)[0] == 200)
        t = int(time.time()) + 4
        run("terms", id=pid, sale=95000, start=t, end=t + 5)
        checks = []
        for step in (-2, 0, 1, 3, 6, 8):
            time.sleep(max(0, t + step + 0.035 - time.time()))
            begin = base.ms()
            if step in [1, 6]:
                run("tick")
            obs = []
            for route in [path, store_page(1, True), BULLETIN, CATALOG]:
                status, size, headers, doc = request(port, key, route)
                need(status == 200 and headers == 0)
                obs.append([base.ms(), size, doc])
            checks.append(
                {"step": step, "begin": begin, "stored": run("prices")[0], "rows": obs}
            )
            print(
                "edge",
                step,
                checks[-1]["stored"],
                obs[0][-1]["prices"],
                len(obs[1][-1]),
                len(obs[2][-1]["items"]),
                file=sys.stderr,
                flush=True,
            )
        run("terms", ids=ids[:3], sale=95000, start=t, end=t + 300)
        run("terms", id=ids[0], stock=0, shipping=5001)
        run("terms", id=ids[1], status="private")
        run("terms", id=ids[2], sale=None)
        run("terms", id=ids[3], sale=95555, start=t + 120, end=t + 300)
        alternate = [
            request(port, key, p)[-1]
            for p in (BULLETIN, CATALOG, store_page(1, True), store_page(1, True, True))
        ]
        print("post-change", str(alternate)[-576:], file=sys.stderr, flush=True)
        return {"ids": ids, "at": t, "steps": checks, "after": alternate}


STAGES = (0, 3, 100, 300, 301, 600)
ARMS = ("all", "filtered", "catalog", "bulletin")


def digest(rows):
    return sha256(
        json.dumps(rows, separators=(",", ":"), ensure_ascii=True).encode()
    ).hexdigest()


def page(port, key, path):
    conn = base.HTTPConnection(base.LO, port, timeout=15)
    try:
        conn.request(
            "GET",
            path,
            headers={
                "X-Ow-Lab": key,
                "Connection": "close",
                "Accept": "application/json",
            },
        )
        r = conn.getresponse()
        body = r.read(1024 * 1024)
        need(len(body) < 1024 * 1024 and r.status == 200)
        cols = ["Set-Cookie", "Nonce", "Cart-Token"]
        return json.loads(body), {
            "code": r.status,
            "bytes": len(body),
            "private": sum(bool(r.getheader(k)) for k in cols),
            "pages": int(r.getheader("X-WP-TotalPages", "-1")),
            "noStore": "no-store" in r.getheader("Cache-Control", ""),
        }
    finally:
        conn.close()


def read(port, key, arm):
    events = []
    path = {
        "all": store_page(1, False, True),
        "filtered": store_page(1, True, True),
        "catalog": CATALOG,
        "bulletin": BULLETIN,
    }[arm]
    while True:
        started = time.monotonic_ns()
        doc, event = page(port, key, path)
        event["us"] = (time.monotonic_ns() - started) // 1000
        if path.startswith(STORE):
            need(type(doc) is list)
            items = [
                [
                    p["id"],
                    p["sku"],
                    int(p["prices"]["regular_price"]),
                    int(p["prices"]["price"]),
                    p["is_in_stock"],
                ]
                for p in doc
            ]
            event["priceFields"] = sorted(doc[0]["prices"]) if doc else []
            event["path"] = "store"
        else:
            need(set(doc) == {"v", "at", "next", "more", "items"})
            event.update({k: v for k, v in doc.items() if k != "items"})
            items = doc["items"]
            event["path"] = "catalog" if path == CATALOG else "bulletin"
        event["rows"] = len(items)
        event["digest"] = digest(items)
        events.append(event)
        if path.startswith(STORE) and len(events) < event["pages"]:
            need(len(events) < 10)
            path = store_page(len(events) + 1, arm == "filtered", True)
        elif path == BULLETIN and doc["more"]:
            path = CATALOG
        else:
            return events


def cost():
    with shop(1000) as (run, port, key, ids):
        versions = run("versions")
        guards = [
            request(port, "wrong")[0],
            request(port, key, BULLETIN + "?ids=10")[0],
        ]
        need(guards == [404, 404])
        t = int(time.time())
        run("terms", ids=ids[-2:], sale=77777, start=t + 1800, end=t + 7200)
        for route in (
            BULLETIN,
            CATALOG,
            store_page(1, False, True),
            store_page(1, True, True),
        ):
            need(request(port, key, route)[0] == 200)
        initial = run("sessions")
        need(initial["shape"] == [])
        offset = len(run("metrics"))
        previous = 0
        stages = []
        for index, count in enumerate(STAGES):
            if count:
                run(
                    "terms",
                    ids=ids[previous:count],
                    sale=95000 - index,
                    start=t - 600 + index,
                    end=t + 7200,
                )
            previous = count
            traces = []
            for client in range(3):
                j = (client + index) % 4
                for arm in ARMS[j:] + ARMS[:j]:
                    records = read(port, key, arm)
                    traces.append({"client": client, "arm": arm, "events": records})
            metrics = run("metrics")[offset:]
            cursor = 0
            for trace in traces:
                for event in trace["events"]:
                    event["metrics"] = metrics[cursor]
                    cursor += 1
            need(cursor == len(metrics))
            offset += cursor
            before = initial == run("sessions")
            print(
                "stage",
                count,
                [
                    (
                        row["arm"],
                        sum(e["rows"] for e in row["events"]),
                        row["events"][0]["pages"],
                        sum(e["bytes"] for e in row["events"]),
                    )
                    for row in traces[:4]
                ],
                file=sys.stderr,
                flush=True,
            )
            stages.append({"count": count, "emptySessions": before, "traces": traces})
        return {
            "versions": versions,
            "guards": guards,
            "base": t,
            "ids": ids,
            "stages": stages,
        }


def trial():
    inputs = pins()
    with patch.object(lab, "router", return_value=extra_routes()):
        result = {
            "inputs": inputs,
            "packages": base.runtime.PACKAGES,
            "edge": edge(),
            "cost": cost(),
        }
    need(inputs == pins())
    return result


if __name__ == "__main__":
    print(json.dumps(trial(), separators=(",", ":")))
