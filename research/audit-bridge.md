# From two public quote readers to a merchant audit

The [bridge test](../tests/test_audit_bridge.py) compares a store's original and proposed feeds with a separately authored synthetic checkout ledger. **Both readers agreed on every observation, including the three unavailable quotes.** That agreement alone missed four incorrect alert proposals. The two readers share a price source. Independent checkout evidence exposed the errors.

## Reproduce

Run from the repository root with Python 3.10+, Node.js 20+ and loopback sockets available. The test runs the [audit command](../tools/audit.cjs) with the strict flag and JSON on standard input.

~~~sh
python3 -B -m unittest discover -s tests -p test_audit_bridge.py -v
~~~

1. Start two disposable PAO labs with separate stores and the same frozen clock. Each receives twelve committed revisions. Every test watch asks for variant Q at or below KRW 700,000 including delivery.
2. At every revision read the public GET `/offers/Q` endpoint and call the authenticated modern MCP `get_offer` tool. Compare the GET body, structured tool result and decoded text. The test makes 24 GETs and 24 tool calls. They cover 24 distinct feed observations.
3. Validate the merchant, SKU, currency and expiry before dropping the merchant identifier. Project each valid quote to the six audit fields. A missing Q, an unsupported currency or an exactly expired price must produce HTTP 404 and a tool error with no structured quote. Use a null snapshot in these cases. Public refusals do not identify the cause. We know those causes from the test inputs.
4. Match the reader observations to independent checkout totals, availability and revision numbers. Keep one checkout entry absent on purpose. The test never reads the internal revision endpoint or databases to supply missing evidence. The CLI receives no URLs, bearer tokens or private state.

## What changed

| Measure | Original | Proposed |
| --- | ---: | ---: |
| Valid alert proposals out of four eligible pairs | 2 | 3 |
| Missed opportunities | 2 | 1 |
| Incorrect proposals | 4 | 0 |
| Correct silence out of four negative pairs | 1 | 4 |
| Exact quotes out of eight comparable pairs | 3 | 7 |

Eight of twelve paired rows were comparable. The other four had unavailable evidence, including one missing independent checkout observation. One understated price on an eligible offer counts as both incorrect and missed. A KRW 680,000 sticker price requiring KRW 710,000 at checkout instead creates an invalid proposal on a negative pair. The other incorrect proposals involve sold-out stock and a withdrawn price.

The proposed feed gained two valid proposals and lost one through a new stock error. Strict mode returned **1** on the complete twelve rows. The preassigned clean control panel of rows 2–8 had three eligible and four negative cases and returned **0**. Adding missing evidence alone or adding the stock regression alone each changed that exit code to **1**. These smaller panels check the gate's behavior. Keep all available rows when reporting a merchant's audit.

Real local HTTP requests and a Node subprocess ran against synthetic offers. The audit models proposed decisions. Device delivery, actual buyers, production costs and commercial integrations remain unobserved.
