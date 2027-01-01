"""Pair live schedules, independent prices and clocked screen traces before counting hits."""

import argparse
import hashlib
import json
import zipfile

from tools import launch_agent as client
from tools.sale_times import require

from . import agenda_check as original
from . import launch_live as lab
from .counter_check import traffic
from .cutoff_check import HIGH, LOW

REPORT = lab.ROOT / "results/launch-live.json"
CONTROL_CASES = {k: lab.CASES[k] for k in ("short", "delay", "cancel", "above")} | {
    "wide": ((4, 17), (4, 17), 4, 8),
    "late": ((10, 18), (10, 18), 10, 6),
}
CONTROL_SHA = "91e8298b9252c4926127abc46ef8f6b36408adaf2d6fac7e6bdde78c596340b7"


def digest(body):
    return hashlib.sha256(body).hexdigest()


def package(revised):
    if revised:
        return digest(lab.kit.package())
    with zipfile.ZipFile(lab.RAW / "launch-control.zip") as z:
        require(z.testzip() is None and digest(z.read(lab.kit.ZIP.name)) == CONTROL_SHA)
    return CONTROL_SHA


def load(case, revised):
    return json.loads(
        (
            lab.RAW / ("launch-" + ("revised-" if revised else "") + case + ".json")
        ).read_bytes()
    )


def schedule(data, files, span, grant, price, rerun):
    start, end = span
    (row,) = data["admin"]
    (product,) = data["products"]
    attrs = product["productAttributes"]
    require((row["id"], row["sku"], product["offerId"]) == (11, "LEAD-B", "gla_11"))
    require(
        row["permalink"]
        == attrs["link"]
        == "https://offerwatch.invalid/?product=example-lead-b"
    )
    require(
        row["sale_price"] == str(price)
        and attrs["salePrice"]
        == {"amountMicros": str(price * 10**6), "currencyCode": "KRW"}
    )
    for tail, key, when in (("from", "startTime", start), ("to", "endTime", end)):
        require(
            client.seconds(row["date_on_sale_" + tail + "_gmt"] + "Z")
            == client.seconds(attrs["salePriceEffectiveDate"][key])
            == when
        )
    created = client.seconds(data["at"])
    expect = {
        "format": "offerwatch-starts-1",
        "origin": lab.c.LAB,
        "created": created,
        "checks": [[start, [[11, "LEAD-B"]]]],
    }
    require(set(files) == {"json", "html"})
    require(json.loads(files["json"]) == client.parse_html(files["html"]) == expect)
    for value in files.values():
        require(client.match(value.encode(), grant, created) == start)
    if rerun:
        require(lab.make(data) == files)
    return created


