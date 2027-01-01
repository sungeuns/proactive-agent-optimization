"""Recompute every verdict from matched seller changes, private cart traces and sampled desktops."""

import argparse
import json
from datetime import datetime
from itertools import pairwise

from tools.sale_times import require

from . import next_live as t
from .counter_check import traffic
from .cutoff_check import HIGH, LOW
from .woo.screen import decode

n = t.n
VALUES = [97500, 2500, 0, 100000]


def check_shop(data, case):
    require(data["case"] == case and data["kit"] == t.b.base.digest(t.kit.package()))
    require(data["base"] == HIGH and data["prior"] == LOW)
    epoch = data["epoch"]
    require(epoch % 1000 == 0 and epoch - 6000 <= data["before"] < epoch)
    require(data["limit"] == t.plan(case)[-1][0] * 1000 + 2500)
    ids = []
    public = []
    for step, (sec, kind, start, end, send) in zip(
        data["steps"], t.plan(case), strict=True
    ):
        a, b, c = step["began"], step["ready"], step["finished"]
        due = epoch + sec * 1000
        require(
            due <= a < due + 500 and a <= b <= c < due + 3900 and step["action"] == kind
        )
        page = step["page"]
        if kind == "replay":
            require(page == public[-1]["page"])
        else:
            require(a <= step["saved"] <= step["confirmed"] <= b)
            actual = LOW if start is not None else HIGH
            require(
                step["actual"] == actual
                and page["id"] == 11
                and page["sku"] == "LEAD-B"
            )
            require(
                page["unit"] == actual["unit"] and page["sale"] is (start is not None)
            )
            require(t.plain(page) == (page["sale"], page["unit"]))
            prices = page["prices"]
            require(
                prices
                == {
                    "price": str(page["unit"]),
                    "currency_code": "KRW",
                    "currency_minor_unit": 0,
                }
            )
            if start is not None:
                require(
                    int(datetime.fromisoformat(page["from"]).timestamp())
                    == epoch // 1000 + start
                )
                require(
                    int(datetime.fromisoformat(page["until"]).timestamp())
                    == epoch // 1000 + end
                )
                p = t.grant("json", epoch)
                proof = n.verify(page["data"], p, b)
                require(proof["unit"] == 97500 and proof["end"] == epoch // 1000 + end)
                require(proof["read"] >= a // 1000)
                require(
                    n.unpack(t.packet(step, "html"), p, b)
                    == n.unpack(t.packet(step, "json"), p, b)
                )
                token = (proof["instance"], proof["regular_at"])
                if kind in ("existing", "new"):
                    require(token[0] not in [i[0] for i in ids])
                    require(
                        (data["before"] - 2000 if kind == "existing" else a) // 1000
                        <= token[1]
                        <= step["saved"] // 1000
                    )
                    ids.append(token)
                require(token == ids[-1])
            else:
                require(page["data"] == [] and page["from"] is page["until"] is None)
                if send:
                    require(
                        step["cancel"]
                        == {
                            "origin": t.c.LAB,
                            "product": 11,
                            "cancel": ids[-1][0],
                            "read": step["cancel"]["read"],
                        }
                    )
                    require(
                        step["confirmed"] // 1000 <= step["cancel"]["read"] <= b // 1000
                    )
        if send:
            public.append(step)
    require(len(ids) == (1 if case == "steady" else 2))
    return public


def device(d, steps, m):
    lane = d["lanes"][m]
    created = lane["created"]
    require(d["before"] <= created < d["epoch"])
    require(steps[0]["page"]["data"]["regular_at"] * 1000 <= created)
    used = 0
    size = 0
    if m == "eager":
        start = lane["start"]
        require(
            start["values"] == VALUES
            and n.same(start["proof"], steps[0]["page"]["data"])
        )
        traffic(start["traffic"], created, d["epoch"], [200, 200, 201])
        used += 1
        size += sum(x[3] for x in start["traffic"])
    if m == "revoked":
        require(lane["stopped"] == {"state": "stopped", "alerts": [], "hide": [1]})
        steps = []
    regular = False
    sent = None
    close = None
    public = None
    for step, event in zip(steps, lane["events"], strict=True):
        kind = step["action"]
        require(kind == event["kind"])
        at, end = event["at"], event["arrived"]
        r = event["reply"]
        require(step["ready"] <= at <= r.get("at", at) <= end <= step["finished"])
        sale = step["page"]["sale"]
        if not sale:
            regular = True
        p = t.grant(m, d["epoch"])
        if m in t.KITS:
            if not sale:
                state = "cancel"
            elif sent:
                state = "done"
            elif step["page"]["data"]["regular_at"] * 1000 <= created + n.SKEW:
                state = "existing"
            elif p["item"][2] < 100000:
                state = "above"
            else:
                state = "checked"
        else:
            eligible = sale and not sent and used < p["budget"]
            if m in ("cart", "eager", "limited", "changed"):
                key = tuple(step["page"][k] for k in ("unit", "from", "until"))
                eligible = (
                    eligible
                    and kind != "existing"
                    and (m != "changed" or key != public)
                )
                public = key
            if m == "dated" and sale:
                begin = datetime.fromisoformat(step["page"]["from"]).timestamp() * 1000
                eligible = eligible and begin > created + n.SKEW
            if m == "native":
                eligible = eligible and regular
            state = (
                "skip"
                if not eligible
                else (
                    "checked" if m in ("native", "dated") or kind == "new" else "read"
                )
            )
        require(r["state"] == state)
        require(r["hide"] == ([1] if sent and kind == "close" else []))
        if r["hide"]:
            close = (at, end)
        net = r.get("traffic", [])
        if state in ("read", "checked"):
            traffic(net, r["at"], r["checked"], [200, 200, 201])
            require(r["checked"] <= end and r["values"] == VALUES)
            if m not in ("native", "dated"):
                proof = n.verify(r["proof"], p, end)
                require(
                    n.same(step["page"]["data"], proof)
                    and proof["read"] >= net[-1][0] // 1000
                )
            used += 1
            size += sum(x[3] for x in net)
        else:
            require(not net)
        require(used <= p["budget"] and r.get("spent", used) == used)
        require(event["sent"] is (state == "checked"))
        if state == "checked":
            require(not sent)
            (alert,) = r["alerts"]
            checked = r["checked"]
            if m in t.KITS:
                expiry = n.bound(r["at"], p, step["page"]["data"])
            elif m == "native":
                expiry = checked + 30000
            elif m == "dated":
                expiry = min(
                    checked + 30000, step["page"]["data"]["end"] * 1000 - n.SKEW
                )
            else:
                expiry = n.bound(checked, p, r["proof"])
            require(
                alert
                == {
                    "number": 1,
                    "total": 100000,
                    "sku": "LEAD-B",
                    "checked": checked,
                    "expires": expiry,
                    "hide_by": min(expiry - n.k.GUARD, checked + 9000),
                }
            )
            sent = (kind, end, alert)
        else:
            require(r["alerts"] == [])
    require(
        lane["spent"] == used
        and len(lane["sent"]) == len(lane["closed"]) == int(bool(sent))
    )
    start = None
    if sent:
        kind, arrival, alert = sent
        ((start, finish, ident, timeout),) = lane["sent"]
        ((x, y, other),) = lane["closed"]
        require(
            arrival <= start <= finish <= x <= y and ident == other and timeout >= 3000
        )
        require(
            0 <= start + timeout - alert["hide_by"] <= 100
            and y <= alert["hide_by"] + 150
        )
        require(
            abs(x - alert["hide_by"]) < 150
            or (close and close[1] <= x <= close[1] + 150)
        )
    return {
        "requests": used * 3,
        "bytes": size,
        "at": start,
        "origin": None if not sent else sent[0],
    }


def screen(d, m, rec):
    template = d["calibration"][m]
    require(
        set(template) == {"blank", "wrong", "exact"}
        and len(set(template.values())) == 3
    )
    require(all(len(bytes.fromhex(v)) == 32 for v in template.values()))
    frames = decode(d["frames"][m])
    require(
        frames[0][0] < 0
        and frames[-1][0] > d["limit"] - 400
        and frames[0][1] == frames[-1][1] == "blank"
    )
    gaps = [b[0] - a[0] for a, b in pairwise(frames)]
    require(
        0 < min(gaps) <= max(gaps) <= 100
        and all(s in ("exact", "blank") for _, s in frames)
    )
    hits = [ms + d["epoch"] for ms, s in frames if s == "exact"]
    require(bool(hits) == (rec["at"] is not None))
    result = {
        "valid": False,
        "wrong": False,
        "visible_ms": 0,
        "tail": 0,
        "gap": max(gaps),
        "left": None,
    }
    if hits:
        require(rec["at"] <= hits[0] <= hits[-1] <= d["lanes"][m]["closed"][0][1] + 150)
        require(
            not any(
                s == "blank" and hits[0] < ms + d["epoch"] < hits[-1]
                for ms, s in frames
            )
        )
        valid = rec["origin"] == "new"
        end = next(
            step
            for step in d["steps"]
            if step["action"] == "close" or (not valid and step["action"] == "clear")
        )
        result["wrong"] = not valid
        if valid:
            new = next(r for r in d["steps"] if r["action"] == "new")
            require(new["confirmed"] <= hits[0] < end["began"])
            result["left"] = end["began"] - hits[0]
            result["visible_ms"] = max(v for v in hits if v < end["began"]) - hits[0]
            result["valid"] = result["visible_ms"] >= 3000
        result["tail"] = max(0, hits[-1] - end["saved"])
    return result


def verify(d, case):
    steps = check_shop(d, case)
    require(all(set(d[k]) == set(t.MODES) for k in ("lanes", "frames", "calibration")))
    out = {}
    for m in t.MODES:
        r = device(d, steps, m)
        out[m] = r | screen(d, m, r)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=t.CASES)
    parser.add_argument("--accept", action="store_true")
    args = parser.parse_args()
    raw = t.path(args.case, args.accept).read_bytes()
    result = verify(json.loads(raw), args.case)
    if args.accept:
        t.path(args.case).write_bytes(raw)
    for m, r in result.items():
        print(m, r["requests"], r["origin"], r["visible_ms"], r["tail"])
