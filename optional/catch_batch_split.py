"""Compare a complete catalog twice with two disjoint guest reads on one enrollment."""

import json
import select
import subprocess
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from tools import offerwatch_catch_batch_split as host

from . import catch_batch_shop as base

lab, cli, w = base.lab, base.cli, base.w
now, need, exact, digest = base.now, base.need, base.exact, base.digest
SKUS = base.SKUS
PLAN = base.ROOT / "research/catch-batch-split-plan.ko.md"
FILE = base.ROOT / "results/measured/catch-batch-split.json"
ORDER = ("full", "split", "split", "full")
GAP = 8000


def inputs():
    pins, kit = base.inputs()
    for path in (Path(__file__), PLAN, Path(host.__file__)):
        pins[path.name] = digest(path.read_bytes())
    return pins, kit


def scopes(method):
    need(method in ORDER)
    if method == "full":
        return [SKUS, SKUS]
    requests = host.split(SKUS, 2)
    exact(requests, [SKUS[:50], SKUS[50:]])
    return requests


def enrollment(first):
    body = cli.example(first)
    body.update(rows=[], allow_catalog=True)
    body["policy"].update(
        consent=True,
        visits=2,
        skus=SKUS,
        slots_ms=[first, first + GAP],
        until_ms=first + GAP + 12000,
    )
    return body


def visit(site, db, cmd, ticket, requested):
    slot = ticket["at_ms"]
    need(ticket["status"] == "catalog" and ticket["until_ms"] == slot + 5501)
    exact(ticket["path"], lab.catalog.path(SKUS))
    need(set(requested) <= set(SKUS))
    begin = now()
    # Only the disposable fixture reads this query file. Fetch the actual
    # subset from WooCommerce; never trim a full response after collection.
    query = lab.query(requested)
    (site.lab / "current.query").write_bytes(query)
    raw = site.raw()
    read = now()
    with subprocess.Popen(
        [*cmd, "session", str(db)],
        cwd=db.parent,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ) as pipe:

        def ask(op, checked, **proof):
            data = {"ticket": ticket["ticket"], "checked_ms": checked, **proof}
            frame = w.encode({"op": op, "data": data}).encode()
            need(len(frame) <= 131072)
            pipe.stdin.write(frame + b"\n")
            pipe.stdin.flush()
            return w.read(pipe.stdout.readline(131073))

        selected = ask("scan", read, products=w.read(raw))
        scanned = now()
        need(selected["status"] == "checkouts")
        skus = selected["skus"]
        need(skus == sorted(set(skus)) and set(skus) <= set(requested))
        waves = []
        for i in range(0, len(skus), 2):
            start = now()
            if start > slot + base.CUTOFF:
                break
            carts = list(site.jobs.map(site.cart, skus[i : i + 2]))
            reports = []
            for bill in carts:
                sent = now()
                response = ask(
                    "quote",
                    bill["end"],
                    sku=bill["sku"],
                    **{k: bill[k] for k in base.BILL},
                )
                received = now()
                reports.append(
                    {
                        "cart": bill,
                        "sent": sent,
                        "response": response,
                        "received": received,
                    }
                )
            waves.append({"at": start, "reports": reports})
        stopped = now()
        pipe.stdin.close()
        need(
            pipe.wait(timeout=5) == 0
            and not pipe.stdout.read()
            and not pipe.stderr.read()
        )
    return {
        "query": query.decode(),
        "selected": selected,
        "trial": {
            "method": "D",
            "slot": slot,
            "begin": begin,
            "read": read,
            "scanned": scanned,
            "body": digest(raw),
            "waves": waves,
            "stopped": stopped,
        },
    }, raw


def execute(site, kit, folder, method, bodies):
    db = folder / "visitor.db"
    cmd = [sys.executable, "-I", "-B", "-S", str(kit), "discover"]

    def single(op, data=None):
        reply = subprocess.run(
            [*cmd, op, str(db)],
            cwd=folder,
            input=w.encode(data).encode(),
            capture_output=True,
            check=True,
            timeout=12,
        )
        need(not reply.stderr)
        return w.read(reply.stdout)

    config = enrollment(now() + 700)
    registration = single("start", config)
    exact(registration["times_ms"], config["policy"]["slots_ms"])
    observations = []
    attempted = set()
    for slot, requested in zip(registration["times_ms"], scopes(method), strict=True):
        claim = single("wait")
        exact(claim["at_ms"], slot)
        row, raw = visit(site, db, cmd, claim, requested)
        need(attempted.isdisjoint(row["selected"]["skus"]))
        attempted.update(row["selected"]["skus"])
        bodies[digest(raw)] = raw.decode()
        observations.append(row)
    summary = single("next")
    exact(single("cancel"), {"status": "cancelled"})
    return {
        "method": method,
        "registration": registration,
        "visits": observations,
        "summary": summary,
    }


