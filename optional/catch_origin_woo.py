"""Coupon-scoped evidence of a new event, with a separate guest basket for every SKU."""

import argparse
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_detour_shop as fixture
from .lantern_latch_pulse_http import ROOT, digest, need

shop = fixture.shop
PHP = Path(__file__).with_suffix(".php")
FILE = ROOT / "results/measured/catch-origin-woo.json"
PLAN = ROOT / "research/catch-origin-woo-plan.ko.md"
PLAN_SHA = "b6b0d475651d4ed7568cf78d637c450c9008ef610923eb576de64c74b8864bff"
BODY = PHP.read_bytes()
SKUS = tuple(f"OW-ORIGIN-{i:02}" for i in range(100))
STEPS = (
    "init",
    "draft",
    "resume",
    "extend",
    "adjust",
    "rename",
    "clone",
    "recreate",
    "minimum",
    "remove",
    "restore",
    "expired",
    "fee",
    "over",
)
REPLACED = {"recreate", "minimum", "expired", "fee", "over"}


def worker():
    raw = fixture.replace(
        fixture.WORKER,
        b"!in_array($op, ['95000 4000', '95000 7000', '98000 4000', 'export', 'quote', 'products'],true)",
        b"(!in_array($op,"
        + json.dumps([*STEPS, "read", "seed"]).encode()
        + rb",true) && !preg_match('/^cart [0-9]{2} ow-origin-[abc]$/D',$op))",
    )
    # Keep the private fork, reconnect and cleanup code. Remove all other commands.
    start = raw.index(b"if ($op === 'export') {")
    end = raw.index(b"exit(0);", start)
    return (
        raw[:start]
        + rb"""require $lab.'/origin.php';
            $data = origin_run($op);
            if (ob_get_clean() !== '') throw new RuntimeException();
            fwrite(STDOUT,json_encode($data,JSON_THROW_ON_ERROR)."\n");
            """
        + raw[end:]
    )


class Store(shop.Shop):
    def __init__(self, site, stack):
        with (site.root / "origin.php").open("xb") as f:
            f.write(BODY)
        super().__init__(site, stack)
        # Bound each operation by the existing 8-second worker timeout.
        for count in range(20, 101, 20):
            need(len(self._call("seed")) == count)

    def snapshot(self, op):
        need(op in STEPS)
        saved = self._call(op)
        coupon = self._call("read")
        calls = [f"cart {n:02} {coupon['code']}" for n in range(len(SKUS))]
        carts = list(self.jobs.map(self._call, calls))
        return {"op": op, "saved": saved, "coupon": coupon, "carts": carts}


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "origin-worker.php"
        path.write_bytes(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            patch.object(shop, "COUNT", 3),
            shop.store() as s,
        ):
            yield s


def encode(value):
    return json.dumps(
        value, allow_nan=False, sort_keys=True, separators=(",", ":")
    ).encode()


def exact(got, expected):
    need(encode(got) == encode(expected))


def sources():
    need(digest(PLAN.read_bytes()) == PLAN_SHA)
    return {
        "plan": PLAN_SHA,
        "php": digest(BODY),
        "python": digest(Path(__file__).read_bytes()),
        "worker": digest(worker()),
        "fixture": digest(Path(fixture.__file__).read_bytes()),
        "shop": shop.sources(),
        "seed": digest(Path(shop.prior.__file__).read_bytes()),
    }


def measure():
    with store() as s:
        rows = [s.snapshot(op) for op in STEPS]
    return {
        "sources": sources(),
        "versions": s.versions,
        "before": s.before,
        "after": s.after,
        "rows": rows,
    }


def positive(v):
    need(type(v) is int and v > 0)
    return v


def check_rows(rows):
    exact([r["op"] for r in rows], STEPS)
    links = rows[0]["coupon"]["links"]
    exact([sku for _, sku in links], SKUS)
    ids = {positive(i) for i, _ in links}
    need(len(ids) == len(SKUS))
    code = "ow-origin-a"
    amount = 25000
    last = current = 0
    review = ""
    for row in rows:
        op, saved, c = row["op"], row["saved"], row["coupon"]
        old = current
        current = positive(c["id"])
        if op in ("init", "clone") or op in REPLACED:
            need(current not in ids)
            ids.add(current)
        else:
            exact(current, old)
        at = positive(saved["at"])
        read = positive(c["at"])
        need(last <= at <= read)
        exact(
            saved, {"id": current, "removed": old if op in REPLACED else None, "at": at}
        )
        if op in ("init", "fee", "expired"):
            until = positive(c["until"])
            delta = -120 if op == "expired" else 1200
            need(0 <= at - (until - delta) * 1000 < 10000)
        if op == "extend":
            until += 600
        if op in ("resume", "clone"):
            review = {
                "from": old,
                "to": current,
                "action": "new" if op == "resume" else "carry",
            }
        elif op in REPLACED:
            review = ""
        code = {"rename": "ow-origin-b", "clone": "ow-origin-c"}.get(op, code)
        amount = {"adjust": 24000, "fee": 25000, "over": 23000}.get(op, amount)
        active = op != "draft"
        exact(
            c,
            {
                "id": current,
                "code": code,
                "status": "publish" if active else "draft",
                "by_code": current if active else 0,
                "type": "fixed_product",
                "minimum": 130000 if op == "minimum" else 0,
                "amount": amount,
                "until": until,
                "review": review,
                "at": read,
                "links": links[:-1] if op == "remove" else links,
            },
        )
        for i, ((pid, sku), cart) in enumerate(zip(links, row["carts"], strict=True)):
            began = positive(cart["at"])
            end = positive(cart["end"])
            need(read <= began <= end and ((end < until * 1000) == (op != "expired")))
            last = max(last, end)
            ok = op not in ("minimum", "draft", "expired") and not (
                op == "remove" and i == 99
            )
            discount = amount if ok else 0
            fee = 7000 if op == "fee" else 4000
            exact(
                cart,
                {
                    "id": pid,
                    "sku": sku,
                    "code": code,
                    "at": began,
                    "end": end,
                    "plain": 120000 + fee,
                    "ok": ok,
                    "discount": discount,
                    "fee": fee,
                    "total": 120000 + fee - discount,
                },
            )


