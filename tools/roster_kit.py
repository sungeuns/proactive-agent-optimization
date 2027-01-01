"""Build the offline seller and agent Roster kit without any raw store records."""

import argparse
import io
import zipfile

from . import (
    lantern_islands_plugin,
    lantern_plugin,
    lantern_return_plugin,
    lantern_timing_plugin,
)
from .bookmark_kit import ROOT, archive, read

NAME = "OfferWatch-Roster"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
FILES = (
    "docs/lantern-porch.ko.html",
    "docs/lantern-porch.js",
    "tools/lantern_porch.cjs",
    "examples/lantern/porch.cjs",
    "pilot/lantern-porch.ko.md",
    "tests/lantern-porch.test.cjs",
    "tests/lantern-porch-reader.test.cjs",
    "docs/lantern-desk.ko.html",
    "docs/lantern-desk.js",
    "tools/lantern_desk.py",
    "examples/lantern/desk.py",
    "pilot/lantern-desk.ko.md",
    "tests/test_lantern_desk.py",
    "tests/lantern-desk.test.cjs",
    "docs/lantern-pledge.ko.html",
    "docs/lantern-pledge.js",
    "tools/lantern_pledge.py",
    "tools/lantern_pledge_once.py",
    "tests/test_lantern_pledge_once.py",
    "examples/lantern/pledge.py",
    "pilot/lantern-pledge.ko.md",
    "tests/test_lantern_pledge.py",
    "tests/lantern-pledge.test.cjs",
    "docs/lantern-wave.ko.html",
    "docs/lantern-wave.js",
    "tools/lantern_wave.py",
    "examples/lantern/wave.py",
    "pilot/lantern-wave.ko.md",
    "tests/test_lantern_wave.py",
    "tests/lantern-wave.test.cjs",
    "docs/lantern-limit.ko.html",
    "docs/lantern-limit.js",
    "tools/lantern_limit.py",
    "tools/lantern_limit_text.py",
    "tools/lantern_limit_check.py",
    "examples/lantern/limit.py",
    "pilot/lantern-limit.ko.md",
    "tests/test_lantern_limit.py",
    "tests/test_lantern_limit_text.py",
    "tests/test_lantern_limit_check.py",
    "tests/lantern-limit.test.cjs",
    "docs/lantern-blend.ko.html",
    "docs/lantern-blend.js",
    "tools/lantern_blend.py",
    "tools/lantern_blend_demo.py",
    "examples/lantern/blend.py",
    "pilot/lantern-blend.ko.md",
    "tests/test_lantern_blend.py",
    "tests/test_lantern_blend_demo.py",
    "tests/lantern-blend.test.cjs",
    "docs/lantern-turn.ko.html",
    "docs/lantern-turn.js",
    "tools/lantern_turn.py",
    "examples/lantern/turn.py",
    "pilot/lantern-turn.ko.md",
    "tests/test_lantern_turn.py",
    "tests/lantern-turn.test.cjs",
    "docs/lantern-duet.ko.html",
    "docs/lantern-duet.js",
    "tools/lantern_duet.py",
    "tools/lantern_duet_cart.py",
    "examples/lantern/duet.py",
    "pilot/lantern-duet.ko.md",
    "tests/test_lantern_duet.py",
    "tests/test_lantern_duet_cart.py",
    "tests/lantern-duet.test.cjs",
    "docs/lantern-tide.ko.html",
    "docs/lantern-tide.js",
    "tools/lantern_tide.py",
    "tools/lantern_tide_pair.py",
    "examples/lantern/tide.py",
    "pilot/lantern-tide.ko.md",
    "tests/test_lantern_tide.py",
    "tests/test_lantern_tide_pair.py",
    "tests/lantern-tide.test.cjs",
    "docs/lantern-flock.ko.html",
    "docs/lantern-flock.js",
    "tools/lantern_flock.py",
    "tools/lantern_flock_price.py",
    "examples/lantern/flock.py",
    "pilot/lantern-flock.ko.md",
    "tests/test_lantern_flock.py",
    "tests/test_lantern_flock_price.py",
    "tests/lantern-flock.test.cjs",
    "docs/lantern-islands.ko.html",
    "docs/lantern-islands.js",
    "tools/lantern_islands.py",
    "tools/lantern_islands_many.py",
    "tools/lantern_islands_index.py",
    "examples/lantern/islands.py",
    "pilot/lantern-islands.ko.md",
    "tests/lantern-islands.test.cjs",
    "tests/test_lantern_islands.py",
    "tests/test_lantern_islands_many.py",
    "tests/test_lantern_islands_index.py",
    "docs/lantern-return.ko.html",
    "docs/lantern-return.js",
    "pilot/lantern-return.ko.md",
    "examples/lantern/returning.py",
    "tools/lantern_return_group.py",
    "tests/test_lantern_return_group.py",
    "tests/lantern-return.test.cjs",
    "docs/lantern-board.ko.html",
    "docs/lantern-board-digest.ko.html",
    "pilot/lantern-board.ko.md",
    "tools/lantern_board.py",
    "docs/lantern-board.js",
    "tools/lantern_board_digest.py",
    "docs/lantern-board-digest.js",
    "tools/lantern_board_watch.py",
    "examples/lantern/board.py",
    "tests/test_lantern_board.py",
    "tests/test_lantern_board_digest.py",
    "tests/test_lantern_board_watch.py",
    "pilot/lantern-channel.ko.md",
    "tools/lantern_channel.py",
    "tools/lantern_channel_plain.py",
    "tools/lantern_channel_watch.py",
    "examples/lantern/channel.py",
    "examples/lantern/channel.json",
    "tests/test_lantern_channel.py",
    "tests/test_lantern_channel_plain.py",
    "docs/lantern-window.ko.html",
    "pilot/lantern-window.ko.md",
    "tools/lantern_window.py",
    "tools/lantern_window_tail.py",
    "tools/lantern_window.js",
    "examples/lantern/window.py",
    "tests/test_lantern_window.py",
    "docs/coupon.ko.html",
    "pilot/lantern-bulletin.ko.md",
    "examples/lantern/bulletins.json",
    "examples/lantern/bulletin-extra.json",
    "examples/lantern/bulletin.php",
    "examples/lantern/bulletin.py",
    "tools/lantern_bulletin.py",
    "tools/lantern_bulletin_agent.py",
    "tests/test_lantern_bulletin.py",
    "pilot/lantern-cart.ko.md",
    "docs/cart.ko.html",
    "research/lantern-cart.ko.md",
    "examples/lantern/cart.py",
    "tools/lantern_cart.py",
    "tests/test_lantern_cart.py",
    "pilot/lantern-check.ko.md",
    "examples/lantern/check.cjs",
    "examples/lantern/check.php",
    "tools/lantern_focus.cjs",
    "tests/lantern-focus.test.cjs",
    "tools/lantern_check.cjs",
    "tests/lantern-check.test.cjs",
    "docs/refresh.ko.html",
    "pilot/lantern-refresh.ko.md",
    "examples/lantern/refresh.cjs",
    "examples/lantern/banners.json",
    "tools/lantern_refresh.cjs",
    "tools/lantern_reason.cjs",
    "examples/lantern/reason.php",
    "tests/lantern-reason.test.cjs",
    "tools/lantern_korean.py",
    "tests/lantern-refresh.test.cjs",
    "tests/test_lantern_korean.py",
    "docs/lantern.ko.html",
    "pilot/lantern-discovery.ko.md",
    "examples/lantern/resume.cjs",
    "examples/lantern/directory.py",
    "examples/lantern/contract.json",
    "tools/lantern_binding.cjs",
    "tests/lantern-binding.test.cjs",
    "pilot/lantern-clock.ko.md",
    "pilot/lantern-timing.ko.md",
    "research/lantern-timing-reader.ko.md",
    "examples/lantern/clock.py",
    "examples/lantern/merchant.py",
    "tests/test_lantern_mcp.py",
    "tests/test_lantern_clock.py",
    "tests/test_lantern_timing_reader.py",
    "tests/lantern-timing.test.cjs",
    "tools/lantern_timing_reader.py",
    "tools/lantern_timing.cjs",
    "docs/roster.ko.html",
    "tools/bookmark.cjs",
    "tools/allowance.cjs",
    "tools/roster.cjs",
    "tools/roster_reader.py",
    "tests/roster.test.cjs",
    "tests/test_roster_reader.py",
    "examples/roster/demo.cjs",
    "examples/roster/compare.py",
    "research/roster-reader.ko.md",
    "tools/lantern.cjs",
    "tools/lantern_setup.cjs",
    "tools/lantern_retry.cjs",
    "tests/lantern.test.cjs",
    "examples/lantern/demo.cjs",
    "pilot/lantern.ko.md",
)


