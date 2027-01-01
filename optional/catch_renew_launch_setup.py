"""Reconstruct public terms and verify the two local Launchpad setup runs."""

import json
from collections import Counter
from hashlib import sha256

from . import catch_renew_launch_setup_live as live
from .catch_renew_bulletin_native_live import ROOT, base

OUT = ROOT / "results/catch-renew-launch-setup.json"
RAW = OUT.parent / "measured" / OUT.name
PIN = "999dd59c8f5ec97c0a1b1be2dc3c019ee60bcb6dbdd05af452fe523e9f1d044d"


def need(ok):
    if not ok:
        raise ValueError("Launchpad setup evidence mismatch")


def same(actual, expected):
    need(
        json.dumps(actual, sort_keys=True, allow_nan=False)
        == json.dumps(expected, sort_keys=True, allow_nan=False)
    )


def expected(a, b):
    # Scenario, expected result, saved IDs, publicly readable IDs.
    yield "empty", "inspect", [], []
    yield "approve", "saved", [a], [a]
    for outcome, cases in (
        ("forbidden", "guest manage_woocommerce publish_products"),
        ("invalid", "edit_published_products"),
        ("forbidden", "get"),
        ("stale", "missingNonce invalidNonce staleClear"),
        ("consent", "noConsent"),
        (
            "invalid",
            "unknownAction blank emptyEntry nested negative zero leadingZero overflow duplicate decimal tooLong tooMany missing",
        ),
        ("unsupported", "private hidden password variable badSKU duplicateSKU"),
        ("storage", "writeFailure"),
    ):
        for name in cases.split():
            yield name, outcome, [a], [a]
    yield "override", "inspect", [a], [b]
    yield "lockedSave", "forbidden", [a], [b]
    yield "lockedClear", "forbidden", [a], [b]
    yield "restore", "inspect", [a], [a]
    yield "add", "saved", [a, b], [a, b]
    yield "unpublish", "inspect", [a, b], [b]
    yield "republish", "inspect", [a, b], [a, b]
    yield "replace", "saved", [b], [b]
    yield "resave", "saved", [a, b], [a, b]
    yield "revoke", "cleared", [], []
    yield "staleAfterClear", "stale", [], []


def pages(a, b):
    base_url = "https://shop.invalid/wp-json/offerwatch/v1/catalog#offerwatch="
    first, second = f"{base_url}{a}.CL-01", f"{base_url}{b}.CL-02"
    return [
        ["empty", [True, []]],
        ["http", [True, []]],
        ["https", [True, [first]]],
        ["path", [True, []]],
        ["readonly", [False, [second]]],
        ["both", [True, [first, second]]],
        ["hidden", [True, [second]]],
        ["cleared", [True, []]],
    ]


def derive(data):
    same(
        sorted(data),
        sorted(("inputs", "packages", "versions", "ids", "t", "events", "pages")),
    )
    same(data["inputs"], live.pins())
    same(data["packages"], base.runtime.PACKAGES)
    same(
        data["versions"],
        {
            "database": "11.8.6",
            "db_schema": "11.4.1",
            "php": "8.5.4",
            "timezone": "Asia/Seoul",
            "woocommerce": "11.4.1",
            "wordpress": "7.2",
        },
    )
    t, ids = data["t"], data["ids"]
    need(type(t) is int and 60 < t < 4102444800 - 3600)
    need(
        len(ids) == 9
        and all(type(pid) is int and 0 < pid <= 2147483647 for pid in ids)
        and sorted(set(ids)) == ids
    )
    a, b = ids[:2]
    same(data["pages"], pages(a, b))
    rows = {
        a: [a, "CL-01", 120000, 93000, 5000, True, 93000, t - 60, t + 3600],
        b: [b, "CL-02", 120000, 120000, 5000, True, None, None, None],
    }
    denied = Counter()
    accepted = inspections = reads = 0
    after = t
    for expected_event, event in zip(expected(a, b), data["events"], strict=True):
        name, result, selection, public = expected_event
        observed, state, catalog, bulletin = event
        changed = result in ("saved", "cleared")
        same(observed, name)
        same(state, [result, selection, changed])
        if changed:
            accepted += 1
        elif result == "inspect":
            inspections += 1
        else:
            denied[result] += 1
        for response, products in (
            (catalog, public),
            (bulletin, [a] if a in public else []),
        ):
            at = response[2]["at"]
            need(type(at) is int and after <= at < t + 3600)
            after = at
            same(
                response,
                [
                    200,
                    0,
                    {
                        "at": at,
                        "items": [rows[p] for p in products],
                        "v": 1,
                        "more": False,
                        "next": None,
                    },
                ],
            )
            reads += 1
    return {
        "versions": data["versions"],
        "products": len(ids),
        "steps": len(data["events"]),
        "inspections": inspections,
        "adminRenders": len(data["pages"]),
        "accepted": accepted,
        "refused": sum(denied.values()),
        "refusalReasons": dict(denied),
        "guestReads": reads,
    }


def repeat(trials):
    first, second = trials
    report = derive(first)
    same(report, derive(second))
    need(first["events"][-1][-1][2]["at"] < second["t"])
    return {"runs": 2, "perRun": report}


def check():
    raw = RAW.read_bytes()
    need(sha256(raw).hexdigest() == PIN)
    result = {"source": PIN, **repeat(json.loads(raw))}
    same(result, json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    r = check()["perRun"]
    print(
        f"Launchpad setup ×2 | each {r['steps']} steps | {r['accepted']} accepted | "
        f"{r['refused']} refused | {r['guestReads']} guest reads | {r['adminRenders']} admin renders"
    )
