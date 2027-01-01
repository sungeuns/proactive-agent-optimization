"""Compare natural merchant notices and one structured quota signal in a disposable shop."""

import html
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from tools import lantern_korean
from tools.sale_times import require, unique

from . import lantern_discovery as d
from . import lantern_infer as model
from . import lantern_timing as t

lt = t.lt
ms = lt.rk.ms
SKU = "L-BULK006"
LABEL = lt.LABEL
COPY = "examples/lantern/banners.json"
PLAN = "research/lantern-refresh-plan.ko.md"
WORDS = "tools/lantern_korean.py"
HOOK = """
if ($role==='url_woo' && isset($input['phrases'])) {
    $GLOBALS['wp_filter']['wp_body_open'][1][]=[
        'function'=>static function() use ($input) {
            $phrases = $input['phrases'];
            $publish = $input['publish'];
            require _BANNER_;
        },'accepted_args'=>0];
}
""".replace("_BANNER_", json.dumps(str(Path(__file__).with_suffix(".php"))))
MODES = ("scheduled", "prior", "rule", "model", "template", "structured", "revisit")
COPY_PIN = "322d7e47cb2d02bd54079e8feee14dd8c69b544899de322da0e4bd1613a9fc5e"
WORDS_PIN = "f7b04b0c9675a4c14b82e321fe7670c7acd8d5f41aa41380bec3ecbe6417ad40"
MARK = '<aside aria-label="쿠폰 안내">'


def plain(fragment):
    require(type(fragment) is str and 0 < len(fragment) < 2000)
    content = re.sub(r"</?(?:div|p|strong|small|em|br|span|b)\s*/?>", " ", fragment)
    require("<" not in content and ">" not in content)
    text = " ".join(html.unescape(content).split())
    require(text.count(SKU) == text.count(LABEL) == 1 and len(text) < 500)
    return text


def inputs():
    require(d.sha(COPY) == COPY_PIN and d.sha(WORDS) == WORDS_PIN)
    require(
        model.PROMPT == (d.ROOT / PLAN).read_text().split("\n> ")[1].splitlines()[0]
    )
    copies = d.read(COPY)
    require(len(copies) == 4 and all(set(c) == set(model.STATES) for c in copies))
    contents = [
        {k: v.format(sku=SKU, label=LABEL) for k, v in c.items()} for c in copies
    ]
    table = {plain(v): k for c in contents for k, v in c.items()}
    require(len(table) == 16)
    return contents, table


def extract(page):
    require(page.count(MARK) == 1)
    fragment, close, _ = page.split(MARK)[1].partition("</aside>")
    require(close)
    return plain(fragment)


@contextmanager
def shop():
    with patch.object(t, "HOOK", t.HOOK + HOOK), t.shop() as (ask, cfg, items):
        require(len(items) == 1 and items[0]["sku"] == SKU)
        yield ask, cfg, items


def page(ask, item, phrases, publish):
    data = ask(
        "url_woo",
        op="page",
        uri=lt.a.b.uri(item["url"]),
        phrases=phrases,
        publish=publish,
    )
    require(data["id"] == item["id"] and data["status"] == 200 and data["product"])
    return extract(data["html"]), len(data["html"].encode())


def snapshot(ctx, publish=True):
    ask, cfg, items, style, lookup, pool, infer = ctx
    begin = ms()
    req = pool.submit(page, ask, items[0], style, publish)
    feed = pool.submit(t.read, ask, cfg, t.consent(cfg, last=publish))
    text, size = req.result()
    answer = pool.submit(infer, text)
    rule = lantern_korean.classify(text, SKU, LABEL)
    exact = lookup.get(text, "unknown")
    first, formats = feed.result()
    raw = formats["json"]
    if first["status"] == 200:
        require(raw)
        info = json.loads(raw, object_pairs_hook=unique)
        now = int(time.time())
        require(
            info["read"] <= now < info["until"] <= info["read"] + 10
            and info["label"] == LABEL
            and info["check"] == first["check"]
        )
        remaining = info["last"]
        require(remaining is None or type(remaining) is bool)
        signal = "unknown" if remaining is None else ("one" if remaining else "many")
    else:
        require(raw is None)
        signal = "empty"
    reply, elapsed = answer.result()
    require(exact == signal and rule in model.STATES and reply in model.STATES)
    return {"response": first, "header": raw}, {
        "rule": rule,
        "model": reply,
        "template": exact,
        "structured": signal,
        "modelMs": elapsed,
        "duration": ms() - begin,
        "pageBytes": size,
        "words": len(text.encode()),
        "headerBytes": len(raw or ""),
    }


