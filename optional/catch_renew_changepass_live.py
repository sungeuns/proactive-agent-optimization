"""Meter publication, independent head reads and calibrated delivery in the private lab."""

import sys
from itertools import product
from pathlib import Path
from unittest.mock import patch

from tools import offerwatch_renew_changepass as cp
from tools import offerwatch_renew_changepass_patch as delta

from . import catch_renew_wave_cases as plan
from . import catch_renew_wave_live as live
from .catch_renew_wave_live import MS, NS, need, query, sleep_until, stamp

SCENES = ("quiet", "few", "all", "gap", "lag", "blind")
METHODS = ("old", "cart", "full", "board", "bits", "patch")
FORMATS = ("html", "json")
SKUS = list(plan.SKUS)


def read(ctx, name, **args):
    trace = []
    begin = NS()
    status, result = live.lab.request(
        ctx[2], ctx[3], {}, trace, 0, "lab-quote", {"cp": name, **args}
    )
    end = NS()
    need(status == 200)
    return {
        "policy": name,
        "start": begin,
        "end": end,
        "result": result,
        "trace": trace,
    }


def bench(ctx, rep, smoke):
    out = {}
    for phase in ("plain", "risk")[:: -1 if rep else 1]:
        sale = ctx[0]("shelf", op="clock", **plan.settings(phase, 30))
        keys = SKUS[:: -1 if rep else 1]
        full = query(ctx, "full", keys)[0]
        if smoke:
            keys = keys[:8]
        carts = [query(ctx, "cart", [k])[0] for k in keys]
        need(stamp() < sale["base"] * 1000 + 30000)
        out[phase] = {"sale": sale, "full": full, "carts": carts}
    return out


def observe(desks, start):
    frames = []
    for n in range(64):
        sleep_until(start + n * 25 * MS)
        frames.append([[NS(), s.state()] for s in desks])
    return frames


def attempt(ctx, desks, pool, rep, scene, fmt, method, sale, base):
    board, ends, size = plan.feed.read(sale, fmt, True)
    initial = {item["sku"]: item["price"] for item in board["items"]}
    need(set(ends.values()) == {base["until"]})
    order = SKUS[:: -1 if rep else 1]
    pub = read(ctx, "blind" if scene == "blind" else "next")
    need(all(s.state() == "blank" for s in desks))
    start = NS() + 30 * MS
    cutoff = start + 700 * MS
    images = pool.submit(observe, desks, start)
    calls = []
    answers = {}
    sent = {}
    why = None
    faces = dict(zip(plan.FACES, desks, strict=True))

    def apply(values):
        when = NS()
        if when >= cutoff:
            return
        for k, v in values.items():
            need(k not in answers)
            answers[k] = [when, v]
        for k, v in values.items():
            if k in faces and v is not None and v <= 100000:
                need(v == initial[k])
                t = NS()
                if t >= cutoff:
                    break
                tag = faces[k].send(k, 750)
                sent[k] = [t, NS(), tag]

    def check_carts(keys):
        for k in keys:
            if NS() >= cutoff:
                break
            request, values = query(ctx, "cart", [k])
            calls.append(request)
            apply(values)

    def full():
        req, values = query(ctx, "full", order)
        calls.append(req)
        apply(values)

    sleep_until(start)
    if method == "cart":
        check_carts(order)
    elif method == "full":
        full()
    elif method == "old":
        apply(initial)
    else:
        q = read(ctx, "head")
        obj = read(ctx, method, prior=scene == "lag")
        calls.extend([q, obj])
        head = q["result"]
        reply = obj["result"]
        if method == "bits":
            decision = cp.plan(
                {"watch": order, "base": base, "head": head, "signal": reply}
            )
            why = decision["why"]
            if why == "fallback":
                full()
            else:
                apply({k: initial[k] for k in decision["reuse"]})
                check_carts(decision["verify"])
        else:
            values = delta.amounts(
                base, head, order, initial, reply, now=stamp(), full=method == "board"
            )
            why = "fallback" if values is None else "matched"
            if values is None:
                full()
            else:
                apply(values)
    finish = NS()
    frames = images.result()
    need(all(s.state() == "blank" for s in desks))
    need(stamp() < base["until"])
    print(
        scene,
        fmt,
        method,
        len(answers),
        len(sent),
        why,
        (finish - start) // MS,
        file=sys.stderr,
        flush=True,
    )
    return {
        "publish": pub,
        "format": fmt,
        "method": method,
        "size": size,
        "start": start,
        "calls": calls,
        "answers": answers,
        "sent": sent,
        "why": why,
        "finish": finish,
        "frames": frames,
    }


def case(ctx, desks, pool, scene, rep):
    ask = ctx[0]
    sale = ask("shelf", op="clock", **plan.settings("plain", 30))
    until = (sale["base"] + 30) * 1000
    initial = read(ctx, "start", scope="cp-" + scene, until=until)
    base = {**initial["result"], "skus": SKUS, "until": until}
    changed = plan.settings("plain", 30)
    if scene == "all":
        changed["prices"] = dict.fromkeys(SKUS, 97000)
    elif scene != "quiet":
        changed["prices"] = {**changed["prices"], "OW-D": 97000}
    mid = ask("shelf", op="change", **changed)
    second = read(ctx, "next")
    middle = query(ctx, "full", SKUS)[0]
    final = ask(
        "shelf",
        op="change",
        **plan.settings("plain" if scene == "quiet" else "risk", 30),
    )
    third = read(ctx, {"gap": "gap", "blind": "blind"}.get(scene, "next"))
    final_values = query(ctx, "full", SKUS)[0]
    matrix = list(product(FORMATS, METHODS))[:: -1 if rep else 1]
    if sys.argv[1] == "smoke":
        matrix = matrix[:6]
    trials = [
        attempt(ctx, desks, pool, rep, scene, fmt, m, sale, base) for fmt, m in matrix
    ]
    return {
        "scene": scene,
        "sale": sale,
        "initial": initial,
        "mid": mid,
        "second": second,
        "middle": middle,
        "final": final,
        "third": third,
        "finalValues": final_values,
        "trials": trials,
    }


def main(mode):
    extra = (
        Path(__file__)
        .with_name("catch_renew_changepass.php")
        .read_text()
        .removeprefix("<?php")
    )
    original = Path.read_text

    def custom(path, *a, **kw):
        raw = original(path, *a, **kw)
        if path == live.HERE / "catch_renew_wave.php":
            return "<?php" + extra + raw.removeprefix("<?php")
        return raw

    def matrix(rep):
        return [(scene,) for scene in SCENES[:: -1 if rep else 1]]

    def trial(ctx, desks, pool, *args):
        return case(ctx, desks, pool, "few" if mode == "smoke" else args[0], args[-1])

    with (
        patch.object(Path, "read_text", custom),
        patch.object(live, "benchmark", bench),
        patch.object(live, "trial", trial),
        patch.object(plan, "matrix", matrix),
    ):
        live.main(mode)


if __name__ == "__main__":
    main(sys.argv[1])
