"""Verify the shipped CLI, scheduled runs, one real guest session per candidate and screen evidence."""

import base64
import json
import zlib

from tools import offerwatch_renew_postage as postage

from . import catch_renew_landed_cases as f
from . import catch_renew_pocket as main
from . import catch_renew_pocket_kit as kit

need, ROOT, sha = main.need, main.ROOT, main.sha
OUT = main.OUT.with_name("catch-renew-pocket-clock.json")
PIN = "3919d8e0f672471e193ad00613c92e0e3892ad64bd8c7e6bd9196da27e9d44b9"
IX = [[0, 1, 2], [0, 1, 2], [2, 3, 4], [4, 6], [4, 5, 6], [6, 7, 8], [8, 9, 10]]
STATUS = [
    ("ask", "ready"),
    ("skip", "skip"),
    ("ask", "ready"),
    ("incomplete", "incomplete"),
    ("ask", "ready"),
    ("ask", "skip"),
    ("revoked", "revoked"),
]
PRICES = [95000, 95000, 94000, 93000, 93000, 92000, 91000]


def sources():
    extra = [
        "research/catch-renew-pocket-clock-plan.ko.md",
        "optional/catch_renew_pocket_tick.py",
        "optional/catch_renew_pocket_clock_live.py",
        "optional/catch_renew_pocket_clock_run.sh",
    ]
    return {**main.sources(), **{k: sha((ROOT / k).read_bytes()) for k in extra}}


def capture(folder):
    d = json.loads((folder / "trial.json").read_bytes())
    for j, c in enumerate(d["cases"]):
        need(json.loads((folder / f"{j}.json").read_bytes()) == c)
    return {
        "inputs": sources(),
        "main": d,
        "pixels": base64.b64encode(
            zlib.compress((folder / "0-agent.bgra").read_bytes(), 9)
        ).decode(),
    }


def audit(record):
    d = record["main"]
    need(record["inputs"] == sources() and d["app"] == sha(kit.package()))
    need(d["versions"]["woocommerce"] == "11.4.1" and d["orders"] == 0)
    need(
        d["start"] == {"status": "watching", "revision": 1}
        and d["stop"] == {"status": "revoked"}
    )
    need(d["seed"][2:] == [[0, 0, 0], []] and d["requests"] == 12)
    need(d["schedule"]["everyMs"] == 9000 and len(d["cases"]) == 7)
    rows = []
    events = []
    t = d["seed"][1]
    jobs = sorted(d["jobs"])
    need(len(jobs) == 7)
    for j, c in enumerate(d["cases"]):
        due = d["schedule"]["anchorMs"] + 9000 * (j + 1)
        end = (due + 4700) // 1000 * 1000
        expiry = end + (9000 if j in (0, 3) else 0)
        need(
            c["due"] == due
            and c["end"] == end
            and c["expiry"] == expiry
            and c["j"] == j
            and c["ix"] == IX[j]
        )
        changes = [] if j in (1, 4) else [(97000, 3001), (PRICES[j], 4000)]
        if j == 0:
            changes.insert(0, (95000, 4000))
        if j == 5:
            changes.append((97000, 3001))
        for i, ((price, fee), v) in enumerate(zip(changes, c["changes"], strict=True)):
            need(
                t <= v[0] <= v[1] <= c["issued"]
                and v[2:] == [f.KEY, price, [fee, 5000], True, expiry, [0, 0, 0]]
            )
            if j != 5 or i != 2:
                rows.append([v[1], price, fee, price + fee, expiry])
            t = v[1]
        raw = main.scenarios.feed(f.address(0), rows, IX[j])
        expected = postage.p.pack(postage.publish(raw)) if j < 2 else raw
        need(c["payload"] == expected)
        marker, started, done, first, final, quote, codes = c["result"]
        need(marker == j and (first, final) == STATUS[j])
        need(t <= c["issued"] < due <= started <= done <= c["shown"] < end - 1400)
        t = end - 130
        a, millis, status, delivered = jobs[j]
        need(
            due - 300 <= a <= started
            and done <= a + millis + 100
            and status == "ok"
            and not delivered
        )
        if first == "ask":
            need(
                codes == [200, 200, 201]
                and quote == ([97000, 3001, 100001] if j == 5 else rows[-1][1:4])
            )
        else:
            need(codes == [] and quote is None)
        need(c["repeat"] == {"status": "empty"})
        hits = final == "ready"
        need(set(c["frames"]) == ({"agent"} if hits else set()))
        elapsed = onset = 0
        if hits:
            need(
                c["take"]
                == {
                    "status": "ready",
                    "sku": f.KEY,
                    "revision": len(rows),
                    "currency": "KRW",
                    "total": quote[-1],
                    "until": expiry,
                }
            )
            elapsed = main.history.earlier.verify_display(d, c, "agent", str(quote[-1]))
            need(elapsed >= 1000)
            onset = c["frames"]["agent"][1][-1][1] - due
        else:
            need(c["take"] == {"status": "empty"})
        events.append([first, final, started - due, done - started, onset, elapsed])
    need(d["rows"] == rows)
    image = zlib.decompress(base64.b64decode(record["pixels"], validate=True))
    need(len(image) == 620 * 170 * 4 and sha(image) == d["references"]["99000"][0])
    return events


def verified():
    raw = OUT.read_bytes()
    need(sha(raw) == PIN)
    return audit(json.loads(raw))


if __name__ == "__main__":
    print(verified())