# The intervention and future state are private to the trial harness.
EVENTS = ("short", "release", "fall", "steady", "spent", "hidden")
FRESH = ("structured", "revisit")
TEXT = ("rule", "model", "template")
OUT = d.OUT.with_name("lantern-refresh.json")
PIN = "5c49698770c02040c11e9c5a760e2e0ccf18eaa5edb25205ed33956a5ea91e2b"


def sources():
    return t.sources() | {
        p: d.sha(p)
        for p in (
            PLAN,
            COPY,
            WORDS,
            "optional/lantern_panel.py",
            "optional/native_display.py",
            "optional/lantern_infer.py",
            "optional/announcement_model.py",
            "optional/intent.py",
            "optional/lantern_refresh.cjs",
            "optional/lantern_refresh.php",
            "optional/lantern_timing.py",
            "optional/lantern.py",
            "optional/url_woo.php",
            "optional/bookmark.py",
            "optional/woo/runtime.py",
            "tools/lantern_refresh.cjs",
        )
    }


def fresh(rows):
    import subprocess

    out = subprocess.check_output(
        ["node", "optional/lantern_refresh.cjs"],
        cwd=d.ROOT,
        input=json.dumps(rows),
        text=True,
        timeout=8,
    )
    return json.loads(out, object_pairs_hook=unique)


def initial(state, first, notice, slot):
    grants = state["grants"]
    pending = [
        k
        for k in MODES
        if not state["permissions"][k]["delivered"] and grants[k]["authorized"]
    ]
    regular = [
        k
        for k in pending
        if k not in FRESH
        and (
            slot
            or (
                k != "scheduled"
                and notice["structured" if k == "prior" else k] == "one"
            )
        )
    ]
    todo = {}
    if regular:
        values = lt.worker(
            "batch", grants=[grants[k] for k in regular], first=first["response"]
        )
        todo = {
            k: v for k, v in zip(regular, values, strict=True) if v["state"] == "verify"
        }
    modern = [k for k in pending if k in FRESH]
    if modern:
        choices = fresh(
            [
                {
                    "grant": grants[k],
                    "permission": state["permissions"][k],
                    "first": first,
                }
                for k in modern
            ]
        )
        todo.update(
            {
                k: v
                for k, v in zip(modern, choices, strict=True)
                if v["state"] == "verify"
            }
        )
    return todo


def carts(ctx, db, slot, first, todo):
    ask, cfg, _, _, _, pool, _ = ctx
    state = lt.rk.read(db)
    require(not set(todo).intersection(state["spent"][slot]))
    state["spent"][slot].extend(todo)
    lt.rk.save(db, state)

    def quote(k):
        return lt.quote(
            ask, cfg, state["grants"][k], first["response"], todo[k], "anonymous"
        )

    return dict(zip(todo, pool.map(quote, todo), strict=True))


def confirm(state, first, receipts, last, notice, slot):
    grants = state["grants"]
    legacy = [k for k in receipts if k not in FRESH]
    result = {}
    if legacy:
        answers = lt.worker(
            "batchConfirm",
            grants=[grants[k] for k in legacy],
            first=first["response"],
            receipts=[receipts[k] for k in legacy],
            last=last["response"],
        )
        for k, v in zip(legacy, answers, strict=True):
            if not slot and k in TEXT and notice[k] != "one":
                v = {"state": "later"}
            result[k] = v
    keys = [k for k in receipts if k in FRESH]
    if keys:
        answers = fresh(
            [
                {
                    "grant": grants[k],
                    "permission": state["permissions"][k],
                    "first": first,
                    "receipt": receipts[k],
                    "last": last,
                }
                for k in keys
            ]
        )
        result.update(dict(zip(keys, answers, strict=True)))
    return result


