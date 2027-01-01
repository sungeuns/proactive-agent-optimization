# Installable OfferWatch libraries

* Author — sungeuns project, drafted by Codex
* Status — Proposed
* Date — 2027-01-02

## Overview

A merchant can already copy a file to validate a body. An agent team can clone the repository and assemble a private packet. Neither approach gives a dependency manager a version to pin. A package is useful if both teams can import the same named dependency in an empty project, create or check each body separately and get the same answer as the released [profile](../spec/0.2/PROFILE.md). Preserve the existing offline ZIP and CLI. Package maintenance is the cost. Avoid adding a second rules engine.

## Boundaries

Build a pure Python 3.12+ wheel (offerwatch-sdk, import offerwatch_sdk) and Node 20+ npm tarball (@sungeuns/offerwatch, CommonJS, ESM named exports and TypeScript types), version 0.2.0. Distribute directly at versioned Pages URLs in docs/downloads with checksums in docs/sdk.json. Use Apache-2.0 for the new SDK and include the licensed profile implementation unchanged in each package. No installers, network actions, registry publication, project-wide license change or runtime dependencies. The reference lab and partner adapters use different trust and storage contexts. Do not package them.

## Detailed design

Sources in sdk/python/__init__.py and sdk/node/index.cjs import adjacent _core.py or core.cjs from the respective unmodified 0.2 checkers copied at build time. Both include the public example.json. example() returns a fresh synthetic local packet. check and validate expose the published results for raw messages. Python accepts bytes and JavaScript accepts strings and Uint8Array with fatal UTF-8 decoding that preserves BOM for rejection.

Merchants call make_hint or makeHint with merchant, sku, version, eventId and timestamp and make_quote or makeQuote with merchant, sku, version, total, stock and valid_until. Python uses keyword-only names with event_id, JavaScript takes one exact record. They return validated JSON bytes or text. Set only the fixed offer.changed name and KRW currency. Reject malformed values and unexpected fields before publishing. The caller chooses stable event identity, UTC whole seconds and revisions.

Agents call evaluate(hint, quote, watch, now) in Python or evaluate({hint,quote,watch,now}) in JS. The bodies are separate raw messages. Validate each before parsing to preserve duplicate-key and numeric checks and prevent fragment injection. Reject each wire body over 16,384 bytes independently. Check in order for a wire syntax error (reject/json), a missing or invalid local clock or outer record (reject/packet), malformed hint or quote (reject/hint then reject/quote), and malformed local watch (reject/watch). These codes describe typed SDK arguments. For a serialized packet, check uses the profile order and exact raw limits.

Accept only the specified fields and primitive values. Use exact native types in Python and plain records with own data fields in JavaScript. Reject extra keys, hooks, accessors and coercion before serialization. Require all nine local watch fields and current Unix seconds. Compact validated messages, assemble a local packet, then run the original checker. No time, consent or state defaults. No input mutation or watch data in a public body. Bundling the released source avoids a registry dependency and removes the need to rewrite policy in the SDK.

Document the host's work separately. Authenticate, verify scope and permission, suppress duplicates and persist the highest authenticated revision before reading. Preserve that floor across failures. Recheck the floor and live grant at atomic commit. Keep the decision private. The package classifies one observation.

## Verification and rollout

Generate deterministic packages from explicit allowlists in tools/offerwatch_sdk.py with embedded license, examples and version metadata. Verify contents, wheel RECORD and checksums, install with pip and npm offline, compare both packages with all 30 packet cases, exercise two-way public messages, escaped duplicate keys, malformed bytes, expired and revoked watches, invalid builders and a one-won boundary. Test isolated imports with no checkout dependency. Link both runtime quickstarts on Pages and in the README. Check public downloads and run clean installations before recommending use. Keep the original profile's exact bytes and check its CLI independently.

The Python builders raise TypeError or ValueError for invalid arguments. JavaScript throws TypeError. Node package exports map types to index.d.ts, import to index.mjs and require to index.cjs. The builder snapshots inputs once, checks bytes before decoding, pins archive metadata and emits offerwatch_sdk-0.2.0-py3-none-any.whl and offerwatch-0.2.0.tgz with --write. Its default mode compares committed bytes. Verify 30 serialized cases and the 28 that have all four typed arguments in Python. Node also checks malformed envelopes. CI installs both files offline and runs both directions. Publish the SDK assets with the Pages file list. Preserve versioned URLs on later releases.

*Drafted with EGM*
