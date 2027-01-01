# A versioned entry point for OfferWatch implementations

* Author — sungeuns project, drafted by Codex
* Status — Proposed
* Date — 2027-01-01

## Overview

A shop and a personal agent need to agree on what one price change means before either team writes an integration. Give them a common packet, independently runnable examples, a visible decision trace and a versioned contract. Anchor the site to the [existing profile](../../PROFILE.md). Keep the experimental evidence available separately.

## The problem

A shop might send a target or a checkout link in an event. A receiver might use a stale event as permission to notify, or take the time in milliseconds. The current decision suite starts after parsing. The reference store uses one merchant called demo. Partners need both a portable boundary and a way to reproduce failures without sharing customer information.

## Goals

A merchant can copy a valid change and implement a current quote reader. An agent can test a grant against those two messages and explain silence. Teams can run the same positive and negative cases in Python and JavaScript offline, then report the exact versions, cases and scope. People and programs can find all files at stable relative URLs. Preserve the homepage experiment, deep links, existing suites and the closed lab merchant.

## Non-goals

This release adds no public receiver, issuance of keys, new network protocol, live checkout, certification, purchase authority or new grant of rights. It cannot prove external adoption. The static page never takes credentials or requests customer files.

## Journeys and technical plan

    Existing trusted subscription → minimal offer.changed hint
    Preset reader → current delivered quote for one variant and region
    Local watch + current time → reject / retry / stay silent / candidate
    Separate local commit with fresh authority → observer measures delivery

Publish a static 0.2 implementation profile for one all-inclusive KRW quote. Bind a merchant alias and exact SKU outside of messages. The existing reference store pins demo. Reuse eventId, name, timestamp and data with merchant, sku and version only. Read merchant, sku, version, total, stock, currency and valid_until independently. Keep the current JSON types and UTC seconds, safe positive integers, no path dot segments and no extension fields. Keep the budget and consent on the device. A schema pass checks structure only. Validate wire text strictly before processing. Suppress stale, duplicate, completed, revoked, expired and wrong-scope cases. Retry a lagging reader. Time and grant must be checked again at the final boundary. Only describe an eligible candidate where authentication and storage are simulated.

Both teams can inspect a static directory, copy a working pair, exercise a negative case and compare output in distinct runtimes. Include the existing 21 local lifecycle cases as a separate test. A real implementation needs authenticated origin, a trusted read endpoint, reconciliation on enrollment or lost events, renewal, revocation and durable deduplication. Use existing transport adapters within their stated boundaries. Document version negotiation by explicit supported identifier, changes that need a new path, and publication criteria.

## Alternatives and risks

Renaming an exploratory lab result as 1.0 would overlook independent vendor experience. A required central hub creates a deployment dependency. Use a proposed 0.2 profile and adapter-specific setup. A static tester can hide duplicate keys or silently round numbers. Enforce strict parsing or explicitly separate generated samples from untrusted text. A valid pair cannot establish receipt. No new external scripts, tracking or network reads. Keep the previous homepage demo accessible by fragment.

## Detailed Implementation Plan

- In [the profile](../../PROFILE.md) clarify the portable scope and link a normative versioned reference at docs/spec/0.2/. Include change control and an issue template for reproducible interoperability failures. Preserve compatibility with [the reader](../../examples/openapi.json) and [the decision vectors](../../examples/vectors.json).
- Add public JSON Schemas, a self-contained OpenAPI reader, manifest, example, fixtures, portable Python and browser/Node checks to the version directory. Test their alignment with the existing [Python code](../../pao/core.py) and [bindings](../../pao/http.py). Reject noncanonical timestamps and dot segments. Keep the lab's internal currency controls intact.
- Update [the homepage](../index.html) and add a Korean and English reference, local interactive test and separate paths for merchant and agent teams. Link from both READMEs. Keep all assets local under the GitHub project path and check keyboard use, narrow screens, two languages, snippets and actual links.
- Integrate checks into [the test runner](../../verify.py) and [publisher](../../tools/publish_pages.py). Validate clean-tree artifacts, real local round trips, invalid controls and legacy examples. Publish only the verified main /docs commit to the designated public repository. Compare live content with the commit and inspect both roles in a browser. Revert a bad release by a follow-up commit, leaving previous version URLs available.