def envelope(ask, cfg):
    response, fmt = t.read(ask, cfg, None)
    return {"response": response, "header": fmt["json"]}


def trial(ctx, db, show, style, event):
    ask, cfg, items, _, _, pool, _ = ctx
    begin = int(time.time()) + 2
    ttl = 7 if event in ("fall", "short") else 16
    t.start(ask, 1 if event in ("short", "spent", "hidden") else 2, begin + ttl)
    if event == "release":
        require(t.request(ask, "hold", index=0)["ok"])
    grants = {k: lt.grant(items, begin + 17) for k in MODES}
    state = {
        "grants": grants,
        "permissions": {
            k: {
                "watch": g["watch"],
                "start": begin,
                "at": begin + 8,
                "earlyGlobal": True,
                "delivered": False,
            }
            for k, g in grants.items()
        },
        "spent": [[], []],
    }
    lt.rk.save(db, state)
    row = {"style": style, "event": event, "ttl": ttl, "slots": []}
    for slot in range(2):
        start = (begin + slot * 8) * 1000
        t.pause(start)
        state = lt.rk.read(db)
        if slot:
            first = envelope(ask, cfg)
            before = after = None
        else:
            first, before = snapshot(ctx, event != "hidden")
        todo = initial(state, first, before, slot)
        receipts = carts(ctx, db, slot, first, todo)
        step = ms() - start
        if not slot:
            if event == "release":
                require(t.request(ask, "release", index=0)["held"] == 0)
            elif event == "fall":
                require(t.request(ask, "hold", index=0)["ok"])
            elif event == "spent":
                require(t.request(ask, "deplete")["used"] == 1)
            last, after = snapshot(ctx, event != "hidden")
        elif todo:
            last = envelope(ask, cfg)
        else:
            last = None
        matches = confirm(lt.rk.read(db), first, receipts, last, after, slot)
        extra = None
        if not slot and "revisit" not in todo:
            st = lt.rk.read(db)
            follow = fresh(
                [
                    {
                        "grant": st["grants"]["revisit"],
                        "permission": st["permissions"]["revisit"],
                        "first": last,
                    }
                ]
            )[0]
            if follow["state"] == "verify":
                second = carts(ctx, db, slot, last, {"revisit": follow})
                response, formats = t.read(
                    ask, cfg, t.consent(cfg, last=event != "hidden")
                )
                extra = {"response": response, "header": formats["json"]}
                matches.update(confirm(lt.rk.read(db), last, second, extra, None, slot))
                receipts.update(second)
        state = lt.rk.read(db)
        shown = {}
        for k, v in matches.items():
            if v["state"] == "matched":
                require(not state["permissions"][k]["delivered"])
                require(v["until"] * 1000 - ms() > 1150, (event, k, "quote life"))
                state["permissions"][k]["delivered"] = True
                shown[k] = [v["sku"], v["total"]]
        lt.rk.save(db, state)
        ref = pool.submit(lt.a.b.guest, ask, items[0]["id"])
        count = pool.submit(t.request, ask, "count")
        stamp = ms() - start
        visible = show(shown)
        finished = ms() - start
        real = lt.rc.project(ref.result(), SKU)
        totals = count.result()
        require(finished < 7000, (event, slot, "overrun", finished))
        require(
            all(
                start + finished < m["until"] * 1000
                for m in matches.values()
                if m["state"] == "matched"
            )
        )
        row["slots"].append(
            {
                "startStatus": first["response"]["status"],
                "endStatus": last and last["response"]["status"],
                "extra": extra and extra["response"]["status"],
                "before": before,
                "after": after,
                "count": totals,
                "reference": real,
                "selected": list(todo),
                "carts": state["spent"][slot],
                "ready": sum(r["cart"]["status"] == "ready" for r in receipts.values()),
                "matched": {k: v["state"] for k, v in matches.items()},
                "shown": shown,
                "visible": visible,
                "cartMs": step,
                "sentMs": stamp,
                "clearedMs": finished,
            }
        )
    if event == "fall":
        require(t.request(ask, "release", index=0)["held"] == 0)
    return row


