"""Check the sanitized loopback trace offline. Does not require PHP or a database."""

import json
from hashlib import sha256

from . import catch_renew_watchlist_native_trial as trial
from .catch_renew_watchlist_native_live import ROOT, base, need

OUT = ROOT / "results/catch-renew-watchlist-native.json"
RAW = OUT.parent / "measured" / OUT.name
FIRST = RAW.with_name("catch-renew-watchlist-native-first.json")
PIN = "133f081532f75a8df8f8b3cf86ea3e6f60281c476e5ec0bc15a46c64026795b5"
FIRST_PIN = "372349163a1ddd0207f6bfe032caf906e1fa89cd07064533589f7cfe5d351bc3"


def same(a, b):
    need(
        json.dumps(a, sort_keys=True, allow_nan=False)
        == json.dumps(b, sort_keys=True, allow_nan=False)
    )


def boundary(rows, pid):
    need(len(rows) == 5)
    start = rows[0]["sent"] // 1000 + 1
    prices = [120000, 95000, 95000, 95000, 120000]
    for i, row in enumerate(rows):
        t = start + i - 1
        need(
            t * 1000 + 100
            <= row["sent"]
            <= row["detailDone"]
            <= row["watchDone"]
            < (t + 1) * 1000
        )
        price = prices[i]
        same(row["stored"], 120000)
        same(row["store"], [pid, "CL-01", 120000, price, True])
        terms = [95000, start, start + 2] if i < 3 else [None] * 3
        same(row["watch"], [pid, "CL-01", 120000, price, 5000, True, *terms])
    return {
        "storeAndWatch": prices,
        "stored": 120000,
        "schedulePresent": [True] * 3 + [False] * 2,
    }


def carts(records, ids):
    same(list(records), ["draft", "expiredCoupon"])
    empty = [0, 0, 0, None]
    plain = [1, 1, 0, 125000]
    for name, case in records.items():
        coupon = name == "expiredCoupon"
        calls = [["", 200], ["/update-customer", 200], ["/add-item", 201]]
        if coupon:
            calls.append(["/apply-coupon", 200])
        same(case["calls"], calls + [["", 200]])
        same(case["before"], [empty, [1, 1, 1, 122000]] if coupon else [plain])
        same(case["after"], [empty, plain] if coupon else [empty])
        same(case["returned"], [int(coupon), 0])
        same(case["changed"], True)
        same(
            case["errors"],
            ["woocommerce_rest_cart_" + ("coupon" if coupon else "item") + "_error"],
        )
        reads = case["reads"]
        need(len(reads) == 2)
        same(reads[0], reads[1])
        for read in reads:
            same(read["items"], ids if coupon else ids[1:])
            same(
                [read["status"], read["privateHeaders"], read["unchanged"]],
                [200, 0, True],
            )
            need(type(read["body"]) is int and read["body"] > 0)
    return {"publicReads": 4, "publicChanges": 0, "cartReads": 2, "cartChanges": 2}


def cost(data, ids):
    t = data["base"]
    samples = data["samples"]
    need(len(samples) == 9)
    expected = []
    for i, pid in enumerate(ids):
        sale = (
            [95000, t - 300, t + 3600]
            if i < 50
            else [89000, t + 900, t + 3600]
            if i < 80
            else [None] * 3
        )
        expected.append(
            [
                pid,
                f"CL-{i + 1:02d}",
                120000,
                95000 if i < 50 else 120000,
                5000,
                i % 10 != 0,
                *sale,
            ]
        )
    compact = [r[:4] + [r[5]] for r in expected]
    arms = ["detail", "collection", "watch"]
    totals = {
        arm: {
            "gets": 0,
            "bodyBytes": 0,
            "sql": 0,
            "phpCpuUs": 0,
            "wallUs": 0,
            "sessions": 0,
            "privateHeaders": 0,
        }
        for arm in arms
    }
    for i, sample in enumerate(samples):
        client, index = divmod(i, 3)
        arm = arms[(index + client) % 3]
        same([sample["client"], sample["arm"]], [client, arm])
        same(sample["rows"], expected if arm == "watch" else compact)
        same([sample["unchanged"], sample["sessionCount"]], [True, 0])
        count = 100 if arm == "detail" else 1
        metrics = sample["metrics"]
        responses = sample["observations"]
        need(len(metrics) == len(responses) == count)
        total = totals[arm]
        total["gets"] += count
        need(type(sample["wallUs"]) is int and sample["wallUs"] > 0)
        total["wallUs"] += sample["wallUs"]
        for response, metric in zip(responses, metrics, strict=True):
            status, size, headers = response
            calls, boot, queries, cpu = metric
            need(all(type(x) is int for x in response + metric))
            need(status == 200 and 0 < size < 1024**2 and headers == 0)
            need(calls == 1 and queries >= boot > 0 and cpu > 0)
            total["bodyBytes"] += size
            total["sql"] += queries
            total["phpCpuUs"] += cpu
    return totals


def capture(path, pin):
    raw = path.read_bytes()
    need(sha256(raw).hexdigest() == pin)
    doc = json.loads(raw)
    sources = trial.pins()
    if path == FIRST:
        # Reverse only the public-post preload. The archive must match the prior source.
        plugin = trial.lab.PLUGIN
        src = plugin.read_bytes()
        i = src.index(b"        // Load posts, terms and metadata in a batch.")
        j = src.index(b"            $item = self::item($id, $at, $fee);", i)
        prev = src[:i] + b"        foreach ($ids as $id) {\n" + src[j:]
        sources[str(plugin.relative_to(ROOT))] = sha256(prev).hexdigest()
    same(doc["inputs"], sources)
    same(doc["packages"], base.runtime.PACKAGES)
    same(doc["guards"], [404, 404])
    versions = doc["versions"]
    same(
        [versions["wordpress"], versions["woocommerce"], versions["timezone"]],
        ["7.2", "11.4.1", "Asia/Seoul"],
    )
    ids = doc["ids"]
    need(
        len(ids) == 100
        and sorted(set(ids)) == ids
        and all(type(pid) is int and pid > 0 for pid in ids)
    )
    return {
        "source": pin,
        "versions": versions,
        "products": 100,
        "clients": 3,
        "boundary": boundary(doc["boundary"], ids[0]),
        "cost": cost(doc["cost"], ids),
        "carts": carts(doc["carts"], ids),
    }


def summarize():
    first = capture(FIRST, FIRST_PIN)
    current = capture(RAW, PIN)
    for key in ("versions", "boundary", "carts"):
        same(current[key], first[key])
    for arm in current["cost"]:
        for key in ("gets", "bodyBytes"):
            same(current["cost"][arm][key], first["cost"][arm][key])
    return current | {"beforePreload": {"source": FIRST_PIN, "cost": first["cost"]}}


def check():
    expected = summarize()
    same(expected, json.loads(OUT.read_bytes()))
    return expected


if __name__ == "__main__":
    print(json.dumps(check(), ensure_ascii=False))
