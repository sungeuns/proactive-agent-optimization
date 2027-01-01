# OfferWatch SDK 0.2.0

Use Python 3.12+ or Node.js 20+ to build the two public messages and evaluate an authenticated observation locally. The SDK includes the original [profile 0.2](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/PROFILE.md) checker. No runtime dependencies, web calls or background worker. Each library uses the Apache-2.0 license included in its package. The repository outside the licensed directories has separate terms.

## Install from GitHub Pages

Use a virtual environment or a new npm project. Install one of the two versioned files. Keep the URL and integrity check in your dependency lock. [Checksums](https://sungeuns.github.io/proactive-agent-optimization/sdk.json) · [Interactive examples](https://sungeuns.github.io/proactive-agent-optimization/sdk.html?lang=en)

```sh
python3 -m pip install https://sungeuns.github.io/proactive-agent-optimization/downloads/offerwatch_sdk-0.2.0-py3-none-any.whl
```

```sh
npm install https://sungeuns.github.io/proactive-agent-optimization/downloads/offerwatch-0.2.0.tgz
```

Run the [Python example](https://github.com/sungeuns/proactive-agent-optimization/blob/main/sdk/examples/demo.py) or [Node example](https://github.com/sungeuns/proactive-agent-optimization/blob/main/sdk/examples/demo.cjs) from your project. Expect `candidate eligible`. Raise the quote total to 700001 to see `silent over-budget`. The two examples simulate a shop and agent in one process. Each real peer owns only its part.

## API

| Purpose | Python import offerwatch_sdk | Node import @sungeuns/offerwatch |
| --- | --- | --- |
| Make a change body | `make_hint(merchant=…, sku=…, version=…, event_id=…, timestamp=…)` | `makeHint({merchant, sku, version, eventId, timestamp})` |
| Make a delivered KRW quote | `make_quote(merchant=…, sku=…, version=…, total=…, stock=…, valid_until=…)` | `makeQuote({merchant, sku, version, total, stock, valid_until})` |
| Check one body format | `validate(raw, "hint")` or `validate(raw, "quote")` | Same |
| Evaluate a local observation | `evaluate(hint, quote, watch, now)` | `evaluate({hint, quote, watch, now})` |
| Compare a serialized test packet | `check(raw)` | Same |
| Fresh synthetic packet for tests | `example()` | Same |

Python consumes bytes. Node accepts UTF-8 text or a Uint8Array, including a Buffer. Keep original bytes for authentication and strict validation. Parsing JSON first may discard duplicate keys. Builders return bytes in Python and a JSON string in Node. Supply all fields with their declared types. Invalid builder inputs raise an exception. Use UTC timestamps with whole seconds, positive safe integer revisions, totals in won, and Unix seconds for expiry and now. A format check alone establishes neither sender identity nor freshness.

The watch is a private record with merchant, sku, ceiling, expires, seen, announced, active, completed and duplicate. Use the current durable state and clock for every observation. Supply plain data under the host's control. Decisions and reasons follow the [profile](https://sungeuns.github.io/proactive-agent-optimization/spec/0.2/PROFILE.md). A candidate still needs a final check. A retry needs a newer read. Silent and rejected observations must not notify.

## Integration boundary

1. Bind a verified subscription and trusted reader, get explicit one-time consent and establish a baseline. A shop publishes a committed revision. Retries reuse the body, event ID and event time.
2. Authenticate the raw hint and verify scope, freshness, permission and duplicates. Persist the highest authenticated in-scope revision **before reading the quote**, including across failed reads. Only call the configured reader. Authenticate the quote independently.
3. Use evaluate with both raw bodies. At commit recheck the highest revision, active permission, expiry and deduplication atomically. Recover gaps after restarts. Keep the watch, packet, decision and receipt private. No operation here delivers a notification or authorizes a purchase.

## Reproduce a release

From a repository checkout run `python3 -B -S -m tools.offerwatch_sdk` and `python3 -B -S -m tools.check_offerwatch_sdk` with pip and npm available. Sources import adjacent files staged at build time. Install the built packages to use these libraries. For a new release update the version and run the builder with `--write`. Preserve previously published versioned archives.
