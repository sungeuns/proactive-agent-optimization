# Select one of two authorized screens for a private price watch

* Author — Codex
* Date — 2026-12-28
* Status — Implemented as a local pilot

## Overview

A user already has a watch on a single trusted host. They explicitly allow a second screen to receive the same offer when their preferred screen is unreachable. Keep one watch and one durable claim for both routes. One item crossing the user's price limit can cause at most one submission attempt across both screens.

## The Problem

The existing Resume pilot can forget an offer while the user's screen is offline. In the [staggered six-hour outages](../../research/lantern-latch-pulse-gap-window-resume.ko.md), instant processing after price application on one device could reach at most 84.98% and 85.41% of the same timely hourly opportunities. Both route counts use this same denominator. Submission and visible pixels cannot establish human attention. Copying the database to another host would let both devices act on the same entry. A receipt lost after a real submission cannot safely tell the host whether it should try the other screen.

## Goals

* Give a single authorized owner a choice between two local host callbacks. Prefer primary when both routes are currently authorized and reachable.
* Retain pending work if both routes are unavailable before the claim. Keep the price, fresh cart, permission, registration and withdrawal boundaries of Resume.
* Compare same-price returns and current price under matched schedules. Separate the value of information from the value of a second route. Count lost, duplicate and wrong-route attempts and recorded screen spans separately.

## Non-Goals

No shared files across computers, remote discovery, unattended enrollment, OS notification service, external message or purchase. No transport registration, distributed lock, timeout takeover, exactly-once receipt or guarantee of a timely human view. The caller controls the host, authenticated seller, current pin, trusted time, private storage, checkout and explicit per-screen permission. We measure artificial outages separately from isolated screen trials.

## Critical User Journeys

1. A watched book rises above budget and returns to its old price. The cart agrees. Only the backup is available. One backup attempt consumes the entry. When the primary returns the same price crossing remains consumed.
2. Both screens are unavailable. A later call with a fresh cart before the exclusive cutoff may claim the pending entry. After cart expiry a new cart suffices if the offer remains actionable. A lapsed price promise requires a new observation. Expired consent permanently closes the watch. No long-lived queue stores a ready-to-display price.
3. Both workers race. Only one can commit a claim. Losing permission, a process exit, a callback exception or a missing receipt after this commit can lose one card. None authorizes a second attempt.
4. A user withdraws the watch before a call. No callback can start after withdrawal commits. Revocation of just one route removes only that route, as determined by the trusted host for each call.

## Technical Plan

One trusted host uses the existing Resume database for enrollment, fresh observations, current work and withdrawal. Do not change the seller envelope. No route name, subscriber identity or device budget enters a public response. Check the host's independent latest pin against the observation under the same lock as selection. Never infer availability or permission from seller data. The two roles are fixed local callback labels. No screen-specific identifiers enter durable storage.

Under the first write lock, check expiry and pinned work, verify global permission, check the independent cart and select a ready route. Both callbacks and clocks can change. Require literal True from permission and readiness. After those calls recheck time and deadlines immediately before claiming. Persist the origin as uncertain and clear pending work. Under a second write lock, check the same pin, claim, authorization, readiness and time again. Run primary-first selection from scratch in both phases, even if the previously preferred role remains reachable. An attempt on a role different from that final selection is a wrong-route attempt. No attempt follows any ambiguous outcome. Return a route only when the host callback was invoked. A failed callback must never trigger an automatic fallback.

## Alternatives Considered

* Issue the same packet to two separate watch files. Rejected because the same price episode could generate two cards.
* Send on both routes and dismiss the later duplicate. Rejected because a user could see both before dismissal and withdrawal would race two owners.
* Reuse Resume deliver with an earlier status check outside its lock. Rejected because a more recent observation can replace an old pin before the claim. Preserve the older pilot's measured source while using its state, validation and locking helpers directly.
* Retry only after a timed-out receipt. Rejected because the first screen could have displayed the offer before losing its response.

