"""Build a self-contained Korean replay from the pinned local observations."""

import argparse
import base64
import json

from optional import lantern_binding as binding
from optional import lantern_discovery as discovery
from optional import lantern_scope as scope
from optional import lantern_timing as lab

ROOT = lab.ROOT
PAGE = ROOT / "docs/lantern.ko.html"


def discovery_data():
    cards, _ = discovery.corpus()
    descriptions = {
        lang: {
            arm: discovery.listed(cards, lang, arm, "normal")["timing"]
            for arm in discovery.ARMS
        }
        for lang in discovery.LANG.values()
    }
    models = {}
    for model in ("main", "small", "panel"):
        choices = discovery.load(model)
        models[model] = {}
        for lang in (None, *discovery.LANG.values()):
            scores = discovery.report(choices, lang)
            models[model][lang or "all"] = {
                arm: {
                    "target": s["need"],
                    "other": s["decisions"] // len(discovery.ORDERS) - s["need"],
                    "hits": s["twice"],
                    "false": s["bad"],
                    "shortlist": s["both_top2"],
                }
                for arm, s in scores.items()
            }
    scope.audit()
    return {
        "models": models,
        "descriptions": descriptions,
        "questions": scope.rows(),
        "choices": {model: scope.load(model) for model in ("main", "small")},
        "contract": discovery.read(scope.CONTRACT)["descriptions"]["ko"],
    }


def render():
    data = lab.load()
    model = {"scores": lab.check(data), "cases": [], "discovery": discovery_data()}
    model["runs"] = [
        binding.check(trace, reverse=bool(i)) for i, trace in enumerate(binding.load())
    ]
    for t in data["trials"]:
        case = {k: t[k] for k in ("name", "expiry", "last", "view", "now")}
        case["later"] = t["slots"][1] is not None
        case["modes"] = {}
        for key in lab.MODES:
            slot = t["slots"][int(not t["now"][key])]
            display = slot and slot["display"].get(key)
            case["modes"][key] = {
                "visible": display[2] if display else 0,
                "total": display[1] if display else None,
                "cart": bool(slot and key in slot["carts"]),
            }
        model["cases"].append(case)
    model["control"] = {k: data["control"][k] for k in ("matched", "attempted", "held")}
    bundle = base64.b64encode(lab.plugin.package()).decode("ascii")

    def src(ext):
        return (ROOT / "tools" / ("lantern_ui." + ext)).read_text()

    text = src("html")
    for key, value in [
        ("CSS", src("css")),
        ("JS", src("js")),
        ("PLUGIN", bundle),
        ("DATA", json.dumps(model, separators=(",", ":")).replace("<", "\\u003c")),
    ]:
        mark = "{{" + key + "}}"
        if text.count(mark) != 1:
            raise ValueError("Missing page slot")
        text = text.replace(mark, value)
    return text.encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = render()
    if PAGE.resolve() != PAGE or args.check and PAGE.read_bytes() != content:
        parser.error("Build docs/lantern.ko.html")
    if not args.check:
        PAGE.write_bytes(content)
    print(PAGE.name, len(content), "bytes")
