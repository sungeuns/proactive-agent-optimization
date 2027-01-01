"""Run CheckPlan's existing commands against an isolated shop with 100 distinct SKUs."""

import io
import json
import subprocess
import sys
import zipfile
from collections import Counter
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from . import catch_gap_shop as lab
from . import catch_window_page as page

ROOT, shop, now, digest = lab.ROOT, lab.shop, lab.now, lab.digest
w, cli, need, exact = page.w, page.discover, page.need, lab.exact
FILE = ROOT / "results/measured/catch-batch-shop.json"
PLAN = ROOT / "research/catch-batch-shop-plan.ko.md"
PHP = Path(__file__).with_suffix(".php")
SKUS = [f"WX-{n}" for n in range(101, 201)]
METHODS = {
    "A": ("fresh", 1),
    "B": ("fresh", 2),
    "C": ("session", 1),
    "D": ("session", 2),
}
ORDER = ("ABDC", "BCAD", "CDBA", "DACB")
CUTOFF = 2500
BILL = {
    "qty": 1,
    "unit": 95000,
    "total": 99000,
    "fee": 4000,
    "on_sale": True,
    "stock": True,
}


def worker():
    replace = lab.ledger.fixture.replace
    raw = replace(
        lab.worker(),
        rb"(!in_array($op,['catalog','outsiders','announce','withdraw','seed','tick','current','guest','negative','export','revise','late'],true) && !preg_match('/^window [1-6]$/D',$op))",
        rb"(!in_array($op,['catalog','batch'],true) && !preg_match('/^bill [0-9]{3}$/D',$op))",
    )
    return replace(
        raw,
        b"$data = ow_gap_run($op);",
        b"require $lab.'/batch.php'; $data = ow_batch_shop_run($op);",
    )


class Store(lab.window.Store):
    def __init__(self, site, stack):
        shop.woo._check(site)
        for name, payload in (
            ("gap.php", lab.FIXTURE.read_bytes()),
            ("batch.php", PHP.read_bytes()),
            ("current.query", lab.query(SKUS)),
        ):
            with (site.root / name).open("xb") as out:
                out.write(payload)
        super().__init__(site, stack)

    def raw(self):
        # The existing CLI worker limits output lines to 16 KiB. Keep the
        # larger list inside the private temporary directory of this shop.
        length = self._call("catalog")
        file = self.lab / "list.json"
        body = file.read_bytes()
        file.unlink()
        need(length == len(body) <= 131072)
        return body

    def cart(self, sku):
        need(sku in SKUS)
        return self._call("bill " + sku[3:])


@contextmanager
def store():
    with TemporaryDirectory(dir=ROOT / "artifacts") as tmp:
        path = Path(tmp) / "worker.php"
        path.write_bytes(worker())
        with (
            patch.object(shop, "PHP", path),
            patch.object(shop, "Shop", Store),
            patch.object(shop, "COUNT", 2),
            shop.store() as site,
        ):
            yield site


def inputs():
    contents = page.package()
    with zipfile.ZipFile(io.BytesIO(contents)) as kit:
        pins = {n: digest(kit.read(n)) for n in kit.namelist() if n.endswith(".py")}
    for path in (
        Path(__file__),
        PLAN,
        PHP,
        lab.FIXTURE,
        lab.window.FIXTURE,
        lab.ledger.PHP,
    ):
        pins[path.name] = digest(path.read_bytes())
    pins["worker"] = digest(worker())
    return pins, contents


