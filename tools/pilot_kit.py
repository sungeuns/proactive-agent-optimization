"""Package only the public, offline pilot material and synthetic practice inputs."""

import argparse
import base64
import io
import json
import posixpath
import re
import zipfile

from optional.frame_trials import study
from pilot.display_cli import compare

from . import (
    ack_kit,
    agenda_kit,
    bell_kit,
    bouquet_kit,
    clock_kit,
    companion_kit,
    counter_kit,
    cutoff_kit,
    evening_kit,
    handoff_kit,
    launch_kit,
    ledger_kit,
    nativewatch_kit,
    next_kit,
    notice_kit,
    pack_woo,
    packing_kit,
    retime_kit,
    revisit_kit,
    settle_kit,
    shift_kit,
    skill_kit,
    sprint_kit,
    stream_kit,
    swift_kit,
    wire_kit,
)
from .pilot_archive import current_pilot

ROOT = pack_woo.ROOT
NAME = "OfferWatch-Pilot"
ZIP = ROOT / "artifacts" / (NAME + ".zip")
FILES = (
    "docs/frames.ko.html",
    "docs/start-card.ko.html",
    "docs/start-report.ko.html",
    "docs/announcement-report.ko.html",
    "docs/recheck-report.ko.html",
    "docs/personal-report.ko.html",
    "docs/sweep-report.ko.html",
    "docs/agent.ko.html",
    "pilot/agent.ko.md",
    "docs/resume.ko.html",
    "pilot/resume.ko.md",
    "docs/holdout.ko.html",
    "docs/offer-line.ko.html",
    "pilot/holdout.ko.md",
    "tools/offer_line.py",
    "docs/sitemap.ko.html",
    "docs/catchup.ko.html",
    "pilot/option-updates.ko.md",
    "tools/option_updates.py",
    "tools/woo_sizes.py",
    "examples/option-updates/after.json",
    "examples/option-updates/base.json",
    "examples/option-updates/before.json",
    "examples/option-updates/current.json",
    "examples/option-updates/history.json",
    "examples/option-updates/last.html",
    "examples/option-updates/local.json",
    "examples/option-updates/measured.json",
    "examples/option-updates/roster.json",
    "examples/option-updates/terms.json",
    "examples/option-updates/three.html",
    "pilot/resend.ko.md",
    "tools/resend.py",
    "tools/action_time.py",
    "examples/resend/first.json",
    "examples/resend/next.json",
    "examples/resend/first.html",
    "examples/resend/next.html",
    "examples/resend/local.json",
    "examples/resend/lag.json",
    "examples/resend/measured.json",
    "docs/closed.ko.html",
    "pilot/closed.ko.md",
    "docs/browser.ko.html",
    "pilot/browser.ko.md",
    "examples/floor-results.json",
    "examples/floor-extension/manifest.json",
    "examples/floor-extension/popup.css",
    "examples/floor-extension/popup.html",
    "examples/floor-extension/popup.js",
    "examples/floor-extension/seller.js",
    "examples/floor-extension/terms.js",
    "examples/floor-extension/worker.js",
    "docs/mqtt.ko.html",
    "pilot/mqtt.ko.md",
    "examples/mqtt/measured.json",
    "examples/mqtt-node/checkpoint.json",
    "examples/mqtt-node/flow.json",
    "tools/mqtt_watch.py",
    "tools/quote_scope.py",
    "tools/mqtt_demo.py",
    "tools/mqtt_outbox.py",
    "docs/subscribe.ko.html",
    "pilot/subscribe.ko.md",
    "tools/sub_page.py",
    "tools/sub_loop.py",
    "tools/sub_demo.py",
    "examples/subscription/seller.json",
    "examples/subscription/measured.json",
    "docs/promotions.ko.html",
    "pilot/promotions.ko.md",
    "tools/promo_import.py",
    "tools/promo_replay.py",
    "examples/promotions/permit.json",
    "examples/promotions/before.json",
    "examples/promotions/after.json",
    "examples/promotions/seller.json",
    "examples/promotions/local.json",
    "examples/promotions/measured.json",
    "docs/perks.ko.html",
    "pilot/perks.ko.md",
    "tools/perks.py",
    "examples/perks/seller.json",
    "examples/perks/notice.html",
    "examples/perks/local.json",
    "examples/perks/measured.json",
    "docs/variants.ko.html",
    "pilot/variants.ko.md",
    "tools/variants.py",
    "tools/variant_once.py",
    "examples/variants/seller.json",
    "examples/variants/notice.html",
    "examples/variants/local.json",
    "examples/variants/quotes.json",
    "examples/variants/measured.json",
    "docs/digest.ko.html",
    "pilot/digest.ko.md",
    "tools/digest.py",
    "tools/digest_focus.py",
    "tools/digest_groups.py",
    "examples/digest/approved.json",
    "examples/digest/compact.html",
    "examples/digest/local.json",
    "examples/digest/measured.json",
    "examples/digest/prices.json",
    "examples/digest/public.json",
    "examples/digest/seller.json",
    "docs/rules.ko.html",
    "pilot/rule-notice.ko.md",
    "pilot/rule-match.ko.md",
    "pilot/rule-watch.ko.md",
    "tools/rule_notice.py",
    "tools/rule_match.py",
    "tools/rule_watch.py",
    "examples/rules/before.json",
    "examples/rules/next.json",
    "examples/rules/change.html",
    "examples/rules/local.json",
    "examples/rules/match.json",
    "examples/rules/measurements.json",
    "examples/rules/series.json",
    "docs/inbox.ko.html",
    "pilot/inbox.ko.md",
    "docs/return.ko.html",
    "docs/lead.ko.html",
    "pilot/lead.ko.md",
    "pilot/revisit.ko.md",
    "pilot/store-clock.ko.md",
    "pilot/counter.ko.md",
    "docs/bell.ko.html",
    "pilot/bell.ko.md",
    "pilot/ack.ko.md",
    "docs/stream.ko.html",
    "docs/next.ko.html",
    "pilot/next.ko.md",
    "pilot/ledger.ko.md",
    "pilot/agenda.ko.md",
    "pilot/retime.ko.md",
    "docs/scarcity.ko.html",
    "tools/scarcity.py",
    "pilot/scarcity.ko.md",
    "docs/handoff.ko.html",
    "pilot/handoff.ko.md",
    "docs/notice.ko.html",
    "pilot/notice.ko.md",
    "docs/settle.ko.html",
    "pilot/settle.ko.md",
    "pilot/settle-device.ko.md",
    "docs/launch.ko.html",
    "pilot/launch.ko.md",
    "tools/launch_agent.py",
    "tools/launch.js",
    "docs/shift.ko.html",
    "docs/nativewatch.ko.html",
    "docs/wire.ko.html",
    "docs/swift.ko.html",
    "docs/twin.ko.html",
    "pilot/twin.ko.md",
    "docs/aisle.ko.html",
    "pilot/aisle.ko.md",
    "tests/meet-clock.cjs",
    "tools/meter_demo.cjs",
    "examples/meter/carts.json",
    "pilot/dispatch.ko.md",
    "docs/dispatch.ko.html",
    "tools/dispatch_demo.cjs",
    "tools/dispatch_first.cjs",
    "tools/dispatch_holds.cjs",
    "examples/dispatch/offer.json",
    "examples/dispatch/observations.json",
    "pilot/rung.ko.md",
    "tools/rung.js",
    "tools/rung_demo.cjs",
    "tools/rung_publish.cjs",
    "tools/rung_study.js",
    "pilot/stamp.ko.md",
    "tools/stamp.js",
    "tools/stamp_agent.cjs",
    "tools/stamp_run.cjs",
    "tools/stamp_publish.cjs",
    "tools/stamp_replay.js",
    "docs/patrol.ko.html",
    "pilot/patrol.ko.md",
    "tools/patrol.cjs",
    "tools/patrol_feed.js",
    "tools/patrol_capture.cjs",
    "tools/patrol_signals.cjs",
    "tools/patrol_report.cjs",
    "examples/patrol/us-1.jsonl",
    "examples/patrol/us-2.jsonl",
    "examples/patrol/us-3.jsonl",
    "docs/switch.ko.html",
    "pilot/switch.ko.md",
    "tools/switch.php",
    "tools/switch_update.php",
    "tools/switch.cjs",
    "tools/switch_agent.cjs",
    "tools/switch_listen.cjs",
    "tools/switch_watch.cjs",
    "tools/switch_terms.cjs",
    "tools/switch_demo.cjs",
    "docs/zone.ko.html",
    "pilot/zone.ko.md",
    "tools/zone.cjs",
    "tools/zone.php",
    "tools/zone_publish.cjs",
    "tools/zone_agent.cjs",
    "tools/zone_demo.cjs",
    "docs/fare.ko.html",
    "pilot/fare.ko.md",
    "tools/fare.cjs",
    "tools/fare.php",
    "tools/fare_demo.cjs",
    "docs/fold.ko.html",
    "pilot/fold.ko.md",
    "tools/fold.cjs",
    "tools/fold_demo.cjs",
    "docs/tray.ko.html",
    "docs/tray-display.ko.html",
    "pilot/tray.ko.md",
    "tools/tray.cjs",
    "tools/tray_demo.cjs",
    "docs/refill.ko.html",
    "pilot/refill.ko.md",
    "tools/refill.cjs",
    "tools/refill_agent.cjs",
    "tools/refill_feed.cjs",
    "tools/refill_demo.cjs",
    "tools/rejoin.cjs",
    "tools/rejoin_serve.cjs",
    "tools/rejoin_agent.cjs",
    "tools/rejoin.html",
    "tools/rejoin_ui.js",
    "examples/rejoin/offers.json",
    "pilot/rejoin.ko.md",
    "pilot/rejoin-agent.ko.md",
    "tools/meter.php",
    "tools/meter.cjs",
    "tools/meter_watch.cjs",
    "pilot/meter.ko.md",
    "tools/bounds.js",
    "tools/bounds_watch.cjs",
    "pilot/bounds.ko.md",
    "tools/frontier_routes.cjs",
    "tools/frontier_groups.cjs",
    "pilot/frontier-groups.ko.md",
    "tools/frontier.js",
    "tools/frontier_agent.cjs",
    "tools/mixed.js",
    "tools/mixed_agent.py",
    "pilot/mixed-python.ko.md",
    "tools/meet.js",
    "tools/carry.js",
    "tools/carry_agent.cjs",
    "tools/mend.js",
    "tools/mend_agent.cjs",
    "tools/when.js",
    "tools/when_agent.cjs",
    "tools/aisle.js",
    "tools/aisle_agent.cjs",
    "tools/aisle_folder.cjs",
    "tools/twin.js",
    "tools/windowcap.js",
    "tools/patience.js",
    "tools/postage.js",
    "tools/voucher.js",
    "tools/relaytime.js",
    "tools/splitfare.js",
    "tools/clearwin.js",
    "tools/pricewindow.js",
    "tools/relaytime_agent.cjs",
    "tools/splitfare_agent.cjs",
    "tools/clearwin_agent.cjs",
    "tools/pricewindow_agent.cjs",
    "tools/twin_agent.cjs",
    "examples/twin/before.csv",
    "examples/twin/after.csv",
    "examples/twin/merchant.csv",
    "examples/twin/postage.tsv",
    "examples/twin/relaytime.tsv",
    "examples/twin/clearwin.json",
    "examples/twin/pricewindow-first.csv",
    "examples/twin/pricewindow-second.csv",
    "examples/twin/pricewindow-third.csv",
    "examples/twin/pricewindow.json",
    "pilot/shift.ko.md",
    "pilot/nativewatch.ko.md",
    "pilot/wire.ko.md",
    "pilot/swift.ko.md",
    "tools/shift.py",
    "tools/nativewatch.py",
    "tools/shift_watch.py",
    "tools/shift_demo.py",
    "tools/nativewatch_demo.py",
    "pilot/packing.ko.md",
    "pilot/bouquet.ko.md",
    "pilot/evening.ko.md",
    "pilot/evening-refresh.ko.md",
    "pilot/cutoff.ko.md",
    "pilot/sprint.ko.md",
    "pilot/stream.ko.md",
    "tools/lead_reader.py",
    "results/lead-woo-small.csv",
    "docs/pin.ko.html",
    "pilot/pin.ko.md",
    "docs/activation.ko.html",
    "tools/sale_wake.py",
    "pilot/return.ko.md",
    "tools/sale_card.py",
    "tools/sale_pair.py",
    "examples/return/offer.html",
    "examples/return/sentence.txt",
    "docs/window.ko.html",
    "pilot/window.ko.md",
    "tools/cart_window.py",
    "tools/end_patch.py",
    "tools/end_exchange.py",
    "examples/window/before.json",
    "examples/window/after.json",
    "examples/window/changes.json",
    "examples/window/demo.json",
    "examples/window/store.json",
    "docs/mobile.ko.html",
    "pilot/mobile.ko.md",
    "examples/inbox/measured.json",
    "tools/surprise_plan.py",
    "pilot/surprise-plan.ko.md",
    "examples/surprise/plan.json",
    "examples/surprise/grid.json",
    "examples/surprise/exceptions.json",
    "examples/surprise/changes.json",
    "examples/surprise/guard.json",
    "examples/surprise/shipping.json",
    "tools/shipping_update.py",
    "pilot/shipping-update.ko.md",
    "docs/compare.ko.html",
    "pilot/compare.ko.md",
    "pilot/price-bands.ko.md",
    "tools/price_bands.py",
    "examples/mail/bands.json",
    "docs/turns.ko.html",
    "pilot/turns.ko.md",
    "pilot/turns-queue.ko.md",
    "tools/turns_queue.py",
    "tools/turns_audit.py",
    "examples/turns/faults.json",
    "examples/turns/fifo.json",
    "examples/turns/measured-arrival.json",
    "examples/turns/measured-delay.json",
    "examples/turns/measured-rotate.json",
    "examples/turns/measured-terms.json",
    "examples/turns/next.json",
    "examples/turns/owners.json",
    "examples/turns/rotate.json",
    "docs/pool.ko.html",
    "pilot/pool.ko.md",
    "tools/pool_cost.py",
    "examples/pool/dense.json",
    "examples/pool/mixed.json",
    "examples/pool/private.json",
    "examples/pool/split.json",
    "docs/basket.ko.html",
    "pilot/basket.ko.md",
    "tools/basket_choice.py",
    "examples/basket/offer.json",
    "examples/basket/stale.json",
    "examples/basket/never.json",
    "examples/basket/required.json",
    "docs/relay.ko.html",
    "pilot/relay.ko.md",
    "tools/relay_watch.py",
    "examples/relay/delivery.json",
    "docs/wake.ko.html",
    "pilot/wake.ko.md",
    "tools/refresh_clock.py",
    "examples/wake/response.json",
    "pilot/directory.ko.md",
    "tools/sitemap_queue.py",
    "tools/market_queue.py",
    "tools/woo_list.py",
    "tools/delivery_check.py",
    "tools/board.py",
    "tools/publish_board.py",
    "tools/pulse.py",
    "tools/woo_watch.py",
    "examples/directory/approved.txt",
    "examples/directory/current.json",
    "examples/directory/drops.json",
    "examples/directory/earlier.json",
    "examples/directory/local.json",
    "examples/directory/new.xml",
    "examples/directory/old.xml",
    "pilot/sweep.ko.md",
    "pilot/personal.ko.md",
    "pilot/read-cost.ko.md",
    "tools/read_cost.py",
    "examples/scope/read-counts.csv",
    "pilot/recheck.ko.md",
    "tools/change_drill.py",
    "tools/notice_changes.py",
    "tools/public_time.py",
    "tools/time_response.cjs",
    "pilot/announcement.ko.md",
    "examples/start/receipt.json",
    "examples/start/merchant.json",
    "examples/start/binding.json",
    "examples/start/minute.json",
    "examples/start/offers.tsv",
    "tools/sale_times.py",
    "pilot/sale-times.ko.md",
    "docs/woo.ko.html",
    "pilot/display.py",
    "pilot/display_cli.py",
    "pilot/store.py",
    "pilot/merchant_cases.py",
    "pilot/merchant_join.py",
    "pilot/merchant_reuse.py",
    "pilot/import_logs.py",
    "pilot/sample-display.json",
    "pilot/merchant-reuse.csv",
    "pilot/merchant-reuse.ko.md",
    "pilot/merchant-batches.ko.md",
    "pilot/merchant-join.ko.md",
    "pilot/merchant-scoring.ko.md",
    "examples/merchant/synthetic-reuse.csv",
    "tools/woo_dates.py",
    "research/woo-preflight.ko.md",
)


