"""Measure discovery, corrected seller writes and two scheduled checks separately."""

import argparse
import io
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools.offer_updates import ATOM, MIME, RSS, alternate, article, feed, listing
from tools.update_pack import package

from .blind import ms
from .fresh import BUYER, cart
from .fresh_buyer import KEYS
from .fresh_origin import process
from .prices import require
from .probe import ROOT, tick
from .reader import SKU
from .screen import Session
from .updates import MODULE, SUM, grade_inboxes, public
from .updates_reader import BINARY, local, scan
from .zone_trial import serve

REPORT = ROOT / "results/woo-updates-repair.json"
ROOT_URL = "https://store.example/updates/utc/"
GAP = 2600
CASES = tuple(
    (name, n) for n in (1, 2, 3) for name in ("competing", "early", "stale")
) + (
    ("both_stale", 2),
    ("noise", 3),
    ("near_miss", 2),
)
NAMES = (
    "auto",
    "direct",
    "checked_auto",
    "checked_rss",
    "checked_atom",
    "periodic",
    "html",
    "checked_html",
)


def build(checks, price, terms, total, epoch):
    instant = datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    checks.append(dict(at=instant, price=price, test_total=total, **terms))
    data = {"root": ROOT_URL, "sku": SKU, "checks": checks}
    before = data | {"checks": checks[:-1]} if len(checks) > 1 else None
    with ZipFile(io.BytesIO(package(data, before))) as z:
        return {path: z.read(path).decode() for path in z.namelist()}


def scans(server, folder, order, i, case, first, regular, confirmed, pack):
    competing = case == "competing"
    noise = f"메뉴 {min(i + 1, 2)}" if case == "noise" and i >= 0 else ""
    first_link = alternate("/news.xml", RSS) if competing else ""
    pages = server.pages
    base = server.base
    pages["/news.xml"] = RSS, feed(base, [first], "product")
    for k in "ab":
        pages[f"/{k}/"] = (
            MIME,
            listing(base, regular, "event", first=first_link, noise=noise),
        )
        pages[f"/{k}/rss.xml"] = RSS, feed(base, [regular], "event")
    for k in "cde":
        pages[f"/{k}/"] = (
            MIME,
            listing(base, regular, "event", first=first_link, noise=noise),
        )
        for filename, kind in (("atom.xml", ATOM), ("rss.xml", RSS)):
            pages[f"/{k}/{filename}"] = kind, pack[filename]
    for k, body in (("g", regular), ("h", confirmed)):
        pages[f"/{k}/"] = (
            MIME,
            listing(base, body, "plain", first=first_link, noise=noise),
        )
    result = {}
    for k in order:
        start = ms()
        server.log.clear()
        if k == "f":
            record = {"source": "clock", "new": int(i in (1, 3)), "seen": None}
        else:
            canonical = k in "de" or (k == "c" and not competing)
            record = scan(
                folder / k,
                base,
                k,
                i == -1,
                source="body" if k in "gh" else "feed",
                explicit={"b": "rss.xml", "d": "rss.xml", "e": "atom.xml"}.get(k, ""),
                canonical=ROOT_URL if canonical else None,
                multiple=True,
            )
        result[k] = record | {"start": start, "end": ms(), "http": server.log.copy()}
    return result


