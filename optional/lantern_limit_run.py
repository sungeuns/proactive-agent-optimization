"""Compare five static representations/readers and a live control on real local pages."""

import json
import sqlite3
from contextlib import closing
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import lantern_limit as cap

from . import lantern_blend_run as prior
from . import lantern_limit_model as model
from .lantern_blend_run import b, d, e, millis, r, require, s, scale, shop, x

PLAN = "research/lantern-limit-plan.ko.md"
INPUT = "research/lantern-limit-holdout.json"
INPUT_PIN = "8add2a3c97fe73c938d4db415c0b9e855191e37d4613cbb0bf7a68a4a99ff050"
MODES = cap.MODES
RACES = ("corrected", "oldtag", "silent")
ANSWER = {"two": 2, "all": 0, "unsure": None}


def sources():
    return prior.sources() | {
        k: e.sha(k)
        for k in (
            PLAN,
            INPUT,
            "tools/lantern_limit.py",
            "tools/lantern_limit_text.py",
            "optional/lantern_limit_run.py",
            "optional/lantern_limit_model.py",
            "optional/lantern_infer.py",
            "optional/intent.py",
            "optional/announcement_model.py",
        )
    }


def inputs():
    require(e.sha(INPUT) == INPUT_PIN, "Different corpus")
    rows = json.loads((model.engine.base.ROOT / INPUT).read_text())
    texts = {n: [row["text"] for row in rows if row["limit"] == n] for n in (0, 2)}
    require(
        len(rows) == len({cap._text(row["text"]) for row in rows}) == 32
        and all(len(group) == 16 for group in texts.values()),
        "Corpus counts",
    )
    return texts


def cases():
    # name, true old limit, old paragraph index, new limit, new index, event type
    return (
        [("release", 2, i, 0, i, i % 2) for i in range(16)]
        + [("rewrite", n, i, n, i + 8, i % 2) for n in (0, 2) for i in range(8)]
        + [("reduce", 0, i, 2, i + 8, i % 2) for i in range(4)]
        + [
            (k, 0 if k.startswith("prior") else 2, 0, 0, 1, 0)
            for k in ("priortag", "priorpage", *RACES, "withdraw", "during")
        ]
    )


def post(source, mode, texts, index, defect):
    offer = d.t.terms(source, "html")
    if defect == "priorpage":
        offer["limit"] = 2
    number = offer["limit"]
    text = texts[number][index] if mode != "fixed" else None
    html = cap.publish(offer, text=text, marked=mode == "marker", approved=True)
    if defect in ("priortag", "oldtag") and mode == "marker":
        html = html.replace(
            f'data-ow-limit="{number}"', f'data-ow-limit="{2 - number}"'
        )
    return html