## Risks and Limits

Use an intact private local database, a nondecreasing clock and quick synchronous callbacks that never reenter the watch. An emitter checks time and permission itself and submits once before the exclusive cutoff. The callback may overlap a withdrawal waiting on the database. The host must maintain coherent access checks until submission. A database lock cannot freeze the authority outside this host. The emitter must revalidate the current independent pin and authorizations atomically with submission or serialize any changes through that point. Two devices can share power or connectivity failure. Count this explicitly. Running an extra screen does not establish a new independent path.

## Open Questions

How much opportunity overlap remains under independent, partly shared and identical downtime? What is the coverage penalty of correlation? Can a fallback improve timely submissions without helping if the price history is missing?

## Detailed Implementation Plan

1. Create `tools/lantern_latch_pulse_gap_window_pair.py` with `deliver(path, quote, *, pin, allowed, ready, emit)`. Use `tools/lantern_latch_pulse_gap_window_resume.py` terminal and view with Pulse locked and ROLE. Require a lower-case 64-hex pin. Compare with the stored observation before any host function and once more under the second lock. Call allowed(pin) for current global watch consent and independent latest pin verification and ready(role) for that role’s authorization and reachability together. Both are synchronous and side-effect free. Pulse locked in `tools/lantern_latch_pulse.py` uses a SQLite immediate transaction with Resume’s role. Use `tools/lantern_latch_pulse_gate.py` check for quote shape, times, currency, quantity, fee and total. A role must be primary or backup. Check the existing Pulse gate on a fresh one-unit guest quote, matching total and stock. The exclusive cutoff is min(cart start + 1600, min(cart expiry, work expiry) − 3630) in absolute Unix milliseconds. The stored work ends at the earliest of price guarantee, known sale end, consent and three hours after entry.
2. Return status and route only. Before the claim, empty, withdrawn, denied, unavailable, expired, superseded or held mean no attempt. Invalid inputs raise and do not consume pending work. A pin identifies an observation. The origin is the applied instant of the last transition from above the private limit to at or below it. A later observation can refresh a promise with the same origin. Only another rise above the limit followed by a new qualifying drop can produce a later claim. Preserve claim and pin after commit. Held means a mismatched total or out of stock. Expired can describe the cart cutoff, price deadline or permanent end of consent. Consult Resume status before obtaining another cart. After claim a superseding observation or an expired or withdrawn watch may prevent invocation. Otherwise keep uncertain until literal True from emit(role, ((sku,total,origin),), cutoff) yields accepted. A non-True result is uncertain with the attempted route. Propagate exceptions. On reentry never submit a claimed origin. Keep prior single-screen callers interoperable.
3. Extend the existing local Resume ZIP with the new module, a two-screen simulation command, setup and trust boundaries. Modify `tools/lantern_latch_pulse_gap_window_resume_cli.py`, `optional/lantern_latch_pulse_gap_window_resume_kit.py` and `pilot/lantern-latch-pulse-gap-window-resume.ko.md`. Keep every old command and filename. Add a local capacity audit for pre-verified discount windows and separately authorized periods of availability, with no identifiers in the result. This is an idealized upper bound using supplied intervals. Do not include a real emitter. Test extraction, real process exits before and after submission, rival workers, stale pin, changing routes, exact cutoffs, permission and withdrawal in `tests/test_lantern_latch_pulse_gap_window_pair_device.py`.
4. Freeze separate price and screen experiment plans. Link verified results from the existing Topics offline page and entry points, regenerate its bundled ZIP and add offline checks to `verify.py`. Run the device tests, the ZIP demo under isolated Python and the offline Chromium download suite. Keep historical experiment sources unchanged.

### Return and replay rules

