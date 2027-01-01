"""Reuse the isolated ReadyCast channel and per-account durable outbox."""

from .catch_renew_inbox_kit import source
from .catch_renew_readycast_build import adapters as previous
from .catch_renew_readycast_build import change


def adapters():
    files = previous()
    channel = change(files["channel.cjs"].decode(), '"ready.py"', '"cross_reader.py"')
    # Up to 128 releases of 64 public totals. The outbound request is still bounded.
    assert channel.count("65536") == 2
    channel = channel.replace("65536", "110000")
    worker = files["ready.py"].decode()
    start = worker.index("def decode(")
    end = worker.index("def serve(", start)
    worker = worker[:start] + 'decode = api("window.py").decode\n\n\n' + worker[end:]
    worker = change(worker, "import base64\n", "")
    return {
        "livecross.cjs": source("tools/offerwatch_renew_livecross.cjs"),
        "window.py": source("tools/offerwatch_renew_livecross_window.py"),
        "cross_channel.cjs": channel.encode(),
        "cross_reader.py": worker.encode(),
    }
