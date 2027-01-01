"""Comparing public single-unit records to separate guest carts, in a local fixture."""

import base64
import json
import os
import socket
import subprocess
import sys
import tempfile
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_choice as watch

from . import catch_renew_wave_cases as plan
from .catch_renew_reprice_live import (
    HERE,
    MS,
    NS,
    lab,
    nd,
    need,
    runtime,
    shop,
    sleep_until,
    stamp,
)


def templates(screens):
    sample = screens[0]
    tags = {sample.stable(): "blank"}
    images = {"blank": base64.b64encode(zlib.compress(sample.pixels())).decode()}
    for k in plan.FACES:
        amount = plan.PRICES[k] + 4000
        nd.PANEL[k] = (f"OfferWatch   /   {k}", f"배송비 포함 {amount:,}원")
        hint = sample.send(k)
        key = sample.stable(next(iter(tags)))
        need(key not in tags)
        tags[key] = k
        images[k] = base64.b64encode(zlib.compress(sample.pixels())).decode()
        sample.close(hint)
        need(sample.stable() == next(iter(tags)))
    for s in screens:
        s.templates = tags
        need(s.state() == "blank")
    return {"images": images, "templates": tags}


def samples(desks, start):
    frames = []
    for i in range(85):
        sleep_until((start + 25 * i) * MS)
        frames.append([[NS(), s.state()] for s in desks])
    return frames


def query(ctx, policy, keys):
    trace = []
    body = (
        {"sku": keys[0]} if policy == "cart" else {"mode": policy, "keys": keys}
    ) | {"zone": plan.ZONE}
    start = NS()
    status, result = lab.request(ctx[2], ctx[3], {}, trace, 0, "lab-quote", body)
    end = NS()
    need(
        status == 200
        and result["zone"] == plan.ZONE
        and result["quantity"] == 1
        and result["currency"] == "KRW"
    )
    if policy == "cart":
        need(result["sku"] == keys[0])
        values = {keys[0]: result.get("total")}
    else:
        need(list(result["rows"]) == keys)
        values = {
            k: (u + s + f if stock > held else None)
            for k, (u, s, f, stock, held) in result["rows"].items()
        }
    return {
        "start": start,
        "end": end,
        "policy": policy,
        "result": result,
        "trace": trace,
    }, values


def benchmark(ctx, rep, smoke):
    out = {}
    for scene in ["risk"] if smoke else list(plan.ROUNDS)[:: -1 if rep else 1]:
        page = ctx[0]("shelf", op="clock", **plan.settings(scene, 30))
        rows = {}
        for method in plan.ROUNDS[scene][:: -1 if rep else 1]:
            rows[method] = [
                query(ctx, p, keys)[0]
                for p, keys in plan.groups(method, plan.SKUS[:: -1 if rep else 1])
            ]
            need(stamp() < page["base"] * 1000 + 30000)
            print(
                scene,
                method,
                (rows[method][-1]["end"] - rows[method][0]["start"]) // MS,
                file=sys.stderr,
                flush=True,
            )
        out[scene] = {"sale": page, "costs": rows}
    return out


def trial(ctx, desks, pool, scene, fmt, method, rep):
    faces = dict(zip(plan.FACES, desks, strict=True))
    keys = plan.SKUS[:: -1 if rep else 1]
    with tempfile.TemporaryDirectory() as name:
        db = Path(name)

        def update(k, op, **kw):
            return watch.update(db / k, op, **kw)

        def row(k, value, at):
            return [
                {
                    "shop": "demo",
                    "zone": plan.ZONE,
                    "at": at,
                    "items": [{"sku": k, "price": value, "available": True}],
                }
            ]

        enrolled = stamp()
        for k in keys:
            prefs = [{"sku": k, "goal": "save", "cap": 100000, "minimum": 1000}]
            need(
                update(
                    k,
                    "enroll",
                    rows=row(k, 101000, enrolled),
                    prefs=prefs,
                    consent=True,
                )
                == {"count": 1}
            )
        need(update("OW-G", "revoke", sku="OW-G") == {"revoked": True})
        revoked = stamp()
        page = ctx[0]("shelf", op="clock", **plan.settings(scene, 2))
        start = page["base"] * 1000
        deadline = start + 2000
        need(stamp() < start and all(s.state() == "blank" for s in desks))
        job = pool.submit(samples, desks, start)
        sleep_until(start * MS)
        since = NS()
        current, ends, size = plan.feed.read(page, fmt, True)
        prices = watch.prices(current)
        candidates = {}
        for k in keys:
            need(ends[k] == deadline)
            update(k, "scan", rows=row(k, prices[k]["price"], current["at"]))
            pending = update(k, "pending")["items"]
            if pending:
                (candidates[k],) = pending
        ready = NS()
        calls = []
        decisions = {}
        issued = {}
        for policy, chunk in plan.groups(method, list(candidates)):
            if stamp() + 1000 >= deadline:
                break
            q, values = query(ctx, policy, chunk)
            calls.append(q)
            for k, total in values.items():
                if stamp() + 1000 >= deadline:
                    break
                cand = candidates[k]
                need(update(k, "pending")["items"] == [cand])
                payload = {key: value for key, value in cand.items() if key != "price"}
                payload.update(
                    available=total is not None, total=total, observed_ms=q["end"] // MS
                )
                before = NS()
                if before // MS + 1000 >= deadline:
                    break
                outcome = update(k, "confirm", quote=payload)
                after = NS()
                decisions[k] = [before, after, outcome["confirmed"]]
                if outcome["confirmed"] and k in faces and stamp() + 1000 < deadline:
                    need(outcome["price"] == plan.PRICES[k] + 4000)
                    opened = NS()
                    tag = faces[k].send(k, 760)
                    issued[k] = [opened, NS(), tag]
        finish = NS()
        frames = job.result()
        need(all(s.state() == "blank" for s in desks))
        print(
            scene,
            fmt,
            method,
            len(calls),
            len(decisions),
            list(issued),
            file=sys.stderr,
            flush=True,
        )
        return {
            "scene": scene,
            "format": fmt,
            "method": method,
            "sale": page,
            "enrolled": enrolled,
            "revoked": revoked,
            "since": since,
            "bytes": size,
            "waiting": list(candidates),
            "ready": ready,
            "calls": calls,
            "decisions": decisions,
            "issued": issued,
            "finish": finish,
            "frames": frames,
        }