def measure():
    pins, contents = inputs()
    bodies = {}
    rows = []
    with TemporaryDirectory() as tmp, base.store() as site:
        kit = Path(tmp) / base.page.ARCHIVE
        kit.write_bytes(contents)

        # A single 100-product seed can take more than the worker's eight
        # seconds. Restore the original worker timeout before any visit.
        def setup_wait(read, write, errors, timeout):
            return select.select(read, write, errors, max(timeout, 45))

        with patch.object(base.shop, "select", SimpleNamespace(select=setup_wait)):
            ids = site._call("batch")
        for method in ORDER:
            with TemporaryDirectory(dir=tmp) as folder:
                row = execute(site, kit, Path(folder), method, bodies)
            rows.append(row)
            print(method, score(row, bodies, ids), flush=True)
    return {
        "pins": pins,
        "python": sys.version.split()[0],
        "versions": site.versions,
        "before": site.before,
        "after": site.after,
        "ids": ids,
        "bodies": bodies,
        "rows": rows,
    }


def score(row, bodies, ids):
    w.fields(row, "method", "registration", "visits", "summary")
    plan = row["registration"]
    first = w.num(plan["times_ms"][0])
    slots = [first, first + GAP]
    exact(
        plan,
        {
            "status": "planned",
            "times_ms": slots,
            "remaining": 2,
            "claimed": 0,
            "missed": 0,
        },
    )
    exact(
        row["summary"], {"status": "spent", "remaining": 0, "claimed": 2, "missed": 0}
    )
    summaries = []
    seen = set()
    previous = 0
    for slot, view, names in zip(
        slots, row["visits"], scopes(row["method"]), strict=True
    ):
        w.fields(view, "query", "selected", "trial")
        exact(view["query"], lab.query(names).decode())
        trial = view["trial"]
        need(trial["slot"] == slot and slot > previous and trial["method"] == "D")
        previous = trial["stopped"]
        text = bodies[trial["body"]]
        raw = text.encode()
        exact(trial["body"], digest(raw))
        products = lab.check_raw(text, names)
        exact({p["sku"]: p["id"] for p in products}, {k: ids[k] for k in names})
        exact(
            lab.catalog.normalize(raw, SKUS),
            [{"sku": s, "on_sale": True, "unit": 95000} for s in names],
        )
        chosen = [s for s in names if s not in seen]
        exact(view["selected"], {"status": "checkouts", "skus": chosen})
        seen.update(chosen)
        # Reuse the original offline verifier with this visit's exact list of
        # candidates. The running kit and store receive no patched policy.
        with patch.object(base, "SKUS", chosen):
            result = base.score(trial)
        summaries.append(result | {"bytes": len(raw), "candidates": len(chosen)})
    exact(sorted(seen), SKUS)
    return summaries


def verify(doc):
    w.fields(
        doc, "pins", "python", "versions", "before", "after", "ids", "bodies", "rows"
    )
    exact(doc["pins"], inputs()[0])
    exact(doc["before"], doc["after"])
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    need(type(doc["python"]) is str and doc["python"].startswith("3."))
    exact(sorted(doc["ids"]), SKUS)
    need(len(set(doc["ids"].values())) == len(SKUS))
    need(
        set(doc["bodies"])
        == {v["trial"]["body"] for row in doc["rows"] for v in row["visits"]}
    )
    totals = {key: Counter() for key in ORDER}
    stop = 0
    for key, row in zip(ORDER, doc["rows"], strict=True):
        need(row["method"] == key and row["registration"]["times_ms"][0] > stop)
        for i, result in enumerate(score(row, doc["bodies"], doc["ids"])):
            totals[key].update(result)
            totals[key][f"visit_{i + 1}"] += result["timely"]
        stop = row["visits"][-1]["trial"]["stopped"]
    return {k: dict(v) for k, v in totals.items()}


def transient(doc, row, active):
    """Replay selection only. A non-sale snapshot has the regular price."""
    first = 1800000000000
    state = cli.agent.enroll(enrollment(first), first - 1)
    counts = []
    for i, view in enumerate(row["visits"]):
        at = first + GAP * i
        ticket = cli.agent.step(state, "take", None, at)
        products = json.loads(doc["bodies"][view["trial"]["body"]])
        if i not in active:
            for item in products:
                item["on_sale"] = False
                p = item["prices"]
                p["price"] = p["sale_price"] = p["regular_price"]
        packet = {"ticket": ticket["ticket"], "products": products, "checked_ms": at}
        picked = cli.agent.step(state, "scan", packet, at)
        need(picked["status"] == "checkouts")
        counts.append(len(picked["skus"]))
    return counts


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        need(args == ["--replay"] or not FILE.exists())
        doc = measure()
        result = verify(doc)
        if args == ["--measure"]:
            with FILE.open("xb") as stream:
                stream.write(lab.ledger.encode(doc) + b"\n")
    else:
        doc = json.loads(FILE.read_bytes())
        result = verify(doc)
    print(result)
    for row in doc["rows"][:2]:
        print(
            row["method"],
            [transient(doc, row, active) for active in ((0,), (1,), (0, 1))],
        )


if __name__ == "__main__":
    main()
