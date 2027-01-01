"""Offline checks of the confirmed cart terms and seller sequence retries."""

import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "results/catch-renew-firstagain-seller.json"
RAW = OUT.parent / "measured" / OUT.name
SHA = "01ad1c0b8844bd628a8261964ec21dc786b0d6bd16dd4324dca71cb1251b77c2"
FILES = (
    "woocommerce/offerwatch-firstagain/offerwatch-firstagain.php",
    "optional/woo/bootstrap.php",
    "optional/woo/runtime.py",
    "optional/catch_renew_firstinbox_store.php",
    *(
        f"optional/catch_renew_firstagain_seller_{n}"
        for n in (
            "live.py",
            "run.sh",
            "repeat.py",
            "repeat.sh",
            "once.php",
            "once.py",
            "once.sh",
        )
    ),
    *(
        f"research/catch-renew-firstagain-seller{k}-plan.ko.md"
        for k in ("", "-repeat", "-once")
    ),
)


def need(test):
    if not test:
        raise ValueError("Inconsistent confirmed seller observation")


def sources():
    return {k: sha256((ROOT / k).read_bytes()).hexdigest() for k in FILES}


def raw():
    content = RAW.read_bytes()
    need(sha256(content).hexdigest() == SHA)
    return json.loads(content)


def start(s, zone):
    v = s["versions"]
    need((v["timezone"], v["wordpress"], v["woocommerce"]) == (zone, "7.2", "11.4.1"))
    need(
        s["orders"] == [0] and len(set(s["seed"]["ids"])) == (1 if zone == "UTC" else 2)
    )


def message(rows):
    return {"sku": "INBOX-0", "currency": "KRW", "rows": rows[-8:]} if rows else []


def add(rows, r, price, fee, until):
    need(len(r) == 5 and all(type(k) is int for k in r))
    need(
        r[0] == len(rows) + 1 and 0 < r[1] < until and (not rows or r[1] >= rows[-1][1])
    )
    need(r[2:] == [price, fee, until])
    rows.append(r)


def cart(r, price, fee, rows, *, fresh=False, slot=0):
    idx, at, end, codes, size, lines, hist = r
    need(idx == slot and 0 < at <= end and size > 0)
    target = [200, 200, 201] if fresh else [200]
    discount = 3000 if slot == 10 else 0
    if discount:
        target.append(200)
    need(
        codes == target
        and lines == [[price, discount, fee, price + fee - discount, []]]
    )
    need(hist == message(rows))
    if rows:
        need(rows[-1][1] <= at <= end < rows[-1][4])
        need(rows[-1][2:4] == [price, fee])


def verify_lab(s):
    start(s, "Asia/Seoul")
    rows = []

    def confirm(k, p, f, n=1):
        until, batch = s[k]
        need(len(batch) == n)
        for doc in batch:
            add(rows, doc["rows"][-1], p, f, until)
            need(doc == message(rows))

    need(s["initial"] == [95000])
    cart(s["before"], 95000, 5000, [], fresh=True)
    confirm("one", 95000, 5000)
    for name in ("opened", "same"):
        cart(s[name], 95000, 5000, rows)
    cart(s["other"], 95000, 5000, [], slot=1, fresh=True)
    cart(s["coupon"], 95000, 5000, [], slot=10, fresh=True)
    for op in ("wrongSku", "expired", "ruleDenied"):
        need(s[op][1] == [[]])
    for k in ("interimPrice", "combined", "edge", "back", "changedRules"):
        need(s[k] == [98000])
    cart(s["interim"], 98000, 5000, [])
    confirm("second", 98000, 2000)
    cart(s["after"], 98000, 2000, rows)
    confirm("third", 98000, 2001)
    cart(s["outside"], 98000, 2001, rows)
    confirm("burst", 98000, 2000, 11)
    cart(s["returned"], 98000, 2000, rows)
    cart(s["unsupported"], 98000, 2000, [])
    return {
        "commits": len(rows),
        "retained": [r[0] for r in rows[-8:]],
        "largestSameSecond": max(Counter(r[1] for r in rows[3:]).values()),
        "unpublishedTotal": s["interim"][-2][0][3],
        "otherScopesHidden": 5,
        "refusedCommits": 3,
    }


def score(s, retry):
    start(s, "UTC")
    until = s["seed"]["end"]
    rows = []
    need(len(s["first"]) == 1)
    add(rows, s["first"][0], 95000, 5000, until)
    cart(s["baseline"], 95000, 5000, rows, fresh=True)
    counts = Counter(
        calls=1,
        opportunities=0,
        recovered=0,
        withPrior=0,
        falsePositive=0,
        holdForGap=0,
        controlGap=0,
        resumeBytes=0,
    )
    per_pair = []
    need(len(s["trials"]) == 22)
    for i, t in enumerate(s["trials"]):
        n, extra = t["duplicates"], t["extraWon"]
        need(n == i // 2 and extra == ((n + i) % 2))
        before = rows[-1][0]
        need(len(t["inside"]) == 1 and len(t["back"]) == 1 + n)
        add(rows, t["inside"][0], 98000, 2000 + extra, until)
        cart(t["truth"], 98000, 2000 + extra, rows, fresh=True)
        need(t["truth"][2] <= t["back"][0][1])
        for j, r in enumerate(t["back"]):
            if retry and j:
                need(r == rows[-1])
            else:
                add(rows, r, 95000, 5000, until)
        cart(t["resume"], 95000, 5000, rows)
        visible = t["resume"][-1]["rows"]
        seen = visible[0][0] <= before + 1
        evidence = seen and any(r[0] > before and r[2] + r[3] > 100000 for r in visible)
        counts.update(
            calls=2 + n,
            opportunities=extra,
            recovered=int(evidence and extra),
            withPrior=int(visible[0][0] <= before and evidence and extra),
            falsePositive=int(evidence and not extra),
            holdForGap=int(not seen),
            controlGap=int(not seen and not extra),
            resumeBytes=t["resume"][4],
        )
        per_pair.append(
            [n, extra, before, visible[0][0], visible[-1][0], seen, evidence]
        )
    counts["commits"] = len(rows)
    # Replay the alternative of suppressing consecutive equal monetary terms and deadlines.
    compact = [r for j, r in enumerate(rows) if not j or r[2:] != rows[j - 1][2:]]
    need(
        len(compact) == 45
        and [r[2] + r[3] for r in compact[1::2]]
        == [100000 + t["extraWon"] for t in s["trials"]]
    )
    counts["replayedDistinctTerms"] = len(compact)
    if retry:
        controls = s["controls"]
        need(
            len(controls) == 8
            and controls[:5] == [[]] * 5
            and controls[5] == message(rows)
            and controls[7] == []
        )
        add(rows, controls[6]["rows"][-1], 95000, 5000, until)
        need(controls[6] == message(rows))
        cart(s["final"], 95000, 5000, rows)
    return {"counts": counts, "segments": per_pair}


def summarize(data):
    need(data["sources"] == sources())
    return {
        "sha256": SHA,
        "lab": verify_lab(data["lab"]),
        "repeat": score(data["repeat"], False),
        "once": score(data["once"], True),
    }


def check():
    result = summarize(raw())
    need(result == json.loads(OUT.read_bytes()))
    return result


if __name__ == "__main__":
    result = check()
    print(json.dumps({k: result[k]["counts"] for k in ("repeat", "once")}))