def study(root, mode):
    rep = mode == "repeat"
    with ExitStack() as stack:
        ctx = stack.enter_context(lab.service(root))
        ask, meta, _, _, log = ctx
        meta["expanded"] = ask("shelf", op="expand", keys=list(plan.SKUS[8:]))
        old = nd.child

        def prepared(args, env):
            if Path(args[0]).name == "dunst":
                subprocess.run(
                    ["/usr/bin/fc-list"],
                    env=env,
                    stdout=subprocess.DEVNULL,
                    check=True,
                    timeout=12,
                )
            return old(args, env)

        with patch.object(nd, "child", prepared):
            screens = [stack.enter_context(nd.desktop()) for _ in plan.FACES]
        meta.update(templates(screens))
        meta["warm"] = query(ctx, "cart", ["OW-A"])[0]
        meta["bench"] = benchmark(ctx, rep, mode == "smoke")
        tasks = plan.matrix(rep) if mode != "smoke" else [("risk", "json", "repair")]
        with ThreadPoolExecutor(max_workers=1) as pool:
            meta["trials"] = [trial(ctx, screens, pool, *step, rep) for step in tasks]
        meta["metrics"] = [json.loads(line) for line in log.read_text().splitlines()]
    return meta


EXPAND = """
if ($input['op']==='expand') {
    $ids=get_option('shelf_ids');
    foreach($input['keys'] as $k){
        shelf_need(preg_match('/^OW-[0-9]{2}$/D',$k)&&!isset($ids[$k]));
        $p=new WC_Product_Simple();
        $p->set_name('Wave '.$k);
        $p->set_sku($k);
        $p->set_regular_price('120000');
        $p->set_price('120000');
        $p->set_tax_status('none');
        $p->set_manage_stock(true);
        $p->set_stock_quantity(1);
        $p->set_stock_status('instock');
        $p->set_status('publish');
        $ids[$k]=$p->save();
        shelf_need($ids[$k]);
    }
    update_option('shelf_ids',$ids);
    ow_reply($ids);
}
"""


def main(mode):
    need(
        mode in ("smoke", "first", "repeat")
        and socket.if_nameindex() == [(1, "lo")]
        and not Path("/home").exists()
        and HERE == Path("/lab/optional")
    )
    os.umask(0o077)
    root = runtime.HERE
    src = (root / "bootstrap.php").read_text()
    tag = "if ($role==='store_return')"
    anchor = "if ($input['op']==='close')"
    fragment = (
        (HERE / "catch_renew_clock.php")
        .read_text()
        .removeprefix("<?php")
        .replace("$base=time()+4", "$base=time()+3")
    )
    shelf = lab.SHELF.read_text()
    edge = lab.EDGE.read_text()
    insert = "    shelf_need(array_keys($input)===['sku','zone']"
    wave = (HERE / "catch_renew_wave.php").read_text().removeprefix("<?php")
    need(src.count(tag) == shelf.count(anchor) == edge.count(insert) == 1)
    with (
        tempfile.TemporaryDirectory() as tmp,
        patch.object(runtime, "HERE", Path(tmp)),
        patch.object(lab, "EDGE", Path(tmp) / "edge.php"),
    ):
        lab.EDGE.write_text(
            edge.replace(insert, wave + insert)
            .replace("<=128", "<=1024")
            .replace("^OW-[A-H]$", "^OW-(?:[A-H]|[0-9]{2})$")
        )
        (runtime.HERE / "bootstrap.php").write_text(src.replace(tag, shop.HOOK + tag))
        (runtime.HERE / "shelf.php").write_text(
            shelf.replace(anchor, EXPAND + fragment + anchor)
        )
        (runtime.HERE / "patch.php").write_bytes((root / "patch.php").read_bytes())
        data = study(root, mode)
    print(json.dumps(data, separators=(",", ":")))


if __name__ == "__main__":
    main(sys.argv[1])
