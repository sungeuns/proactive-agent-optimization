"""Derive standalone entry points from the exact previous review and outbox paths."""

from .catch_renew_inbox_kit import source


def change(text, old, new):
    if text.count(old) != 1:
        raise ValueError(old)
    return text.replace(old, new)


def adapters():
    q = source("tools/offerwatch_renew_queueonce_openclaw.cjs").decode()
    c = source("tools/offerwatch_renew_pricecast_openclaw.cjs").decode()
    q = change(
        q,
        "    file: resolve(file),",
        "    account: options.account,\n    file: resolve(file),",
    )
    q = change(
        q,
        "function request(cfg, input, signal) {",
        """function request(cfg, input, signal) {
  if (cfg.account !== undefined)
    return require("./channel.cjs").record(cfg, input, signal);""",
    )
    c = change(c, 'require("./queueonce.cjs")', 'require("./readyqueue.cjs")')
    c = change(c, '{ mode = "stream", python', '{ reader, mode = "stream", python')
    c = change(c, "    mode,\n    python,", "    reader,\n    mode,\n    python,")
    c = change(
        c,
        "  return new Promise((resolve, reject) => {",
        """  if (feed.reader !== undefined)
    return require("./channel.cjs").read(feed, data, signal);
  return new Promise((resolve, reject) => {""",
    )
    c = change(
        c,
        "module.exports = { create, follow };",
        """const { openReader, openAccount } = require("./channel.cjs");
module.exports = { create, follow, openReader, openAccount };""",
    )
    return {
        "readyqueue.cjs": q.encode(),
        "readycast.cjs": c.encode(),
        "channel.cjs": source("tools/offerwatch_renew_readycast_channel.cjs"),
        "ready.py": source("tools/offerwatch_renew_readycast.py"),
    }
