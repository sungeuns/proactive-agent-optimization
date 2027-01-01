# Shopify · one store, one variant

Shopify sends a `products/update` webhook. The local MCP bridge tells the subscribed agent that a quote may have changed. The agent then reads the selected variant from Admin GraphQL. The shop never receives the budget. The agent and its server must stay connected.

Use this pilot for one active, tax-inclusive KRW product with a known fixed shipping charge, one unit, no backorders and a single agreed selling context. Confirm the variant is available on your intended sales channel and inventory tracking is enabled. Keep subscription-only products, checkout discounts, customer-specific taxes, regional prices, currency conversion and variable shipping outside this pilot.

## Connect a development store

1. Create a dedicated app in the [Shopify Dev Dashboard](https://dev.shopify.com/) and install it on **one store only**. Request `read_products`. For an app and store in the same organization, use [client credentials](https://shopify.dev/docs/apps/build/authentication-authorization/access-tokens/client-credentials-grant). For a separately managed installation, supply a valid Admin API access token and handle its rotation externally.
2. Configure a public HTTPS reverse proxy that forwards only `POST /webhooks/shopify` to `http://127.0.0.1:<OW_PORT>/webhooks/shopify`. Preserve the original request bytes and Shopify headers. Keep the MCP connection on local stdio. GitHub Pages hosts the guide and downloads only.
3. In a linked Shopify CLI project, merge the scope and webhook settings from [shopify.app.toml.example](shopify.app.toml.example) into `shopify.app.toml`. Use your app's real public client ID, app URL, authorization settings and webhook URI. Keep the three requested fields, especially `updated_at`. The bridge caps request bodies at 16 KiB. Run `shopify app config validate` and review the deployment target before `shopify app deploy`. This changes the app configuration. Host the receiver separately. See [app configuration](https://shopify.dev/docs/apps/build/cli-for-apps/app-configuration) and [webhook subscriptions](https://shopify.dev/docs/apps/build/webhooks/subscribe/get-started).
4. Set the bridge environment alongside the shared watch settings. Store secrets only in the service's secret manager. Never paste tokens into chat, TOML, logs or MCP tool arguments.

| Variable | Value |
| --- | --- |
| `OW_SOURCE` | `shopify` |
| `OW_SKU` | The bridge's local alias for this exact variant |
| `OW_DELIVERY_KRW` | Known mandatory delivery amount in whole won, including zero for free delivery |
| `SHOPIFY_SHOP` | Canonical domain such as `example-shop.myshopify.com` |
| `SHOPIFY_PRODUCT_ID` | Positive decimal product ID without the GraphQL prefix |
| `SHOPIFY_VARIANT_ID` | Positive decimal variant ID belonging to the product |
| `SHOPIFY_CLIENT_SECRET` | App client secret for classic Shopify webhook verification |
| `SHOPIFY_CLIENT_ID` | Set for a same-organization client credentials grant |
| `SHOPIFY_ACCESS_TOKEN` | Set for a pre-issued Admin token instead of `SHOPIFY_CLIENT_ID` |

Select exactly one token strategy. The client credentials flow gets a token on demand and caches it in memory until one minute before expiry. It has no renewal timer. The [variant](https://shopify.dev/docs/api/admin-graphql/2026-10/queries/productVariant) and [shop](https://shopify.dev/docs/api/admin-graphql/2026-10/objects/Shop) query and webhook template use API version `2026-10`. Review [the support window](https://shopify.dev/docs/api/usage/versioning) before upgrades.

## Check the route

Run `node --test shopify/shopify.test.cjs` in the extracted bridge directory with Node.js 24. The tests use signed synthetic payloads and an injected Admin API transport. They require no account. Live installation and delivery by Shopify require your own development store and reachable receiver.

For a live smoke test, use free delivery and a baseline price of ₩800,000, then start the agent with a one-time limit of ₩700,000. After enrollment, leave the product unchanged and check there are no periodic GraphQL calls. Lower the variant price to ₩700,001 and then ₩700,000 in separate saves a few seconds apart. Only the second price qualifies. Confirm the agent's receipt separately from the webhook HTTP acknowledgement.

## Delivery boundaries

- Classic [Shopify HMAC verification](https://shopify.dev/docs/apps/build/webhooks/verify-deliveries) covers the raw body. Routing headers are checked separately. The bridge hashes the signed body for replay detection. The signed product ID must match and the signed update must be less than 300 seconds old. Keep server clocks synchronized.
- A webhook price or URL is ignored. The trusted reader checks the canonical shop, KRW, tax setting, exact product and variant, `ACTIVE`, inventory policy `DENY`, and `availableForSale`. It rejects a product timestamp older than the last accepted update, measured in seconds. A product update can cause a read even when another variant changed.
- Identical projections from the same second can collapse into one event. Product edits, delayed delivery, simultaneous writes and disconnections can hide a short price drop. Use a fresh read after reconnect. This subscription does not cover inventory-only events, shipping-rule changes or checkout-only promotions. When the binding or pricing context changes, revoke and provision a new watch.
