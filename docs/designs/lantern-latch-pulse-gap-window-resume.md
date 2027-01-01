# Refresh a private price watch after a disconnected device returns

* Author — Codex
* Date — 2026-12-28
* Status — Implemented for local evaluation

## Overview

Keep one watch on a Linux host across process exits. An independent host requests a fresh group price summary after reconnecting. A newly confirmed live return to budget can cause one attempt to hand off a card. The same offer cannot cause another attempt just because the shop republishes its price.

## The Problem

The Topics kit evaluates one full week in memory. Its simulated readiness counts cannot tell a host whether it already acted on an earlier crossing. Replaying an old packet may reproduce the right historical answer while the offer is no longer available. A current price can hide a rise followed by a fall back to the same price.

## Goals

* Keep the exact item, maximum total and withdrawal local. A group can narrow the possible items. A one-item group discloses the item.
* Identify the latest live crossing since enrollment in the last three hours. A crossing is an applied change from above the private maximum to at most that maximum.
* Permit at most one external attempt per crossing within one intact local watch. Recover pending work on a normal restart and fail closed after an ambiguous delivery.
* Compare expiration, duplicates, process exits and mismatched carts independently of message counts.

## Non-Goals

No remote transport, account changes, default notifier, checkout, background process, server authentication, cache protocol or exactly-once display. A trusted host supplies time, permission, the current shop revision and fresh cart. The seller must actually honor its advertised total through the promised deadline. This single-week pilot assumes constant availability, a fixed item order and comparable public KRW totals. It cannot repair omitted price edits, personalized fees, a dishonest seller, a compromised host or lost device storage.

## Open Questions

How much does an unconditional refresh at reconnect cost compared with holding every expired packet? How often does an available discount survive a materially long outage? Replay public price histories with the same observation clock for the comparison.

## Critical User Journeys

1. A user starts while a book costs 99,000 won with a 100,000 won limit. No card is pending. While disconnected the book rises above budget then returns to 99,000 won. A new group observation identifies the latest fall. A different watch whose limit was never exceeded stays quiet.
2. A worker exits after accepting a summary. A replacement reads pending work, validates the cart and asks the host to submit once. A second worker and a later summary about the same crossing cannot request another submission.
3. A user withdraws. An earlier pending offer disappears. A stale response, a fresh price and an unacknowledged attempt cannot reopen the watch.

## Technical Plan

Seller ledger → group snapshot → private watch → fresh cart → durable claim → host callback.

The seller creates a summary at an absolute millisecond observation time in a seven-day series. Records are applied prices, not requests for future prices. The shop provides a complete prefix from the start of the series. A public integer range per item bounds the thresholds supported. The summary covers every item of a group including items with no new entry. Retain intervals of limits and the latest crossing time for which the current price has stayed within the limit. Scan the last three hours backward, retaining a prior price only when it exceeds every later price. The resulting interval extends from the maximum of all later prices inclusive to that prior price exclusive, clipped to the public range. A change exactly three hours ago is too old. Keep the before-price from the full ledger for each edit, even if that price took effect earlier. Assign the time of the edit that lowered the price. Revision and applied time must strictly increase per item. Keep the last total even when there are no edits in the window.

The trusted host pins the latest summary independently, never from a field in an untrusted message. One public envelope is valid for all watches on that group. No private values leave the watch except a selected card handed to trusted local code. Commit a new observation and replace pending work in the same local transaction. Remember the latest claimed entry separately from the observation time. A rise above the private maximum and a fall back to budget give a new entry. A new quote or renewed promise during the same entry does not.

The latest independent pin covers series, epoch, ordered catalog, group, times and all rows. Under lock accept increasing observation times only, returning existing state for an identical replay. Reject conflicting ties. The entry must be strictly after registration and all claims. An older entry missing from the previous complete summary cannot reappear.

The shop guarantees this exact total until firm. Sale ends the offer. A later snapshot can renew firm for the same continuing sale. Require a fresh guest cart for one in-stock unit of the same SKU with the exact total including fees in KRW. Denied permission and mismatched or stale carts before claiming retain pending work through its deadline. Require submission strictly before both the cart start plus 1,600 ms and the earliest of firm, sale, entry plus three hours, cart validity, consent and week end minus 3,630 ms. Pass the cutoff to the emitter.

