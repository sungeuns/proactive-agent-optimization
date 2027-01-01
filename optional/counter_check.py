"""Grade local merchant reads, same-body controls, client traffic and screen evidence."""

import argparse
import itertools
import json
import re
from datetime import datetime, timedelta, timezone

from pilot.display import grade
from tools import clock_kit, counter_kit
from tools.sale_times import require

from . import counter_live as t
from .revisit_live import digest
from .woo.screen import decode


def expected(index):
    fee = 2200 if index % 2 == 0 else 0
    return [97500, 2500, fee, 100000 + fee]


def stage(data, a, b):
    steps = data["changes"]
    n = max(i for i, s in enumerate(steps) if s["confirmed"] <= a)
    require(a <= b and (n + 1 == len(steps) or b < steps[n + 1]["began"]))
    return n


def traffic(net, start, end, codes):
    require([r[2] for r in net] == codes)
    for a, b, _, size in net:
        require(start <= a <= b <= end and 0 < size <= t.c.LIMIT)
        start = b


def seller(data, steps):
    epoch = data["origin"]
    require(len(data["changes"]) == len(steps))
    for i, (s, sec) in enumerate(zip(data["changes"], steps, strict=True)):
        require(s["began"] <= s["applied"] <= s["confirmed"])
        if i:
            require(0 <= s["began"] - epoch - sec * 1000 < 500)
        else:
            require(s["confirmed"] <= epoch - 7000)
        a, b, c, d = expected(i)
        require(
            s["actual"]
            == {"sku": "LEAD-B", "unit": a, "shipping": b, "fee": c, "total": d}
        )
    require(data["withdrawn"] == list(t.JOBS) and set(data["jobs"]) == set(t.JOBS))
    stats = {}
    for job, (interval, count, ttl) in t.JOBS.items():
        rows = data["jobs"][job]
        require(len(rows) == count)
        last = 0
        delays = {}
        for i, r in enumerate(rows):
            q = r["quote"]
            require(r["spent"] == i + 1 and r["result"] == "sampled")
            require(
                last + interval * 1000
                <= q["began"]
                <= q["ready"]
                <= r["saved"]
                < q["expires"]
            )
            require(r["expires"] == q["expires"] == q["began"] + ttl * 1000)
            traffic(r["traffic"], q["began"], q["ready"], [200, 200, 201])
            due = epoch - 4000 + i * interval * 1000
            if job == "change" and i:
                due = data["changes"][i]["confirmed"]
            require(0 <= q["began"] - due < 1000)
            current = stage(data, q["began"], r["saved"])
            require(q["values"] == expected(current))
            last = q["began"]
            delays.setdefault(
                current, r["saved"] - data["changes"][current]["confirmed"]
            )
        stats[job] = {
            "carts": count,
            "requests": 3 * count,
            "ready_ms": [delays.get(i) for i in range(1, 5)],
        }
    return stats


FIRST = "ff10b8cc5c7803548ec3514175d5ec8eda89fe653006f42f0fdef17a5a7091ee"


def block(q, tag):
    def kst(stamp):
        return datetime.fromtimestamp(
            stamp // 1000, timezone(timedelta(hours=9))
        ).strftime("%Y-%m-%d %H:%M:%S")

    _, ship, fee, total = q["values"]
    return (
        f'<{tag} class="offerwatch-counter" data-checked="{q["ready"]}" data-expires="{q["expires"]}">'
        f"<p>한국 비회원 1개 · LEAD-B · 배송 포함 {total:,}원</p>"
        f"<p>시험 배송지 04524 · 배송비 {ship:,}원 · 추가비 {fee:,}원 · 쿠폰 없음</p>"
        f"<p>한국 시각 {kst(q['ready'])} 확인 · {kst(q['expires'])}까지 참고 · 결제 전 재확인</p></{tag}>"
    )


def pages(data):
    tag = "aside" if data["counter"] == FIRST else "div"
    for key, row in data["pages"].items():
        stamp = data["origin"] + int(key) * 1000
        served = row["served"]
        require(set(served) == set(t.MODES) and set(row["jobs"]) == set(t.JOBS))
        require(served["native"] == row["jobs"]["fast"]["base"])
        require(
            served["direct"] == served["ample"]
            and served["direct"][2:4] == ["text", None]
        )
        for mark, size, _, _, fp in served.values():
            require(
                re.fullmatch("[0-9a-f]{64}", mark) and re.fullmatch("[0-9a-f]{64}", fp)
            )
            require(10000 < size <= t.c.LIMIT)
        for job, screen in row["jobs"].items():
            require(
                stamp <= screen["start"] <= screen["end"] <= row["ready"] < stamp + 3000
            )
            raw = screen["block"]
            reads = data["jobs"][job]
            eligible = [
                s["quote"]
                for i, s in enumerate(reads)
                if s["quote"]["ready"] <= screen["end"]
                and screen["start"] < s["quote"]["expires"]
                and (i + 1 == len(reads) or reads[i + 1]["saved"] >= screen["start"])
            ]
            (quote,) = [q for q in eligible if block(q, tag) == raw]
            text = ["line", quote["values"][-1]]
            require(screen["page"][2:4] == served[job][2:4] == text)
            require(screen["page"][1] == screen["base"][1] + len(raw.encode()))
            require(
                screen["base"][2:] == served["native"][2:]
                and served["native"][2:4] == ["text", None]
            )
            require(served[job][1] == served["native"][1] + len(raw.encode()))
            require(served[job][4] == screen["page"][4])
        require(served["fast"] == row["jobs"]["fast"]["page"])


