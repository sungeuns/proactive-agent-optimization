"""Make an offline Korean product identity exercise with a bundled extension."""

import argparse
import base64
import json

from optional import allowance
from optional import bookmark as lab
from optional import bookmark_follow as follow
from optional import bookmark_variants as variants

from . import bookmark_kit as kit
from . import coverage_plugin

PAGE = kit.ROOT / "docs/bookmark.ko.html"


def rechecks():
    """Only embed measured item/total pairs and request counts in the preview."""
    rows = json.loads(kit.read("results/measured/recheck-rank.json"))["trials"]

    def pair(value):
        if value is not None and not (
            isinstance(value, list)
            and len(value) == 2
            and all(type(x) is int for x in value)
            and 1 <= value[0] <= 12
            and 0 <= value[1] < 10**12
        ):
            raise ValueError("Invalid Recheck item or total")
        return value

    trials = []
    for row in rows:
        modes = {}
        for key in ("old", "cart", "shipping", "reuse", "late", "fresh"):
            mode = row["modes"][key]
            counts = {k: mode[k] for k in ("reads", "carts")}
            if not all(type(n) is int and n >= 0 for n in counts.values()):
                raise ValueError("Invalid Recheck request count")
            modes[key] = {"shown": pair(mode["shown"]), **counts}
        trials.append(
            {
                "name": row["name"],
                "previous": pair(row["previous"]),
                "truth": pair(row["truth"]),
                "modes": modes,
            }
        )
    return trials


def model():
    d = lab.load()
    a = allowance.load()
    cases = []
    for name in [f"step{i}" for i in range(12)] + [
        "outside",
        "free",
        "before",
        "cheaper",
        "between",
    ]:
        t = a["trials"][name]
        c = allowance.comparison(t)
        cases.append(
            {
                "key": name,
                **t["fees"],
                **c,
                "prices": [x["total"] for x in t["truth"]],
                "visible": t["screen"]["visible"]["extension"],
            }
        )
    v = variants.load()
    b = d["bulk"]
    sample = b["pages"][0]["item"]
    out = []
    for k in variants.STAGES[:-1]:
        case = v["cases"][k]
        row = case["direct"]
        out.append(
            {
                "key": k,
                "id": row["id"],
                "sku": row["sku"],
                "size": case["form"]["selected"],
                "option": row["variation"].split(": ")[-1],
                "parent": int(case["parent"]["prices"]["price"]),
                "unit": int(row["prices"]["price"]),
                "stock": row["is_in_stock"],
                "total": case["cart"]["total"],
                "shipping": case["cart"]["shipping"],
                "matched": variants.accepts(case, v["ids"]),
            }
        )
    return {
        "allowance": cases,
        "recheck": rechecks(),
        "trial": out,
        "follow": [
            {
                "key": name,
                "prior": t["prior"]["total"],
                "unit": follow.CASES[name][1],
                "total": follow.CASES[name][-1],
                "modes": [
                    {
                        "visible": t["screen"]["visible"][m],
                        "reads": sum(p["modes"][m]["reads"] for p in t["passes"]),
                        "cart": sum(
                            p["modes"][m]["cart"] is not None for p in t["passes"]
                        ),
                    }
                    for m in follow.MODES
                ],
            }
            for name, t in follow.load()["cases"].items()
        ],
        "card": sample,
        "verified": sum(len(m["response"]["review"]) for m in d["matrix"]),
        "html": sum(x["bytes"] for x in b["revisit"]),
        "api": b["known"]["bytes"],
        "after": sum(x["state"] == "cart_needed" for x in b["after"]["review"]),
    }


def render():
    def read(name):
        return kit.read("tools/" + name).decode()

    data = json.dumps(model(), ensure_ascii=False, separators=(",", ":")).replace(
        "<", "\\u003c"
    )
    ext = base64.b64encode(
        kit.archive(kit.extension(), "OfferWatch-Extension")
    ).decode()
    text = read("bookmark_ui.html")
    for key, value in {
        "DATA": data,
        "CSS": read("bookmark_ui.css"),
        "AGENT": read("bookmark.cjs"),
        "JS": read("bookmark_ui.js"),
        "ZIP": ext,
        "FILTER": read("allowance.cjs"),
        "COVERAGE": base64.b64encode(coverage_plugin.package()).decode(),
        "PLUGINS": base64.b64encode(
            kit.archive(kit.plugins(), "OfferWatch-Shipping")
        ).decode(),
    }.items():
        token = "{{" + key + "}}"
        if text.count(token) != 1:
            raise ValueError(token)
        text = text.replace(token, value)
    return text.encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = render()
    if PAGE.resolve() != PAGE or args.check and PAGE.read_bytes() != data:
        parser.exit(1, "Rebuild with python3 -B -m tools.bookmark_page\n")
    if not args.check:
        PAGE.write_bytes(data)
    print(PAGE.name, len(data), "bytes")


if __name__ == "__main__":
    main()
