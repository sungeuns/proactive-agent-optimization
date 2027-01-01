"""Get two small raw public responses from an isolated Store API fixture."""

import json

from tools.variants import require
from tools.woo_sizes import FIELDS, project

from ..fresh_panel import PLAN, ROOT, data
from .fresh_store import lab


def capture():
    with lab() as ask:
        ask("seed", items=[], before_coupon=True)
        p = ask("fresh", op="create")
        spec = {
            "group": "SIZE",
            "parent": p["parent"],
            "bindings": [
                {"id": i, "sku": s, "size": s[5:]} for s, i in p["ids"].items()
            ],
        }
        history = data(PLAN[13])
        replies = []
        for image in history:
            require(ask("fresh", op="apply", records=[image]) == [image])
            result = ask("fresh", op="export", fields=FIELDS)
            require(result["total"] == 24 and result["pages"] == 1)
            require(
                project(result["body"], spec, result["total"], result["pages"])
                == image["items"]
            )
            replies.append(result["body"])
        require(ask("orders") == {"count": 0})
    return spec, replies


if __name__ == "__main__":
    spec, responses = capture()
    require(
        spec == json.loads((ROOT / "examples/option-updates/roster.json").read_bytes())
    )
    for key, doc in zip(
        ("before", "after"), (responses[0], responses[-1]), strict=True
    ):
        require(
            json.loads(
                (ROOT / ("examples/option-updates/" + key + ".json")).read_bytes()
            )
            == doc
        )
    print("Verified all", len(responses), "local group snapshots")
