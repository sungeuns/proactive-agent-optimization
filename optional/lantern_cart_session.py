"""Compare per-check guests with one dedicated scratch guest in a private HTTP lab."""

import re
from unittest.mock import patch

from tools.lantern_cart import delivered

from . import lantern_cart_http as h
from .lantern_cart_run import EVENTS, lab, policy, require, stage
from .woo.quote_http import quote_router

REPEATS = 8
PLAN = "research/lantern-cart-session-plan.ko.md"


def scratch_router(dest, source):
    path = quote_router(dest, source)
    src = path.read_text()
    old = """if (array_map('ow_projection_path',array_column($body['requests'],'path')) !== array_map(static fn($p)=>'/wc/store/v1/'.$p, $writes)
        || array_column($body['requests'],'method') !== ['POST','POST','POST'])"""
    require(src.count(old) == 1, "Batch validation changed")
    new = """$paths=array_map('ow_projection_path',array_column($body['requests'],'path'));
    $normal=array_map(static fn($p)=>'/wc/store/v1/'.$p, $writes);
    $prior=$body['requests'][0]['body']['key']??'';
    $refresh=$paths===['/wc/store/v1/cart/remove-item',...$normal] && is_string($prior)
        && preg_match('/^[a-f0-9]{32}$/D',$prior) && !empty($_SERVER['HTTP_CART_TOKEN']);
    if ((!$refresh && $paths!==$normal) || count($body['requests'])!==count($paths)
        || array_column($body['requests'],'method')!==array_fill(0,count($paths),'POST'))"""
    path.write_text(src.replace(old, new))
    return path


class Scratch:
    """One owner, one synthetic zone. Never accept an existing token or line key."""

    def __init__(self, client, zone):
        self.client = client
        self.zone = zone
        self.tokens = None
        self.line = None

    def inspect(self):
        client = self.client
        bills = []
        if not self.tokens:
            blank, self.tokens, bill = client.send("GET", lab.PREFIX + "cart", {})
            require(
                all(self.tokens.values())
                and not blank["items"]
                and not blank["coupons"],
                "Missing empty guest",
            )
            bills.append(bill)
        addr = lab.address(self.zone)
        jobs = [
            (lab.PATHS[0], {"shipping_address": addr, "billing_address": addr}),
            (lab.PATHS[1], {"id": client.pid, "quantity": 1}),
            (lab.PATHS[2], {"code": "save10"}),
        ]
        if self.line:
            jobs.insert(0, ("cart/remove-item", {"key": self.line}))
        batch = [
            {
                "method": "POST",
                "path": lab.PREFIX + path,
                "body": body,
                "headers": {"Nonce": self.tokens["Nonce"]},
            }
            for path, body in jobs
        ]
        data, _, cost = client.send(
            "POST",
            lab.PREFIX + "batch",
            self.tokens,
            {"requests": batch, "validation": "normal"},
        )
        bills.append(cost)
        steps = data["responses"]
        statuses = [s["status"] for s in steps]
        require(len(steps) == len(jobs), "Missing step")
        first, add, apply = steps[-3:]
        ok = all(200 <= s < 300 for s in statuses)
        empty = (
            first["status"] == 200
            and first["body"]["items"] == []
            and first["body"]["coupons"] == []
        )
        if add["status"] in (200, 201):
            (line,) = add["body"]["items"]
            require(
                line["id"] == client.pid
                and line["sku"] == "UTC"
                and line["quantity"] == 1
                and re.fullmatch("[0-9a-f]{32}", line["key"]),
                "Unexpected item",
            )
            self.line = line["key"]
        else:
            self.line = None
        return apply["body"] if ok and empty else None, statuses, bills, empty


def read(client, cache, zone, mode):
    if mode == "new":
        result, status, bills = client.fresh(zone)
        empty = True
    else:
        result, status, bills, empty = cache[zone].inspect()
    total = delivered(policy(client.pid, zone), result) if result else None
    return {"total": total, "status": status, "empty": empty, "meters": bills}


def run():
    rows = []
    with (
        patch.object(h, "quote_router", scratch_router),
        h.local() as (ask, versions, client),
    ):
        cache = {z: Scratch(client, z) for z in lab.ZONES}
        for i, event in enumerate(EVENTS):
            stage(ask, client.pid, event)
            for zone in lab.ZONES:
                ref = ask("rest", id=client.pid, coupon="save10", **lab.address(zone))
                runs = []
                for j in range(REPEATS):
                    modes = ("new", "one") if (j + i) % 2 else ("one", "new")
                    runs.append({m: read(client, cache, zone, m) for m in modes})
                print(
                    event,
                    zone,
                    ref["total"],
                    [p["one"]["total"] for p in runs],
                    runs[0]["one"]["status"],
                    runs[0]["one"]["empty"],
                    flush=True,
                )
                rows.append(
                    {
                        "event": event,
                        "country": zone,
                        "reference": ref["total"],
                        "rows": runs,
                    }
                )
                if all(c.tokens for c in cache.values()):
                    require(
                        cache["KR"].tokens["Cart-Token"]
                        != cache["JP"].tokens["Cart-Token"],
                        "Guest overlap",
                    )
        return {
            "versions": versions,
            "orders": ask("orders")["count"],
            "requests": client.count,
            "trials": rows,
        }
