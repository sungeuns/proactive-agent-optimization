# Reproduce the browser and relay handoff

Open [the handoff lab](../docs/bindings.html) from disk or from the static site. The shopper wants one alert when the queen mattress costs at most ₩700,000 delivered. The lab starts with a proposal. Select **One alert authorized** and compare the same incoming message against different current offers. Only the in-stock, current revision at ₩700,000 qualifies. Revoking the watch suppresses even the verification read.

Each run starts from an independent example with a fixed clock and no network access. The disclosure panels show the selected read route, original quote, proposal, relay message and current quote. An eligible result shows what the agent could do. This page cannot activate a real watch, send an alert or initiate checkout.

## Run the checks

From the repository root, run these local checks with Node.js 20+ and Python 3. The unit tests need no npm packages.

```sh
node tests/bindings.test.js
python3 -B -m unittest discover -s tests -p 'test_interop.py' -v
```

The [Node tests](../tests/bindings.test.js) cover origin and route restrictions, scope, sender identity, extra fields, malformed timestamps, freshness boundaries, cancellation and both browser registration shapes. The [Python test](../tests/test_interop.py) runs a loopback shop and passes its signed fixture to a [Node receiver](../tests/interop.cjs). The receiver checks the signature, round-trips the A2A data part and reads the actual loopback offer. The Python lab owns the final receipt. This test uses a local fixture secret and no provider account.

### Optional native Chromium test

Reproduce with Playwright **1.62.1** and its Chromium **151.0.7922.34** build. Install into the ignored `artifacts/` directory so the main lab stays dependency-free. The two installation commands may use the network. The test itself uses offline browser contexts and opens local files.

```sh
npm install --prefix artifacts/browser --no-save --package-lock=false playwright@1.62.1
./artifacts/browser/node_modules/.bin/playwright install chromium
NODE_PATH="$PWD/artifacts/browser/node_modules" node tests/webmcp-browser.cjs
NODE_PATH="$PWD/artifacts/browser/node_modules" node tests/site-browser.cjs
```

The [browser script](../tests/webmcp-browser.cjs) first runs unflagged Chromium. It tests three permission states and five offer states in English at 1280 px and Korean at 360 px, checks the language switch, and fails on unexpected requests, page errors or horizontal overflow. It then launches a separate Chromium process with `--enable-experimental-web-platform-features` and `--enable-features=WebMCP,WebMCPTesting`. The experimental test hook lists the registered tools and executes each one. A simulated `pagehide` must remove both registrations.

Local result on 2026-12-25 with Node.js 24.19.0 and the pinned browser build above — 30 UI scenarios passed. The unflagged browser reported WebMCP unavailable. The flagged browser registered both tools through `document.modelContext`, returned the version 1 quote and a proposal, and removed both tools. A missing native test hook fails this check. The editor draft surface was exercised using a test double. No commercial assistant participated.

## Connect the pieces

[bindings.js](../docs/bindings.js) exports the same functions through CommonJS and `window.PAOBindings`. Pass plain JSON records, an independently configured merchant and variant, and an authenticated peer identifier. Three example documents use reserved domains. The static site never attempts to reach them.

| Illustrative HTTPS location | File and function | Responsibility |
| --- | --- | --- |
| `https://shop.example/.well-known/poppy.json` | [Poppy discovery](../examples/poppy.json) and `discoverOffer` | Match the expected company domain and one OpenAPI descriptor. |
| `https://shop.example/openapi.json` | [OpenAPI 3.1 description](../examples/openapi.json) and `checkOffer` | Select only `GET /offers/{sku}` and validate the response against the local quote policy. |
| `https://agent.example/.well-known/agent-card.json` | [A2A Agent Card](../examples/agent-card.json), `toA2A` and `fromA2A` | Model a single inbound structured message. The sample declares no task push or streaming support. |

### Merchant discovery

`discoverOffer(origin, sku, finalURL, manifest, description)` operates on documents already obtained by the caller. It requires the exact configured HTTPS discovery URL, a matching domain, Poppy 1.0, a same-origin descriptor and one known catalog operation. It returns the pinned route and never follows arbitrary server URLs. The HTML uses small offline projections of the documents. The Node suite uses the full example files.

These are local restrictions. The parser rejects issuer configurations and does not implement general OpenAPI validation, Poppy identity, sessions, account linking or redirects. A deployment must independently validate HTTPS requests and preserve the origin binding. Send the required `Poppy-Version` and signed `Poppy-Session` headers on the actual offer API request even when the shopper is signed out. Omit the session header when fetching discovery documents, API descriptions and OAuth endpoints. Follow [Poppy 1.0](https://personalagentprotocol.org/docs/1.0/spec) for actual sessions. The proposed [push extension](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/22) remains separate.

### Browser tools

Call `registerWebMCP(window, {merchant, sku, read})` on the merchant page. Supply a trusted `read(sku, signal)` function that resolves to a current quote for this buyer's delivery context. Use the returned `dispose()` on route or product changes. Re-register after restoring a cached page. Feature detection prefers the [editor draft](https://webmachinelearning.github.io/webmcp/) form `window.toolManager`, then the [Chrome](https://developer.chrome.com/docs/ai/webmcp/updates) form `document.modelContext`. An unsupported page can still use the same handlers locally.

Both tools take an empty JSON object. `read_current_offer` returns a validated quote in integer KRW. `propose_offer_watch` returns only the merchant, variant, revision, currency and proposal state. A site cannot activate permission by adding tool arguments. The page binding has no background delivery mechanism. An active watch requires an independent user decision, an expiry, revocation controls and a separate source of changes.

### Agent relay

The [SDK relay](a2a.md) runs a real local A2A request. The [combined experiment](webhook-a2a.md) supplies it with signed changes from the Python merchant. The static page presents the recorded price decisions separately from its interactive simulation.

The application chooses the peer, merchant and variant before parsing a packet. `toA2A(event, scope, messageId)` wraps an `offer.changed` reference in one JSON data part for [A2A 1.0](https://a2a-protocol.org/v1.0.0/specification/) JSON-RPC `SendMessage`. `ROLE_USER` identifies the client direction. It supplies no evidence of personal approval. Keep the source cursor, personal budget and grant records on the originating system.

`fromA2A(request, scope, authenticatedPeer, now)` accepts only that narrow shape with an independently supplied matching peer, an exact merchant and variant, a positive safe integer version and a UTC timestamp less than 300 seconds old. It rejects future timestamps. It returns a candidate event. The receiver must still check the local grant, deduplicate, fetch a fresh quote, compare the exact revision and recheck authorization at delivery.

The handoff passes a synthetic peer label. A real implementation needs authenticated transport, an approved agent endpoint, advertised security requirements, version negotiation, response handling, retry and replay controls, and durable local state. The adapter does not implement a full A2A server or MCP Events subscription. The [protocol crosswalk](standards.md) separates these responsibilities and identifies related implementations.
