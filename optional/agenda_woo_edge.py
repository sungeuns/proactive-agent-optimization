"""Force a genuine Woo scheduled boundary between totals and display, without seller edits."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor

from tools.sale_times import require

from . import agenda_woo as lab

REPORT = lab.REPORT.with_name("agenda-woo-edge.json")


def measure():
    cases = []
    with lab.store() as (ask, ids), ThreadPoolExecutor(max_workers=3) as pool:
        for i, case in enumerate(("never", "native")):
            pid = ids[case]
            t = lab.now() // 1000 + 7
            e = t + 7
            plan = ask("agenda_woo", op="plan", items={case: [pid, t, e]})[case]
            rows = {}
            for key, target in (("open", t), ("close", e + 1)):
                lab.wait(target * 1000 - 2700)
                order = ("before", "cross", "after")[:: (1 if not i else -1)]
                pending = {
                    k: pool.submit(
                        ask,
                        "agenda_woo",
                        op="probe",
                        id=pid,
                        mode="plain",
                        steps=["cart", "public"],
                        gate=target * 1000
                        + (250 if k == "after" else (-700 if key == "open" else -1500)),
                        barrier=target * 1000 + 35 if k == "cross" else 0,
                    )
                    for k in order
                }
                rows[key] = {k: q.result() for k, q in pending.items()}
                print(
                    case,
                    key,
                    [r["items"][0]["data"] for r in rows[key].values()],
                    flush=True,
                )
            cases.append({"plan": plan, "rows": rows})
        return {
            "version": ask("versions"),
            "orders": ask("orders")["count"],
            "cases": cases,
        }


def grade(data):
    require(data["version"]["woocommerce"] == "11.4.1" and data["orders"] == 0)
    cases = data["cases"]
    require(len(cases) == 2 and cases[0]["plan"]["id"] != cases[1]["plan"]["id"])
    durations = {"open": [], "close": []}
    disagreements = controls = 0
    for index, case in enumerate(cases):
        plan = case["plan"]
        raw = plan["raw"]
        t = raw["from"]
        e = t + 7
        require(raw == lab.state(t, e) and plan["at"] < t * 1000)
        require(plan["jobs"]["start"][1] == t and plan["jobs"]["end"][1] == e)
        require(tuple(case["rows"]) == ("open", "close"))
        for edge, rows in case["rows"].items():
            boundary = (t if edge == "open" else e + 1) * 1000
            before, after = (
                (lab.REGULAR, lab.SALE) if edge == "open" else (lab.SALE, lab.REGULAR)
            )
            require(
                tuple(rows) == ("before", "cross", "after")[:: (1 if not index else -1)]
            )
            for key, q in rows.items():
                require(
                    q["id"] == plan["id"]
                    and q["events"] == []
                    and q["pending"] == plan["jobs"]
                )
                require(q["before"] == raw and q["mode"] == "plain")
                require([i["step"] for i in q["items"]] == ["cart", "public"])
                cart, public = q["items"]
                require(cart["after"] == public["after"] == raw)
                c = cart["data"]
                b = c["barrier"]
                require(
                    q["ready"]
                    <= q["began"]
                    <= cart["at"]
                    <= b["began"]
                    <= b["left"]
                    <= cart["done"]
                    <= public["at"]
                    <= public["done"]
                    <= q["done"]
                )
                if key == "cross":
                    require(b["began"] < boundary <= b["left"])
                    durations[edge].append(b["left"] - b["began"])
                    disagreements += int(c["display"] != c["unit"])
                else:
                    require(
                        (q["done"] < boundary)
                        if key == "before"
                        else q["began"] >= boundary
                    )
                    controls += int(c["display"] == c["unit"])
                line = before if key != "after" else after
                display = before if key == "before" else after
                require(c["display"] == display and c["unit"] == b["line"] == line)
                require(c["shipping"] == 2500 and c["total"] == line + 2500)
                require(
                    set(cart["trace"])
                    == {f"{lab.REGULAR}->{value}" for value in (line, display)}
                )
                require(all(type(v) is int and v > 0 for v in cart["trace"].values()))
                require(lab.verify_read(public, raw, "plain") == display)
    return {
        "crossed_different": disagreements,
        "controls_agree": controls,
        "wait_ms": durations,
    }


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--measure", action="store_true")
    if cli.parse_args().measure:
        data = measure()
        grade(data)
        REPORT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(json.dumps(grade(json.loads(REPORT.read_bytes())), indent=2))