def measure():
    import tempfile

    from .lantern_panel import panels

    cards, lookup = inputs()
    with (
        model.reader() as infer,
        panels(MODES) as show,
        shop() as (ask, cfg, items),
        ThreadPoolExecutor(max_workers=9) as pool,
        tempfile.TemporaryDirectory() as work,
    ):
        # Warm the isolated local model on unrelated data before timed trials.
        infer("이것은 도구와 무관한 준비 문장입니다.")
        log = {
            "sources": sources(),
            "model": model.MODEL,
            "weight": model.WEIGHT,
            "build": d.BUILD,
            "versions": ask("versions"),
            "trials": [],
        }
        for i, style in enumerate(cards):
            ctx = ask, cfg, items, style, lookup, pool, infer
            for event in EVENTS:
                print(i, event, flush=True)
                record = trial(ctx, Path(work) / "jobs.sqlite", show, i, event)
                log["trials"].append(record)
                print(
                    [(x["sentMs"], list(x["shown"])) for x in record["slots"]],
                    flush=True,
                )
        log.update(ask("lantern", op="orders"))
    return log


def verify_read(r, style, state):
    require(
        set(r)
        == {
            "rule",
            "model",
            "template",
            "structured",
            "duration",
            "modelMs",
            "pageBytes",
            "words",
            "headerBytes",
        }
    )
    text = plain(style[state])
    require(r["template"] == r["structured"] == state and r["model"] in model.STATES)
    require(r["rule"] == lantern_korean.classify(text, SKU, LABEL))
    require(
        all(
            type(r[k]) is int
            for k in ("duration", "modelMs", "pageBytes", "words", "headerBytes")
        )
    )
    require(
        0 < r["modelMs"] <= r["duration"] < 7000
        and r["pageBytes"] > 10000
        and r["words"] == len(text.encode())
    )
    require(
        r["headerBytes"] == 0 if state == "empty" else 60 <= r["headerBytes"] <= 512
    )


def allowed(row):
    permissions = []
    for i, slot in enumerate(row["slots"]):
        counts = slot["count"]
        left = counts["limit"] - counts["held"] - counts["used"]
        usable = (
            slot["reference"] == [10000, 0, 94200]
            and slot["clearedMs"] + i * 8000 < row["ttl"] * 1000
            and left > 0
        )
        permissions.append(
            usable and (bool(i) or (left == 1 and slot["after"]["structured"] == "one"))
        )
    return permissions