def check(case, revised, row, sha, rerun=False):
    planned, actual, job, cadence = (lab.CASES if revised else CONTROL_CASES)[case]
    q = row["epoch"]
    require(q % 1000 == 0 and row["kit"] == sha)

    def ts(n):
        return q + 1000 * n

    def times(window):
        return [ts(s) // 1000 for s in window] if window else []

    price = 97501 if case == "above" else 97500
    grant = lab.lab.policy(q, "regular") | {"reads": 2, "cadence": cadence}
    modes = lab.MODES if revised else lab.CONTROL
    require(set(row["lanes"]) == set(modes) and len(row["calibration"]) == len(modes))
    for digests in row["calibration"]:
        require(
            set(digests) == {"blank", "exact", "wrong"}
            and len(set(digests.values())) == 3
        )
        require(all(len(s) == 64 and int(s, 16) > 0 for s in digests.values()))
    first = row["first"]
    require(first["before"] < first["completed"] < q)
    require(
        first["result"] == {"jobs": times(planned), "regular": 111000}
        and row["initial"] == HIGH
    )
    peek = row["preview"]
    require(
        peek["hint"] is None
        and lab.lab.price_block(peek["html"])
        == {"unit": 111000, "sale": False, "check_at": None}
    )
    require(
        all(
            peek["prices"][key] == "111000"
            for key in ("sale_price", "regular_price", "price")
        )
    )
    created = schedule(row["pair"], row["files"], times(planned), grant, price, rerun)
    require(first["completed"] // 1000 <= created < q // 1000)
    change = actual != planned
    require(("edit" in row) == change)
    if change:
        edit = row["edit"]
        require(ts(2) <= edit["before"] < edit["completed"] < ts(3))
        require(edit["result"] == {"jobs": times(actual), "regular": 111000})
    prepared = bool(revised and actual and change)
    delivered = prepared and case != "lost"
    require(
        ("new_files" in row) == ("new_pair" in row) == prepared
        and ("provided" in row) == delivered
    )
    if prepared:
        stamp = schedule(
            row["new_pair"], row["new_files"], times(actual), grant, price, rerun
        )
        require(edit["completed"] // 1000 <= stamp < times(actual)[0])
        if delivered:
            require(max(stamp * 1000, edit["completed"]) <= row["provided"] < ts(4))
    after = row["after"]
    require(
        after["before"] < after["completed"] <= row["finish"]
        and after["result"] == HIGH
    )
    interval = None
    if actual:
        start, end = map(ts, actual)
        interval = (start, end, price)
        for key, at, old, new in (
            ("start", ts(job), 111000, price),
            ("end", end, price, 111000),
        ):
            change_job = row[key]
            require(at <= change_job["before"] < change_job["completed"] < at + 1000)
            require(
                change_job["result"]
                == {
                    "edge": key,
                    "due": at // 1000,
                    "saved": new,
                    "was": old,
                    "updates": 1,
                    "signals": [],
                }
            )
        for key in ("active", "last"):
            cart = row[key]
            require(start <= cart["before"] < cart["completed"] < end)
            require(cart["result"] == LOW | {"unit": price, "total": price + 2500})
        require(
            row["active"]["completed"] < row["last"]["before"]
            and row["last"]["before"] >= end - 2000
        )
        require(after["before"] >= end + 1000)
    else:
        require(
            not {"active", "last", "start", "end"}.intersection(row)
            and after["before"] >= ts(8)
        )
    result = {}
    for mode, lane in row["lanes"].items():
        scheduled = mode not in ("html", "regular")
        corrected = delivered and mode.startswith("revised_")
        require(("revision" in lane) == corrected)
        grant_time = lane["begin"]["next"]
        require(q <= grant_time < ts(1) and lane["begin"]["state"] == "armed")
        due = grant_time
        public = private = spent = 0
        checks = lane["checks"]
        require(len(checks) == 2)
        for i, response in enumerate(checks):
            if i and corrected:
                revision = lane["revision"]
                require(
                    row["provided"] <= revision["before"] < revision["completed"] < due
                )
                due = ts(actual[0] + 1)
                require(
                    revision["completed"] < due
                    and revision["result"]
                    == {
                        "state": "revised",
                        "next": due,
                        "reads": 1,
                        "spent": 0,
                        "alerts": [],
                    }
                )
            stamp = response["at"]
            require(
                0 <= stamp - due < 1000
                and response["reads"] == i + 1
                and not response["hide"]
            )
            traffic(response["public"], stamp, row["finish"], [200])
            a, b, _, n = response["public"][0]
            if not i:
                require(b < ts(2))
            public += n
            on = bool(actual and start <= a < end)
            if actual:
                require(
                    (on and row["start"]["completed"] <= a <= b < end)
                    or (not on and (b < start or a >= row["end"]["completed"]))
                )
            hint = times(planned)[0] if scheduled and i == 0 else None
            require(
                response["page"]
                == {"unit": price if on else 111000, "sale": on, "check_at": hint}
            )
            due = lab.a.plan(grant, stamp, i + 1, hint)
            require(response["next"] == due)
            if on and price == 97500:
                require(i and response["values"] == [97500, 2500, 0, 100000])
                traffic(response["private"], b, response["checked"], [200, 200, 201])
                lab.a.valid(
                    response["proof"],
                    grant,
                    response["private"][-1][0],
                    response["checked"],
                )
                proof = response["proof"]
                require(
                    [proof["start"], proof["end"]] == times(actual)
                    and proof["unit"] == price
                )
                private += sum(item[-1] for item in response["private"])
                spent += 1
                enough = response["checked"] + lab.a.MINIMUM <= end - 1000
                require(
                    response["state"] == ("checked" if enough else "short")
                    and len(response["alerts"]) == int(enough)
                )
            else:
                require(not response["alerts"] and not response["private"])
                require(
                    response["state"]
                    == ("above" if on else "planned" if hint else "regular")
                )
            require(response["spent"] == spent)
        duration, gap, margin = original.verify_screen(lane, row, interval, checks[-1])
        fmt = "html" if mode in ("same", "sentence", "revised_html") else "json"
        files = ([row["files"]] if scheduled else []) + (
            [row["new_files"]] if corrected else []
        )
        result[mode] = {
            "eligible": bool(actual and price == 97500),
            "hit": duration > 0,
            "visible_ms": duration,
            "max_frame_gap_ms": gap,
            "left_ms": margin,
            "files": len(files),
            "file_bytes": sum(len(f[fmt].encode()) for f in files),
            "reads": len(checks),
            "carts": spent,
            "requests": len(checks) + 3 * spent,
            "body_bytes": public + private,
            "second_ms": checks[1]["at"] - q,
            "revision": corrected,
        }
    return result


def repeat(rerun=False):
    """Do not execute archived code. Check both implementation scope and original traces."""
    with zipfile.ZipFile(lab.RAW / "launch-repeat.zip") as z:
        require(z.testzip() is None)
        sha = digest(z.read(lab.kit.ZIP.name))
        require(
            sha == "4666d7e43e5c3c8565aef6d6cda35888b8ae01985c7893f9ff21558f1e9ed974"
        )

        def without_demo(raw):
            return raw.split(b"def demo():")[0] + raw.split(b"def main():")[1]

        require(
            without_demo(z.read("tools/launch_agent.py"))
            == without_demo((lab.ROOT / "tools/launch_agent.py").read_bytes())
        )
        require(
            z.read("tools/launch.js") == (lab.ROOT / "tools/launch.js").read_bytes()
        )
        return {
            "kit": sha,
            "cases": {
                case: check(
                    case,
                    True,
                    json.loads(z.read("launch-revised-" + case + ".json")),
                    sha,
                    rerun,
                )
                for case in lab.CASES
            },
        }


def report(rerun=False):
    outputs = {}
    for revised in (False, True):
        sha = package(revised)
        data = {
            case: check(case, revised, load(case, revised), sha, rerun)
            for case in (lab.CASES if revised else CONTROL_CASES)
        }
        totals = {}
        for mode in lab.MODES if revised else lab.CONTROL:
            totals[mode] = {
                k: sum(v[mode][k] for v in data.values())
                for k in (
                    "eligible",
                    "hit",
                    "reads",
                    "files",
                    "file_bytes",
                    "carts",
                    "requests",
                    "body_bytes",
                    "revision",
                )
            }
        outputs["revised" if revised else "first"] = {
            "kit": sha,
            "totals": totals,
            "cases": data,
        }
    outputs["repeat"] = repeat(rerun)
    return outputs


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--write", action="store_true")
    p.add_argument("--replay", action="store_true")
    opts = p.parse_args()
    data = report(opts.replay)
    if opts.write:
        REPORT.write_text(json.dumps(data, indent=2) + "\n")
    require(json.loads(REPORT.read_bytes()) == data)
    for key, values in data.items():
        print(key, values.get("totals", "replayed 30 prior paths"))
