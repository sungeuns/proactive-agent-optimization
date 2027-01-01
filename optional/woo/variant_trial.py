"""Local mail and isolated cart checks with exact SKU and amount on private screens."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory

from optional.inbox_lab import PIN, lab
from optional.native_display import PANEL
from optional.native_trials import now, publish
from optional.variant_panel import (
    CLOSED,
    KEYS,
    PLAN,
    PROGRESS,
    RESULT,
    SECONDS,
    K,
    Q,
    S,
    approval,
    catalog,
    choices,
    label,
    notice,
    public,
)
from pao.core import require
from tools import variants
from tools.basket_choice import verify_quote
from tools.variant_once import Once

from .inbox_transport import checkpoint, fetch, ids, select
from .pool_trial import clock
from .reader import page
from .receipt_trial import wait
from .rule_mail import body_of, send
from .rule_pixels import Separate
from .runtime import store
from .screen import encode
from .skill_trial import compact


class Monitors(Separate):
    def prepare(self):
        badges = {}
        for _, q, k, before in PLAN:
            for sku, price in ((Q, q), (K, k)):
                total = (
                    price
                    - 10000
                    + (0 if price >= (100000 if before else 110000) else 15000)
                )
                if total <= 100000:
                    badges[label(sku, total)] = (
                        f"OfferWatch   /   {sku}",
                        f"배송비와 쿠폰 적용   {total:,}원",
                    )
        PANEL.update(badges)

        def prepare_one(screen):
            blank = screen.stable()
            for key in sorted(badges):
                ref = screen.send(key)
                pixels = screen.stable(blank)
                require(pixels not in screen.templates)
                screen.templates[pixels] = key
                screen.close(ref)
                require(screen.stable(pixels) == blank)

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(prepare_one, self.screens))

    def score(self, released, t, truth, receipts):
        self.thread.join(timeout=2)
        require(not self.thread.is_alive())
        if self.error:
            raise self.error
        labels = {}
        for i, (key, trace) in enumerate(zip(KEYS, self.traces, strict=True)):
            labels[key] = encode(trace)["states"]
            r = receipts[key]
            exact = (
                label(r["sku"], r["total"])
                if r and truth.get(r["sku"]) == r["total"]
                else None
            )
            self.traces[i] = [
                [
                    ms,
                    raw
                    if raw in ("blank", "unknown")
                    else "exact"
                    if raw == exact
                    else "wrong",
                ]
                for ms, raw in trace
            ]
        return labels, self.finish(start=released, end=t, eligible=bool(truth))


def inbox(box, index, k, base, anchor, local, agent, buy):
    valid, last = anchor
    wait(base, -1000)
    with box.connect(index) as conn:
        _, v = select(conn)
        require(v == valid and not ids(conn, last))
        ready = now() - base
        require(ready < 0)
        while now() - base < 10000:
            with conn.idle(duration=0.4) as stream:
                for event, _ in stream:
                    if event == "EXISTS":
                        break
            new = ids(conn, last)
            if not new:
                continue
            (uid,) = new
            raw = fetch(conn, uid)
            arrival = now() - base
            body = body_of(index, raw)
            doc = variants.parse(body)
            state = agent.accept(doc)
            targets = choices(k, local, doc) if state == "open" else []
            at = now() - base
            decision = buy(doc, targets)
            return dict(
                ready=ready,
                arrival=arrival,
                at=at,
                inbox=len(raw),
                body=body,
                state=state,
                targets=targets,
                **decision,
            )
    raise RuntimeError("No local message")


def trial(n, box, ask, pids, phones, home):
    case = PLAN[n]
    mode, q, kprice, before = case
    t = SECONDS * 1000
    quota = t - 240
    local = approval(case, clock() + 600)
    require(ask("terms", before_coupon=False) == CLOSED)

    def reopen(key):
        return Once(home / (key + ".db"), clock)

    for key in KEYS:
        reopen(key).start(local)
    anchors = [checkpoint(box, i) for i in range(len(KEYS))]
    epoch = clock() + 3
    base = epoch * 1000
    deadline = epoch + SECONDS
    phones.start(epoch, KEYS, coverage_ms=t)
    revoked = None
    if mode == "revoked":
        for key in KEYS:
            require(reopen(key).revoke())
        revoked = now() - base
        require(revoked < 0)
    calls = {k: [] for k in KEYS}

    def cart(name):
        require(name in (Q, K))
        start = now() - base
        raw = ask("rest", id=pids["BED"], variation_id=pids[name], coupon="save10")
        end = now() - base
        if raw["status"] == "ready":
            amount = raw["total"] - raw["shipping"] + raw["discount"]
            verify_quote(raw, name, amount, 10000, "required")
        else:
            require(raw["status"] == "unavailable")
        return {"sku": name, "start": start, "end": end, "quote": raw}

    def buy(key, i, doc, targets):
        for name in targets:
            require(name in local["allowed"] and revoked is None)
            if now() - base >= quota:
                break
            calls[key].append(cart(name))
        proofs = [r["quote"] for r in calls[key] if r["quote"]["status"] == "ready"]
        result = "slow" if now() - base >= quota else reopen(key).decide(doc, proofs)
        commit = now() - base
        if result == "recorded" and commit < quota:
            chosen = reopen(key).receipt()
            if now() - base < quota:
                phones.sent[key] = now() - base
                phones.screens[i].send(
                    label(chosen["sku"], chosen["total"]), timeout=130
                )
        repeat = reopen(key).decide(doc, proofs) if result != "slow" else None
        return {"result": result, "commit": commit, "replay": repeat}

    def announce(key, j):
        start = now() - base
        body = public(doc, key)
        made = now() - base
        (sent,) = send(box, j, base, [(0, body)])
        return [start, made, *sent[1:]]

    def reset():
        wait(base, t)
        for name in (Q, K):
            ask("update", id=pids[name], price=150000, stock=True)
        return now() - base

    def control(sku, at):
        wait(base, at)
        return cart(sku)

    with ThreadPoolExecutor(22) as pool:
        readers = {}
        for i, k in enumerate(KEYS):
            j = (n + i) % 8
            readers[k] = pool.submit(
                inbox,
                box,
                j,
                k,
                base,
                anchors[j],
                local,
                reopen(k),
                lambda msg, targets, k=k, i=i: buy(k, i, msg, targets),
            )
        end = pool.submit(reset)
        wait(base)
        began = now() - base
        ask("update", id=pids[Q], price=q, stock=mode not in ("sold", "stale_stock"))
        ask("update", id=pids[K], price=kprice, stock=True)
        rule = ask("terms", before_coupon=before)
        released = now() - base
        compare = [pool.submit(control, Q, 1200), pool.submit(control, K, 1500)]
        items = []
        for row in ask("pages", ids=[pids[sku] for sku in (S, Q, K)]):
            require(row["type"] == "variation")
            sku = row["sku"]
            items.append(
                {
                    "sku": sku,
                    "size": sku[4:],
                    "price": page(row["html"], False),
                    "stock": row["stock"],
                }
            )
        require(
            items == catalog(case)
            and rule == ask("terms_signal") == CLOSED | {"before_coupon": before}
        )
        doc = notice(mode, items, rule, deadline)
        ready = now() - base
        require(ready < quota)
        writers = {}
        for i in range(8):
            idx = (i + 2 * n) % 8
            key = KEYS[idx]
            writers[key] = pool.submit(announce, key, (idx + n) % 8)
        sent = {k: f.result() for k, f in writers.items()}
        read = {k: f.result() for k, f in readers.items()}
        control_quotes = [f.result() for f in compare]
        reset_at = end.result()
    require(all(released <= c["start"] <= c["end"] < t for c in control_quotes))
    truth = {
        c["sku"]: c["quote"]["total"]
        for c in control_quotes
        if revoked is None
        and c["sku"] in local["allowed"]
        and c["quote"]["status"] == "ready"
        and c["quote"]["total"] <= local["ceiling"]
    }
    receipts = {k: reopen(k).receipt() for k in KEYS}
    labels, screens = phones.score(released, t, truth, receipts)
    after = [cart(sku) for sku in (Q, K)]
    require(
        all(c["quote"]["total"] == 140000 for c in after)
        and ask("orders") == {"count": 0}
    )
    return {
        "n": n,
        "case": list(case),
        "local": local,
        "revoked": revoked,
        "deadline": deadline,
        "began": began,
        "released": released,
        "items": items,
        "rule": rule,
        "ready": ready,
        "sent": sent,
        "read": read,
        "control": control_quotes,
        "calls": calls,
        "reset": reset_at,
        "after": after,
        "screens": screens,
        "labels": labels,
        "unknown": phones.errors,
        "receipts": receipts,
        "orders": 0,
    }


def run(smoke):
    require(smoke or not RESULT.exists())
    data = (
        json.loads(PROGRESS.read_bytes())
        if PROGRESS.exists() and not smoke
        else {"smtp": PIN, "rows": []}
    )
    rows = data["rows"]
    plan = (1, 34, 37) if smoke else range(len(PLAN))
    require([r["case"] for r in rows] == [list(PLAN[i]) for i in plan[: len(rows)]])
    with ExitStack() as stack, lab(8) as box, store(zone="UTC", bytecode=True) as ask:
        require(data.setdefault("versions", ask("versions")) == ask("versions"))
        pids = ask("seed", items=[], before_coupon=False)["ids"]
        for sku in Q, K:
            ask("update", id=pids[sku], price=150000, stock=True)
        phones = Monitors(stack)
        phones.prepare()
        step = len(rows) % 8
        phones.screens = phones.screens[step:] + phones.screens[:step]
        for n in plan[len(rows) :]:
            with TemporaryDirectory() as folder:
                row = trial(n, box, ask, pids, phones, Path(folder))
            phones.screens.append(phones.screens.pop(0))
            rows.append(row)
            if not smoke:
                publish(PROGRESS, compact(data))
            print(
                n,
                row["case"][0],
                row["ready"],
                [
                    (
                        k,
                        v["targets"],
                        row["screens"][k]["score"]["outcome"],
                    )
                    for k, v in row["read"].items()
                ],
                len(row["unknown"]),
                flush=True,
            )
    if not smoke:
        with RESULT.open("xb") as out:
            out.write(compact(data) + b"\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    m = cli.add_mutually_exclusive_group(required=True)
    m.add_argument("--smoke", action="store_true")
    m.add_argument("--measure", action="store_true")
    run(cli.parse_args().smoke)
