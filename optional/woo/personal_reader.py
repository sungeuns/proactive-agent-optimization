"""Local research reader. Each synthetic shopper owns a watch and a final checkout."""

import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from pathlib import Path

from pao.core import Agent
from pao.demo import offer
from tools.notice_changes import tag
from tools.sale_times import parse_time, render
from tools.zone_offer import block
from tools.zone_offer import render as shipping

from .blind import ms
from .fresh_buyer import emit
from .prices import require
from .reader import SKU
from .zone_coupon import COUPONS
from .zone_reader import adapt, visible

METHODS = (
    "individual",
    "shared",
    "forecast",
    "forecast_data",
    "current",
    "current_data",
)
PANEL = (
    ("KR", "save10", 90000),
    ("KR", "save10", 89999),
    ("JP", "save10", 105000),
    ("JP", "save10", 104999),
    ("KR", "none", 100000),
    ("KR", "none", 99999),
    ("JP", "none", 100000),
    ("JP", "none", 99999),
    ("KR", "one", 99999),
    ("KR", "one", 99998),
    ("JP", "one", 114999),
    ("JP", "one", 114998),
    ("KR", "save10", 120000),
    ("JP", "save10", 120000),
    ("JP", "save10", 90000),
    ("KR", "save10", 105000),
)
KEYS = tuple(f"P{i:02d}" for i in range(1, 17))


def profiles(sparse):
    return {
        k: (
            country,
            coupon,
            80000 if sparse and k not in ("P01", "P13", "P14") else maximum,
        )
        for k, (country, coupon, maximum) in zip(KEYS, PANEL, strict=True)
    }


def markup(view, typed):
    body = shipping(view["terms"], typed=typed)
    line = render(
        {"sku": SKU, "validFrom": view["when"]}, "markup" if typed else "plain"
    )
    return body.replace("</body>", line + "</body>")


def decode(body, typed):
    # Split out the final time announcement. Exact render comparison also
    # rejects hidden conflicts in these two known synthetic templates.
    prefix = "<p>" + SKU + " 할인 시작 예정 · "
    require(body.count(prefix) == 1 and len(body) <= 8192, "Bad notice")
    price, tail = body.split(prefix)
    doc = price + "</body></html>"
    if typed:
        terms = block(doc)
        (stamp,) = re.findall(r'"validFrom":"([^"]+)"', tail)
    else:
        amount, lines = visible(doc)
        terms = adapt(doc, amount, lines)
        stamp = tail.split("</p>", 1)[0].replace(" ", "T", 1).replace(" UTC", "Z")
    parse_time(stamp)
    view = {"terms": terms, "when": stamp}
    require(
        terms["sku"] == SKU and terms["stock"] and body == markup(view, typed),
        "Invalid offer copy",
    )
    return view


def estimate(terms, profile):
    country, coupon, _ = profile
    price = terms["price"]
    net = price - COUPONS[coupon][1]
    rule = terms["zones"][country]
    basis = price if rule["before_coupon"] else net
    return net + (0 if basis >= rule["minimum"] else rule["fee"])


def fetch(port, typed, previous):
    url = "/offer" if typed else "/notice"
    start = ms()
    prior = previous["tag"] if previous else None
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", url, headers={"If-None-Match": prior} if prior else {})
        response = conn.getresponse()
        body = response.read(8193)
        token = response.getheader("ETag")
        require(response.getheader("Cache-Control") == "no-cache", "Wrong cache policy")
        if response.status == 304:
            require(previous and not body and token == prior, "Invalid 304")
            view = previous["view"]
        else:
            require(
                response.status == 200 and token == tag(body.decode()), "Invalid ETag"
            )
            view = decode(body.decode(), typed)
        return {
            "from": start,
            "to": ms(),
            "status": response.status,
            "url": url,
            "bytes": len(body),
            "prior": prior,
            "tag": token,
            "view": view,
        }
    finally:
        conn.close()