def source(name):
    path = ROOT / name
    if path.resolve() != path or not path.is_file():
        raise ValueError("Expected regular pilot source files.")
    return path.read_bytes()


def offline_links(name, data, included):
    def keep(match):
        label, target = match.groups()
        path = posixpath.join(posixpath.dirname(name), target.split("#")[0])
        return match[0] if posixpath.normpath(path) in included else label

    return re.sub(r"\[([^\]\n]+)\]\(([^)\n]+)\)", keep, data.decode("utf-8")).encode()


def demo():
    trial = json.loads(source("results/frame-trial.json"))
    exercise = (json.dumps(study(trial), indent=2) + "\n").encode()
    if compare(exercise) != trial["summary"]:
        raise ValueError("Practice study and archived summary disagree.")
    images = [base64.b64decode(s, validate=True) for s in trial["images"]]
    if any(not img.startswith(b"\x89PNG\r\n\x1a\n") for img in images):
        raise ValueError("Expected PNG frames.")
    files = {
        f"demo/png/{label}.png": images[i]
        for i, label in enumerate(("blank", "exact", "wrong"))
    }
    lines = []
    for plan, pair in zip(trial["plan"], trial["pairs"], strict=True):
        code = plan["id"]
        if not re.fullmatch("P[0-9]{1,6}", code):
            raise ValueError("Invalid practice ID.")
        revoked = "-" if plan["revoked"] is None else plan["revoked"]
        lines.append(
            f"{code},{plan['start']},{plan['end']},{int(plan['eligible'])},{revoked}\n"
        )
        for arm, trace in zip("AB", pair, strict=True):
            for stamp, i in trace:
                if (
                    type(stamp) is not int
                    or type(i) is not int
                    or not 0 <= i < len(images)
                ):
                    raise ValueError("Invalid practice frame.")
                name = f"demo/png/{code}_{arm}_{stamp}.png"
                if name in files:
                    raise ValueError("Duplicate practice frame.")
                files[name] = images[i]
    files["demo/plan.txt"] = "".join(lines).encode("ascii")
    files["demo/practice-display.json"] = exercise
    return files


