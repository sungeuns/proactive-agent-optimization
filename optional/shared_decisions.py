"""Exercise the single-user scheduler behind a common synthetic sale notice.

Private quote ownership and checkout context are local test plumbing. No public
notice, quote adapter or callback can grant a new watch or permission to retry.
"""

import argparse
import json
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import NamedTuple

from pao.core import Agent, require
from pao.demo import offer
from pao.schedule import Schedule

REPORT = Path(__file__).resolve().parents[1] / "results/shared-decisions.json"
KR = "KRW-KR-all-in"
SKU = "Q"
LIMITS = (89999, 90000, 99999, 100000, 104999, 105000, 114999, 115000)
# The first time is superseded. The corrected notice is repeated, then the old
# notice is delivered again. Every recipient sees exactly the same four tuples.
PUBLIC = ((1, 112, 118), (2, 120, 130), (2, 120, 130), (1, 112, 118))
STATES = ("scheduled", "scheduled", "unchanged", "ignored")
FAULTS = (
    "healthy",
    "no_schedule",
    "withdraw",
    "revoked",
    "expires_at_start",
    "revoke_inflight",
    "expires_inflight",
    "expired_claim",
    "timeout",
    "other_owner",
    "old_context",
    "other_market",
    "wrong_sku",
    "wrong_currency",
    "superseded",
    "late_offer",
    "out_of_stock",
    "over_budget",
    "cancelled",
    "conflict",
    "wrong_watch",
)


@dataclass(frozen=True)
class Profile:
    shipping: int
    coupon: int
    stock: bool
    limit: int

    @property
    def total(self):
        return 100000 + self.shipping - self.coupon

    @property
    def target(self):
        return self.total if self.stock and self.total <= self.limit else None


PROFILES = tuple(
    Profile(shipping, coupon, stock, ceiling)
    for stock in (True, False)
    for shipping in (0, 15000)
    for coupon in (10000, 0)
    for ceiling in LIMITS
)


class Reply(NamedTuple):
    owner: str
    context: int
    market: str
    quote: dict


class Session:
    """One local watch and one SQLite path, with a controlled clock in seconds."""

    def __init__(self, path, profile, fault="healthy", retry=False):
        self.path = path
        self.now = 100
        self.profile = profile
        self.fault = fault
        self.restore()
        initial = offer(
            1, 150000, sku="Q-2" if fault == "wrong_watch" else SKU, until=210
        )
        expires = {"expires_at_start": 120, "expires_inflight": 121}.get(fault, 200)
        self.sid = self.agent.propose(
            initial,
            "local",
            approved=True,
            kind="price",
            ceiling=profile.limit,
            expires=expires,
        )
        self.agent.decide(self.sid, initial, 1, "activate", activate=True)
        if fault != "no_schedule":
            self.schedule.approve(self.sid, approved=True, market=KR)
        if retry:
            self.agent.approve_recovery(self.sid, approved=True)
        states = tuple(self.suggest(*message) for message in PUBLIC)
        disabled = fault in ("no_schedule", "wrong_watch")
        expected = ("ignored",) * 4 if disabled else STATES
        if fault == "expires_at_start":
            expected = ("scheduled", "outside", "unchanged", "ignored")
        require(states == expected, f"{fault} changed the scheduling evidence")
        # Unrelated revisions cannot replace an otherwise matching schedule.
        require(self.suggest(4, 114, 117, sku="Q-3") == "ignored")
        require(self.suggest(4, 114, 117, market="USD-US-all-in") == "ignored")
        if fault == "withdraw":
            self.schedule.withdraw(self.sid)
        if fault == "cancelled":
            require(self.suggest(3, None, None) == "cancelled")
            require(self.suggest(2, 120, 130) == "ignored")
        if fault == "conflict":
            require(self.suggest(2, 121, 131) == "quarantined")
        if fault == "revoked":
            self.agent.revoke(self.sid)

    def restore(self):
        self.agent = Agent(self.path, lambda: self.now)
        self.schedule = Schedule(self.agent)

    def suggest(self, revision, start, end, sku=SKU, market=KR):
        return self.schedule.suggest(
            self.sid, sku=sku, market=market, revision=revision, start=start, end=end
        )

    def claim(self):
        self.restore()
        self.now = 112
        require(self.schedule.claim() is None)
        self.now = 120
        claim = self.schedule.claim()
        # A second callback after the store is reopened cannot spend the same timer.
        self.restore()
        require(self.schedule.claim() is None and not self.agent.receipts())
        if claim is not None:
            require(
                claim.sid == self.sid
                and claim.due == 120
                and claim.sku == SKU
                and claim.market == KR
            )
        return claim

    def answer(self, version=2):
        p = self.profile
        # The cart TTL may outlast this particular sale.
        return Reply(
            self.sid, 1, KR, offer(version, p.total, sku=SKU, stock=p.stock, until=150)
        )

    def decide(self, claim, result, *, bound, minimum=1):
        if bound and (result.owner, result.context, result.market) != (
            self.sid,
            1,
            claim.market,
        ):
            return "unbound"
        if result.quote["sku"] != claim.sku:
            return "wrong_sku"
        if not claim.due <= self.now < claim.deadline:
            return "outside"
        quote = result.quote | {
            "valid_until": min(claim.deadline, result.quote["valid_until"])
        }
        status = self.agent.decide(
            self.sid, quote, max(claim.minimum, minimum), "same-event"
        )
        require(
            self.agent.decide(
                self.sid, quote, max(claim.minimum, minimum), "same-event"
            )
            != "recorded"
        )
        return status

    def inbox(self):
        self.restore()
        rows = self.agent.receipts()
        require(len(rows) <= 1)
        if not rows:
            return None
        (row,) = rows
        require(
            row["sub"] == self.sid and row["sku"] == SKU and row["currency"] == "KRW"
        )
        require(
            row["stock"]
            and 120 <= row["received"] < 130
            and row["received"] < row["valid_until"]
        )
        return row["total"]