def refresh(port, method, earlier):
    scopes = KEYS if method == "individual" else ("public",)
    with ThreadPoolExecutor(8) as pool:
        tasks = {
            k: pool.submit(fetch, port, method.endswith("_data"), earlier.get(k))
            for k in scopes
        }
        return {k: task.result() for k, task in tasks.items()}


def now():
    return int(time.time())


def enroll(root, people):
    saved = json.loads(input())
    for k, (country, coupon, ceiling) in people.items():
        folder = root / k
        folder.mkdir()
        user = Agent(folder / "watch.db", now)
        amount = saved[k]["cart"]["total"]
        require(amount > ceiling, "Unexpected baseline")
        first = offer(1, total=amount, sku=SKU, until=now() + 120)
        sid = user.propose(
            first,
            "local",
            approved=True,
            ceiling=ceiling,
            kind="price",
            expires=now() + 120,
        )
        user.decide(sid, first, 1, "setup", activate=True)
        (folder / "id").write_text(sid, encoding="ascii")


def run(root, port, method, people):
    agents = {}
    for k, profile in people.items():
        user = Agent(root / k / "watch.db", now)
        sid = (root / k / "id").read_text(encoding="ascii")
        w = user.watch(sid)
        require(
            w["state"] == "active" and w["sku"] == SKU and w["ceiling"] == profile[2],
            "Not restored",
        )
        agents[k] = (user, sid)
    prime = json.loads((root / "prime.json").read_bytes())
    emit(prime)
    require(input().strip() == '"review"', "Expected review")
    second = refresh(port, method, prime)
    clocks = {r["view"]["when"] for r in second.values()}
    require(len(clocks) == 1, "Expected a single public clock")
    due = int(parse_time(clocks.pop()).timestamp()) * 1000 + 150
    emit({"reads": second, "due": due})
    require(input().strip() == '"withdraw"', "Missing withdrawal")
    agents["P13"][0].revoke(agents["P13"][1])
    emit(ms())
    require(input().strip() == '"confirm"' and ms() >= due, "Early check")
    last = refresh(port, method, second) if method.startswith("current") else {}
    selected = []
    guesses = {}
    for k, (user, sid) in agents.items():
        if user.watch(sid)["state"] != "active":
            continue
        source = (last or second)["public" if method != "individual" else k]["view"]
        guess = estimate(source["terms"], people[k])
        guesses[k] = guess
        if method in ("individual", "shared") or guess <= people[k][2]:
            selected.append(k)
    emit({"reads": last, "selected": selected, "estimates": guesses})
    for _ in selected:
        record = json.loads(input())
        k = record["key"]
        require(k in selected, "Unrequested cart")
        user, sid = agents[k]
        revoked = None
        if k == "P14":
            user.revoke(sid)
            revoked = ms()
        c = record["cart"]
        require(
            c["status"] == "ready"
            and c["sku"] == SKU
            and c["currency"] == "KRW"
            and c["count"] == 1
            and c["discount"] == COUPONS[people[k][1]][1]
            and 0 <= ms() - record["from"] < 4000,
            "Mismatched or expired quote",
        )
        decision = user.decide(
            sid,
            offer(2, total=c["total"], sku=SKU, until=record["from"] // 1000 + 4),
            2,
            "quote",
        )
        receipts = user.receipts()
        emit(
            {
                "key": k,
                "decision": decision,
                "revoked": revoked,
                "at": ms(),
                "delivered": receipts[0]["total"] if receipts else None,
            }
        )
    require(input().strip() == '"audit"', "Missing audit")
    emit(
        {
            k: [agent.watch(sid)["state"], len(agent.receipts())]
            for k, (agent, sid) in agents.items()
        }
    )


if __name__ == "__main__":
    root = Path(sys.argv[1])
    mode = sys.argv[2]
    people = profiles(sys.argv[3] == "sparse")
    if mode == "enroll":
        enroll(root, people)
    else:
        port = int(sys.argv[4])
        method = sys.argv[5]
        if mode == "prime":
            reads = refresh(port, method, {})
            (root / "prime.json").write_text(json.dumps(reads))
            emit(reads)
        else:
            run(root, port, method, people)
