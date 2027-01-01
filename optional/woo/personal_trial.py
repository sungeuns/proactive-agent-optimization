"""Live shared public reads with separate scoped checkout and display evidence."""

import argparse
import json
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import ExitStack
from tempfile import TemporaryDirectory

from optional.native_trials import publish
from tools.notice_changes import tag

from .blind import ms
from .fresh_origin import process, rpc
from .personal_reader import KEYS, METHODS, markup, profiles
from .prices import require
from .probe import ROOT, seed, tick
from .reader import SKU
from .recheck_trial import host
from .screen import Session, encode, inspect
from .start_trial import stamp
from .zone_coupon import check, read

REPORT = ROOT / "results/woo-personal.json"
CASES = tuple(
    (case, METHODS[(i + 2 * j) % 6])
    for j, case in enumerate(("stable", "flip", "sparse"))
    for i in range(6)
)
AMOUNTS = (90000, 99999, 100000, 105000, 114999)


class Displays(Session):
    def __init__(self, stack):
        from optional.native_display import PANEL, desktop

        self.stop = threading.Event()
        self.thread = None
        self.screens = []
        for amount in AMOUNTS:
            PANEL[str(amount)] = (
                "OfferWatch   /   UTC",
                f"행사 상품  ·  배송비 포함 {amount:,}원",
            )
        stack.callback(lambda: [PANEL.pop(str(a)) for a in AMOUNTS])
        for _ in KEYS:
            screen = stack.enter_context(desktop())
            blank = screen.stable()
            screen.templates = {blank: "blank"}
            for amount in (*AMOUNTS, AMOUNTS[0]):
                ref = screen.send(str(amount))
                fingerprint = screen.stable(blank)
                require(
                    screen.templates.setdefault(fingerprint, str(amount))
                    == str(amount),
                    "Calibration changed",
                )
                screen.close(ref)
                require(screen.stable(fingerprint) == blank, "Not cleared")
            require(len(screen.templates) == len(AMOUNTS) + 1, "Bad templates")
            self.screens.append(screen)
        stack.callback(self.shutdown)

    def grade(self, people, oracle):
        self.thread.join(timeout=3)
        require(not self.thread.is_alive(), "Screens still running")
        if self.error:
            raise self.error
        out = {}
        for k, raw in zip(KEYS, self.traces, strict=True):
            country, coupon, limit = people[k]
            total = oracle[country + "." + coupon]["cart"]["total"]
            eligible = k not in ("P13", "P14") and total <= limit
            mapped = encode(
                [
                    (t, ("exact" if v == str(total) else "wrong") if v.isdigit() else v)
                    for t, v in raw
                ]
            )
            out[k] = {
                "total": total,
                "eligible": eligible,
                "frames": encode(raw),
                "score": inspect(mapped, start=4000, end=9000, eligible=eligible),
            }
        return out


def quote(ask, product, person):
    before = ms()
    result = read(ask, product, *person[:2])
    return {"from": before, "to": ms(), "cart": result}


def quotes(pool, ask, product, people):
    jobs = {k: pool.submit(quote, ask, product, p) for k, p in people.items()}
    return {k: f.result() for k, f in jobs.items()}


def reference(pool, ask, product, people, origin):
    tick(origin + 6.5)
    return quotes(
        pool, ask, product, {c + "." + n: (c, n) for c, n, _ in people.values()}
    )


def zones(ask, flip):
    return {
        country: ask(
            "zones", op="set", country=country, before_coupon=(country == "KR") != flip
        )
        for country in ("KR", "JP")
    }


def post(server, ask, product, origin, offset=None):
    before = ms()
    if offset is not None:
        first = origin + offset
        require(
            ask("discovery", op="schedule", first=first, end=first + 5, price=100000)
            == {"alarm": first, "end": first + 5},
            "Bad dates",
        )
    stored = ask("discovery", op="scheduled_terms")
    public = ask("zones", op="read", id=product)
    require(
        stored["sku"] == public["sku"] == SKU and stored["end"] == stored["first"] + 5,
        "Wrong SKU or duration",
    )
    view = {
        "terms": public | {"price": stored["price"]},
        "when": stamp(stored["first"]),
    }
    with server.changed:
        docs = {url: markup(view, url == "/offer") for url in ("/notice", "/offer")}
        server.pages = {url: (tag(body), body.encode()) for url, body in docs.items()}
        published = ms()
        server.changed.notify_all()
    return {"from": before, "published": published, "view": view, "saved": stored}