The reply is exactly `{"status": text, "route": role_or_null}`. With a closed or expired watch only the terminal marker survives. A malformed pin is rejected. A well-formed pin that conflicts with a stored observation yields superseded even with no pending entry. A watch with no observation is empty. The pin persists until supersession and the most recent claim survives until the next claim or closure. A missed submission cutoff or new denial after claiming yields uncertain unless the whole watch expired or was withdrawn. A racing new observation yields superseded. The route is null for all no-call outcomes. A caller must read status to see whether work is still eligible. After a claimed loss, verify both single and paired delivery stay silent. Test a changed independent pin before and after claim and the host's final guard during an availability callback.

### New files and validation

* Create `tools/lantern_latch_pulse_gap_window_pair_audit.py`. The existing ZIP includes both pair and pair_audit modules. Regenerate `artifacts/OfferWatch-Resume.zip` with `python3 -B -m optional.lantern_latch_pulse_gap_window_resume_kit --build` and copy exactly those bytes to the top of the unpacked preview. No root kit is tracked in the checkout. Existing Resume commands are unchanged. `pair-demo` records one local backup after unavailable, then empty on retry. The statuses and routes arrays are separate. `pair-example` prints a synthetic CSV. `pair-fit windows.csv` uses kind,start_ms,end_ms with half-open weekly offsets and at most 50,000 data rows and 2 MiB. Reject overlap, duplicates or disorder within each kind. Only adjacent intervals of the same screen merge. Each verified DEAL counts once. Require a continuous PRIMARY or BACKUP slot exceeding 4,630 ms within both the deal and the first three hours. Report the count possible per screen, their intersection, union and increment over primary, infeasible and too-short counts, earliest routing with primary ties, and whether 95% is possible. Invalid commands give a redacted hold and exit 2.
* `pair-release catalog.csv applied.csv WIDTH AFTER_MS THROUGH_MS` reuses Topics CSV and crossing helpers. Return each effective public drop time in (after, through] with the distinct sorted group numbers at that instant. Reject future revisions. Apply no artificial scheduling delay to a ledger of effective times. There are no personal inputs. The response contains mode, sent=false and events. This is a trigger list only.
* Create `tests/test_lantern_latch_pulse_gap_window_pair_audit.py` and `tests/test_lantern_latch_pulse_gap_window_pair_release.py`. Exercise the audit and release against independent enumerations including exclusive deadlines and multiple updates at once. Run `python3 -B -m unittest discover -s tests -p 'test_lantern_latch_pulse_gap_window_pair*.py'`.
* Five separate price, timing and display studies use the stems `lantern-latch-pulse-gap-window-pair`, `-pair-seeds`, `-pair-pace`, `-pair-market` and `-pair-shop` with the same prefix. For each create `research/<stem>-plan.ko.md`, `results/measured/<stem>.json`, `optional/<stem>.py` and `tests/test_<stem>.py` with underscores in Python names. Plans specify the original hourly denominator, fixed seller constraints, outage schedules and costs separately from screen grading. Create `optional/lantern_latch_pulse_gap_window_pair_shop_run.py` for the opt-in isolated shop. Report limits in `research/lantern-latch-pulse-gap-window-pair.ko.md`.
* Create `tools/lantern_latch_pulse_gap_window_pair.html`, `tools/lantern_latch_pulse_gap_window_pair.js`, `optional/lantern_latch_pulse_gap_window_pair_page.py`, `docs/lantern-latch-pulse-gap-window-pair.ko.html` and `tests/lantern-latch-pulse-gap-window-pair.test.cjs`. Run `python3 -B -m optional.lantern_latch_pulse_gap_window_pair_page --write`. Modify the Topics template `tools/lantern_latch_pulse_gap_window_topics.html` and rebuild `docs/lantern-latch-pulse-gap-window-topics.ko.html` with its matching page module. Update `README.md`, `README.ko.md`, `docs/index.html`, `ROADMAP.md`, `CHANGELOG.md` and `verify.py`. Check both pages using Chromium offline, the isolated download, the status and permission fixtures, the original one-watch tests and package byte equality.

*Drafted with EGM*
