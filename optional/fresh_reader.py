"""Read public variant updates on either side of a simulated publication lag."""

import argparse
import hashlib
import json
import shutil
import subprocess
from collections import Counter
from datetime import datetime, timedelta, timezone

from tools.variants import render

from .variant_panel import RESULT, ROOT

OUT = ROOT / "results/fresh-reader.json"
SOURCE = (39, 1, 0, 5, 5, 17, 33, 21, 21, 7, 7, 39)
DURATION = (12, 5, 6, 6, 0, 3, 6, 6, 0, 1, 6, 3)


def date(t):
    return (
        datetime(2030, 2, 10, 3, 0, 0, tzinfo=timezone.utc) + timedelta(seconds=t)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")


def groups():
    rows = json.loads(RESULT.read_bytes())["rows"]
    return [
        {
            "group": "BED",
            "items": rows[n]["items"],
            "revision": i + 1,
            "terms": rows[n]["rule"],
            "until": date(i * 3 + DURATION[i]),
        }
        for i, n in enumerate(SOURCE)
    ]


def pages():
    docs = groups()
    return {
        fmt: [
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Mattress options</title></head><body><article><h1>Mattress options</h1>'
            + render(doc, fmt == "linked")
            + "</article></body></html>"
            for doc in docs
        ]
        for fmt in ("html", "linked")
    }


def measure():
    cli = shutil.which("openclaw")
    if not cli:
        raise RuntimeError("Need the pinned OpenClaw package")
    raw = subprocess.check_output(
        ["node", str(ROOT / "optional/fresh_reader.cjs"), cli],
        input=json.dumps(pages()).encode(),
        timeout=150,
    )
    return json.loads(raw)


LANES = (
    "stable",
    "store",
    "revalidate",
    "uncached",
    "last",
    "path",
    "query",
    "checked",
    "repair",
    "unready",
    "release",
    "signal",
    "origin",
    "edge",
)
VERSIONED = LANES[4:11]
STRICT = {"checked", "repair", "unready", "release"}


def sha(s):
    return hashlib.sha256(s.encode("ascii")).hexdigest()


def expect(signal_lag, slot):
    i, offset = divmod(slot, 3)
    if not i:
        return 1 if offset == 0 else None
    delay = int(i == 5)
    if i != 8 and offset == max(delay, signal_lag):
        return i + 1
    return i if offset == 1 + delay else None


def expected_header(lane, target, visible):
    if lane == "stable":
        return None
    if lane == "store" or (target and target > visible):
        return "no-store"
    if target:
        return "public, max-age=86400, immutable"
    return "no-cache, max-age=0, must-revalidate"


def check_row(raw, lane, lag, fmt, slot, history, documents):
    from pao.core import require

    current = slot // 3 + 1
    visible = max(1, current - int(slot % 3 < lag))
    msg = expect(lag if lane == "release" else 0, slot)
    if msg:
        history["head"] = msg if lane == "last" else max(history["head"], msg)
    target = history["head"] if lane in VERSIONED else None
    home = f"/{fmt}/{lag}/{lane}/BED"
    path = home + (
        f"?v={target}" if lane == "query" else f"/v{target}" if target else ""
    )
    require((msg, target, path) == (raw["signal"], raw["target"], raw["path"]))
    seen = raw["seen"]
    prior = history["etag"]
    if lane in ("origin", "edge"):
        source = "http"
    elif (lane == "signal" and not msg) or (
        lane == "repair" and history["held"] == target
    ):
        source = "held"
    elif lane == "unready" and target > visible:
        source = "error"
    elif lane in ("signal", "uncached") or (lane == "repair" and history["restore"]):
        source = "direct"
    else:
        source = "default"
    require(source == seen["source"])
    get = source != "held" and (source != "default" or path not in history["cache"])
    if get:
        n = current if lane in ("signal", "origin") else min(visible, target or visible)
        if source == "error":
            n = None
            body = "Snapshot pending"
            status = 503
        else:
            body = documents[n - 1]
            tag = '"' + sha(body) + '"'
            status = 304 if tag == prior else 200
            if source == "http":
                history["etag"] = tag
        require(
            raw["requests"]
            == [
                {
                    "rev": n,
                    "status": status,
                    "control": expected_header(lane, target, visible),
                    "bytes": 0 if status == 304 else len(body.encode()),
                    "prior": prior,
                }
            ]
        )
        if source == "default":
            history["cache"][path] = n
    else:
        require(not raw["requests"])
        n = history["held"] if source == "held" else history["cache"][path]
    if source == "error":
        require(seen == {"source": "error", "status": 503})
    elif source == "http":
        require(seen == {"source": "http", "sha256": sha(documents[n - 1])})
    else:
        require(
            seen
            == {
                "source": source,
                "cached": None if source == "held" else not get,
                "revision": n,
                "id": n - 1,
            }
        )
    if lane == "repair":
        history["restore"] = target != n
    if lane == "signal" or (lane == "repair" and n == target):
        history["held"] = n
    return n


def validate(data):
    from pao.core import require
    from tools.variants import parse

    require(data["node"] == "v24.19.0" and data["openclaw"] == "2026.12.12")
    require(
        data["reader"]
        == "18e4068fe5962f30c5c2f9cead83a2e22736c531e599e05af1faf9567681ff5d"
    )
    docs = groups()
    # Only the fixed text extracted from this retailer is parsed.
    require(len(data["texts"]) == len(docs))
    decoded = []
    for text, d in zip(data["texts"], docs, strict=True):
        parsed = parse("\n".join(f"<p>{s}</p>" for s in text.split("\n\n")))
        require(parsed == d)
        decoded.append(parsed)
    bodies = pages()
    require(
        [(p["fmt"], p["lag"], p["lane"]) for p in data["panels"]]
        == [(fmt, lag, lane) for fmt in bodies for lag in range(3) for lane in LANES]
    )
    for panel in data["panels"]:
        fmt = panel["fmt"]
        history = {"head": 0, "cache": {}, "held": None, "restore": False, "etag": None}
        require(len(panel["rows"]) == 36)
        for t, row in enumerate(panel["rows"]):
            check_row(row, panel["lane"], panel["lag"], fmt, t, history, bodies[fmt])
    return decoded


def cart_truth():
    from pao.core import require
    from tools.basket_choice import verify_quote

    from .variant_panel import K, Q

    rows = json.loads(RESULT.read_bytes())["rows"]
    truth = []
    for n in SOURCE:
        r = rows[n]
        good = []
        for j, (sku, c, v) in enumerate(
            zip([Q, K], r["control"], r["items"][1:], strict=True)
        ):
            require(
                c["sku"] == sku == v["sku"]
                and r["released"] <= c["start"] <= c["end"] < 4000
            )
            if not v["stock"]:
                require(c["quote"]["status"] == "unavailable")
                continue
            _, amount = verify_quote(c["quote"], sku, v["price"], 10000, "required")
            if amount <= 100000:
                good.append((amount, j, sku))
        truth.append([x[2] for x in sorted(good)])
    return truth


def summary(data):
    from tools.variants import select

    from .variant_panel import approval

    docs = validate(data)
    bodies = pages()
    truth = cart_truth()
    local = approval(("normal",), 1896926400)
    for panel in data["panels"]:
        fmt, lag, lane = (panel[k] for k in ("fmt", "lag", "lane"))
        totals = Counter()
        by_issue = set()
        opportunity = set()
        elapsed = set()
        for t, row in enumerate(panel["rows"]):
            i = t // 3
            eligible = truth[i] if t % 3 < DURATION[i] else []
            if eligible:
                opportunity.add(i + 1)
            seen = row["seen"]
            if seen["source"] == "http":
                # Body hash equality was checked in validate, including 304 reuse.
                n = next(
                    j for j, s in enumerate(bodies[fmt], 1) if sha(s) == seen["sha256"]
                )
            else:
                n = seen.get("revision")
            stale = bool(n and n != row["target"] and row["target"] is not None)
            rejected = bool(stale and lane in STRICT)
            chosen = (
                select(local, docs[n - 1], date(t)).get("sku")
                if n and not rejected
                else None
            )
            if chosen and eligible and chosen == eligible[0]:
                by_issue.add(i + 1)
                if n == i + 1:
                    elapsed.add(i + 1)
            totals.update(
                current=int(n == i + 1),
                eligible=int(bool(eligible)),
                choices=int(chosen is not None),
                qualifies=int(chosen in eligible),
                best=int(bool(eligible) and chosen == eligible[0]),
                exact=int(bool(eligible) and chosen == eligible[0] and n == i + 1),
                wasted=int(bool(chosen) and chosen not in eligible),
                withdrawn=int(bool(chosen) and DURATION[i] == 0),
                cached=int(bool(seen.get("cached"))),
                held=int(seen["source"] == "held"),
                errors=int(seen["source"] == "error"),
                mismatches=int(stale),
                rejected=int(rejected),
                web_fetch=int(seen["source"] in ("error", "direct", "default")),
                requests=len(row["requests"]),
                conditional=sum(c["status"] == 304 for c in row["requests"]),
                size=sum(c["bytes"] for c in row["requests"]),
            )
        yield (
            (fmt, lag, lane),
            dict(
                totals,
                issues=sorted(opportunity),
                selected=sorted(by_issue),
                exact_issues=sorted(elapsed),
            ),
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="Repeat real web_fetch in isolated lab and compare output",
    )
    args = parser.parse_args()
    observed = json.loads(OUT.read_bytes())
    if args.check and observed != measure():
        raise ValueError("Reader results changed")
    report = dict(summary(observed))
    keys = [
        "current",
        "eligible",
        "choices",
        "qualifies",
        "best",
        "exact",
        "wasted",
        "withdrawn",
        "cached",
        "held",
        "errors",
        "mismatches",
        "rejected",
        "web_fetch",
        "requests",
        "conditional",
        "size",
    ]
    print("lag lane", " ".join(keys), "linked_bytes selected exact_issues")
    for (fmt, lag, lane), r in report.items():
        if fmt != "html":
            continue
        print(
            lag,
            lane,
            *(r[k] for k in keys),
            report["linked", lag, lane]["size"],
            r["selected"],
            r["exact_issues"],
        )


if __name__ == "__main__":
    main()