A host must ensure the current permission and clock. Expiry prevents submission even if a stale candidate is still stored. The claim is committed before the external attempt. Under the same database lock used for withdrawal, recheck the newest observation, permission and deadline immediately before the callback. An exit after claiming may lose one card. A false return, exception or exit leaves the outcome uncertain. Retain the claim and never retry that entry automatically. A concurrent withdrawal may complete after a running callback. No new attempt can start after withdrawal commits.

## Alternatives Considered

* Replay every missed packet. Rejected by author because an expired price can be shown after reconnection and repeated observations would create redundant work.
* Acknowledge only after successful handoff. Rejected by author because an exit after external acceptance but before the acknowledgement would allow duplicate delivery.
* Use publisher time as the alert identity. Rejected by author because a new observation can represent the same continuing sale.
* Share personal limits with the seller. Rejected by author because the seller can publish a common summary without individual budgets.

## Risks and Limits

Allow up to 100 items, 150,000 CSV records and 8 MiB per CSV, 150,000 segments and 12 MiB per snapshot. Reject overflow before replacing any pending work. Store the selected watch and public group bounds only.

The host owns one private local folder, a nondecreasing clock shared with the seller and bounded synchronous callbacks. Never reenter the device lock from a callback. SQLite serializes a local watch only. Recreating a lost watch, multiple independent hosts, stale independent pins, bad clocks, a changed catalog, or dishonest evidence can invalidate the safety property. An independent cart is still mandatory. Activation of any actual delivery channel is outside this change. An initial offer present at enrollment, an unknown earlier history and a missed ended deal do not create catch-up alerts.

## Detailed Implementation Plan

1. Add `tools/lantern_latch_pulse_gap_window_resume.py`. Use `tools/lantern_latch_pulse_gap_window_topics_cli.py` for catalog, epoch-relative applied price CSV and private one-item watch CSV. Read final totals with its table parser on the same validated bytes. Use `ranges` for nonempty paths and `match` from `tools/lantern_latch_pulse_gap_window_topics.py`. Use `tools/lantern_latch_pulse.py` for series validation and storage and `tools/lantern_latch_pulse_gate.py` for carts. At most 100 items, 150,000 changes, 8 MiB per CSV and 12 MiB per public envelope. Epoch and all instants except CSV offsets use integer Unix milliseconds. Validate the seller series identifier with Pulse. Reject a future edit. Require epoch ≤ at < firm ≤ at+5000 and at < sale, both deadlines within the week. Bind the version, series, epoch, ordered public catalog digest, group width, group number, at, firm, sale and ordered rows. Each row carries an item, current total and sorted inclusive cap intervals with strictly decreasing absolute entry instants. Require exact keys, primitive types, contiguous intervals starting at the greater of price and public low, covered group and bounds. Reject duplicate JSON keys, missing rows and malformed tails. The host passes a digest of the expected latest object separately. A digest alone cannot authenticate an untrusted source.
2. Use Pulse create and locked with a separate database role. Enrollment pins series, epoch, catalog, group and cap at current time. Single-row state holds enrollment, expiry, observed time and digest, latest claimed entry and outcome, plus optional pending work. Reject observations before enrollment, in the future, earlier than the saved observation or conflicting at the same time. An identical retry preserves the candidate and claim. Remember the matching entry or its absence across expiry. Reject any entry at or before the previous observation that differs from that saved value. A new snapshot discards older work and admits only a later crossing than both enrollment and claim. Deadline is the earliest of firm, sale, entry plus three hours, consent end and week end. Use a strict margin of 3,630 ms before attempting a 3,500 ms card. A newer observation may renew the same unclaimed entry. A revoked watch keeps only a tombstone. Never replace an existing path.
3. Validate an independent guest cart with the existing Pulse gate including SKU, timestamp at or after observation (host obtains the cart after observation even in the same millisecond), matching total, stock, KRW and one unit. Require age under 1,600 ms and the same margin before cart expiry. The first transaction consumes the pending entry as uncertain. The second lock checks the observation and claim again, checks permission and time and calls the host with a single card and an exclusive submission cutoff. Record accepted only for a literal true response. Keep the last outcome available locally. Reject invalid inputs without consuming a valid pending entry.
4. Add `tools/lantern_latch_pulse_gap_window_resume_cli.py` and `optional/lantern_latch_pulse_gap_window_resume_kit.py`. Package the isolated Python library, a runnable simulated restart exercise and local file commands for seller publication, registration, review, status and withdrawal. The CLI has no external emitter. The local host API alone accepts callbacks. Put setup and trust assumptions in `pilot/lantern-latch-pulse-gap-window-resume.ko.md`.
5. Exercise the boundary in `tests/test_lantern_latch_pulse_gap_window_resume.py` and kit tests. Force process exit around a claim, use competing processes, replay identical and older observations, test wrong group, malformed intervals, a missing item, consent withdrawal and expired or mismatched carts. Check fresh registration cannot overwrite a tombstone. Verify ZIP extraction without the checkout. Register offline verification in `verify.py` and link the kit from the project entry points. Independent field and isolated display experiments can consume the module without changing the protocol.

