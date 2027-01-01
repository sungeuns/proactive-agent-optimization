"""Repeat the pre-approved offline sample. CLI arguments select the seller converter."""

import json
import sys
import zipfile
from pathlib import Path

from tools import promo_import, resend

EX = "examples/promotions/"


def replay(fetch):
    def sample(name):
        return json.loads(fetch(EX + name + ".json"))

    permit, local = sample("permit"), sample("local")
    campaign = local["campaign"]
    # The seller checks a live, approved snapshot at publication. Recheck at resume.
    at = local["resume"]
    before, after = (
        promo_import.convert(permit, sample(k), at) for k in ("before", "after")
    )
    first = resend.render(campaign, 1, before)
    edited = resend.revise(resend.parse(first), after)
    original, revised = resend.parse(first), resend.parse(edited)
    initial = resend.plan(local, at, [original])
    next_plan = resend.plan(local, at, [revised, original, revised])
    if after != sample("seller") or next_plan["revision"] != 2:
        raise ValueError("Unexpected sample")
    return {"offline": True, "before": initial, "after": next_plan}


def main():
    if sys.argv[1:]:
        promo_import.main()
        return
    if zipfile.is_zipfile(sys.argv[0]):
        with zipfile.ZipFile(sys.argv[0]) as archive:
            result = replay(archive.read)
    else:
        here = Path(__file__).resolve()
        root = here.parent if here.name == "__main__.py" else here.parents[1]
        result = replay(lambda name: (root / name).read_bytes())
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
