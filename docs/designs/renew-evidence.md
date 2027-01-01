# Can a store verify a price alert on a screen?

* Author — sungeuns project, pilot drafted by Codex
* Date — 2026-12-30
* Status — Local research design

## Overview

The existing dispatch player compares agents in an isolated shop. Its field calculator accepts totals. The next pilot helps a shop and an agent operator derive those totals from their own local records. They can check a proposed reduction in missed opportunities without selecting only displays that left a receipt.

## Goals and limits

A consenting test enrolment and a single eligible offer change form one unit. Freeze that list before the experiment. Record assignment separately from attempts. Recheck one item and one delivery zone at the cart. Require one second of sampled display at the correct total before the earliest cutoff. Treat an absent observer as uncertainty. Show the next record to inspect without prompting a resend.

Assume honest, complete enrolment and consent ledgers, a single authorized display per unit, and trusted normalized local mappings. Unverified eligibility prevents running this protocol. No customer contact, identity resolution, production transport, raw push logs, statistical inference, human attention or assurance between frames. Use synthetic cohorts for teaching. Use prior isolated observations for method validation separately.

## Detailed Implementation Plan

### 1. Local scorer and command

Add tools/offerwatch_renew_evidence.js as a browser global ReceiptProof and CommonJS module. Reuse tools/offerwatch_renew_dispatch_field.js FieldAudit.audit for independent cohorts. Add tools/offerwatch_renew_evidence.cjs for Node 24 with two regular file paths. Emit aggregate JSON and exit 0 for valid inputs. On any error emit only a fixed diagnostic to stderr and exit 2. Use the same parse and audit functions from both interfaces. No dependencies or writes.

Read two UTF-8 JSON arrays up to 4 MiB each with fatal decoding. Permit only positional rows. Require nonnegative safe integers unless specified. Store file [1,run,rows] contains 1–2000 unique [id,arm,end,withdraw,total] rows. Run and id are independent opaque ASCII codes of 8–24 uppercase letters or digits. Arm is A for HTML or B for structured offers. Times are milliseconds relative to offer opening on one reference clock. End is 1–3600000 and includes price and policy deadlines. Withdraw is null or a time through end. Total is 1–10^9 KRW including shipping. Never drop a row on withdrawal.

Evidence [1,run,rows] has at most one [id,cart,error,frames,transport] per enrolled id. Reject mismatched runs, repeated ids, orphan rows, extra fields and wrong types. Cart is null for missing proof, false for a rejected check or [time,total] for an approved check inside the hour. Error bounds a constant additive screen clock offset with 0 ≤ error ≤ 500 and −error ≤ offset ≤ error. Require strictly increasing [time,value] frames between −1000 and 3602000. Value is 0 for observed absence of this unit, null for unreadable, −1 for a wrong item attributed to the unit or the observed amount. Transport lists [attempt,event] for scoped attempt codes of the same syntax as id and MESSAGE_ACCEPTED or MESSAGE_DELIVERED. Reject cross-unit attempt reuse. Fold repeats and arbitrary order into one highest observed stage per unit. Count distinct attempts. No receipt can establish visibility.

Score the whole supplied series. An observed wrong amount or item, observed display with rejected cart, definitely early or late visible sample, or two appearances separated by observed absence is a miss even with gaps. Early means time plus error is before cart approval or opening. Late means time minus error is at least the cutoff (end unless an earlier withdrawal exists). Otherwise require observations spanning −error through end + 200 + error with gaps at most 100 ms and no null. Missing series or incomplete coverage is unknown. A fully observed blank is a miss. A visible card with missing cart proof is unknown. Require first visible time minus error at or after approval and first following absent time plus error strictly before cutoff, else unknown. Given those checks require last minus first at least 1000 ms for success, else a short sampled miss.

Return only fixed numeric counts per arm for outcomes and reasons, highest transport stage and attempts, plus FieldAudit bounds and status. Also count delivered units by outcome. Never echo codes, amounts, times, input or paths. Verify locally with tests/renew-evidence-agent.cjs using node, covering thresholds, gaps, privacy, retries, invalid data and bounds.

Expose audit(store,evidence) on parsed arrays and read(storeBytes,evidenceBytes) on Uint8Arrays. Only integer decimal literals are valid. The report {A,B,status,hundred} extends each FieldAudit arm with reasons, stages, attempts and delivered. Map reason totals to n (all), s (shown), u (unknown). Reason names and priority are as follows.

1. Miss — wrong (screen amount or item), unsafe (visible with refusal or cart price mismatch), early, late, duplicate. All amounts use the same positive range as total. A different cart total invalidates approval.
2. For incomplete screens, miss as blocked for a refused or mismatched cart or a known remaining interval shorter than 1002 ms. Otherwise unknown — absent (no row), gap (missing coverage). A break with observed absence separates displays even if unreadable frames also occur.
3. Miss for complete absence — stopped (withdrawal), rejected (refusal or mismatched cart), blank (other).
4. Miss for short sampled duration. Then unknown — cart (missing approval), clock (ambiguous timing). Otherwise success for shown.

