"""Generate one synthetic WooCommerce mail pair for the offline reader exercise."""

import tempfile
import time
from pathlib import Path

from optional.inbox_lab import lab
from pao.core import require

from .inbox_transport import check, fetch, ids, select
from .mail_store import store


def sample():
    pair = []
    with lab() as box, store(inbox=box) as (ask, _pid):
        first = int(time.time()) + 2
        end = first + 30
        scheduled = ask("discovery", op="schedule", first=first, end=end, price=100000)
        require(scheduled == {"alarm": first, "end": end})
        time.sleep(max(0, first - time.time() + 0.02))
        require(ask("inbox", op="activate") == {"started": [1, 1], "waiting": [2, 0]})
        require(ask("inbox", op="dispatch")["tasks"] == [2, 2])
        for index in (0, 1):
            with box.connect(index) as m:
                require(select(m)[0] == 1 and ids(m, 0) == [1])
                raw = fetch(m, 1)
                check(raw, index, index == 1, end)
                require(m.uid("SEARCH", None, "SEEN") == ("OK", [b""]))
                pair.append(raw)
        require(ask("orders") == {"count": 0})
    folder = Path(tempfile.mkdtemp(prefix="ow-test-price-", dir="/tmp"))
    for index, raw in enumerate(pair):
        target = folder / f"{index}.eml"
        with target.open("xb") as out:
            target.chmod(0o600)
            require(out.write(raw) == len(raw))
        require(target.read_bytes() == raw)
    return folder


if __name__ == "__main__":
    print(sample())
