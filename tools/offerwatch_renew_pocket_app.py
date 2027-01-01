"""Single-file pilot. Source input always comes from the local operator."""

import sys

from tools import offerwatch_renew_pocket as watch


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if not args or args[0] != "publish":
        return watch.main(args)
    try:
        watch.need(len(args) == 2)
        doc = watch.postage.publish(watch.load(args[1]))
        print(watch.p.pack(doc))
    except (OSError, TypeError, ValueError):
        print(watch.p.pack({"status": "hold"}))
        return 2
    return 0
