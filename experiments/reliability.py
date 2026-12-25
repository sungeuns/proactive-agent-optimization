"""Seeded loopback delivery histories with independent expected receipt revisions."""

import argparse
import json
import random
import tempfile
from collections import Counter
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from unittest.mock import patch

from pao.http import Lab

SEED = 20261225
WAVES = 12
START = 1893456000
REPORT = Path(__file__).resolve().parents[1] / "results" / "reliability.json"
SCENARIOS = (
    "ordinary",
    "setup_sale",
    "corrected",
    "stockout",
    "expired_quote",
    "cross_currency",
    "extra_fee",
    "age_299",
    "age_300",
    "lost_ack",
    "temporary_503",
    "replica_lag",
    "incomplete_quote",
    "reject_413",
    "retry_exhausted",
    "withdraw_before_retry",
)
ROLES = ("target", "tight", "cancel", "expires", "cancel_during_setup")


@dataclass(frozen=True)
class Product:
    sku: str
    scenario: str
    kind: str
    list_price: int
    ceiling: int
    tight: int
    final_sale: bool

    def quote(self, revision):
        # The shop's intended catalog history, independent of receipt labels.
        stock = self.kind == "price" or revision >= 5
        total, currency, expiry = self.list_price, "KRW", 7200
        if revision == 2 and self.scenario == "setup_sale":
            total, stock = self.ceiling, True
        elif revision == 3:
            total += 100
        elif revision == 4:
            total = self.ceiling + 1000
        elif revision == 5:
            total = self.ceiling + int(self.scenario == "extra_fee")
            stock = self.scenario != "stockout"
            if self.scenario == "expired_quote":
                expiry = 390
            if self.scenario == "cross_currency":
                currency = "USD"
        elif revision == 7 and self.final_sale:
            total = self.tight
        elif revision == 8:
            stock = False
        return {
            "merchant": "demo",
            "sku": self.sku,
            "currency": currency,
            "version": revision,
            "stock": stock,
            "total": total,
            "valid_until": START + expiry,
        }


def products(seed, wave):
    # Paired waves alternate final opportunities, independently of the early fault.
    rng = random.Random(seed + wave)
    batch = []
    for i, scenario in enumerate(SCENARIOS):
        price = rng.choice((39000, 89000, 150000, 290000, 550000, 1000000, 1500000))
        ceiling = price * rng.choice((65, 70, 75, 80, 85, 90)) // 100
        tight = ceiling - rng.choice((500, 1000, 2000, 5000))
        batch.append(
            Product(
                f"W{wave:03d}-{i:02d}",
                scenario,
                rng.choice(("price", "price", "restock")),
                price,
                ceiling,
                tight,
                (wave + i) % 2 == 0,
            )
        )
    rng.shuffle(batch)
    return batch


def expected(p, role):
    """Predeclared first useful revision, dispatch second and delivered amount.

    No merchant state, quote renderer, outbox, receiver or production decision code
    participates in these labels. All grants are one-shot and start at second zero.
    """
    if role == "target":
        if p.scenario == "setup_sale":
            return [2, 0, p.ceiling]
        if p.scenario in ("ordinary", "lost_ack", "age_299"):
            return [5, 390, p.ceiling]
        if p.scenario in ("temporary_503", "incomplete_quote", "replica_lag"):
            return [5, 391, p.ceiling]
        if p.scenario == "withdraw_before_retry":
            return None
    if role in ("target", "tight") and p.final_sale:
        return [7, 450, p.tight]
    return None


def register(lab, p, publish, counts):
    """Schedule two deterministic interleavings around actual HTTP registration."""
    propose = lab.agent.propose

    def during_gap(*args, **kwargs):
        sid = propose(*args, **kwargs)
        publish(p, 2)
        return sid

    def watch(ceiling, ttl=3600):
        return lab.watch(
            sku=p.sku, approved=True, ceiling=ceiling, kind=p.kind, ttl=ttl
        )

    publish(p, 1)
    with patch.object(lab.agent, "propose", new=during_gap):
        target = watch(p.ceiling)
    publish(p, 3)
    members = {
        "target": target,
        "tight": watch(p.tight),
        "cancel": watch(p.ceiling),
        "expires": watch(p.ceiling, 390),
    }
    # The fifth user cancels after challenge verification but before the shop
    # commits. Stop this request at the protocol boundary, without Lab.watch's
    # best-effort cleanup, as if the enrolling client disconnected.
    sid = propose(
        lab.snapshot(p.sku),
        lab.callback,
        approved=True,
        ceiling=p.ceiling,
        kind=p.kind,
        expires=START + 3600,
    )
    register_at_shop = lab.shop.register

    def cancel_then_commit(*args):
        lab.revoke(sid)
        return register_at_shop(*args)

    with patch.object(lab.shop, "register", new=cancel_then_commit):
        try:
            lab.rpc("events/subscribe", lab.params(sid))
        except ValueError:
            pass
    if lab.agent.watch(sid)["state"] != "revoked":
        raise RuntimeError("Setup cancellation did not execute")
    with lab.shop.transaction() as db:
        counts["revived_subscriptions"] += db.execute(
            "SELECT COUNT(*) FROM subscriptions WHERE id=? AND live=1", (sid,)
        ).fetchone()[0]
    return {**members, "cancel_during_setup": sid}


