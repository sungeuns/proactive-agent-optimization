"""Secondary measurement after seeing the main cart experiment. Synthetic KR guests only."""

import json
import sys

from tools import offerwatch_catch_fare as fare

from . import catch_renew_cart as study

public = study.public
wire = public.wire
exact, need = study.exact, study.need
PLAN = study.PLAN.with_name("catch-renew-cart-hint-plan.ko.md")
OUT = study.OUT.with_name("catch-renew-cart-hint.json")
TEMP = study.TEMP.with_name("hints.json")
PLAN_SHA = "8db5a154b07fa074d059a1e8696ef6fee35a458c65d809d4073fef91f2243c6c"
PIN = "c9c6cfb147c40487beae61e69457a6b227df2b392e42762a77676a8e603a354d"


def unpack(body, sample, scope):
    sign, raw, hints = json.loads(body)
    need(sign == "kr-single-1" and type(hints) is list)
    msg = public.lab.digest.encode(raw)
    public.lab.digest.restore(msg, store=public.lab.STORE, sample=sample)
    names = [row[0] for row in raw[4]]
    exact(len(names), len(hints))
    return msg, {
        name: value if scope is True else None
        for name, value in zip(names, hints, strict=True)
    }


def scenarios(live):
    import contextlib

    all_tasks, totals, versions = study.inputs()
    tasks = iter(all_tasks)
    selected = []
    summary = []
    with contextlib.ExitStack() as stack:
        if live:
            ctx = stack.enter_context(wire.tls())
        for doc in json.loads(public.lab.OUTPUT.read_bytes()):
            views = list(public.review.grade.read_views(doc).values())[3:]
            meta = {"case": doc["case"], "sizes": []}
            with contextlib.ExitStack() as case:
                if live:
                    site = case.enter_context(wire.origin(ctx))
                    guest = site.connect()
                for step, ((msg, sample), view) in enumerate(
                    zip(public.steps(doc), views, strict=True)
                ):
                    offers = fare.snapshot(doc["ids"], view.raw)
                    packet = json.loads(msg)
                    hints = [offers[row[0]]["fee"] for row in packet[4]]
                    body = public.lab.digest.encode(["kr-single-1", packet, hints])
                    meta["sizes"].append(
                        [len(wire.packed(msg)), len(wire.packed(body))]
                    )
                    if live:
                        site.update(body)
                        got = guest.get()
                        need(got == body)
                        body = got
                    parsed, fees = unpack(body, sample, True)
                    need(parsed == msg)
                    prices = {p[0]: p[2] for p in sample[2]}
                    for i, watch in enumerate(public.profiles(doc["t"], 100)):
                        for sku in public.choices(parsed, sample, watch, doc["t"])[
                            "check"
                        ]:
                            keep = study.keep(prices[sku], watch[sku][1], fees[sku])
                            item = next(tasks)
                            exact(item[:5], [doc["case"], step, i, sku, prices[sku]])
                            if keep:
                                selected.append(item)
                            else:
                                need(item[6] > watch[sku][1])
                if live:
                    meta["traffic"] = site.finish()
            summary.append(meta)
    need(next(tasks, None) is None and len(selected) == 168)
    return (selected, totals, versions), summary


def validate(result):
    need(PLAN_SHA == study.sha(PLAN.read_bytes()))
    exact(result["plan"], PLAN_SHA)
    exact(result["baseline"], study.PIN)
    expected, meta = scenarios(False)
    size = 0
    for reference, store in zip(meta, result["public"], strict=True):
        exact(reference, {k: v for k, v in store.items() if k != "traffic"})
        stats = store["traffic"]
        exact([stats[k] for k in ("check", "connections", "revision")], [3, 1, 0])
        need(stats["rx"] > 0 and stats["tx"] > sum(p[1] for p in store["sizes"]))
        exact(stats["bytes"], stats["rx"] + stats["tx"])
        size += stats["bytes"]
    private = study.validate(result["private"], expected)[100]
    before = study.read()[100]["combined"]["shared"][0]
    return {
        "public": size,
        "private": private["tls"],
        "connections": private["connections"],
        "before": before,
        "after": size + private["tls"],
    }


def main(args):
    if args == ["--measure"]:
        need(not TEMP.exists() and PLAN_SHA == study.sha(PLAN.read_bytes()))
        study.read()
        (selected, _, _), meta = scenarios(True)
        data = {
            "plan": PLAN_SHA,
            "baseline": study.PIN,
            "public": meta,
            "private": study.measure(selected),
        }
        with TEMP.open("xb") as f:
            f.write(public.run.w.encode(data).encode())
        print(validate(data))
    else:
        need(args in ([], ["--assemble"]))
        data = (TEMP if args else OUT).read_bytes()
        need(study.sha(data) == PIN)
        print(validate(json.loads(data)))
        if args:
            with OUT.open("xb") as f:
                f.write(data)


if __name__ == "__main__":
    main(sys.argv[1:])