def trial(pool, ask, product, displays, spec):
    case, method = spec
    people = profiles(case == "sparse")
    with TemporaryDirectory(prefix="ow-personal-") as tmp, ExitStack() as stack:
        terms = zones(ask, False)
        initial = quotes(pool, ask, product, people)
        for k, (country, name, _) in people.items():
            check(initial[k]["cart"], 150000, terms[country], name)
        command = [sys.executable, "-B", "-m", "optional.woo.personal_reader", tmp]
        subprocess.run(
            [*command, "enroll", case],
            input=json.dumps(initial).encode(),
            cwd=ROOT,
            check=True,
            timeout=10,
        )
        enrolled = ms()
        origin = enrolled // 1000 + 3
        base = origin * 1000
        server = stack.enter_context(host())
        history = [post(server, ask, product, origin, 8)]
        args = [case, str(server.server_port), method]
        prime = json.loads(
            subprocess.check_output([*command, "prime", *args], cwd=ROOT, timeout=8)
        )
        buyer = stack.enter_context(process([*command, "resume", *args]))
        require(
            json.loads(buyer.stdout.readline()) == prime, "Approval or restart failed"
        )
        ready = ms()
        require(ready < base, "Late experiment")
        displays.start(origin, KEYS, coverage_ms=9500)
        tick(origin + 0.55)
        history.append(post(server, ask, product, origin, 4))
        tick(origin + 1.5)
        reviewed = rpc(buyer, "review")
        withdrawal = rpc(buyer, "withdraw")
        tick(origin + 2.25)
        if case == "flip":
            zones(ask, True)
        history.append(post(server, ask, product, origin))
        terms = history[-1]["view"]["terms"]["zones"]
        require(history[-1]["published"] < base + 4000, "Late terms")
        proof = pool.submit(reference, pool, ask, product, people, origin)
        tick(reviewed["due"] / 1000)
        decision = rpc(buyer, "confirm")
        wanted = decision["selected"]
        require("P13" not in wanted and "P14" in wanted, "Withdrawal mismatch")
        jobs = {pool.submit(quote, ask, product, people[k]): k for k in wanted}
        applied = {}
        for task in as_completed(jobs):
            k = jobs[task]
            received = task.result()
            result = rpc(buyer, {"key": k, **received})
            require(result["key"] == k, "Private checkout mix-up")
            now = ms()
            amount = result["delivered"]
            if amount is not None:
                require(
                    amount in AMOUNTS and amount == received["cart"]["total"],
                    "Bad receipt",
                )
                displays.screens[KEYS.index(k)].send(str(amount), timeout=750)
            applied[k] = {
                **received,
                **result,
                "sent": now if amount is not None else None,
            }
        audit = rpc(buyer, "audit")
        oracle = proof.result()
        for k, (country, name, _) in people.items():
            ref = oracle[country + "." + name]
            check(ref["cart"], 100000, terms[country], name)
            require(
                base + 4000 <= ref["from"] <= ref["to"] < base + 9000,
                "Oracle outside sale",
            )
            if k in applied:
                require(applied[k]["cart"] == ref["cart"], "Independent price differed")
        tick(origin + 9.5)
        screens = displays.grade(people, oracle)
        require(ask("discovery", op="cancel") == {"cancelled": True}, "Bad cleanup")
        return {
            "spec": spec,
            "initial": initial,
            "enrolled": enrolled,
            "base": base,
            "history": history,
            "prime": prime,
            "ready": ready,
            "reviewed": reviewed,
            "withdrawal": withdrawal,
            "decision": decision,
            "applied": applied,
            "audit": audit,
            "oracle": oracle,
            "screens": screens,
        }


def run(save):
    from .runtime import store

    with (
        store(bytecode=True) as ask,
        ExitStack() as stack,
        ThreadPoolExecutor(7) as pool,
    ):
        product = seed(ask)
        ask("zones", op="setup")
        print("Preparing private screens", flush=True)
        displays = Displays(stack)
        data = {"versions": ask("versions"), "trials": []}
        for spec in CASES:
            row = trial(pool, ask, product, displays, spec)
            data["trials"].append(row)
            print(
                spec,
                "".join(
                    "+"
                    if r["score"]["confirmed"]
                    else "."
                    if r["score"]["outcome"] == "quiet"
                    else r["score"]["outcome"] + " "
                    for r in row["screens"].values()
                ),
                len(row["applied"]),
                flush=True,
            )
            displays.screens.append(displays.screens.pop(0))
            if save:
                publish(
                    ROOT / "artifacts/personal-progress.json", json.dumps(data).encode()
                )
        data["orders"] = ask("orders")["count"]
        require(data["orders"] == 0, "Unexpected orders")
        if save:
            publish(
                REPORT,
                (
                    json.dumps(data, sort_keys=True, separators=(",", ":")) + "\n"
                ).encode(),
            )
        return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", action="store_true")
    run(parser.parse_args().save)
