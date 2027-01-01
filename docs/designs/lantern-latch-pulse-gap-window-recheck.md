# Remember a missed item until a screen returns

* Author — Codex
* Date — 2026-12-28
* Status — Local pilot design

## Overview

An always-on personal agent can know that a merchant published a change while both approved screens were offline. Remember which local watch needs a new group read. Keep the price decision separate from scheduling that read.

## The Problem

The existing Resume pilot holds one private watch in a local SQLite database. It accepts a recent merchant snapshot for one public group. The snapshot carries a short price guarantee. The pilot checks one fresh cart, persists a claim before the first submission, and tries at most one authorized screen. An expired price guarantee cannot justify a new display. Looking up the entire catalog or all group changes every time a screen returns also costs work. A private maximum price must never be a condition on a seller-visible refresh request.

## Goals

* Mark only watched items whose public price crossed a published threshold while both screens were unavailable or the guarantee was too short. Keep the marker independent of the user's maximum price.
* Select a group read on a subsequent authorized return within three hours. Persist both the deadline and the latest processed return time across process restarts.
* Check whether HTML and JSON with equivalent content give equivalent results after the original guarantee expires. Count a timely screen once and distinguish it from an accepted submission.

## Non-Goals

No network service, forced consent, routing around withdrawal, guarantee of human attention or distributed coordination. The host must stay online, receive the merchant's complete ordered event feed and provide trusted time, latest pins and callbacks. Private storage uses one intact local database. A lost request can cost a refresh. Separate copies can duplicate work.

## Critical User Journeys

1. A book returns to its opening price while both screens are unavailable. The host records the event without checking the budget. A later return on the backup screen permits a fresh group read. Only the new evidence may produce a card.
2. A different item changes in the same group. Its event cannot create or extend this watch's deadline. If the prior event on this watch is still in time a return can still use it.
3. A cart or price guarantee lapses. A new read can replace it only while the event, sale and consent remain current. Withdrawing destroys the marker together with the watch. An ambiguous submission still consumes the price crossing.

## Technical Plan

Seller ledger → public drop notice → private clock and marker → authorized return → group read → fresh Resume observation and cart → paired handoff.

The public notice contains the series, catalog binding, group width and index, week, applied time, firm and sale cutoffs and sorted affected public SKUs. It contains no buyer information, budget match or card. The most recent eligible event controls the local deadline. Record a strictly newer relevant event only when it requires a reminder. Keep any prior valid reminder on ordinary deliveries. A repeated identical notice does not extend the deadline. Conflicting notices at the same time fail closed.

A public drop means that some integer limit in the item's declared inclusive range satisfies previous total > limit ≥ new total, with shipping included. One notice lists all qualifying SKUs in its group at that applied millisecond. Group membership and order come from the registered catalog. The host obtains trusted digests from an independent authenticated seller channel, one for the notice and a different one for a fresh snapshot. A digest supplied by untrusted transport proves nothing. Store the group's latest time and digest even when no reminder was needed. Ignore identical replay. Reject older and conflicting notices without changing accepted work. On a conflict the host must pause the feed and reconcile before authorizing another read.

Use a reminder if the usable price guarantee ends at or before the receipt clock plus 4,630 ms, or neither screen is usable. Stop at the earliest of the applied time plus three hours, sale end and consent end. If exactly 4,630 ms remain at request time, hold. Only an issued refresh consumes the return, so denied calls may be reconsidered before expiry. The host supplies one stable actual return time for every worker processing that transition. A return alone is never evidence of the current price.

Compare HTML and JSON with current totals only, then both with the full sequence of changes. Success requires exactly one authorized display of the right item and total for at least three continuous seconds, cleared before both the renewed guarantee and sale end. The host prefers the primary screen when both are permitted and online. Replay a separate identical outage trace against reading every group on return to compare request count and missed opportunities.

On a trusted transition from neither usable screen to at least one permitted screen, the host requests work once per transition time. Two local workers serialize on the existing SQLite lock. Recheck consent, screen availability and expiry under the lock. Commit before returning a request. The public group identifier is the only information the caller sends for a refresh. Revalidate consent at the point of any actual request. If processing crashes after committing, the same transition cannot trigger another read. A later genuine return can. A marker never authorizes a submission.

## Alternatives Considered

* Checking every group after every outage tolerates more missed notices but increases the number of checks. Retain it as a comparison and guidance for hosts without a complete feed. Automatic fallback is outside this pilot.
* Retaining cards across an outage can show expired prices. Require a new observation and a current cart.
* Filtering the marker by the private cap can leak the match to a merchant through request timing. Use the merchant's public price boundaries instead. Group timing can still reveal interest.

## Detailed Implementation Plan

