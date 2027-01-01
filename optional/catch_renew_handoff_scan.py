"""New read-only interpreter. No expected revision, device state or active process."""

import json
import sys
from pathlib import Path

from tools.offerwatch_renew_handoff_relay import latest


def scan(path):
    return {
        "reopen": latest(path, ("queue", "both")),
        "guard": latest(path, ("queue", "both", "direct")),
    }


if __name__ == "__main__":
    print(json.dumps(scan(Path(sys.argv[1]))))
