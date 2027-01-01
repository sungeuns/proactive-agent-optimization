"""New pair. Only change the decision when one postage amount was published."""

import sys
from unittest.mock import patch

from . import catch_renew_outbid_live as base

LANES = [
    (f, p, 0)
    for f in ("html", "json")
    for p in ("incumbent", "try-incumbent", "challenger", "try-challenger", "both")
]
page = base.page


def render(fmt, policy, *args):
    return page(fmt, policy.removeprefix("try-"), *args)


if __name__ == "__main__":
    base.need(sys.argv[1:] == ["choice"])
    with patch.object(base, "LANES", LANES), patch.object(base, "page", render):
        base.main("first")