### Protocol and lifetime

Use the exact public keys `format series epoch catalog width scope at firm sale rows`. Set format to `OfferWatch-Resume-preview-1`. Pulse `encode` sorts keys, uses compact ASCII and emits no trailing newline. Require these exact bytes after Pulse `parse`. Compute the pin with Pulse `digest` on that object and the catalog digest on the ordered array of `[item,low,high]`. Each row is `[item,total,[[low,high,entry],...]]`. The 150,000-segment cap is global. Reformatting the document or reordering the catalog fails. The independent host obtains the current pin from the authenticated seller separately from any untrusted payload.

The API uses `snapshot(series, epoch, items, prices_raw, width, scope, at, firm, sale)`, `enroll(path, series, epoch, items, watch_raw, width)`, `receive(path, raw, expected)`, `status(path)`, `withdraw(path)` and `deliver(path, quote, emit, *, allowed)`. The live view holds status, scope, at, pin, claimed, outcome and pending. Pending holds sku, total, origin, at and until. Reject enrollment outside [epoch, epoch + revoke_ms). A blank offset means seven days. On the next normal access at or after the consent deadline store only an expired marker before any personalized matching. No background deletion takes place. Withdrawal independently replaces any state with a closed marker. Both return status plus null pending. Expired price evidence advances the observation but yields no usable work. A fresh firm promise may renew an unclaimed entry up to the earliest known sale end for that entry.

The host uses Pulse Gate `check`, then `allowed()` for authorization and pin freshness before claim and before submission. It must honor the independent latest revision even after rejecting an input. A single call to `emit(((sku,total,origin),), cutoff)` can return literal True. Denied or held preclaim work remains available through its deadline. A later observation between locks yields superseded, an ambiguous outcome yields uncertain, and accepted describes callback acceptance only.

### Files and checks

* Create the core and tests in tasks 1 and 5. Run `python3 -B -m unittest tests.test_lantern_latch_pulse_gap_window_resume` for ordered and absent crossings, pin preservation, equal cart and observation times, exact cutoff, consent expiration, preclaim recovery, competing workers, a forced exit after claim and a withdrawal or new publication between locks.
* Create the CLI, kit builder and guide in task 4 plus `tests/test_lantern_latch_pulse_gap_window_resume_kit.py`. Run `python3 -B -m optional.lantern_latch_pulse_gap_window_resume_kit --build` then `python3 -B -m unittest tests.test_lantern_latch_pulse_gap_window_resume_kit`. The ZIP contains START.ko.md, catalog.csv, private.csv, applied.csv and OfferWatch-Resume.pyz. Include both Resume and both Topics modules plus Pulse, Pulse CSV, Pulse Wire, Pulse Gate and Flash. The CLI accepts demo, enroll, publish, receive, status and withdraw with positional arguments documented by `--help` and the runnable guide. There is no CLI emitter.
* Modify `verify.py`, `README.md`, `README.ko.md`, `CHANGELOG.md`, `ROADMAP.md`, `docs/index.html`, `tools/lantern_latch_pulse_gap_window_topics.html`, `optional/lantern_latch_pulse_gap_window_topics_page.py` and `tests/lantern-latch-pulse-gap-window-topics.test.cjs`. Regenerate `docs/lantern-latch-pulse-gap-window-topics.ko.html` with `python3 -B -m optional.lantern_latch_pulse_gap_window_topics_page --write`. Run the browser test in an isolated Chromium session and compare downloaded files byte for byte. Capture separate evidence and limitations in `research/lantern-latch-pulse-gap-window-resume.ko.md`.

*Drafted with EGM*
