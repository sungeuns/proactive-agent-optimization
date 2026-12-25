# Can an official MCP client read an offer?

Yes, in both protocol revisions tested. On 25 December 2026 a fresh client discovered `get_offer` on the local PAO 0.2.1 merchant and retrieved the exact published price, stock, revision and expiry. An expired quote, an unsupported currency and a missing SKU all produced explicit tool errors. The client did not create a watch or an inbox receipt.

**Update for 0.4.1.** The original 0.2.1 results below predate the additional discovery declaration. The same check now requires `eventsSupported` to be false on the legacy handshake and true on modern discovery. The [linked test](webhook-a2a.md) verifies delivery separately.

## Reproduce locally

Use Python 3.10+ and Node 24. The test used Python 3.14.6, Node.js 24.19.0, npm 11.17.0 and the official [MCP TypeScript client 2.6.0](https://github.com/modelcontextprotocol/typescript-sdk/releases). Its [manifest](../optional/mcp/package.json) and [lockfile](../optional/mcp/package-lock.json) are separate from the core lab.

```sh
mkdir -p artifacts/mcp
cp optional/mcp/package.json optional/mcp/package-lock.json artifacts/mcp/
npm ci --prefix artifacts/mcp --cache=artifacts/mcp/cache --ignore-scripts --no-audit --no-fund
python3 -B -m optional.mcp.check -v
```

The first installation downloads 14 packages with lifecycle scripts disabled. The same installation worked with `--offline` after the cache was populated. The check itself uses loopback HTTP only. The [Python driver](../optional/mcp/check.py) starts a merchant with a frozen clock, publishes three disposable offers and passes its temporary port and bearer token to a local Node child via standard input. An anonymous connection first tests the access boundary.

The [Node probe](../optional/mcp/client.cjs) uses the SDK's `Client` and `StreamableHTTPClientTransport`. All MCP calls originate in the official client. The fetch observer records HTTP method and status and restricts destinations to the fixture endpoint. It does not add protocol headers, repair responses or bypass SDK validation. The [SDK's negotiation options](https://raw.githubusercontent.com/modelcontextprotocol/typescript-sdk/main/packages/client/src/client/client.ts) let the probe use legacy initialization and separately pin a modern revision, preventing a silent fallback.

## What the client observed on 0.2.1

| Check | Legacy 2025-03-26 | Pinned 2026-07-28 |
| --- | --- | --- |
| Handshake | `initialize` succeeded, initialized notification returned HTTP 202 | `server/discover` selected the pinned version |
| `tools/list` | Read-only `get_offer`, required `sku` | Same tool with `ttlMs` 0 and `cacheScope` private |
| In-stock variant Q | Version 2, ₩700,000 delivered | Identical quote |
| Exactly at expiry, USD or absent SKU | Three tool errors, no structured quote | Three tool errors, no structured quote |
| SDK Events extension detected | No | No |

The unauthenticated legacy connection was refused with HTTP 403. Both authenticated runs compared the tool's seven required fields against the [OpenAPI offer schema](../examples/openapi.json). The JSON in the text block, the structured result, a direct `GET /offers/Q` and the original published fixture all matched. The output includes the synthetic quote, protocol versions, status trace and extension support. Expiry varies with the run time. For negative cases the RPC itself succeeded, with `isError: true` inside the tool result.

## Two compatibility problems found

- The first modern connection completed discovery but the SDK rejected `tools/list` with `INVALID_RESULT`. The result lacked both cache fields. The lab now supplies a private, immediately stale listing. See the [MCP tool listing format](https://modelcontextprotocol.io/specification/2026-07-28/server/tools). This cache directive describes the catalog of tools. It does not determine quote expiry.
- During legacy initialization the SDK tried to open a standalone event stream. HTTP 404 produced `CLIENT_HTTP_FAILED_TO_OPEN_STREAM` while ordinary tool requests still worked. The [legacy HTTP transport](https://modelcontextprotocol.io/specification/2025-03-26/basic/transports) specifies HTTP 405 when the endpoint offers no stream. The recheck received 405 and completed without SDK errors.

## Original limitations

The SDK's experimental `EventsClientExtension.supported` reported false. The [official Events extension](https://modelcontextprotocol.io/extensions/events/overview) uses the namespaced `io.modelcontextprotocol/events` declaration in `capabilities.extensions`. The lab's [OpenAI-documented webhook subset](https://developers.openai.com/plugins/build/mcp-events) uses `capabilities.events`. A successful quote call does not establish an SDK event subscription. The probe does not contact a hosted assistant, test OAuth, or measure device delivery. The [separate connected stream](stream.md) exercises a native SDK extension on both sides. See the [webhook and CloudEvents check](interop.md) for the separately tested push components.