def package():
    contents = {k: read(k) for k in FILES}
    contents["plugins/" + lantern_plugin.ZIP.name] = lantern_plugin.package()
    contents["plugins/" + lantern_timing_plugin.ZIP.name] = (
        lantern_timing_plugin.package()
    )
    contents["plugins/" + lantern_return_plugin.ZIP.name] = (
        lantern_return_plugin.package()
    )
    contents["plugins/" + lantern_islands_plugin.ZIP.name] = (
        lantern_islands_plugin.package()
    )
    contents["START.ko.md"] = read("pilot/roster.ko.md").replace(b"](../", b"](")
    return archive(contents, NAME)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--check", action="store_true")
    args = p.parse_args()
    body = package()
    with zipfile.ZipFile(io.BytesIO(body)) as z:
        if z.testzip() or len(z.namelist()) != len(FILES) + 5:
            p.error("Invalid kit")
    if ZIP.resolve() != ZIP:
        p.error("Use a regular destination")
    if args.check:
        for path in [ZIP, ROOT / ZIP.name]:
            if path.resolve() != path or path.exists() and path.read_bytes() != body:
                p.error("Rebuild with python3 -B -m tools.roster_kit")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(body)
    print(ZIP.name, len(body), "bytes")


if __name__ == "__main__":
    main()
