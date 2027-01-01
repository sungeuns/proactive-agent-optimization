"""Read three owner-controlled, frozen lab files. Write only a new private folder."""

import json
import os
import sys
from pathlib import Path

from optional.catch_renew_encore_woo_split import panel, split


def main(args):
    if len(args) != 4:
        raise ValueError
    before, after, archive, folder = [Path(v).absolute() for v in args]
    data = split(*(panel.regular(p) for p in (before, after, archive)))
    panel.need(folder == folder.resolve() and not folder.exists())
    folder.mkdir(mode=0o700)
    names = ("kept.csv", "fresh.csv", "history.csv")
    totals = {}
    for name, raw in zip(names, data, strict=True):
        if raw:
            with (folder / name).open("xb") as f:
                f.write(raw)
        totals[name] = len(raw.splitlines()) - 1 if raw else 0
    print(json.dumps(totals, sort_keys=True))


if __name__ == "__main__":
    os.umask(0o077)
    try:
        main(sys.argv[1:])
    except (OSError, ValueError, RuntimeError, IndexError):
        sys.exit("hold")