def trial(ask, client, ids, pages, displays, seen, classify, texts, pos):
    kind, old, left, new, right, better = cases()[pos]
    budget, event = (302700, "better") if better else (297700, "first")
    order = MODES[pos % 6 :] + MODES[: pos % 6]
    before = s.control(ask, client, "create", members=s.CATALOG, limit=old, seconds=30)
    code = before["code"]
    start = millis()
    options = s.watches(ids, start, s.DESC, budget)

    def change(n):
        return s.control(ask, client, "edit", code=code, members=s.CATALOG, limit=n)

    def reference(n):
        lines = s.lines(ids, *prior.probe(s.DESC, (s.CATALOG, n), budget))
        return d.guest(client, seen, lines, options, before)[1]

    def phase(k, enrolling, source):
        page = pages[int(k == "live")]
        grant = b.Grant(d.agent.Plan(page, options, False, 1), "html", event, 1)
        log = {
            "saves": [],
            "reads": [],
            "carts": [],
            "consent": [],
            "model": [],
            "caps": [],
        }
        path = Path(folder) / (k + ".db")

        def write(src, index, defect):
            if k != "live":
                html = post(src, k, texts, index, defect)
                log["saves"].append(x.command(ask, client, "static", html=html))

        def fetch(route):
            require(route == page.path() and len(log["reads"]) < 2, "Bad read")
            entry = r.read(client, page)
            log["reads"].append(entry)
            return s.raw(entry, page)

        def infer(text):
            require(not log["model"], "Repeated model")
            answer, ms = classify(model.question(text))
            log["model"].append([answer, ms])
            return ANSWER[answer]

        def quote(lines, c):
            require(
                not enrolling
                and not log["carts"]
                and c == code.lower()
                and sorted(n for _, _, n in lines) == [1, 2]
                and all(
                    (i, sku) in [(w.item, w.sku) for w in options]
                    for i, sku, _ in lines
                ),
                "Unauthorized quote",
            )
            result, receipt = d.guest(client, seen, lines, options, before)
            log["carts"].append(receipt)
            if kind in RACES:
                log["change"] = change(2)
                if kind != "silent":
                    write(log["change"], left, kind)
            return result

        def permitted(g):
            require(g == grant, "Rebound grant")
            allow = enrolling or (
                kind != "withdraw" and not (kind == "during" and log["carts"])
            )
            log["consent"].append(allow)
            return allow

        if not enrolling and baseline[k]["status"] != "enrolled":
            return dict(
                log,
                start=millis(),
                finish=millis(),
                status="inactive",
                candidate=None,
                state=None,
                repeat=None,
            )
        write(
            source,
            left if enrolling else right,
            kind if enrolling and kind.startswith("prior") else None,
        )
        cfg = {
            "clock": millis,
            "permitted": permitted,
            "fetch": cap.adapt(page, k, fetch, infer=infer, observe=log["caps"].append),
        }
        log["start"] = millis()
        candidate = state = repeat = None
        with closing(sqlite3.connect(path)) as db:
            if enrolling:
                try:
                    b.enroll(db, grant, **cfg)
                    status = "enrolled"
                except ValueError:
                    require(
                        not log["caps"] and not db.in_transaction, "Enrollment failure"
                    )
                    status = "abstained"
            else:
                status, candidate = b.wake(db, grant, read_cart=quote, **cfg)
            if status != "abstained":
                [snap] = db.execute(
                    "SELECT baseline IS NOT NULL,used,last,state FROM ranked"
                )
                state = list(snap)
        finish = millis()
        if not enrolling:
            counters = client.count, len(log["consent"])
            with closing(sqlite3.connect(path)) as db:
                repeat, again = b.wake(db, grant, read_cart=quote, **cfg)
            require(
                counters == (client.count, len(log["consent"]))
                and again is None
                and repeat == state[3],
                "Duplicate",
            )
        return dict(
            log,
            finish=finish,
            status=status,
            candidate=candidate,
            state=state,
            repeat=repeat,
        )

    with TemporaryDirectory() as folder:
        baseline = {k: phase(k, True, before) for k in order}
        initial = reference(old)
        after = change(new)
        actual = reference(new)
        arms = {}
        restored = []
        for k in order:
            arms[k] = phase(k, False, after)
            if "change" in arms[k]:
                # Verify the rolled-back total before preparing the next independent lane.
                arms[k]["final"] = reference(2)
                if k != order[-1]:
                    restored.append(change(new))
        winner = s.reference(s.DESC, s.CATALOG, new, budget)
        sku = total = without = None
        if winner:
            _, i, j, without, total = winner
            sku = d.t.caption(s.lines(ids, i, j))

        def badge(c, n):
            return (
                f"{d.run.SKU}   ·   {c}",
                f"배송 포함  쿠폰 없이 {without:,}원  ·  적용 {n:,}원",
            )

        with patch.object(d.run, "TARGET", total), patch.object(d.run, "badge", badge):
            lanes = d.show(displays, arms, sku, before, total, without)
        closed = millis()
    drop = s.control(ask, client, "drop")
    print(
        pos + 1,
        kind,
        [(k, arms[k]["status"], lanes[k]["ms"]) for k in MODES],
        flush=True,
    )
    return {
        "kind": kind,
        "start": start,
        "before": before,
        "order": list(order),
        "baseline": baseline,
        "initial": initial,
        "after": after,
        "actual": actual,
        "arms": arms,
        "restored": restored,
        "lanes": lanes,
        "closed": closed,
        "drop": drop,
    }


def measure():
    hashes = sources()
    texts = inputs()
    with (
        model.reader() as classify,
        patch.object(shop, "router", s.router),
        shop.shop() as (ask, versions, client, setup),
        patch.object(d, "MODES", MODES),
        patch.object(d.run, "MODES", MODES),
        d.run.desktops() as displays,
    ):
        ids = setup["ids"]
        pages = x.pages(ask, client)
        vary = s.control(ask, client, "vary")
        public = scale.catalog(client, ids)
        seen = set()
        warm = classify(model.question("두 개까지만 할인받아요."))
        rows = [
            trial(ask, client, ids, pages, displays, seen, classify, texts, i)
            for i in range(len(cases()))
        ]
        # When an enrollment abstains, its later paragraph is still scored
        # in isolation. It cannot wake a customer or open a private cart.
        withheld = {}
        for i, row in enumerate(rows[:16]):
            if row["arms"]["model"]["status"] == "inactive":
                withheld[str(i)] = classify(model.question(texts[0][i]))
        require(hashes == sources(), "Source drift")
        return {
            "writer": "limit",
            "versions": versions,
            "setup": setup,
            "pages": [asdict(pg) for pg in pages],
            "vary": vary,
            "catalog": public,
            "sources": hashes,
            "rows": rows,
            "guests": len(seen),
            "requests": client.count,
            "orders": ask("orders")["count"],
            "warm": warm,
            "withheld": withheld,
        }


if __name__ == "__main__":
    e.prior.res.exp.clock.keep(measure())