def run(site, kit, folder, method):
    mode, width = METHODS[method]
    db = folder / "agent.db"
    cmd = [sys.executable, "-I", "-B", "-S", str(kit), "discover"]

    def single(op, data=None):
        reply = subprocess.run(
            [*cmd, op, str(db)],
            cwd=folder,
            input=w.encode(data).encode(),
            capture_output=True,
            check=True,
            timeout=10,
        )
        need(not reply.stderr)
        return w.read(reply.stdout)

    at = now() + 700
    data = cli.example(at)
    data.update(rows=[], allow_catalog=True)
    data["policy"].update(
        consent=True, visits=1, skus=SKUS, slots_ms=[at], until_ms=at + 12000
    )
    need(single("start", data)["status"] == "planned")
    ticket = single("wait")
    need(
        ticket["status"] == "catalog"
        and ticket["at_ms"] == at
        and ticket["until_ms"] == at + 5501
    )
    exact(ticket["path"], lab.catalog.path(SKUS))
    begin = now()
    raw = site.raw()
    read = now()
    with ExitStack() as stack:
        if mode == "session":
            process = stack.enter_context(
                subprocess.Popen(
                    [*cmd, mode, str(db)],
                    cwd=folder,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
            )

        def ask(op, checked, **proof):
            packet = {"ticket": ticket["ticket"], "checked_ms": checked, **proof}
            if mode == "fresh":
                return single(op, packet)
            frame = w.encode({"op": op, "data": packet}).encode()
            need(len(frame) <= 131072)
            process.stdin.write(frame + b"\n")
            process.stdin.flush()
            return w.read(process.stdout.readline(131073))

        scan = ask("scan", read, products=w.read(raw))
        scanned = now()
        exact(scan, {"status": "checkouts", "skus": SKUS})
        waves = []
        for i in range(0, len(SKUS), width):
            start = now()
            if start > at + CUTOFF:
                break
            carts = list(site.jobs.map(site.cart, scan["skus"][i : i + width]))
            reports = []
            for bill in carts:
                sent = now()
                result = ask(
                    "quote", bill["end"], sku=bill["sku"], **{k: bill[k] for k in BILL}
                )
                received = now()
                reports.append(
                    {
                        "cart": bill,
                        "sent": sent,
                        "response": result,
                        "received": received,
                    }
                )
            waves.append({"at": start, "reports": reports})
        stopped = now()
        if mode == "session":
            process.stdin.close()
            need(
                process.wait(timeout=5) == 0
                and not process.stdout.read()
                and not process.stderr.read()
            )
    exact(single("cancel"), {"status": "cancelled"})
    return {
        "method": method,
        "slot": at,
        "begin": begin,
        "read": read,
        "scanned": scanned,
        "body": digest(raw),
        "waves": waves,
        "stopped": stopped,
    }, raw


def measure():
    pins, contents = inputs()
    bodies = {}
    rows = []
    with TemporaryDirectory() as tmp, store() as site:
        kit = Path(tmp) / page.ARCHIVE
        kit.write_bytes(contents)
        ids = site._call("batch")
        for order in ORDER:
            for method in order:
                with TemporaryDirectory(dir=tmp) as folder:
                    row, raw = run(site, kit, Path(folder), method)
                bodies[digest(raw)] = raw.decode()
                rows.append(row)
                print(method, score(row), flush=True)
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


def score(row):
    w.fields(
        row, "method", "slot", "begin", "read", "scanned", "body", "waves", "stopped"
    )
    _, width = METHODS[row["method"]]
    slot, begin, read, last = (
        w.num(row[k]) for k in ("slot", "begin", "read", "scanned")
    )
    need(slot <= begin <= read <= last <= read + 1000)
    counts = Counter(
        {k: 0 for k in ("timely", "reply_late", "late", "spent", "expired", "stale")}
    )
    issued = 0
    overlaps = 0
    for wave in row["waves"]:
        w.fields(wave, "at", "reports")
        start = w.num(wave["at"])
        reports = wave["reports"]
        need(last <= start <= slot + CUTOFF and len(reports) == width)
        first = w.num(reports[0]["sent"])
        if width == 2 and max(r["cart"]["start"] for r in reports) < min(
            r["cart"]["end"] for r in reports
        ):
            overlaps += 1
        for report in reports:
            w.fields(report, "cart", "sent", "response", "received")
            cart = report["cart"]
            a, b = w.num(cart["start"]), w.num(cart["end"])
            sent, received = w.num(report["sent"]), w.num(report["received"])
            need(
                start <= a <= b <= first
                and last <= sent <= received
                and issued < len(SKUS)
            )
            sku = SKUS[issued]
            exact(
                cart,
                BILL
                | {
                    "sku": sku,
                    "regular": 120000,
                    "stored": 95000,
                    "start": a,
                    "end": b,
                },
            )
            result = report["response"]
            status = result["status"]
            if status == "verified":
                need(sent <= slot + CUTOFF and sent <= b + 1000)
                exact(
                    result,
                    {
                        "status": status,
                        "sku": sku,
                        "total": cart["total"],
                        "until_ms": slot + 5501,
                        "announced_end_ms": None,
                    },
                )
                counts["timely" if received <= slot + CUTOFF else "reply_late"] += 1
            else:
                lower = {
                    "late": slot + CUTOFF + 1,
                    "stale": b + 1001,
                    "spent": slot + 5501,
                    "expired": slot + 12000,
                }
                need(status in lower and received >= lower[status])
                exact(result, {"status": status})
                counts[status] += 1
            issued += 1
            last = received
    stopped = w.num(row["stopped"])
    need(last <= stopped and (issued == len(SKUS) or stopped > slot + CUTOFF))
    return dict(
        counts,
        unissued=len(SKUS) - issued,
        carts=issued,
        rest=1 + 3 * issued,
        overlaps=overlaps,
    )


def verify(doc):
    w.fields(
        doc, "pins", "python", "versions", "before", "after", "ids", "bodies", "rows"
    )
    exact(doc["pins"], inputs()[0])
    exact(doc["before"], doc["after"])
    need(type(doc["python"]) is str and doc["python"].startswith("3."))
    need(doc["before"]["orders"] == 0 and doc["versions"]["timezone"] == "Asia/Seoul")
    need(set(doc["bodies"]) == {row["body"] for row in doc["rows"]})
    for key, text in doc["bodies"].items():
        raw = text.encode()
        need(key == digest(raw))
        products = lab.check_raw(text, SKUS)
        exact({p["sku"]: p["id"] for p in products}, doc["ids"])
        exact(
            lab.catalog.normalize(raw, SKUS),
            [{"sku": s, "on_sale": True, "unit": 95000} for s in SKUS],
        )
    totals = {k: Counter() for k in METHODS}
    previous = 0
    for method, row in zip("".join(ORDER), doc["rows"], strict=True):
        need(method == row["method"] and row["slot"] > previous)
        totals[method].update(score(row))
        previous = row["stopped"]
    return {k: dict(v) for k, v in totals.items()}


def main():
    args = sys.argv[1:]
    need(args in ([], ["--measure"], ["--replay"]))
    if args:
        need(args == ["--replay"] or not FILE.exists())
        evidence = measure()
        result = verify(evidence)
        if args == ["--measure"]:
            with FILE.open("xb") as out:
                out.write(lab.ledger.encode(evidence) + b"\n")
        print(result)
    else:
        print(verify(json.loads(FILE.read_bytes())))


if __name__ == "__main__":
    main()