def check_trial(row, cards):
    require(
        set(row) == {"style", "event", "ttl", "slots"}
        and type(row["style"]) is int
        and row["style"] in range(4)
    )
    event = row["event"]
    require(
        event in EVENTS
        and row["ttl"] == (7 if event in ("short", "fall") else 16)
        and len(row["slots"]) == 2
    )
    states = {
        "short": ("one", "one"),
        "fall": ("many", "one"),
        "release": ("one", "many"),
        "steady": ("many", "many"),
        "spent": ("one", "empty"),
        "hidden": ("unknown", "unknown"),
    }
    earlier = set()
    for slot, s in enumerate(row["slots"]):
        require(
            set(s)
            == {
                "startStatus",
                "endStatus",
                "extra",
                "before",
                "after",
                "count",
                "reference",
                "selected",
                "carts",
                "ready",
                "matched",
                "shown",
                "visible",
                "cartMs",
                "sentMs",
                "clearedMs",
            }
        )
        require(
            all(type(s[k]) is int for k in ("cartMs", "sentMs", "clearedMs", "ready"))
        )
        require(0 < s["cartMs"] <= s["sentMs"] < s["clearedMs"] < 7000)
        require(not s["carts"] or s["cartMs"] < s["sentMs"])
        short = event in ("short", "fall")
        available = event != "spent" and not (slot and short)
        require(
            s["count"]
            == {
                "limit": 1 if event in ("short", "spent", "hidden") else 2,
                "held": int(event == "fall"),
                "used": int(event == "spent"),
            }
        )
        require(all(type(x) is int for x in s["count"].values()))
        require(s["reference"] == ([10000, 0, 94200] if available else None))
        require(s["startStatus"] == (200 if not slot or available else 404))
        if not slot:
            for key, truth in zip(("before", "after"), states[event], strict=True):
                verify_read(s[key], cards[row["style"]], truth)
            require(
                s["cartMs"] >= s["before"]["duration"]
                and s["sentMs"] >= s["cartMs"] + s["after"]["duration"]
            )
            leading = [
                k
                for k in MODES
                if k != "scheduled"
                and s["before"][k if k in TEXT else "structured"] == "one"
            ]
            extra = event == "fall"
            require(s["endStatus"] == (200 if available else 404))
        else:
            require(s["before"] is None and s["after"] is None)
            leading = [k for k in MODES if available and k not in earlier]
            extra = False
            require(s["endStatus"] == (200 if leading else None))
        todo = leading + (["revisit"] if extra else [])
        require(s["extra"] == (200 if extra else None))
        require(
            s["selected"] == leading and s["carts"] == todo and s["ready"] == len(todo)
        )
        require(set(s["matched"]) == set(todo) and set(s["visible"]) == set(MODES))
        visible = set()
        for k in todo:
            if slot or k == "prior":
                out = "matched" if available else "hold"
            elif k in TEXT and s["after"][k] != "one":
                out = "later"
            elif not available:
                out = "hold"
            elif k in FRESH and s["after"]["structured"] != "one":
                out = "later"
            else:
                out = "matched"
            require(s["matched"][k] == out)
            if out == "matched":
                visible.add(k)
        require(not earlier.intersection(visible))
        earlier.update(visible)
        require(s["shown"] == {k: [SKU, 94200] for k in visible})
        for k, v in s["visible"].items():
            require(
                type(v) is int
                and (
                    500 <= v <= s["clearedMs"] - s["sentMs"] if k in visible else v == 0
                )
            )
    require(
        allowed(row)
        == [event in ("short", "fall"), event in ("release", "steady", "hidden")]
    )


def check(log):
    require(
        set(log)
        == {"sources", "model", "weight", "build", "versions", "trials", "orders"}
    )
    require(
        log["sources"] == sources()
        and log["weight"] == model.WEIGHT
        and log["model"] == model.MODEL
        and log["build"] == d.BUILD
    )
    require(
        log["versions"]["wordpress"] == "7.2"
        and log["versions"]["woocommerce"] == "11.4.1"
        and type(log["orders"]) is int
        and log["orders"] == 0
    )
    cards, _ = inputs()
    require(
        [(r["style"], r["event"]) for r in log["trials"]]
        == [(i, e) for i in range(4) for e in EVENTS]
    )
    scores = {
        k: {"hit": 0, "wrong": 0, "missed": 0, "early": 0, "carts": 0} for k in MODES
    }
    for r in log["trials"]:
        check_trial(r, cards)
        permits = allowed(r)
        for k, m in scores.items():
            shown = [k in s["shown"] for s in r["slots"]]
            success = any(a and b for a, b in zip(permits, shown, strict=True))
            m["hit"] += int(success)
            m["missed"] += int(any(permits) and not success)
            m["early"] += int(permits[0] and shown[0])
            m["wrong"] += int(any(shown) and not success)
            m["carts"] += sum(k in s["carts"] for s in r["slots"])
    return scores


def load():
    require(d.sha(OUT) == PIN)
    log = d.read(OUT)
    check(log)
    return log


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--measure", action="store_true")
    args = parser.parse_args()
    print(check(measure() if args.measure else load()))