def package():
    files = {name: source(name) for name in FILES}
    files["START.ko.md"] = source("pilot/START.ko.md")
    files[pack_woo.DELIVERY_ZIP.name] = pack_woo.delivery_package()
    files[pack_woo.PULSE_ZIP.name] = pack_woo.pulse_package()
    files[pack_woo.WINDOW_ZIP.name] = pack_woo.window_package()
    files[pack_woo.ZIP.name] = pack_woo.package()
    files[skill_kit.ZIP.name] = skill_kit.package()
    files[clock_kit.ZIP.name] = clock_kit.package()
    files[bell_kit.ZIP.name] = bell_kit.package()
    files[ack_kit.ZIP.name] = ack_kit.package()
    files[next_kit.ZIP.name] = next_kit.package()
    files[ledger_kit.ZIP.name] = ledger_kit.package()
    files[agenda_kit.ZIP.name] = agenda_kit.package()
    files[handoff_kit.ZIP.name] = handoff_kit.package()
    files[notice_kit.ZIP.name] = notice_kit.package()
    files[settle_kit.ZIP.name] = settle_kit.package()
    files["OfferWatch-Settle-Extras.zip"] = settle_kit.companion()
    files["OfferWatch-Launch.zip"] = launch_kit.package()
    files["OfferWatch-Shift.zip"] = shift_kit.package()
    files["OfferWatch-Native.zip"] = nativewatch_kit.package()
    files[wire_kit.ZIP.name] = wire_kit.package()
    files[swift_kit.ZIP.name] = swift_kit.package()
    files[packing_kit.ZIP.name] = packing_kit.package()
    files[bouquet_kit.ZIP.name] = bouquet_kit.package()
    files[evening_kit.ZIP.name] = evening_kit.package()
    files[retime_kit.ZIP.name] = retime_kit.package()
    files[cutoff_kit.ZIP.name] = cutoff_kit.package()
    files[sprint_kit.ZIP.name] = sprint_kit.package()
    files[stream_kit.ZIP.name] = stream_kit.package()
    files[counter_kit.ZIP.name] = counter_kit.package()
    files[revisit_kit.ZIP.name] = revisit_kit.package()
    files[companion_kit.ZIP.name] = companion_kit.package()
    files.update(demo())
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for name, data in sorted(files.items()):
            if name.endswith(".md"):
                data = offline_links(name, data, files)
            info = zipfile.ZipInfo(f"{NAME}/{name}", (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, data)
    return stream.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    check = parser.parse_args().check
    data = package()
    if ZIP.resolve() != ZIP:
        raise SystemExit("Expected a local archive path.")
    if check:
        try:
            checked = current_pilot(ROOT)
        except (OSError, ValueError) as exc:
            raise SystemExit(str(exc)) from exc
        if checked.read_bytes() != data:
            raise SystemExit("Pilot ZIP missing or stale.")
    else:
        ZIP.parent.mkdir(exist_ok=True)
        ZIP.write_bytes(data)
    print(checked if check else ZIP)


if __name__ == "__main__":
    main()
