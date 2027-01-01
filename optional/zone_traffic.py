"""Cost accounting using measured REST body lengths, not HTTP or active subscribers."""

import argparse
import json
from unittest.mock import patch

from tools.sale_times import require, unique

from . import zone_sparse as base
from .fold import digest

ROOT = base.ROOT
COHORT = ROOT / "results/zone-cohort.json"
OUT = base.OUT.with_name("zone-traffic.json")
PLAN = base.PLAN.with_name("zone-traffic-plan.ko.md")
PIN = "4773a97462dcd1b45dc3d5ff3c21e663e958d2765874f6ad833a4df01fd74049"


def capture():
    from . import zone_sparse_store as z

    # Instrument only the disposable lab's existing guest-cart wrapper.
    raw = z._hook()
    point = "$res = rest_do_request($req);"
    end = "return [$sku, $price, $total, $shipping];"
    require(raw.count(point) == raw.count(end) == 1)
    measured = raw.replace(
        point,
        point
        + """
        $wire = wp_json_encode($res->get_data(), JSON_THROW_ON_ERROR);
        $GLOBALS['ow_sizes'][] = [strlen((string)$req->get_body()), strlen($wire), strlen(gzencode($wire, 6))];
    """,
    ).replace(
        end,
        """
        $sizes = $GLOBALS['ow_sizes'];
        $GLOBALS['ow_sizes'] = [];
        return [$sku, $price, $total, $shipping, $sizes];
    """,
    )
    cases = []
    with patch.object(z, "_hook", lambda: measured), z.store() as ask:
        for k, free in base.CASES.items():
            z.configure(ask, free)
            rows = ask("sparse_quote", skus=list(z.SKUS), postcode="63122")
            cases.append(rows)
            print(k, len(rows), flush=True)
        require(ask("orders")["count"] == 0)
    return {"plan": digest(PLAN), "public": digest(COHORT), "cases": cases}


def totals(doc):
    require(doc["plan"] == digest(PLAN) and doc["public"] == digest(COHORT))
    require(digest(base.OUT) == base.PIN)
    offers = json.loads(COHORT.read_bytes(), object_pairs_hook=unique)
    study = json.loads(base.OUT.read_bytes(), object_pairs_hook=unique)
    require(len(doc["cases"]) == 6 and offers[-1]["postcode"] == "04524")
    result = {}
    for case, rows, info in zip(study["cases"], doc["cases"], offers[:-1], strict=True):
        key = case["name"]
        require(key == info["name"] and [r[:4] for r in rows] == case["quotes"])
        selected = [i for i, r in enumerate(rows) if int(r[2]) <= 10000]
        require(selected == base.CASES[key])
        require(
            info["current"]["checks"]
            == info["current"]["confirmed"]
            == info["price"]["confirmed"]
            == len(selected)
        )
        for _, _, _, _, sizes in rows:
            require(len(sizes) == 3)
            for j, (req, raw, compressed) in enumerate(sizes):
                require(all(type(n) is int for n in (req, raw, compressed)))
                require((req == 0 if j == 0 else req > 0) and 0 < compressed < raw)
        table = {}
        for mode, body, col in [
            ("raw", "raw", 1),
            ("notice", "gzip", 1),
            ("both", "gzip", 2),
        ]:
            costs = [sum(r[0] + r[col] for r in v[4]) for v in rows]
            table[mode] = [
                100 * info["price"][body] + sum(costs),
                100 * info["current"][body] + sum(costs[i] for i in selected),
            ]
        result[key] = table
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--capture", action="store_true")
    args = p.parse_args()
    if args.capture:
        require(not OUT.exists())
        data = capture()
        totals(data)
        with OUT.open("x") as f:
            json.dump(data, f, separators=(",", ":"))
            f.write("\n")
    require(args.capture or digest(OUT) == PIN)
    print(digest(OUT))
    for key, table in totals(
        json.loads(OUT.read_bytes(), object_pairs_hook=unique)
    ).items():
        print(key, table, [round(a / b, 2) for a, b in table.values()])


if __name__ == "__main__":
    main()
