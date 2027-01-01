"""Counterfactuals on fixed public-price traces, with same-cap rolling histories."""

import gzip
import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from typing import NamedTuple

SOURCE = Path(__file__).resolve().parents[1] / "results/measured/lantern-peak.json"
SHA = "767747aa3f599e888d743a360f945da896d9986014d1e8337d54ef836ea888ff"
OUT = SOURCE.parents[1] / "lantern-peak-controls.json"
CAPS = (1, 2, 4, 8)
BUDGET = 100000


def require(ok):
    if not ok:
        raise ValueError("Inconsistent fixed trace")


class Quote(NamedTuple):
    unit: int
    fee: int

    @property
    def total(self):
        return self.unit + self.fee

    def html(self, snapshot=None, label=None):
        text = (
            '<!doctype html><html lang="ko"><head><meta charset="utf-8"><title>배송비 확인</title></head><body>\n'
            "<h1>LOC01</h1>\n"
            f'<p>상품가 <span class="ow-unit" data-krw="{self.unit}">{self.unit:,}원</span></p>\n'
            '<p class="ow-delivery">국내 일반 배송 · 비회원 한 개 기준 · '
            f'<span class="ow-shipping" data-krw="{self.fee}" data-sku="LOC01">{self.fee:,}원</span></p>'
            f"<p>예상 합계 {self.total:,}원 · 결제 전 다시 확인하세요.</p>\n"
        )
        if snapshot:
            msg = {
                "v": 1,
                "series": "ShopTrial",
                "id": 10,
                "sku": "LOC01",
                "rev": snapshot.rev,
                "unit": self.unit,
                "fee": self.fee,
                "mode": label,
                "cut": snapshot.cut,
                "prior": snapshot.rows,
            }
            text += (
                '<script type="application/json" id="ow-history">'
                + json.dumps(msg, separators=(",", ":"))
                + "</script>\n"
            )
        return (text + "</body></html>\n").encode()


class Snapshot(NamedTuple):
    rev: int
    cut: int
    rows: tuple

    def read(self, previous, old_rev, now):
        above = max(
            (r for r, v in self.rows if r > old_rev and v > BUDGET), default=None
        )
        if previous is None:
            status = "baseline"
        elif now > BUDGET:
            status = "outside"
        elif previous > BUDGET:
            status = "entered"
        elif above is not None:
            status = "returned"
        elif old_rev < self.cut:
            status = "unknown"
        else:
            status = "inside"
        return {
            "status": status,
            "check": status in ("entered", "returned"),
            "above": above,
            "rev": self.rev,
            "total": now,
        }


class Publisher:
    """Only K rows persist. Newer prices can clear rows, never undo an old cut."""

    def __init__(self, method, k):
        require(method in ("changes", "rises") and type(k) is int and k > 0)
        self.method = method
        self.k = k
        self.last = None
        self.rev = self.cut = 0
        self.rising = False
        self.rows = []

    def publish(self, price):
        require(type(price) is int and price > 0)
        if self.last is not None and self.last != price:
            if self.method == "changes":
                self.rows.append((self.rev, self.last))
            else:
                while self.rows and self.rows[-1][1] <= price:
                    self.rows.pop()
                if self.rising and self.last > price:
                    self.rows.append((self.rev, self.last))
            if len(self.rows) > self.k:
                self.cut = self.rows.pop(0)[0]
            self.rising = price > self.last
        self.rev += 1
        self.last = price
        return Snapshot(self.rev, self.cut, tuple(self.rows))


@dataclass
class Trace:
    quotes: dict
    visits: dict

    def transitions(self, left, right):
        return [
            r
            for r in range(left + 1, right + 1)
            if r > 1 and self.quotes[r - 1].total > BUDGET >= self.quotes[r].total
        ]

    def published(self, method, k, omit=()):
        store = Publisher(method, k)
        return {
            r: store.publish(q.total) for r, q in self.quotes.items() if r not in omit
        }


def load():
    raw = SOURCE.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == SHA)
    visits, quotes = {}, {}
    for visit in json.loads(raw)["case"]["reads"]:
        for step in visit["steps"]:
            rev = step["publish"][1]["revision"]
            require(rev == len(quotes) + 1)
            cart = step["truth"][1]["after"]
            require(
                cart["quantity"] == 1 and cart["sku"] == "LOC01" and cart["id"] == 10
            )
            q = Quote(int(cart["unit"]), int(cart["totals"]["total_shipping"]))
            require(q.total == int(cart["totals"]["total_price"]))
            source = step["change"][1]
            require(q == Quote(source["unit"], source["rule"]["fee"]))
            quotes[rev] = q
        require(visit["pages"]["plain"][1]["html"].encode() == q.html())
        visits[rev] = visit
    require(len(quotes) == 82 and len(visits) == 27)
    return Trace(quotes, visits)