def display(data, i, sent):
    template = data["calibration"][i]
    require(
        set(template) == {"blank", "exact", "wrong"}
        and len(set(template.values())) == 3
    )
    require(all(re.fullmatch("[0-9a-f]{64}", s) for s in template.values()))
    trace = decode(data["screens"][i])
    gap = max(b[0] - a[0] for a, b in itertools.pairwise(trace))
    require(trace[0][0] < 0 and trace[-1][0] > t.LIMIT - 500 and gap <= 100)
    require(all(a[0] < b[0] for a, b in itertools.pairwise(trace)))
    windows = []
    results = []
    uncertain = []
    epoch = data["origin"]
    for j in (1, 3):
        left = data["changes"][j]["confirmed"] - epoch
        right = data["changes"][j + 1]["began"] - epoch
        windows.append((left, right))
        sample = [s for s in trace if left - 125 <= s[0] <= right + 125]
        score = grade(samples=sample, start=left, end=right, max_gap=100)
        # A real capture can contain a transition frame. Keep its exact flag
        # and count the whole opportunity as unverified, never as a hit.
        require(not score["flags"] or score["flags"] == ["unknown_pixels"])
        uncertain.append(score["counts"]["unknown"])
        if score["outcome"] == "hit":
            by = score["brackets"][0]["by"] + epoch
            require(
                any(epoch + left <= start <= by < expires for start, expires in sent)
            )
            results.append(
                [by - epoch - left, epoch + right - by] if score["coverage"] else "?"
            )
        else:
            require(score["outcome"] == "miss")
            results.append(None)
    for instant, pixel in trace:
        require(
            pixel == "blank"
            or (
                pixel in ("exact", "unknown")
                and any(a <= instant < b for a, b in windows)
            )
        )
    require(len(sent) == sum(v is not None for v in results))
    return {
        "display": results,
        "hits": sum(isinstance(v, list) for v in results),
        "unknown_frames": uncertain,
        "max_gap": gap,
    }


def agent(data, arm):
    epoch = data["origin"]
    grant = t.policy(arm, epoch)
    mode, period = t.ARMS[arm]
    lane = data["lanes"][arm]
    require(
        data["starts"][arm] == {"active": True, "limit": 2}
        and data["stops"][arm] == {"stopped": True}
    )
    require(lane["status"] == 0)
    cap = grant["budget"]
    last = under = None
    used = gets = 0
    sent = []
    finished = False
    stale = 0
    count = 120 // period + 1
    ticks = lane["ticks"]
    require(1 <= len(ticks) <= count)
    for n, entry in enumerate(ticks):
        r = entry["reply"]
        scheduled = n * period
        require(not finished and 0 <= r["at"] - epoch - scheduled * 1000 < 1800)
        require(r["at"] <= r["finished"] <= entry["received"])
        if used >= cap or len(sent) >= 2:
            require(r["state"] == "done" and not r["alerts"] and "traffic" not in r)
            finished = True
            continue
        net = r["traffic"]
        view = data["pages"][str(scheduled)]
        mark, size, kind, value, fp = view["served"][mode]
        require(
            view["ready"] <= net[0][1]
            and [r["digest"], net[0][3], r["source"]] == [mark, size, kind]
        )
        active = stage(data, r["at"], r["finished"])
        actual = expected(active)
        stale += int(value is not None and value != actual[-1])
        needs = under is None or (
            last != fp if value is None else (value <= 100000) != under
        )
        last = fp
        gets += 1
        traffic(net, r["at"], r["finished"], [200, 200, 200, 201] if needs else [200])
        notice = False
        if needs:
            used += 1
            require(r["state"] == "checked" and r["values"] == actual)
            notice = under is False and active in (1, 3)
            under = active in (1, 3)
        else:
            require(r["state"] == "skip" and "values" not in r)
        require(r["spent"] == used and len(r["alerts"]) == int(notice))
        if notice:
            (a,) = r["alerts"]
            require(
                [a["id"], a["sku"], a["total"]] == t.lab.PRODUCT
                and a["number"] == len(sent) + 1
            )
            require(
                net[-1][1]
                <= a["checked"]
                <= r["finished"]
                <= entry["received"]
                <= entry["sent"]
                <= entry["accepted"]
                < a["expires"]
                <= net[-1][1] + 30000
            )
            sent.append([entry["sent"], a["expires"]])
        else:
            require("sent" not in entry and "accepted" not in entry)
    require(finished or len(ticks) == count)
    return {
        "carts": used,
        "pages": gets,
        "requests": gets + 3 * used,
        "different": stale,
    }, sent


def verify(data, *, short=False):
    require(
        data["orders"] == 0
        and data["agent"] == digest(clock_kit.package())
        and (
            data["counter"] == digest(counter_kit.package())
            or (not short and data["counter"] == FIRST)
        )
    )
    require(all(tuple(data[k]) == tuple(t.ARMS) for k in ("lanes", "starts", "stops")))
    require(len(data["screens"]) == len(data["calibration"]) == len(t.ARMS))
    jobs = seller(data, t.SHORT if short else t.STEPS)
    pages(data)
    arms = {}
    for i, arm in enumerate(t.ARMS):
        score, notices = agent(data, arm)
        arms[arm] = score | display(data, i, notices)
    return {"seller": jobs, "agents": arms}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--accept", action="store_true")
    parser.add_argument("--short", action="store_true")
    args = parser.parse_args()
    capture, output = (t.SHORT_RAW, t.SHORT_OUT) if args.short else (t.RAW, t.OUT)
    raw = (capture if args.accept else output).read_bytes()
    results = verify(json.loads(raw), short=args.short)
    if args.accept:
        output.write_bytes(raw)
    for table in results.values():
        for code, stats in table.items():
            print(code, stats)
