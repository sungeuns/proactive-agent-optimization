"""Additional shops with a two-visit schedule chosen after all windows were known."""

import sys

from . import catch_renew_reopen_retry_live as lab


def run(rep):
    # This entrypoint executes once in its own temporary store and interpreter.
    lab.SHIFTED = {"best": (450, 3250)}
    lab.SCENES = {
        k: v for k, v in lab.SCENES.items() if k not in ("repeat", "missing", "revoked")
    }
    lab.run(rep, True)


if __name__ == "__main__":
    run(int(sys.argv[1]))