### Single observation checker and artifact contract

`docs/spec/0.2/` publishes independent Apache-2.0 materials at https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/ . Identifier `pao-offer-watch/0.2`, artifact release `0.2.0`, and per-offer revision are distinct. Explicit agreement on profile and KRW quote scope occurs before enrollment. Incompatible changes get a new identifier and directory. The merchant alias is a token on the portable wire. The older reference lab still pins demo and accepts other currencies in internal negative controls. Native CloudEvents conversion can normalize .000Z before checking canonical events.

- `hint.schema.json`, `quote.schema.json`, `openapi.json`, `example.json`, `cases.json`, `offerwatch.py` and `offerwatch.js` have no runtime dependencies. The case list is an array of objects with id, packet and expected. Use lowercase kebab-case IDs, first case `eligible`, also `revoked`, `sold-out`, `over-budget`, `expired`, `behind`, `duplicate`, `newer`, `wrong-scope`, `announced`. Expected is the exact result object. Use separate malformed-text tests. Example equals eligible.packet.
- Each CLI defaults to reading one packet from stdin. `python3 -B -S offerwatch.py < example.json` and `node offerwatch.js < example.json` emit one JSON result. Use exit 0 for classified observations, exit 1 for reject. Each supports `--example` to emit the eligible packet. Browser global and CommonJS export `OfferWatch.check(text)` return the same object synchronously. No network or clock reads. No evidence of actual delivery. Reject an input over 16384 UTF-8 bytes, BOM, invalid UTF-8, unpaired surrogates, duplicate keys (including escaped aliases), depth over 8 containers, non-JSON syntax, decimal or exponent forms, negative or unsafe numbers as reject/json. Whitespace per JSON. Booleans are not numbers. A token is 1 to 64 ASCII letters, digits, period, underscore or hyphen except single and double dots. No extra keys anywhere.
- Packet is strictly {hint,quote,watch,now}. The two wire records contain exactly the fields in PROFILE.md §3, token merchant instead of demo constant. Positive safe integers for version, total, valid_until. Only KRW. Uppercase UTC whole seconds with valid Gregorian date, year 0001..9999, no leap seconds. Local positive Unix seconds now. Local watch has exactly {merchant,sku,ceiling,expires,seen,announced,active,completed,duplicate}. Two tokens, four positive safe integers and three booleans respectively. Existing eligible registration with a previously nonqualifying baseline is assumed. seen is the last committed offer revision. announced is the highest previously authenticated hint revision. duplicate means an already processed event ID. Persist the maximum authenticated revision before I/O across restarts. Never consume a lagging hint on retry.
- Example uses the §3 hint evt_01 and quote with data demo, Q, 2. Set now=1893456005, ceiling=700000, expires=1893459600, seen=announced=1, active=true, completed=duplicate=false. Quote stock true, total 700000, valid_until=1893458700. Result always exactly {decision,reason}, strings. First match wins, in order: reject/json → reject/packet (envelope or now) → reject/hint → reject/quote → reject/watch → reject/scope (merchant or SKU mismatch) → reject/time (age outside [0,300) seconds) → silent/revoked (!active) → silent/completed → silent/grant-expired (now >= expires) → silent/duplicate (duplicate flag or hint.version <= seen) → retry/behind (quote.version < max(hint.version,announced)) → silent/expired (now >= valid_until) → silent/sold-out → silent/over-budget → candidate/eligible. Recheck authority, announced floor and expiry at the real inbox commit. This stateless tool simulates one observation with trusted inputs and never verifies signatures.
- Publish `manifest.json`, `PROFILE.md`, `LICENSE`, `README.md` and `index.html` with merchant and agent anchors, a generated local case script, CSS and browser controller. Include a reproducible kit and link published assets from the home page. Keep private files outside the kit. Ship only synthetic events. Public reports contain versions and synthetic case IDs, never raw customer evidence.

Run Python unit tests and Node comparisons including a deliberately changed verdict, calendar and numeric boundaries, plus original 18-case and 21-case checks. Verify Pages assets with tests/test_publish_pages.py and tools/publish_pages.py --check locally, then --publish on a clean, pushed sungeuns/proactive-agent-optimization main. Exercise #merchant, #agent and #check in the browser at the live version URL. Keep existing research accessible.

*Drafted with EGM*