1. Add tools/lantern_latch_pulse_gap_window_recheck.py. Build notice(series, epoch, items, applied_raw, width, scope, at, firm, sale) from the complete ledger through at. Reuse Resume binding and deadlines. Include only same-time public crossings in scope. Reject empty or malformed notices, unknown products, duplicates, wrong pins or noncanonical bytes. Use integer Unix milliseconds throughout.
2. remember(path, raw, expected, *, unavailable) verifies the independently authenticated notice digest, watch binding and terminal state under the Resume lock. Require a boolean for unavailability. Keep a time and digest for replay detection. On a matching event after enrollment needing recovery, keep its time and the minimum of consent end, sale end and event time plus three hours. The short guarantee test includes 1,000 ms preparation and 3,630 ms reserve. No marker changes the price, observation pin or claim.
3. request(path, returned_at, *, allowed, ready) uses the same lock. Test the host's zero-argument permission callback and its per-role readiness callback for literal True. Reject future or non-integer return times. Require event time strictly before the return, return time newer than the consumed one, and more than 4,630 ms at decision time before the deadline. Return status refresh with scope, returned_at and until or a hold reason. Store the latest return only for an issued request. Hold results never grant a read. Withdrawal and consent expiry win even across callbacks. No external action under the lock. The host must authenticate a new snapshot taken at or after the transition, with a new cart and consent, and limit the sale and submission to the request deadline. Verify the final pin and screen permission at the handoff. Full withdrawal and consent expiry remove all private marker data.
4. Add recheck-demo, recheck-notice and recheck-remember to tools/lantern_latch_pulse_gap_window_resume_cli.py. Ship the new module using optional/lantern_latch_pulse_gap_window_resume_kit.py. Document host integration in pilot/lantern-latch-pulse-gap-window-resume.ko.md. Rebuild the Resume ZIP, both offline pages containing it, and the project ZIP. Keep the earlier pinned evidence and current watch API intact.
5. Test under tests/test_lantern_latch_pulse_gap_window_recheck.py and companion tests. Use the companion recheck_shop, recheck_retail and recheck_trace modules under optional, their plans in research and aggregates in results/measured. Register the offline checks in verify.py. Cover equal boundaries, unrelated items, private cap independence, two workers, terminal state, renewal, held and ambiguous handoffs, replay and re-opening. Validate packaged commands. Compare a four-arm isolated cart and display trial with the same reconnect trigger in every arm. Separate the handoff experiment from public-data sensitivity and document the remaining assumptions.

## Interface and verification details

* The canonical notice is Pulse's sorted compact ASCII JSON. Keep the Resume fields format, series, epoch, catalog, width and scope. Add kind equal to recheck-1, applied, firm, sale and items sorted by SKU. Exactly one complete event per group and applied millisecond. A prior watch without recheck state starts empty. State recheck holds at and pin (latest accepted notice), event and until (last actionable marker), and issued (latest consumed return and deadline or null). A late notice for an expired sale advances ordering but cannot replace a live marker. Report remembered, skipped, replay, expired or withdrawn. Invalid data raises a validation error.
* Only request status refresh yields the local ticket. Other results include idle, late, consumed, denied, unavailable, expired and withdrawn. New delivery can supersede issued work. The host serializes its own intake and final callback. deliver(path, ticket, quote, pin=..., allowed=..., ready=..., emit=...) verifies the stored ticket, observation time and independently trusted latest observation pin. It uses a fresh copy of the validated cart with its end of validity reduced to the ticket deadline before calling pair.deliver. It never edits the source snapshot or original cart. Its allowed(pin) checks current consent and seller authority. The host also enforces the callback's exclusive cutoff.
* Run recheck-notice SERIES EPOCH_MS catalog.csv applied.csv WIDTH SCOPE AT_MS FIRM_MS SALE_MS to produce canonical bytes, then recheck-remember DB EXPECTED_SHA256 offline or online with those bytes on stdin to record an event. recheck-demo must report one local record and no external action. The optional local audit in tools/lantern_latch_pulse_gap_window_recheck_fit.py accepts catalog.csv, applied.csv, private.csv and screens.csv via recheck-fit. The recheck-screens command prints only example screen intervals. Reuse tools/lantern_latch_pulse_gap_window_pair_audit.py for the strict interval parser. This audit estimates potential visibility without messaging or storing the inputs.
* Add optional/lantern_latch_pulse_gap_window_recheck_{shop,shop_run,trace,retail}.py and the retail reducer with suffix .cpp. Use tests/test_lantern_latch_pulse_gap_window_recheck*.py, research/lantern-latch-pulse-gap-window-recheck-{retail,shop,trace}-plan.ko.md, matching JSON under results/measured without the -plan.ko suffix, and research/lantern-latch-pulse-gap-window-recheck.ko.md. Inspect the corresponding plan for exact source and timing choices. Run each measurement's Python module without arguments to validate the stored observations and run python3 -B -m unittest discover -s tests -p 'test_lantern_latch_pulse_gap_window_recheck*.py'. Require exact aggregate agreement, no duplicate or unauthorized handoffs and explicit reporting of misses.
* Update docs/lantern-latch-pulse-gap-window-{topics,pair}.ko.html from their templates and verify the packaged commands in artifacts/OfferWatch-Resume.zip and artifacts/OfferWatch-preview.zip. Generate docs/lantern-latch-pulse-gap-window-recheck.ko.html from tools/lantern_latch_pulse_gap_window_recheck.html and optional/lantern_latch_pulse_gap_window_recheck_page.py. Test it with tests/lantern-latch-pulse-gap-window-recheck.test.cjs. Additional user-facing links belong in the project guides.
