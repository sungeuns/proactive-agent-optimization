"""Unpack the standalone pilot ZIP and rehearse its public entry points."""

import base64
import io
import json
import posixpath
import re
import subprocess
import sys
import unittest
import zipfile
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from tools import (
    ack_kit,
    agenda_kit,
    bell_kit,
    bouquet_kit,
    clock_kit,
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
    pilot_kit,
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


class PilotKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = pilot_kit.package()
        cls.trial = json.loads(
            (pilot_kit.ROOT / "results/frame-trial.json").read_bytes()
        )

    def test_check_reads_local_or_unpacked_archive_and_refuses_conflict(self):
        with TemporaryDirectory() as t:
            root = Path(t).resolve()
            output = root / "artifacts" / pilot_kit.ZIP.name
            preview = root / pilot_kit.ZIP.name
            with self.assertRaises(FileNotFoundError):
                pilot_kit.current_pilot(root)
            preview.write_bytes(self.data)
            self.assertEqual(pilot_kit.current_pilot(root), preview)
            output.parent.mkdir()
            output.write_bytes(self.data)
            self.assertEqual(pilot_kit.current_pilot(root), output)
            preview.write_bytes(b"stale")
            with self.assertRaises(ValueError):
                pilot_kit.current_pilot(root)
            preview.unlink()
            self.assertEqual(pilot_kit.current_pilot(root), output)
            preview.symlink_to(output)
            with self.assertRaises(ValueError):
                pilot_kit.current_pilot(root)

    def test_deterministic_allowlist_and_links(self):
        self.assertEqual(self.data, pilot_kit.package())
        with zipfile.ZipFile(io.BytesIO(self.data)) as archive:
            self.assertIsNone(archive.testzip())
            names = archive.namelist()
            self.assertEqual(len(names), len(set(names)))
            for name in names:
                self.assertTrue(name.startswith("OfferWatch-Pilot/"))
                self.assertNotIn("..", name.split("/"))
                self.assertNotIn("private", name.split("/"))
            files = {name.split("/", 1)[1]: archive.read(name) for name in names}
        self.assertEqual(
            {n for n in files if not n.startswith("demo/png/")},
            {
                "START.ko.md",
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
                "OfferWatch-Revisit.zip",
                "OfferWatch-Clock.zip",
                "OfferWatch-Counter.zip",
                "pilot/counter.ko.md",
                "OfferWatch-Bell.zip",
                "pilot/bell.ko.md",
                "pilot/ack.ko.md",
                "docs/stream.ko.html",
                "pilot/stream.ko.md",
                "pilot/sprint.ko.md",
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
                "OfferWatch-Next.zip",
                "OfferWatch-Ledger.zip",
                "OfferWatch-Agenda.zip",
                "OfferWatch-Handoff.zip",
                "OfferWatch-Notice.zip",
                "OfferWatch-Settle.zip",
                "OfferWatch-Settle-Extras.zip",
                "OfferWatch-Launch.zip",
                "OfferWatch-Shift.zip",
                "OfferWatch-Native.zip",
                "OfferWatch-Wire.zip",
                "OfferWatch-Swift.zip",
                "OfferWatch-Packing.zip",
                "OfferWatch-Bouquet.zip",
                "OfferWatch-Evening.zip",
                "OfferWatch-Retime.zip",
                "OfferWatch-Cutoff.zip",
                "OfferWatch-Sprint.zip",
                "OfferWatch-Stream.zip",
                "OfferWatch-Ack.zip",
                "docs/bell.ko.html",
                "pilot/store-clock.ko.md",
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
                "OfferWatch-Companion.zip",
                "OfferWatch-Agent.zip",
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
                "pilot/import_logs.py",
                "pilot/sample-display.json",
                "pilot/merchant-reuse.csv",
                "pilot/merchant_cases.py",
                "pilot/merchant_join.py",
                "pilot/merchant_reuse.py",
                "pilot/merchant-reuse.ko.md",
                "pilot/merchant-batches.ko.md",
                "pilot/merchant-scoring.ko.md",
                "pilot/merchant-join.ko.md",
                "tools/woo_dates.py",
                "examples/merchant/synthetic-reuse.csv",
                "research/woo-preflight.ko.md",
                "offerwatch-window-0.1.0.zip",
                "offerwatch-delivery-0.1.0.zip",
                "offerwatch-pulse-0.1.0.zip",
                "offerwatch-woocommerce-0.1.0.zip",
                "demo/plan.txt",
                "demo/practice-display.json",
            },
        )
        self.assertEqual(files["offerwatch-woocommerce-0.1.0.zip"], pack_woo.package())
        self.assertEqual(files[pack_woo.DELIVERY_ZIP.name], pack_woo.delivery_package())
        self.assertEqual(files[pack_woo.PULSE_ZIP.name], pack_woo.pulse_package())
        self.assertEqual(files[pack_woo.WINDOW_ZIP.name], pack_woo.window_package())
        self.assertEqual(files["OfferWatch-Agent.zip"], skill_kit.package())
        self.assertEqual(files["OfferWatch-Clock.zip"], clock_kit.package())
        self.assertEqual(files["OfferWatch-Bell.zip"], bell_kit.package())
        self.assertEqual(files["OfferWatch-Ack.zip"], ack_kit.package())
        self.assertEqual(files["OfferWatch-Next.zip"], next_kit.package())
        self.assertEqual(files["OfferWatch-Ledger.zip"], ledger_kit.package())
        self.assertEqual(files["OfferWatch-Agenda.zip"], agenda_kit.package())
        self.assertEqual(files["OfferWatch-Handoff.zip"], handoff_kit.package())
        self.assertEqual(files["OfferWatch-Notice.zip"], notice_kit.package())
        self.assertEqual(files["OfferWatch-Settle.zip"], settle_kit.package())
        self.assertEqual(files["OfferWatch-Settle-Extras.zip"], settle_kit.companion())
        self.assertEqual(files["OfferWatch-Launch.zip"], launch_kit.package())
        self.assertEqual(files["OfferWatch-Shift.zip"], shift_kit.package())
        self.assertEqual(files["OfferWatch-Native.zip"], nativewatch_kit.package())
        self.assertEqual(files["OfferWatch-Wire.zip"], wire_kit.package())
        self.assertEqual(files["OfferWatch-Swift.zip"], swift_kit.package())
        for src in (
            "tools/launch_agent.py",
            "tools/launch.js",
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
            "tools/shift.py",
            "tools/shift_watch.py",
            "tools/shift_demo.py",
            "tools/nativewatch.py",
            "tools/nativewatch_demo.py",
        ):
            self.assertEqual(files[src], pilot_kit.source(src))
        for name in (
            "handoff",
            "notice",
            "settle",
            "launch",
            "shift",
            "nativewatch",
            "wire",
            "swift",
            "twin",
            "aisle",
        ):
            page = f"docs/{name}.ko.html"
            guide = f"pilot/{name}.ko.md"
            self.assertEqual(files[page], pilot_kit.source(page))
            self.assertEqual(
                files[guide],
                pilot_kit.offline_links(guide, pilot_kit.source(guide), files),
            )
        self.assertEqual(files["OfferWatch-Packing.zip"], packing_kit.package())
        self.assertEqual(files["OfferWatch-Bouquet.zip"], bouquet_kit.package())
        self.assertEqual(files["OfferWatch-Evening.zip"], evening_kit.package())
        self.assertEqual(files["OfferWatch-Retime.zip"], retime_kit.package())
        self.assertEqual(files["OfferWatch-Cutoff.zip"], cutoff_kit.package())
        self.assertEqual(files["OfferWatch-Sprint.zip"], sprint_kit.package())
        self.assertEqual(files["OfferWatch-Stream.zip"], stream_kit.package())
        self.assertEqual(files["OfferWatch-Counter.zip"], counter_kit.package())
        self.assertEqual(files["OfferWatch-Revisit.zip"], revisit_kit.package())
        for name, data in files.items():
            if name.endswith(".md"):
                for link in re.findall(r"\]\(([^)]+)\)", data.decode()):
                    page, _, anchor = link.partition("#")
                    target = posixpath.normpath(
                        posixpath.join(posixpath.dirname(name), page)
                    )
                    self.assertIn(target, files.keys())
                    if anchor and target == "docs/perks.ko.html":
                        self.assertEqual(anchor, "resume")
                        self.assertEqual(files[target].decode().count('id="resume"'), 1)
                    elif anchor and target == "docs/launch.ko.html":
                        self.assertIn(anchor, ("merchant", "shop", "agent", "personal"))
                        self.assertEqual(
                            files[target].decode().count(f'id="{anchor}"'), 1
                        )
                    elif anchor and target == "docs/zone.ko.html":
                        self.assertEqual(anchor, "hundred")
                        html = files[target].decode()
                        self.assertEqual(html.count('data-tab="hundred"'), 1)
                        self.assertEqual(html.count('id="hundredCard"'), 1)
                        self.assertIn('b.dataset.tab === "hundred" ? "hundred"', html)
                        self.assertIn("routeFor(b) === location.hash.slice(1)", html)
                    elif anchor and target == "docs/twin.ko.html":
                        self.assertIn(
                            anchor,
                            (
                                "budget",
                                "deadlines",
                                "personal",
                                "seller",
                                "voucher",
                                "relaytime",
                                "splitfare",
                                "clearwin",
                                "pricewindow",
                                "since",
                            ),
                        )
                        self.assertEqual(
                            files[target].decode().count(f'id="{anchor}"'), 1
                        )
                    elif anchor and target == "docs/aisle.ko.html":
                        self.assertEqual(
                            files[target].decode().count(f'id="{anchor}"'), 1
                        )
                    elif anchor and target == "docs/pin.ko.html":
                        self.assertIn(
                            anchor, ("seller", "delivery", "board", "pulse", "trail")
                        )
                        self.assertEqual(
                            files[target].decode().count(f'id="{anchor}"'), 1
                        )
                    elif anchor and target == "docs/patrol.ko.html":
                        self.assertIn(anchor, ("return","rung"))
                        page = files[target].decode()
                        self.assertIn(f'location.hash === "#{anchor}"', page)
                        self.assertEqual(page.count(f'data-mode="{anchor}"'), 1)
                    elif anchor:
                        self.assertEqual(target, "docs/inbox.ko.html")
                        self.assertIn(anchor, ("shipping", "guard"))
                        self.assertIn(
                            f'location.hash==="#{anchor}"', files[target].decode()
                        )
        guide = files["research/woo-preflight.ko.md"].decode()
        self.assertIn("예시 CSV", guide)
        self.assertNotIn("../examples/woo-sale.csv", guide)
        self.assertIn("(../docs/woo.ko.html)", guide)

    def test_all_523_pngs_and_plan_match_captured_study(self):
        images = [base64.b64decode(v) for v in self.trial["images"]]
        expected = {
            "blank.png": images[0],
            "exact.png": images[1],
            "wrong.png": images[2],
        }
        with zipfile.ZipFile(io.BytesIO(self.data)) as archive:
            plan = archive.read("OfferWatch-Pilot/demo/plan.txt").decode().splitlines()
            for line, row, pair in zip(
                plan, self.trial["plan"], self.trial["pairs"], strict=True
            ):
                name, start, end, ok, revoke = line.split(",")
                parsed = {
                    "id": name,
                    "start": int(start),
                    "end": int(end),
                    "eligible": bool(int(ok)),
                    "revoked": None if revoke == "-" else int(revoke),
                }
                self.assertEqual(parsed, row)
                for arm, trace in zip("AB", pair, strict=True):
                    for stamp, index in trace:
                        expected[f"{name}_{arm}_{stamp}.png"] = images[index]
            prefix = "OfferWatch-Pilot/demo/png/"
            actual = {
                n.removeprefix(prefix): archive.read(n)
                for n in archive.namelist()
                if n.startswith(prefix)
            }
            self.assertEqual(len(actual), 523)
            self.assertEqual(actual, expected)

    def test_standalone_commands(self):
        with TemporaryDirectory() as tmp:
            with zipfile.ZipFile(io.BytesIO(self.data)) as archive:
                archive.extractall(tmp)
            dest = Path(tmp) / "OfferWatch-Pilot"

            def run(module, *args):
                return subprocess.run(
                    [sys.executable, "-B", "-E", "-s", "-m", module, *args],
                    cwd=dest,
                    capture_output=True,
                    check=True,
                    timeout=20,
                ).stdout

            ex = "examples/return/"
            record = json.loads(
                run(
                    "tools.sale_card", "compare", ex + "offer.html", ex + "sentence.txt"
                )
            )
            self.assertEqual(
                record, {"match": True, "changed": [], "markup": "unknown"}
            )
            self.assertTrue(
                json.loads(run("tools.sale_card", "check", ex + "offer.html"))[
                    "cart_label_compatible"
                ]
            )
            window = "examples/window/"
            packet = run(
                "tools.end_exchange",
                "publish",
                window + "before.json",
                window + "after.json",
            )
            (dest / "corrections.json").write_bytes(packet)
            result = json.loads(
                run(
                    "tools.end_exchange",
                    "review",
                    window + "before.json",
                    "corrections.json",
                    "--as-of",
                    "2026-12-08",
                )
            )
            self.assertEqual(
                [row[1] for row in result["changes"]],
                ["gained", "lost", "verify", "verify", "changed"],
            )
            self.assertEqual(
                json.loads(run("tools.cart_window", "reused"))["status"], "campaign"
            )
            self.assertEqual(
                json.loads(run("tools.cart_window", "extend"))["seconds_left"], 299
            )

            ex = "examples/option-updates/"
            body = run("tools.option_updates", "publish", ex + "history.json")
            self.assertEqual(
                body.replace(b"\r\n", b"\n"), (dest / ex / "three.html").read_bytes()
            )
            restored = json.loads(
                run(
                    "tools.option_updates",
                    "plan",
                    ex + "local.json",
                    ex + "base.json",
                    ex + "last.html",
                    "--at",
                    "2030-02-10T02:59:00Z",
                    "--recover-with",
                    ex + "current.json",
                )
            )
            self.assertEqual(restored["checks"], ["SIZE-1"])
            raw = run(
                "tools.woo_sizes",
                ex + "roster.json",
                "--rows",
                ex + "after.json",
                "--terms",
                ex + "terms.json",
            )
            self.assertEqual(
                json.loads(raw), json.loads((dest / ex / "current.json").read_bytes())
            )
            ex = "examples/subscription/"
            html = run(
                "tools.sub_page",
                "publish",
                ex + "seller.json",
                "--topic",
                "https://store.example/offers",
                "--hub",
                "https://hub.example/updates",
                "--campaign",
                "STORE",
                "--revision",
                "2",
            )
            (dest / "page.html").write_bytes(html)
            pair = run(
                "tools.sub_page",
                "inspect",
                "page.html",
                "--page",
                "https://store.example/lamp",
                "--hub",
                "https://hub.example/updates",
            )
            self.assertEqual(
                json.loads(pair),
                {
                    "self": "https://store.example/offers",
                    "hub": "https://hub.example/updates",
                },
            )
            ex = "examples/promotions/"
            result = json.loads(
                run(
                    "tools.promo_import",
                    ex + "permit.json",
                    ex + "after.json",
                    "--at",
                    "2026-12-26T05:08:48Z",
                )
            )
            self.assertEqual(
                result, json.loads((dest / ex / "seller.json").read_bytes())
            )
            result = json.loads(run("tools.promo_replay"))
            self.assertEqual(result["after"]["candidates"][0]["estimate"], 98500)
            ex = "examples/resend/"
            sample = run("tools.resend", "revise", ex + "first.html", ex + "next.json")
            self.assertEqual(
                sample.replace(b"\r\n", b"\n"), (dest / ex / "next.html").read_bytes()
            )
            outcome = json.loads(
                run(
                    "tools.resend",
                    "resume",
                    ex + "local.json",
                    ex + "next.html",
                    ex + "first.html",
                    "--at",
                    "2030-02-10T02:59:00Z",
                )
            )
            self.assertEqual(outcome["revision"], 2)
            self.assertEqual(outcome["candidates"][0]["code"], "perk02")
            for second, status in [("00", "check_cart"), ("01", "too_short")]:
                planned = json.loads(
                    run(
                        "tools.action_time",
                        ex + "local.json",
                        ex + "next.html",
                        ex + "first.html",
                        "--at",
                        "2030-02-10T02:58:" + second + "Z",
                        "--known-revision",
                        "2",
                        "--lead",
                        "60",
                        "--latency",
                        "60",
                    )
                )
                self.assertEqual(planned["status"], status)
                self.assertFalse(planned["armed"])
                self.assertEqual(planned["sent"], 0)
            ex = "examples/perks/"
            sample = run("tools.perks", "publish", ex + "seller.json", "--typed")
            self.assertEqual(
                sample.replace(b"\r\n", b"\n"), (dest / ex / "notice.html").read_bytes()
            )
            options = json.loads(
                run(
                    "tools.perks",
                    "pick",
                    ex + "local.json",
                    ex + "notice.html",
                    "--at",
                    "2030-02-10T02:59:00Z",
                )
            )
            self.assertEqual(
                [v["estimate"] for v in options["candidates"]], [95000, 100000]
            )
            ex = "examples/variants/"
            sample = run("tools.variants", "publish", ex + "seller.json", "--linked")
            self.assertEqual(
                sample.replace(b"\r\n", b"\n"), (dest / ex / "notice.html").read_bytes()
            )
            receipt = json.loads(
                run(
                    "tools.variant_once",
                    ex + "local.json",
                    ex + "seller.json",
                    ex + "quotes.json",
                    "--at",
                    "2030-02-10T02:59:00Z",
                )
            )
            self.assertEqual(receipt["receipt"]["sku"], "BED-KING")
            self.assertEqual(receipt["replay"], "complete")
            ex = "examples/digest/"
            short = run("tools.digest", ex + "prices.json", "--publish", "compact")
            self.assertEqual(
                short.replace(b"\r\n", b"\n"), (dest / ex / "compact.html").read_bytes()
            )
            matched = json.loads(
                run(
                    "tools.digest_focus",
                    ex + "approved.json",
                    ex + "compact.html",
                    "--format",
                    "compact",
                    "--rows",
                    "4",
                )
            )
            self.assertEqual(matched["hints"], [["UTC", 100000]])
            self.assertEqual(
                run("tools.digest_groups", "publish", ex + "seller.json"),
                (dest / ex / "public.json").read_bytes(),
            )
            grouped = json.loads(
                run(
                    "tools.digest_groups", "pick", ex + "local.json", ex + "public.json"
                )
            )
            self.assertEqual(grouped["relevant_pages"], 1)
            rule = "examples/rules/"
            old, new, patch = [
                rule + x for x in ("before.json", "next.json", "change.html")
            ]
            self.assertEqual(
                run("tools.rule_notice", "publish", new, "--previous", old),
                (dest / patch).read_bytes(),
            )
            self.assertEqual(
                json.loads(run("tools.rule_notice", "apply", old, patch))["snapshot"],
                json.loads((dest / new).read_bytes()),
            )
            updates = json.loads(
                run("tools.rule_watch", rule + "local.json", old, patch)
            )
            self.assertEqual(updates["entered"], ["W1", "W2"])
            self.assertTrue(json.loads(run("tools.rule_match", rule + "match.json")))
            changes = json.loads(
                run(
                    "tools.shipping_update", "replay", "examples/surprise/shipping.json"
                )
            )
            self.assertEqual(changes["checks"], {"all": 2, "plausible": 1})
            bands = json.loads(run("tools.price_bands", "examples/mail/bands.json"))
            self.assertEqual(
                bands["candidate_bands"], [[10001, 95000], [100000, 110000]]
            )
            self.assertEqual(bands["extra_below_upper"], [[95001, 99999]])
            schedule = json.loads(run("tools.turns_queue", "examples/turns/next.json"))
            self.assertEqual(schedule["choices"]["fresh"], [7, 8, 9])
            for kind, n in [
                ("arrival", 12),
                ("rotate", 0),
                ("terms", 24),
                ("delay", 20),
            ]:
                checked = json.loads(
                    run("tools.turns_audit", f"examples/turns/measured-{kind}.json")
                )
                self.assertEqual(checked["reached_watches"], n)
                self.assertFalse(checked["issues"])
            pooled = json.loads(run("tools.pool_cost", "examples/pool/dense.json"))
            self.assertEqual((pooled["baseline"], pooled["proposed"]), (201550, 2000))
            self.assertEqual(pooled["targets"]["100"]["max_private"], 515)
            quote = json.loads(run("tools.basket_choice", "examples/basket/stale.json"))
            self.assertEqual(quote["coupon_effect_krw"], 5000)
            self.assertEqual(quote["confirmed_choice"], "plain")
            self.assertEqual(quote["estimated_choice"], "use")
            relay = json.loads(run("tools.relay_watch", "examples/relay/delivery.json"))
            self.assertEqual(
                [k for k, v in relay.items() if v["eligible_quote"]], ["priced"]
            )
            wake = json.loads(
                run("tools.refresh_clock", "agent", "examples/wake/response.json")
            )
            self.assertEqual((wake["status"], wake["wait_ms"]), ("recheck_only", 12750))
            env = "examples/directory/"
            maps = json.loads(
                run(
                    "tools.sitemap_queue",
                    env + "approved.txt",
                    env + "old.xml",
                    env + "new.xml",
                )
            )
            self.assertEqual(maps["planned"], [{"line": 4, "reason": "changed"}])
            drops = run(
                "tools.market_queue",
                "build",
                env + "earlier.json",
                env + "current.json",
            )
            self.assertEqual(drops, (dest / (env + "drops.json")).read_bytes())
            plan = json.loads(
                run(
                    "tools.market_queue",
                    "plan",
                    env + "drops.json",
                    env + "local.json",
                    "--budget",
                    "2",
                    "--max-age",
                    "30",
                    "--at",
                    "1924992040",
                )
            )
            self.assertEqual(
                plan["planned"], [{"line": 3, "reason": "lower", "possible": 2}]
            )

            model = json.loads(run("tools.read_cost", "examples/scope/read-counts.csv"))
            self.assertEqual(
                [model[k]["total_reads"] for k in ("baseline", "shared", "refreshed")],
                [47, 17, 18],
            )

            self.assertEqual(
                json.loads(run("pilot.display_cli", "demo/practice-display.json")),
                self.trial["summary"],
            )
            draft = run(
                "tools.sale_times",
                "examples/start/merchant.json",
                "--input",
                "merchant",
                "--binding",
                "examples/start/binding.json",
                "--at",
                "2032-01-01T00:00Z",
                "--preview",
                "json",
            )
            self.assertEqual(
                json.loads(draft), {"sku": "OW-M1", "validFrom": "2032-01-02T01:02:21Z"}
            )
            run("tools.change_drill", "--make", "changes.zip")
            with zipfile.ZipFile(dest / "changes.zip") as packet:
                (dest / "answer.json").write_bytes(packet.read("reference.json"))
            self.assertEqual(
                json.loads(run("tools.change_drill", "--score", "answer.json"))[
                    "correct"
                ],
                96,
            )
            args = (
                "tools.public_time",
                "examples/start/merchant.json",
                "--input",
                "merchant",
                "--binding",
                "examples/start/binding.json",
                "--at",
                "2032-01-01T00:00Z",
            )
            run(*args, "sample.zip")
            with zipfile.ZipFile(dest / "sample.zip") as z:
                self.assertEqual(z.namelist(), ["notice.html", "notice.md"])
            run(*args, "--receipt", "examples/start/receipt.json")
            exercise = json.loads(
                run("pilot.merchant_reuse", "examples/merchant/synthetic-reuse.csv")
            )
            self.assertEqual(exercise["first_campaign"]["tenfold_threshold"], "not_met")
            run("pilot.merchant_cases", "private/merchant-kit")
            empty = json.loads(
                run(
                    "pilot.merchant_reuse",
                    "pilot/merchant-reuse.csv",
                    "--assignments",
                    "private/merchant-kit/private/assignments.csv",
                )
            )
            self.assertEqual(empty["first_campaign"]["tenfold_threshold"], "withheld")
            guide = (dest / "pilot/merchant-join.ko.md").read_text(encoding="utf-8")
            for name, block in zip(
                ("plan", "saved"),
                re.findall(r"~~~csv\n(.*?)~~~", guide, re.DOTALL),
                strict=True,
            ):
                (dest / (name + ".csv")).write_text(block, encoding="utf-8")
            joined = json.loads(
                run(
                    "pilot.merchant_join",
                    "plan.csv",
                    "saved.csv",
                    "--observed-rows",
                    "2",
                )
            )
            self.assertEqual(
                joined["issues"],
                [{"plan_row": 2, "cause": "shifted", "disjoint": True}],
            )

    def test_rejects_symbolic_link_to_unlisted_source(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "docs").mkdir()
            (root / "private.csv").write_bytes(b"private")
            (root / "docs/frames.ko.html").symlink_to(root / "private.csv")
            with patch.object(pilot_kit, "ROOT", root), self.assertRaises(ValueError):
                pilot_kit.package()