def inject_faults(stack, lab, catalog, clock, counts):
    """Use real requests, controlled endpoint failures and one lost client ACK."""
    receiver, store, send = lab.receiver.route, lab.store.route, lab.post_hint

    def receive(method, path, headers, msg, raw):
        scenario = catalog[msg["data"]["sku"]].scenario
        if scenario == "retry_exhausted" and msg["data"]["version"] == 5:
            counts["http_503"] += 1
            return 503, {}
        if clock() == START + 390:
            if scenario in ("temporary_503", "withdraw_before_retry"):
                counts["http_503"] += 1
                return 503, {}
            if scenario == "reject_413":
                counts["http_413"] += 1
                return 413, {}
        return receiver(method, path, headers, msg, raw)

    def read(method, path, *args):
        status, body = store(method, path, *args)
        if method == "GET" and clock() == START + 390:
            product = catalog[body["sku"]]
            if product.scenario == "incomplete_quote":
                counts["malformed_reads"] += 1
                return 200, {"stock": True}
            if product.scenario == "replica_lag":
                counts["lagged_reads"] += 1
                return 200, product.quote(4)
        return status, body

    def post(body, headers):
        reply = send(body, headers)
        sku = json.loads(body)["data"]["sku"]
        if clock() == START + 390 and catalog[sku].scenario == "lost_ack":
            if reply[0] != 200:
                raise RuntimeError("Lost ACK fixture must follow actual acceptance")
            counts["lost_acks"] += 1
            raise TimeoutError
        return reply

    stack.enter_context(patch.object(lab.receiver, "route", new=receive))
    stack.enter_context(patch.object(lab.store, "route", new=read))
    stack.enter_context(patch.object(lab, "post_hint", new=post))


def run_wave(
    folder, batch, counts, *, resume_at=390, after_dispatch=None, oracle=expected
):
    now = 0

    def clock():
        return START + now

    def publish(p, revision):
        counts["queued"] += lab.publish(p.quote(revision))
        counts["published"] += 1

    with Lab(folder, clock=clock, auto=False) as lab:
        members = {p.sku: register(lab, p, publish, counts) for p in batch}
        now = 45
        for p in batch:
            publish(p, 4)
            if lab.publish(p.quote(4)) != 0:
                raise RuntimeError("Duplicate commit created a new delivery")
            counts["duplicate_publications"] += 1
        lab.flush()
        # Near-expiry, expired and fresh items all compete in the same batch.
        for now, labels in [
            (90, {"age_300"}),
            (91, {"age_299"}),
            (389, set(SCENARIOS) - {"age_299", "age_300"}),
        ]:
            for p in batch:
                if p.scenario in labels:
                    publish(p, 5)
                    if p.scenario == "corrected":
                        publish(p, 6)
        counts["pending_at_restart"] += len(lab.shop.ready())
        counts.update(lab.counts)

    now = 390
    with Lab(folder, clock=clock, auto=False) as lab:
        counts["restarts"] += 1
        for user in members.values():
            lab.revoke(user["cancel"])
        with ExitStack() as stack:
            inject_faults(stack, lab, {p.sku: p for p in batch}, clock, counts)
            updates = {420: 6, 450: 7, 480: 8, 520: 9}
            # Merchant changes and user withdrawals keep their own schedule
            # even if the transport resumes later in the reconnect experiment.
            for now in sorted({390, *updates, *(resume_at + d for d in (0, 1, 3, 7))}):
                if now in updates:
                    revision = updates[now]
                    for p in batch:
                        if revision != 6 or p.scenario != "corrected":
                            publish(p, revision)
                if now == resume_at:
                    ready = lab.shop.ready
                    with patch.object(
                        lab.shop, "ready", new=lambda ready=ready: ready()[::-1]
                    ):
                        lab.flush()
                elif now > resume_at:
                    lab.flush()
                if now == 390:
                    for p in batch:
                        if p.scenario == "withdraw_before_retry":
                            lab.revoke(members[p.sku]["target"])
                if now == resume_at and after_dispatch is not None:
                    after_dispatch(lab, members, counts)
        if lab.shop.next_due() is not None:
            raise RuntimeError("Undrained work")
        counts.update(lab.counts)
        with lab.shop.transaction() as db:
            for state, n in db.execute(
                "SELECT state, COUNT(*) FROM outbox GROUP BY state"
            ):
                counts["outbox_" + state] += n
        inbox = lab.agent.receipts()
    return evaluate(batch, members, inbox, counts, oracle)


