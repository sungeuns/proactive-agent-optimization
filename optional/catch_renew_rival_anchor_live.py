"""Same private devices and HTTP work. Add one server clock value to the quote."""

import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from . import catch_renew_rival_live as old
from .catch_renew_rival_live import http, need, tick

LANES = [
    (f, p, 100000) for f in ("html", "json") for p in ("raw", "guard", "stamp", "drift")
] + [("json", "drift", 99000), ("json", "drift", 101000)]
ORIGINAL = old.page
CALL = http.run_one


def publication(fmt, policy, rev, views, panels, case):
    shifted = [
        [[x + drift, y + drift, p] for x, y, p in arr]
        for drift, arr in zip((250, -250), panels, strict=True)
    ]
    return ORIGINAL(fmt, "all", rev, views, shifted, case)


def request(*args):
    start = tick()
    result = CALL(*args)
    end = tick()
    result["bill"].update(opened=start, closed=end)
    need("serverMs" in result["bill"])
    return result


def php():
    src = http.EDGE.read_text()
    marker = "    unset($result['started'],$result['finished']);"
    need(src.count(marker) == 1)
    return src.replace(
        marker,
        marker
        + "\n    $result['serverMs']=shelf_now()+($input['sku']==='OW-A'?250:-250);",
    )


def main():
    need(sys.argv[1:] == ["anchor"] and Path.cwd() == Path("/lab"))
    with tempfile.TemporaryDirectory() as d:
        file = Path(d) / "stamp.php"
        file.write_text(php())
        with (
            patch.object(http, "EDGE", file),
            patch.object(old, "LANES", LANES),
            patch.object(http, "run_one", request),
            patch.object(old, "page", publication),
        ):
            old.main("first")


if __name__ == "__main__":
    main()