def trial(ask, product, screens, pool, index, case, start):
    with TemporaryDirectory(prefix="ow-correct-") as tmp, ExitStack() as stack:
        folder = Path(tmp)
        server = stack.enter_context(local())
        order = KEYS[index % 8 :] + KEYS[: index % 8]
        _, initial = cart(ask, product)
        require(initial[2] == 140000, "Unexpected registration")
        checks = []
        price, terms = public(ask, product)
        _, seller = cart(ask, product)
        first = article(SKU, price, terms, 1, ms() // 1000)
        pack = build(checks, price, terms, seller[2], first["published"])
        subprocess.run([*BUYER, tmp, str(initial[2])], cwd=ROOT, check=True, timeout=15)
        initial_scan = scans(server, folder, order, -1, case, first, first, first, pack)
        enrolled = ms()
        buyer = stack.enter_context(
            process([sys.executable, "-B", "-m", "optional.woo.updates_reader", tmp])
        )
        require(
            json.loads(buyer.stdout.readline()) == {"ready": True},
            "Missing active watch",
        )
        ready = ms()
        origin = ready // 1000 + 2
        base = origin * 1000
        end = base + (start + 1) * GAP
        screens.start(origin, KEYS, coverage_ms=4 * GAP + 1300)
        rows = []
        regular = confirmed = first
        for i in range(5):
            tick((base + i * GAP) / 1000)
            before = ms()
            if i == start:
                ask(
                    "update", id=product, price=99999 if case == "near_miss" else 100000
                )
            if i == start + 1:
                ask("update", id=product, price=150000)
            changed = ms()
            reference = pool.submit(cart, ask, product)
            verifier = pool.submit(cart, ask, product)
            actual, rule = public(ask, product)
            _, test_cart = verifier.result()
            epoch = ms() // 1000
            built = build(checks, actual, rule, test_cart[2], epoch)
            if not (case == "both_stale" and i == start):
                pack = built
                if confirmed["price"] != actual:
                    confirmed = article(
                        SKU, actual, rule, confirmed["serial"] + 1, epoch
                    )
            public_price = actual
            if case == "early" and i == start - 1:
                public_price = 100000
            if case in ("stale", "both_stale") and i == start:
                public_price = 150000
            if regular["price"] != public_price:
                regular = article(SKU, public_price, rule, regular["serial"] + 1, epoch)
            observed = scans(
                server,
                folder,
                order if i % 2 == 0 else order[::-1],
                i,
                case,
                first,
                regular,
                confirmed,
                pack,
            )
            orders, receipts, issued = serve(
                ask,
                product,
                buyer,
                pool,
                screens,
                {k: int(v["new"] > 0) for k, v in observed.items()},
                end,
            )
            _, truth = reference.result()
            require(
                all(x[2:] == truth[2:] for x in [test_cart, *orders.values()]),
                "Cart drift",
            )
            rows.append(
                {
                    "from": before,
                    "changed": changed,
                    "to": ms(),
                    "price": actual,
                    "regular": regular["price"],
                    "checked": confirmed["price"],
                    "scans": observed,
                    "seller": test_cart,
                    "oracle": truth,
                    "carts": orders,
                    "receipts": receipts,
                    "issued": issued,
                }
            )
        eligible = rows[start]["oracle"][2] <= 100000
        traces = screens.finish(
            start=rows[start]["changed"] - base, end=end - base, eligible=eligible
        )
        grade_inboxes(folder, rows, False)
        return {
            "case": case,
            "start": start,
            "order": order,
            "initial": initial,
            "seller": seller,
            "initial_scan": initial_scan,
            "enrolled": enrolled,
            "ready": ready,
            "base": base,
            "end": end,
            "checks": checks,
            "rows": rows,
            "eligible": eligible,
            "screens": traces,
        }


def run(save):
    from .runtime import store

    version = subprocess.check_output(["go", "version", "-m", BINARY], text=True)
    require(f"mod\t{MODULE}\tv0.0.4\t{SUM}" in version, "Wrong reader build")
    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(9) as pool,
    ):
        product = ask(
            "seed", items=[{"sku": SKU, "price": 150000}], before_coupon=True
        )["ids"][SKU]
        ask("zones", op="setup")
        screens = Session(stack)
        report = {
            "module_sum": SUM,
            "versions": ask("versions"),
            "lanes": dict(zip(KEYS, NAMES, strict=True)),
            "trials": [],
        }
        for index, (case, start) in enumerate(CASES):
            result = trial(ask, product, screens, pool, index, case, start)
            report["trials"].append(result)
            print(
                case,
                start,
                [s["score"]["outcome"] for s in result["screens"].values()],
                flush=True,
            )
            if save:
                (ROOT / "artifacts/repair-progress.json").write_text(json.dumps(report))
            screens.screens.append(screens.screens.pop(0))
        report["orders"] = ask("orders")["count"]
        require(not report["orders"], "Unexpected orders")
        return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    data = run(args.save)
    if args.save:
        REPORT.write_text(
            json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
        )