def summarize(totals):
    counts = {"exact": 0, "wrong_amount": 0, "unwanted": 0, "missed": 0, "quiet": 0}
    for profile, value in zip(PROFILES, totals, strict=True):
        if profile.target is None:
            key = "quiet" if value is None else "unwanted"
        elif value is None:
            key = "missed"
        else:
            key = "exact" if value == profile.target else "wrong_amount"
        counts[key] += 1
    return counts


def cohort(folder, mode, representative=None):
    """Deliberately incorrect comparators reuse the private total or swap replies."""
    sessions = [Session(folder / f"{i}.db", p) for i, p in enumerate(PROFILES)]
    claims = [s.claim() for s in sessions]
    require(all(claims))
    if mode == "shared_total":
        require(representative is not None)
        deliveries = [sessions[representative].answer()] * len(sessions)
        reads = 1
    else:
        deliveries = [s.answer() for s in sessions]
        reads = len(deliveries)
        if mode in ("swapped", "guarded"):
            # Swap the free/paid shipping cohorts while preserving SKU, currency,
            # revision, coupon, stock flag, and the recipient's spending limit.
            deliveries = [deliveries[i ^ 16] for i in range(len(deliveries))]
        else:
            require(mode == "private")
    rejected = 0
    mismatch = 0
    totals = []
    for s, ticket, reply in zip(sessions, claims, deliveries, strict=True):
        mismatch += int(reply.owner != s.sid)
        result = s.decide(ticket, reply, bound=mode in ("private", "guarded"))
        rejected += int(result == "unbound")
        totals.append(s.inbox())
    return {
        "reads": reads,
        "different_owner": mismatch,
        "rejected": rejected,
        "totals": totals,
        "score": summarize(totals),
    }


def inject(s, peer):
    """One perturbation per separate grant. All arrivals and clocks are local."""
    fault = s.fault
    if fault == "timeout":
        raise TimeoutError("Synthetic checkout timeout")
    result = s.answer()
    if fault == "revoke_inflight":
        s.agent.revoke(s.sid)
    if fault == "expired_claim":
        s.now = 130
    if fault == "superseded":
        s.agent.note_change(s.sid, 3)
        s.restore()
    if fault == "other_owner":
        return peer.answer()
    if fault == "other_market":
        return result._replace(market="other-market")
    if fault == "old_context":
        return result._replace(context=0)
    patch = {
        "wrong_sku": {"sku": "Q-2"},
        "wrong_currency": {"currency": "USD"},
        "late_offer": {"valid_until": s.now},
        "out_of_stock": {"stock": False},
        "over_budget": {"total": 100001},
    }.get(fault, {})
    return result._replace(quote=result.quote | patch)