def size(body):
    return {
        "bytes": len(body),
        "gzip": len(gzip.compress(body, compresslevel=6, mtime=0)),
    }


def screen(samples, at, total):
    sent, frames = samples
    close = at + 5000
    require(at <= sent < close)
    last = sent
    cleared = start = None
    longest = 0
    exact = f"LOC01-{total}exact"
    for lo, label, hi in frames:
        require(last <= lo <= hi <= last + 100 and label in ("blank", "unknown", exact))
        if label == exact:
            require(hi < close and cleared is None)
            if start is None:
                start = hi
            longest = max(longest, lo - start)
        else:
            if label == "blank" and longest and cleared is None:
                cleared = hi
            start = None
        last = hi
    require(last >= close and frames[-1][1] == "blank")
    return int(longest >= 500 and cleared is not None and cleared < close)


def measured(trace, docs, mode):
    counts = Counter()
    left = 0
    for r, visit in trace.visits.items():
        q = trace.quotes[r]
        html = q.html(docs[r], mode)
        require(html == visit["pages"][mode][1]["html"].encode())
        counts.update(size(html))
        decision = docs[r].read(
            trace.quotes[left].total if left else None, left, q.total
        )
        attempt = visit["attempts"][mode]
        require(
            attempt["read"][1] == decision
            and ("screen" in attempt) == decision["check"]
        )
        if decision["check"]:
            require(trace.transitions(left, r) and q.total <= BUDGET)
            require(
                attempt["cart"][1]["after"] == visit["steps"][-1]["truth"][1]["after"]
            )
            require(attempt["claim"][1] == {"sku": "LOC01", "matched_krw": q.total})
            counts["carts"] += 1
            counts["shown"] += screen(attempt["screen"], visit["epoch"], q.total)
        left = r
    return counts


def intervals(trace, docs, pairs):
    """First and last members of each pair are agent visits, not every publication."""
    counts = Counter(
        windows=0,
        entries=0,
        expired=0,
        ended_outside=0,
        superseded=0,
        observable=0,
        direct=0,
        hidden=0,
        checks=0,
        returned=0,
        missed=0,
        merged=0,
        deferred=0,
        duplicates=0,
        unknown=0,
        cut_over_cursor=0,
    )
    for left, right in pairs:
        prev = trace.quotes[left].total
        now = trace.quotes[right].total
        entries = trace.transitions(left, right)
        active = bool(entries and now <= BUDGET)
        hidden = active and prev <= BUDGET
        cursor = docs[left].rev
        current = docs[right]
        answer = current.read(prev, cursor, now)
        status = answer["status"]
        check = answer["check"]
        counts.update(
            windows=1,
            entries=len(entries),
            expired=len(entries) - int(active),
            ended_outside=0 if active else len(entries),
            superseded=len(entries) - 1 if active else 0,
            observable=int(active),
            direct=int(active and not hidden),
            hidden=int(hidden),
            checks=int(check),
            returned=int(status == "returned"),
            duplicates=int(check and not active),
            merged=int(hidden and status == "inside"),
            deferred=int(hidden and status == "unknown"),
            missed=int(active and not check),
            unknown=int(status == "unknown"),
            cut_over_cursor=int(current.cut > cursor),
        )
    require(
        counts["checks"] + counts["missed"] == counts["observable"]
        and not counts["duplicates"]
    )
    require(
        counts["missed"]
        == counts["merged"] + counts["deferred"]
        == counts["hidden"] - counts["returned"]
    )
    require(counts["ended_outside"] + counts["superseded"] == counts["expired"])
    return counts


def paired(visits):
    left = next(iter(visits))
    for right in visits:
        if right > left:
            yield left, right
        left = right


def costs(trace, docs):
    output = {"all": Counter(), "visits": Counter()}
    previous = 0
    for r, doc in docs.items():
        require(previous <= doc.cut < doc.rev)
        body = trace.quotes[r].html(doc, "test")
        for group in ("all", "visits") if r in trace.visits else ("all",):
            output[group].update(size(body))
            output[group].update(
                rows=len(doc.rows),
                pages=1,
                cut_nonzero=int(doc.cut > 0),
                cut_advanced_on_this_state=int(doc.cut > previous),
            )
        previous = doc.cut
    return output


