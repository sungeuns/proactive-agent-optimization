"""Replace leading product tags between two HTTP pages, keeping the count fixed."""

from unittest.mock import patch

from tools import lantern_window_tail as tail

from . import lantern_window_run as main
from .lantern_window_run import (
    Subscription,
    b,
    fragment,
    lab,
    millis,
    observe,
    require,
    res,
    run,
    s,
    sha,
    store,
)

PLAN = "research/lantern-window-race-plan.ko.md"
SHIFTS = (0, 1, 2, 5, 10, 11)
SWAP = """<?php
if (PHP_SAPI !== 'cli' || !defined('ABSPATH') || ABSPATH !== getenv('OW_LAB').'/wordpress/'
    || getcwd() !== getenv('OW_LAB') || !defined('WP_HTTP_BLOCK_EXTERNAL') || !WP_HTTP_BLOCK_EXTERNAL
    || WP_HOME !== 'http://offerwatch.invalid' || DB_HOST !== 'localhost:'.getcwd().'/store.sock'
    || ($GLOBALS['role']??null)!=='versions' || !isset($GLOBALS['input']['swap'])) return;
add_action('wp_loaded',static function(){
    $n=$GLOBALS['input']['swap'];
    $state=get_option('ow_window');
    if (get_current_user_id()!==0 || !in_array($n,[0,1,2,5,10,11],true)
        || count($state['ids'])!==201 || $state['ids'][100]!==$state['pid']) throw new RuntimeException('Fixture');
    for ($i=0;$i<$n;$i++) {
        foreach ([0,190] as $offset) {
            $item=wc_get_product($state['ids'][$i+$offset]);
            if ((bool)$item->get_tag_ids()!==($offset===0)) throw new RuntimeException('Wrong precondition');
            $item->set_tag_ids($offset===0?[]:[$state['tag']]);
            $item->save();
        }
    }
});
"""
original = store.router


def router(dest, source):
    result = original(dest, source)
    (dest / "wordpress/wp-content/mu-plugins/swap.php").write_text(SWAP)
    src = result.read_text()
    marker = "&page=[1-5])?$~D"
    require(src.count(marker) == 1, "Unexpected route")
    result.write_text(src.replace(marker, "(?:&page=[1-5]|&offset=9[09]))?$~D"))
    return result


def sources():
    return main.sources() | {
        f: sha(f)
        for f in (
            PLAN,
            "optional/lantern_window_race.py",
            "tools/lantern_window_tail.py",
        )
    }


def trial(ask, client, displays, j, case, shift):
    store.update(ask, client, "reset", listed=True)
    start = millis()
    (item,), reg = s.fetch(client, s.path([client.pid]))
    require(item["short_description"] == "" and item["sku"] == lab.SKU, "Registration")
    addr = lab.h.lab.address("KR")
    watch = Subscription(
        "local",
        client.pid,
        lab.SKU,
        "KR",
        addr["state"],
        addr["postcode"],
        lab.TARGET,
        start,
        start + 90000,
    )
    grant = {"start": start, "until": watch.until, "zone": "KR"}
    edits = store.update(ask, client, "noise", tagged=189, seq=j + 1)
    issued = s.publish(ask, client, case)
    truth = lab.quote(client, issued["code"], grant, issued["end"])
    require(truth["total"] == lab.TARGET, "Reference cart")
    path = tail.w.route("tag", reg["start"], client.pid)
    page, initial = observe(client, path)
    require(
        page.total == 190
        and len(page.rows) == 100
        and all(r["id"] != client.pid for r in page.rows),
        "Unexpected first page",
    )
    ask("versions", swap=shift)
    swapped = millis()
    logs = [initial]
    lanes = {}

    def fetch(query):
        if query == path:
            return page
        second, record = observe(client, query)
        logs.append(record)
        return second

    keys = tail.POLICIES
    k = j % len(keys)
    for policy in keys[k:] + keys[:k]:
        found = tail.two(
            watch,
            item["permalink"],
            reg["start"],
            clock=millis,
            permit=lambda m: m == "tag",
            fetch=fetch,
            policy=policy,
        )
        require(found.requests == 2, "Missing second read")
        at = millis()
        choice = (
            b.candidate(fragment(found.html), watch.sku, now=at // 1000, permitted=True)
            if found.html
            else None
        )
        lanes[policy] = {
            "state": found.state,
            "reads": [0, len(logs) - 1],
            "at": at,
            "choice": choice,
            "send": None,
        }
    for r in logs:
        items = r.pop("rows")
        r["ids"] = [v["id"] for v in items]
        r["target"] = next((v for v in items if v["id"] == client.pid), None)
    quote, traces = main.display(*displays, lanes, client, grant)
    if any(traces.values()):
        gold = run.calibrate(*displays, issued["code"])
    for key, lane in lanes.items():
        trace = traces[key]
        if trace:
            lane["first"], lane["ms"] = run.longest(
                trace, gold[key], issued["end"] * 1000
            )
            lane["different"] = any(
                px not in (gold[key], displays[1][key]) for _, px in trace
            )
        else:
            lane.update(first=None, ms=0, different=False)
    return {
        "case": case["id"],
        "shift": shift,
        "swapped": swapped,
        "initial": item,
        "registration": reg,
        "edits": edits,
        "seller": issued,
        "truth": truth,
        "reads": logs,
        "lanes": lanes,
        "quote": quote,
    }


def measure():
    hashes = sources()
    rows = []
    cases = main.events("early")
    with (
        patch.object(store, "router", router),
        patch.object(run, "MODES", tail.POLICIES),
        store.shop(101, 201) as (ask, versions, client, setup),
        run.desktops() as displays,
    ):
        for j, shift in enumerate(SHIFTS):
            row = trial(ask, client, displays, j, cases[j][0], shift)
            rows.append(row)
            print(
                shift,
                {k: l["state"] for k, l in row["lanes"].items()},
                [r["n"] for r in row["reads"]],
                flush=True,
            )
        require(hashes == sources(), "Source drift")
        return {
            "group": "race",
            "versions": versions,
            "setup": setup,
            "sources": hashes,
            "requests": client.count,
            "orders": ask("orders")["count"],
            "rows": rows,
        }


if __name__ == "__main__":
    res.exp.clock.keep(measure())