def token(mode, coupon):
    if mode == "code":
        return coupon["code"]
    if mode == "terms":
        return (coupon["code"], coupon["amount"], coupon["until"])
    need(mode in ("native", "screened", "assisted"))
    return coupon["id"]


def resolve(previous, current):
    """Use a single attestation for this specific transition in a two-snapshot comparison."""
    review = current["review"]
    need(review["from"] == previous["id"] and review["to"] == current["id"])
    action = review["action"]
    need(action in ("new", "carry"))
    if action == "carry":
        return previous["id"]
    return (current["id"], "new")


def score(rows, mode, fresh):
    """Warm start at the first row. The declared truth is only used for scoring."""
    stats = {
        "known": 0,
        "hits": 0,
        "miss": 0,
        "old": 0,
        "checks": 0,
        "rejected": 0,
        "over": 0,
    }
    seen = set()
    for n, row in enumerate(rows):
        c = row["coupon"]
        key = token(mode, c)
        if mode == "assisted" and n:
            need(len(rows) == 2)
            key = resolve(rows[0]["coupon"], c)
        listed = {sku for _, sku in c["links"]}
        live = c["status"] == "publish" and c["at"] < c["until"] * 1000
        for cart in row["carts"]:
            sku = cart["sku"]
            item = (sku, key)
            if n == 0:
                need(cart["ok"] and cart["total"] <= 100000)
                seen.add(item)
                continue
            candidate = live and sku in listed and item not in seen
            if mode == "screened" and c["minimum"] > 120000:
                candidate = False
            # All independent carts are measured, including negative controls.
            # The simulated agent can inspect only the carts it requests.
            valid = cart["ok"] and cart["total"] <= 100000
            wanted = valid and fresh(row["op"], sku)
            stats["known"] += wanted
            stats["miss"] += wanted and not candidate
            if not candidate:
                continue
            stats["checks"] += 1
            if not cart["ok"]:
                stats["rejected"] += 1
            elif not valid:
                stats["over"] += 1
            else:
                stats["hits" if wanted else "old"] += 1
                seen.add(item)
    need(stats["hits"] + stats["miss"] == stats["known"])
    need(sum(stats[k] for k in ("hits", "old", "rejected", "over")) == stats["checks"])
    return stats


def wanted_main(op, sku):
    # After a failed minimum-spend attempt the last item only becomes
    # eligible on re-entry. The other 99 have already been reviewed.
    return op in ("clone", "recreate", "remove") or (
        op == "restore" and sku == SKUS[-1]
    )


def analyze(report):
    exact(report["sources"], sources())
    exact(report["before"], report["after"])
    exact(report["after"]["orders"], 0)
    need(report["versions"]["timezone"] == "Asia/Seoul")
    rows = report["rows"]
    check_rows(rows)
    by_op = {r["op"]: r for r in rows}
    modes = ("code", "terms", "native", "screened")
    main = {mode: score(rows, mode, wanted_main) for mode in modes}

    def pair(a, b, new):
        def wanted(op, sku):
            return new

        return {m: score([by_op[a], by_op[b]], m, wanted) for m in (*modes, "assisted")}

    pairs = {}
    for a, b, new, label in (
        ("init", "resume", True, "reuse"),
        ("rename", "clone", False, "migration"),
    ):
        pairs[label] = {"exception": pair(a, b, new), "wrong": pair(a, b, not new)}

    return {
        "main": main,
        "pairs": pairs,
        "steps": len(rows),
        "products": len(SKUS),
        "records": len({row["coupon"]["id"] for row in rows}),
        "by_step": {
            row["op"]: {
                "listed": len(row["coupon"]["links"]),
                "applied": sum(c["ok"] for c in row["carts"]),
                "eligible": sum(c["ok"] and c["total"] <= 100000 for c in row["carts"]),
            }
            for row in rows
        },
        "baskets": sum(len(row["carts"]) for row in rows),
        "no_coupon_eligible": sum(
            c["plain"] <= 100000 for row in rows for c in row["carts"]
        ),
        "exception_records": len(
            {encode(r["coupon"]["review"]) for r in rows if r["coupon"]["review"]}
        ),
    }


def verify(report):
    summary = analyze(report)
    exact(summary, report["summary"])
    return summary


def main():
    parser = argparse.ArgumentParser()
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--measure", action="store_true")
    action.add_argument("--replay", action="store_true")
    options = parser.parse_args()
    if options.measure or options.replay:
        report = measure()
        report["summary"] = analyze(report)
        if options.measure:
            FILE.write_bytes(encode(report) + b"\n")
        else:
            saved = json.loads(FILE.read_bytes())
            exact(verify(saved), report["summary"])
            exact(saved["versions"], report["versions"])
    else:
        report = json.loads(FILE.read_bytes())
    print(json.dumps(verify(report)))


if __name__ == "__main__":
    main()