def faults(folder, retry):
    cases = {}
    healthy = Profile(0, 10000, True, 100000)
    peers = [Session(folder / f"{fault}.db", healthy, fault, retry) for fault in FAULTS]
    for s in peers:
        fault = s.fault
        claim = s.claim()
        status = "no_claim"
        recovery = None
        if claim:
            s.now = 121
            try:
                reply = inject(s, peers[0])
                status = s.decide(claim, reply, bound=True)
            except TimeoutError:
                status = "timeout"
            if (
                status in ("unbound", "timeout", "behind", "wrong_sku")
                and s.now < claim.deadline
            ):
                # A separate recovery grant is required even on a transient failure.
                s.restore()
                s.now += 1
                rows, more = s.agent.claim_recovery(1)
                require(not more)
                if rows:
                    (row,) = rows
                    require(row["id"] == s.sid and row["sku"] == claim.sku)
                    recovery = s.decide(
                        claim, s.answer(version=3), bound=True, minimum=row["version"]
                    )
                require(s.agent.claim_recovery(1) == ([], False))
        cases[fault] = {"initial": status, "recovery": recovery, "total": s.inbox()}
    return cases


def filtered(folder, policy):
    """Compare a conservative public bound with exact or stale local shipping data."""
    result = []
    calls = 0
    for n, profile in enumerate(PROFILES):
        local = Session(folder / f"{n}.db", profile)
        potential = {
            "public_floor": 90000,
            "known_terms": 100000 - profile.coupon + profile.shipping,
            "stale_terms": 100000 - profile.coupon + (15000 - profile.shipping),
        }[policy]
        # Check the independently known lower bound before claiming anything.
        if potential <= profile.limit:
            claim = local.claim()
            require(claim)
            local.decide(claim, local.answer(), bound=True)
            calls += 1
        result.append(local.inbox())
    return {"reads": calls, "totals": result, "score": summarize(result)}


def isolated(folder, retry):
    """One failed checkout in a mixed panel must not stop the other recipients."""
    result = []
    calls = 0
    for n, profile in enumerate(PROFILES):
        local = Session(
            folder / f"{n}.db", profile, "timeout" if n == 1 else "healthy", retry
        )
        claim = local.claim()
        require(claim)
        calls += 1
        try:
            reply = inject(local, None)
        except TimeoutError:
            local.restore()
            local.now += 1
            rows, more = local.agent.claim_recovery(1)
            require(not more)
            if rows:
                calls += 1
                local.decide(
                    claim,
                    local.answer(version=3),
                    bound=True,
                    minimum=rows[0]["version"],
                )
        else:
            local.decide(claim, reply, bound=True)
        result.append(local.inbox())
    return {"reads": calls, "totals": result, "score": summarize(result)}


def run():
    modes = {}
    for i in range(0, len(PROFILES), len(LIMITS)):
        with TemporaryDirectory() as tmp:
            modes[f"shared_{i // len(LIMITS)}"] = cohort(Path(tmp), "shared_total", i)
    for mode in ("private", "swapped", "guarded"):
        with TemporaryDirectory() as tmp:
            modes[mode] = cohort(Path(tmp), mode)
    for policy in ("public_floor", "known_terms", "stale_terms"):
        with TemporaryDirectory() as tmp:
            modes[policy] = filtered(Path(tmp), policy)
    controls = {}
    for retry in (False, True):
        with TemporaryDirectory() as tmp:
            modes["one_retry" if retry else "one_failure"] = isolated(Path(tmp), retry)
        with TemporaryDirectory() as tmp:
            controls["with_grant" if retry else "once"] = faults(Path(tmp), retry)
    return {
        "public": PUBLIC,
        "ceilings": LIMITS,
        "profiles": [list(vars(p).values()) for p in PROFILES],
        "modes": modes,
        "faults": controls,
    }


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("--check", action="store_true")
    output = json.dumps(run(), indent=2) + "\n"
    if args.parse_args().check:
        if output != REPORT.read_text(encoding="utf-8"):
            raise SystemExit("Recheck the synthetic receipts and permission fixtures.")
    else:
        REPORT.write_text(output, encoding="utf-8")
    print("Verified 16 cohorts of 64 local watches, plus 42 fault/control runs.")
