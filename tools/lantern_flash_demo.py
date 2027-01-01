"""Run the private agent on 14 captured drops with a simulated clock and signal loss."""

import argparse
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

if __package__:
    from . import lantern_flash as device
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import lantern_flash as device

DEFAULT = (2, 6, 13, 17)


def replay(example, code, cap, missing):
    head = example["initial"]
    messages = example["updates"]
    device.need(len(messages) == 14 and len(missing) == len(set(missing)))
    device.need(set(missing) <= {m["seq"] for m in messages})
    watches = [{"slot": "sample", "code": code, "cap": cap}]
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "state.db"

        def call(op, data):
            return device.handle(path, "demo", op, data)

        with patch.object(device, "now", return_value=messages[0]["at"] - 1):
            call("init", head | {"watches": watches})
        hits = []
        for packet in messages:
            if packet["seq"] in missing:
                continue
            head = {k: packet[k] for k in device.HEAD.split()}
            with patch.object(device, "now", return_value=packet["expires"] - 1):
                device.need(call("accept", packet)["status"] == "stored")
                rows = call("pending", head)["ready"]
                if rows:
                    (row,) = rows
                    hits.append([packet["seq"], row["sample_krw"]])
                    call("ack", {"seq": packet["seq"], "slots": ["sample"]})
                device.need(call("accept", packet)["status"] == "duplicate")
                device.need(call("pending", head)["ready"] == [])
        call("withdraw", {"slot": "sample"})
    return {"offline": True, "skipped": list(missing), "matches": hits}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("code", nargs="?", default="63122")
    parser.add_argument("cap", nargs="?", type=int, default=100000)
    parser.add_argument("--miss", nargs="*", type=int, default=DEFAULT)
    args = parser.parse_args()
    try:
        sample = Path(__file__).resolve().parents[1] / "example.json"
        print(
            json.dumps(
                replay(
                    device.parse(sample.read_bytes()), args.code, args.cap, args.miss
                )
            )
        )
    except (KeyError, TypeError, ValueError, OSError, IndexError):
        parser.error(
            "Use the extracted kit, a five-digit example, a positive KRW budget and valid drop numbers."
        )
