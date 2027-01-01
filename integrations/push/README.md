# Agent Push over MCP Events · 0.1.0

Wake a connected agent once when a job finishes, stock returns or a delivered price meets a budget. Compatible producers send a signed change notice and expose a separate current-state read. The listener keeps the target condition private. The [MCP Events extension](https://modelcontextprotocol.io/extensions/events/overview) is optional. This pilot ships both peers. It runs one watch for one object at a time on a trusted machine.

## Try four examples

Use Node.js 24 on Linux or macOS. Work in the extracted `offerwatch-push` directory or in `integrations/push` in the repository. Installation downloads locked packages including the OfferWatch SDK. The subsequent demo uses loopback and disposable data. No account, real store or model is needed.

```sh
npm ci --ignore-scripts
npm test
npm run demo
```

Each example starts a separate stdio server, registers a push stream, reads once, verifies zero reads during 1.2 seconds of idle time and posts two changes. Expect `streams: 1`, `polls: 0`, `reads: 3` and `alerts: 1` for each source and rule. Synthetic tests include a bad signature and a replay. The longer [recorded trials](https://sungeuns.github.io/proactive-agent-optimization/push.json) use a real isolated OpenClaw process and a loopback model stub.

| Rule | Starting observation | First update | Triggers once |
| --- | --- | --- | --- |
| Job or any status | queued | running | succeeded |
| WooCommerce restock | sold out | price changed while sold out | in stock |
| WooCommerce or Shopify price | ₩800,000 | ₩700,001 | ₩700,000 delivered |

## Start a watch

1. Use a dedicated OS account. Keep its state, console logs and secrets private. Copy the example outside the checkout. Choose a fresh, absolute state directory per binding on local storage. Let the process create the directory with mode 0700. Use one listener per directory and port. Different grants for the same binding need new watch IDs.
2. Give the watch an explicit future expiry in Unix seconds and a unique ID. For example, run `node -p 'Math.floor(Date.now()/1000)+3600'` and paste that number into the private file once. Generate independent keys by running `openssl rand -hex 32` twice. Never send keys through MCP or a URL.
3. Choose one producer below. Configure a reverse proxy on your own HTTPS host that routes **only** POST `/webhooks/<source>` to the same path on `127.0.0.1:8787`. Preserve bytes, Content-Type and signature headers. Disable body logging and redirects. Limit requests to 16 KiB and rate limit senders. Keep clocks synchronized. GitHub Pages hosts the downloads. Run the receiver separately.
4. Start the agent. It starts the MCP server itself. Wait for `ready`, then allow the producer to send real changes. Starting with a condition that already matches ends the watch as `satisfied` without a wake. A price watch also stops on an unavailable baseline. For an out-of-stock item choose the restock rule.

```sh
install -m 600 config.example "$HOME/.agent-push.env"
# Edit the private copy before running the next line.
node --env-file="$HOME/.agent-push.env" agent.cjs watch
```

In another terminal use the same configuration for inspection or cancellation. Revocation is final for this ID. Ctrl-C interrupts the listener and leaves an active watch resumable. An alert writes one private inbox receipt and ends the listener. No purchase, booking or external message is authorized.

```sh
node --env-file="$HOME/.agent-push.env" agent.cjs inbox
node --env-file="$HOME/.agent-push.env" agent.cjs revoke
```

### Any service with a status

Keep the resource block in `config.example`. Follow the [producer contract and Python sender](resource/README.md) with matching identifiers, keys and URL. For a seat, set the subject to a seat ID and target to `available`. For a build, use `build-42` and `succeeded`. Publish only after the updated record is readable. Keep the user target on the listener.

### WooCommerce

Install the [WooCommerce plugin ZIP](https://sungeuns.github.io/proactive-agent-optimization/downloads/offerwatch-push-woo-0.1.0.zip) from WordPress → Plugins → Add New → Upload. Follow its [readme](https://github.com/sungeuns/proactive-agent-optimization/blob/main/woocommerce/offerwatch-push/readme.txt) for the four wp-config constants and activate it. In the agent file replace everything from OW_SOURCE with this block. Set the actual shop URL, product ID and two shared secrets. For restock, set OW_RULE to restock **and remove OW_CEILING**.

```ini
OW_SOURCE=woocommerce
OW_MERCHANT=demo
OW_SKU=Q
OW_DELIVERY_KRW=0
OW_RULE=price
OW_CEILING=700000
OW_WOO_PRODUCT_ID=123
OW_WOO_QUOTE_URL=https://shop.example.org/wp-json/offerwatch/v1/quote
OW_WOO_SECRET=REPLACE
OW_WOO_READ_TOKEN=REPLACE
```

### Shopify

Use the [single-store app guide](shopify/README.md) and [Shopify CLI template](shopify/shopify.app.toml.example). Replace the same section in the agent file. Use one credentials strategy. This price pilot subscribes to product updates. Inventory-only changes have no dedicated subscription. Start with a development store.

```ini
OW_SOURCE=shopify
OW_MERCHANT=demo
OW_SKU=Q
OW_DELIVERY_KRW=0
OW_RULE=price
OW_CEILING=700000
SHOPIFY_SHOP=example-shop.myshopify.com
SHOPIFY_PRODUCT_ID=123
SHOPIFY_VARIANT_ID=456
SHOPIFY_CLIENT_ID=REPLACE
SHOPIFY_CLIENT_SECRET=REPLACE
```

For both shops use one supported variant, quantity one and a known final KRW unit price plus a fixed compulsory delivery amount. Enter 0 only for free delivery. Unsupported contexts include personalized pricing, extra tax at checkout, variable fees, coupons and bundles. Revoke and reconfigure if terms or the bound product change.

## Integrate another agent

The included client pins MCP 2026-07-28 with the Events extension. Adapters are fixed by operator configuration. To implement a compatible client, start `node server.cjs` on stdio with only the variables selected by `publicConfig` in [agent.cjs](agent.cjs). Use an Events-capable host. List events, open a push subscription, read a baseline and await the stream. Do not supply the private target, budget, expiry or hook token to the child. Both processes share trusted local SQLite storage. Do not expose the MCP server or database publicly.

| Event | Subscription and tool input | Read tool | Event data |
| --- | --- | --- | --- |
| resource.changed | `{"subject":"build-42"}` | get_state | subject, version |
| offer.changed | `{"sku":"Q"}` | get_offer | merchant, sku, version |

The event's local version invalidates older observations. For resources the read returns subject, status, producer revision, local version and valid_until. Never compare the upstream revision directly with the local version. Receipt of a hint alone cannot trigger a wake. Follow [watch.cjs](watch.cjs) to check the current state, consent, expiry and latest version together. The server offers push only. Hosts that only call tools can use the included listener plus an [optional OpenClaw agent hook](OPENCLAW.md).

## Failures and verification

HTTP 202 acknowledges handling of the change notice, including ignored duplicates. There is no periodic reconciliation. A missing webhook can hide even a lasting change. Three attempts cover reported read failures and crossed revisions. On a stream gap, process failure or interrupted delivery, restart the same command with the original watch and database. One new read recovers the latest state of an armed watch. A transient change can be lost. The first successful read of a new watch defines its baseline. Once committed, the receipt is final even if the optional hook fails. Inspect the local inbox before taking any further action.

With the full checkout, run `node optional/offerwatch_push_trial.cjs resource` from the project root for the isolated Gateway experiment. Substitute `woocommerce`, `woocommerce restock` or `shopify` for the other cases. See [OpenClaw prerequisites](OPENCLAW.md). WooCommerce also requires the pinned local WordPress lab. The test stubs HTTPS locally. Shopify and general producer endpoints are simulated. No inference or personal channel delivery was tested.

Bridge sources in this directory use [Apache-2.0](LICENSE). The separate WooCommerce plugin uses GPL-2.0-or-later.
