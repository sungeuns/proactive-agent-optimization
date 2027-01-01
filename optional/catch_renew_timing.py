"""Count timing-specific cart work and replay the independently observed screens."""

import json

from . import catch_renew_promise as prior

ROOT, need, sha = prior.ROOT, prior.need, prior.sha
PIN = "d0d02ee97f582be6089a661fe406afcee724dc67d1e3a5b2d7006378fbf90dff"
OUT = prior.OUT.with_name("catch-renew-timing.json")
SCENES = ("missing", "steady", "short", "unchanged", "honored", "breach", "later")
MODES = ("early", "strict", "fallback", "late")


def sources():
    names = [
        "optional/catch_renew_timing_run.sh",
        "optional/catch_renew_timing_live.py",
        "research/catch-renew-timing-plan.ko.md",
    ]
    return {**prior.sources(), **{k: sha((ROOT / k).read_bytes()) for k in names}}


def capture(folders):
    (folder,) = folders
    d = json.loads((folder / "trial.json").read_bytes())
    for case, scene in zip(d["cases"], SCENES, strict=True):
        need(case == json.loads((folder / (scene + ".json")).read_bytes()))
    return {"inputs": sources(), "main": d}


class Rules:
    @staticmethod
    def check_timing(c, scene, rows, early, through):
        cart = c["later"]
        need(prior.total(cart, early) == 100000 + early)
        need(
            c["issued"]
            <= c["decided"]
            <= cart["begin"]
            <= cart["finish"]
            <= c["dispatch"]
        )
        if early:
            need(c["issued"] <= c["edits"][-1][0] <= rows[-1][1] <= c["decided"])
            need((rows[-1][1] < through) == (scene == "breach"))
        if scene in ("short", "unchanged"):
            need(c["decided"] >= through)
        if scene == "later":
            need(cart["finish"] <= c["edits"][-1][0] <= rows[-1][1] <= c["dispatch"])

    @staticmethod
    def select(i, j, c, x, through, expected):
        mode = MODES[(i + j) % 4]
        need(x["mode"] == mode)
        enough = expected is not None and through - c["decided"] >= 1800
        extra = mode == "fallback" and not enough
        chosen = c["later"] if extra or mode == "late" else c["cart"]
        ok = chosen["cart"][3] <= 100000
        need(
            x["checked"] == chosen["finish"]
            and x["quote"] == ("ready" if ok else "skip")
        )
        show = ok and (mode != "strict" or enough)
        return (
            {"mode": mode, "carts": 1 + extra},
            show,
            mode in ("strict", "fallback") and enough,
        )


def audit(record):
    need(record["inputs"] == sources())
    return prior.check(record["main"], SCENES, Rules)


def verified():
    data = OUT.read_bytes()
    need(sha(data) == PIN)
    return audit(json.loads(data))


def summary(rows):
    report = {}
    for mode in MODES:
        group = [r for r in rows if r["mode"] == mode]
        count = {r["scene"]: r["carts"] for r in group}
        need(len(group) == 2 * len(count) == 2 * len(SCENES))
        report[mode] = {
            k: sum(r[k] for r in group)
            for k in ("correct", "stale", "skipped", "avoided")
        }
        report[mode]["carts"] = sum(count.values())
    return report


if __name__ == "__main__":
    print(summary(verified()))