Keep zero counts. Stages use none, accepted, delivered. None means no linked receipt. Delivered splits into s, miss, u. Use FieldAudit status including undefined for an empty arm or no possible A miss. Repeat with factor 100 using exact integer products for hundred. Show reason-specific guidance for price, consent, timing and observer faults. Exercise multiple faults and an empty arm.

### 2. Replay

Use optional/catch_renew_evidence.py to read verified dispatch and pace runs, project each screen onto each unit and score arms separately via the CLI. Treat calibrated item markers as proxies for price and set zero offset in the baseline. Keep paired lanes separate from bounds for independently assigned cohorts. Record changes under clock uncertainty, missing screens and price faults in results/measured/catch-renew-evidence.json. Recompute in tests/test_catch_renew_evidence.py via unittest. Document assumptions in research/catch-renew-evidence.ko.md.

Use trial.verified() and pace.verified(). Each event times four lanes times all three SKUs gives 396 diagnostic opportunities, including safety cases and untried units. Lanes 0 and 1 use HTML, 2 and 3 use JSON. Keep their policy differences. Time zero is base times 1000 plus 1000 (first scheduled read). Subtract it from catalog expiry, first revocation for that lane, and host.received. Use bill total for status 201, false for rejection, null for missing. Subtract 1000 from relative frame times. Preserve null for unknown and 0 for other units. No transport. Test 0, 20 and 100 ms absolute error, removing all observations and adding one won to every visible amount. The original visible counts per lane are 24/30/24/30, 20/18/20/18 and 18/27/18/27. Preserve unexplained gaps as unknown even for an earlier successful display.

### 3. Pilot

Build examples/renew-evidence/template.html and examples/renew-evidence/ui.js with two local file inputs, sample, reset and aggregate download. Use textContent, no network, no persisted state and no stale result after changing files. Generate docs/renew-evidence.ko.html and artifacts/OfferWatch-ReceiptProof.zip using optional/catch_renew_evidence_kit.py and the dispatch kit helpers. Include offline page, synthetic files, scripts, tests and pilot/renew-evidence.ko.md. Verify deterministic generation and browser parity, errors and mobile layout via tests/renew-evidence-browser.cjs. Register in verify.py, docs/index.html and tests/site-browser.cjs. Link through RESEARCH.md, RESEARCH.ko.md, CHANGELOG.md and ROADMAP.md. Rollback removes these additions and leaves old trials intact.

Create all named implementation files except reused field and trial modules and existing registration targets. Modify only the six registration files in the preceding paragraph plus ROADMAP.md. Import source from optional.catch_renew_inbox_kit and _zip from optional.catch_renew_delivery_kit. Write a new page builder. Use flat archive members 실습.html, 시작.ko.md, store.json, evidence.json, check.cjs and the three tool basenames. Tests load siblings when extracted. Increment a generation on any input, sample, clear or run and discard stale reads. Disable downloads without a current result.

### 4. Confirmation on the display device

Exploratory replay motivates a fresh measure run. Create research/catch-renew-evidence-clock-plan.ko.md, results/measured/catch-renew-evidence-clock.json and include separate results in the replay. A third cart field "DEVICE" declares a confirmed local receipt on the same continuous clock as the independent display observer. Compare it directly to the first visible frame. Keep the full clock bound on approval relative to opening, expiry, withdrawal and coverage. If approval may precede opening, retain uncertainty. Never infer this property from closeness. Compare 0, 20 and 100 ms bounds.

Create optional/catch_renew_evidence_join.py, tests/test_catch_renew_evidence_join.py and pilot/renew-evidence-join.ko.md. Include the join script and guide as flat kit members. Inside the authorized environment only, require unique assignment of scoped transport records before emitting pseudonymous attempts. Abort on ambiguous joins. Exercise this path on synthetic rows only.

### 5. Record retention and scope

The explicit CLI flag --compact produces a private observation file. Merge equal non-null samples with consecutive gaps no greater than 100 ms. Store [first,value,last,maxGap], validate ordered spans and check agreement with the raw report before returning. Reject a nonpositive maximum, one greater than the span or more than 100 ms. Preserve raw times for gaps and nulls. Only default mode emits the aggregate report.

Create results/measured/catch-renew-evidence-device.json for the separate pace follow-up. The first measure run stopped before serialization. Keep the second as an excluded diagnostic file. Compare both clocks using the separately planned pace run. Keep older pins and procedures unchanged. The two-file input uses the first matching observation as its timing endpoint. A stronger claim about when rendering started requires a separate submission log.