def sensitivity(trace, method, k, base):
    # One silent missed publication per replay. The seller renumbers what it knows.
    absent = trace.quotes.keys() - trace.visits.keys()
    loss, unchanged, increased = [], [], []
    pooled, local, changed = Counter(), Counter(), Counter()
    merged_at = []
    boundaries = list(paired(trace.visits))
    for drop in sorted(absent):
        if trace.quotes[drop].total == trace.quotes[drop - 1].total:
            unchanged.append(drop)
        docs = trace.published(method, k, {drop})
        sample = intervals(trace, docs, paired(trace.visits))
        pooled.update(sample)
        window = next(
            (left, right) for left, right in boundaries if left < drop < right
        )
        affected = intervals(trace, docs, [window])
        local.update(affected)
        if drop not in unchanged:
            changed.update(affected)
        if affected["merged"]:
            merged_at.append(drop)
        if sample["returned"] < base["returned"]:
            loss.append(drop)
        elif sample["returned"] > base["returned"]:
            increased.append(drop)
    coalesced = intervals(
        trace, trace.published(method, k, absent), paired(trace.visits)
    )
    require(pooled["merged"] == local["merged"] == len(merged_at))
    # A missed update may suppress the entire plateau if the seller records
    # changes only. Keep the observed endpoints fixed, so omit unseen runs only.
    run_totals = Counter()
    merged_runs = []
    for _, group in groupby(trace.quotes, key=lambda r: trace.quotes[r].total):
        run = tuple(group)
        if any(r in trace.visits for r in run):
            continue
        window = next((l, r) for l, r in boundaries if l < run[0] < r)
        docs = trace.published(method, k, set(run))
        affected = intervals(trace, docs, [window])
        run_totals.update(affected)
        if affected["merged"]:
            merged_runs.append(run)
    return {
        "omissions": len(absent),
        "same_total": unchanged,
        "fewer": loss,
        "more": increased,
        "pooled": pooled,
        "only_at_visits": coalesced,
        "merged_at": merged_at,
        "affected_only": local,
        "affected_changed_only": changed,
        "entire_run": run_totals,
        "merged_runs": merged_runs,
    }


def package():
    trace = load()
    rows, actual = {}, {}
    opportunities = []
    for left, right in paired(trace.visits):
        entries = trace.transitions(left, right)
        live = bool(entries and trace.quotes[right].total <= BUDGET)
        opportunities.append(
            {
                "previous": left,
                "return": right,
                "entries": entries,
                "live": live,
                "hidden": live and trace.quotes[left].total <= BUDGET,
            }
        )
    for method in ("changes", "rises"):
        for k in CAPS:
            docs = trace.published(method, k)
            main = intervals(trace, docs, paired(trace.visits))
            pairs = ((a, b) for b in trace.quotes for a in range(1, b))
            cuts = [r for r, doc in docs.items() if r > 1 and doc.cut > docs[r - 1].cut]
            rows[method + str(k)] = {
                "visits": main,
                "pairs": intervals(trace, docs, pairs),
                "floor_advanced_at": cuts,
                "cost": costs(trace, docs),
                "sensitivity": sensitivity(trace, method, k, main),
            }
            mode = {("changes", 2): "two", ("rises", 8): "peaks"}.get((method, k))
            if mode:
                actual[mode] = measured(trace, docs, mode)
                require(main["checks"] == actual[mode]["carts"])
    return {
        "source_sha256": SHA,
        "budget": BUDGET,
        "states": len(trace.quotes),
        "visits": len(trace.visits),
        "measured": actual,
        "intervals": opportunities,
        "models": rows,
    }


def canonical(doc):
    return (json.dumps(doc, sort_keys=True, separators=(",", ":")) + "\n").encode()


def verify():
    doc = package()
    require(canonical(doc) == OUT.read_bytes())
    return doc


if __name__ == "__main__":
    result = verify()
    print("verified", result["measured"])
    for name, r in result["models"].items():
        counts = r["visits"]
        print(
            name,
            counts["returned"],
            "/",
            counts["hidden"],
            "hidden returns,",
            r["cost"]["visits"]["gzip"],
            "gzip bytes",
        )