# Separate product metric. At second 390, the broad watch has not completed,
# remains authorized until the correction, and revision 5 is actually usable.
# Include transport failures. A later sale never rescues this particular window.
SALE_AT_DISPATCH = {
    "ordinary",
    "age_299",
    "age_300",
    "lost_ack",
    "temporary_503",
    "replica_lag",
    "incomplete_quote",
    "reject_413",
    "retry_exhausted",
}


def evaluate(batch, members, inbox, counts, oracle=expected):
    rows = []
    owners = {
        sid: (sku, role)
        for sku, group in members.items()
        for role, sid in group.items()
    }
    observed = {sid: [] for sid in owners}
    for receipt in inbox:
        sid = receipt["sub"]
        if sid not in owners:
            raise RuntimeError("Unexpected subscription in inbox")
        observed[sid].append(receipt)
    for p in batch:
        outcomes = {}
        for role in ROLES:
            target = oracle(p, role)
            got = observed[members[p.sku][role]]
            actual = [[r["version"], r["received"] - START, r["total"]] for r in got]
            invalid = any(
                r["sku"] != p.sku
                or r["kind"] != p.kind
                or r["currency"] != "KRW"
                or r["merchant"] != "demo"
                or r["stock"] is not True
                or r["valid_until"] <= r["received"]
                for r in got
            )
            exact = actual == ([] if target is None else [target]) and not invalid
            if role == "target" and p.scenario in SALE_AT_DISPATCH:
                counts["v5_opportunities"] += 1
                counts["v5_hits"] += int(
                    not invalid
                    and any(
                        v == 5 and 390 <= second < 420 and total == p.ceiling
                        for v, second, total in actual
                    )
                )
            counts["expected_receipts"] += int(target is not None)
            counts["observed_receipts"] += len(got)
            counts["missed"] += int(target is not None and not got)
            counts["unexpected"] += int(target is None and bool(got))
            counts["duplicates"] += max(0, len(got) - 1)
            counts["wrong_receipt"] += int(
                target is not None and bool(got) and not exact
            )
            counts["histories"] += 1
            counts["exact_histories"] += int(exact)
            outcomes[role] = {"expected": target, "actual": actual, "exact": exact}
        rows.append({**vars(p), "outcomes": outcomes})
    return rows


def run(seed=SEED, waves=WAVES):
    if type(waves) is not int or waves <= 0:
        raise ValueError("Use a positive wave count")
    rows, counts = [], Counter()
    for wave in range(waves):
        with tempfile.TemporaryDirectory(prefix="pao-history-") as folder:
            rows.extend(run_wave(folder, products(seed, wave), counts))
    counts["catalog_changes"] = counts["published"] - len(rows)
    if counts["queued"] != sum(v for k, v in counts.items() if k.startswith("outbox_")):
        raise RuntimeError("Outbox and publication counts disagree")
    return {
        "environment": "Synthetic local HTTP and SQLite, virtual seconds, manual dispatch",
        "seed": seed,
        "waves": waves,
        "skus": len(rows),
        "summary": dict(counts),
        "receipt_columns": ["version", "second", "total_krw"],
        "products": rows,
    }


def passed(report):
    c = report["summary"]
    return c["histories"] == c["exact_histories"] and c["revived_subscriptions"] == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--waves", type=int, default=WAVES)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--check", action="store_true")
    action.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if (args.check or args.save) and (args.seed, args.waves) != (SEED, WAVES):
        parser.error("Saved report uses the default seed and wave count")
    report = run(args.seed, args.waves)
    print(json.dumps(report["summary"], indent=2, sort_keys=True))
    if not passed(report):
        raise SystemExit("Observed histories differ from the reference expectations")
    data = (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    if args.save:
        REPORT.write_bytes(data)
    if args.check and REPORT.read_bytes() != data:
        raise SystemExit("Saved reliability report differs from replay")


if __name__ == "__main__":
    main()
