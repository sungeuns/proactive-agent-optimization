# Close the shop tab before the price drops

**What we saw.** In ten isolated Chromium contexts we closed the merchant page before activating any watch or changing any price. Two visible notifications reached the personal inbox. Five changes qualified for local inbox commits. Three of those five were subsequently withheld before display. No store reads occurred during the ten short idle probes.

A consumer device, a live agent provider and a shopper were absent. Chromium rendered actual text and the runner checked its visibility. It did not test a native OS push, a backgrounded phone, a human reading the message or a seven-day wall clock. A test harness clicked approval and cancellation in the second page. No model was needed for these deterministic controls.

## Trace one offer

1. The [browser runner](../optional/browser-watch.cjs) reads the [Poppy example](../examples/poppy.json) and resolves the [OpenAPI route](../examples/openapi.json). It uses the same-origin path with the pinned loopback store. The two reserved-domain pages are synthetic HTML served by Playwright interception. This covers a narrow discovery mapping. The full [Poppy specification](https://personalagentprotocol.org/docs/1.0/spec) also addresses HTTPS discovery, redirects, authority and sessions. None is established by this fixture.
2. The merchant page registers the two PAO tools in the actual experimental Chromium implementation. The browser's test API calls the proposal tool. A local HTTP read verifies the product and returns a proposal. The shop sees no private ceiling. The runner verifies zero subscriptions at this point. We observed the Chromium 151 implementation. The [WebMCP draft](https://webmachinelearning.github.io/webmcp/) also describes the ToolManager interface. A feature flag on a test browser does not imply general support.
3. The merchant tab closes. In a separate personal tab an explicit button allows one price alert on Q for at most KRW 700,000 within 60 test seconds. A fresh [Python agent](../optional/browser_watch.py) verifies the baseline, subscribes to signed messages and reconciles once. The proposal-only case skips approval. The browser does not hold the subscription keys.
4. We inspect local read counters around a 120 ms idle period. A catalog commit wakes the actual background dispatcher. The test waits for the webhook acknowledgment using a synchronization event. No timer scans the store, no manual outbox flush runs and no browser checks for a new offer.
5. When a receipt enters the personal inbox, the Python process emits a wake signal on a private test pipe. The browser harness requests a pending handoff. The [relay](../optional/openclaw.py) checks for withdrawal, deadlines and a superseding public quote through MCP. Only the SKU, amount, currency and revision enter the display step. Deliberately queued cases let a correction, cancellation or expiry intervene. DOM visibility is verified at the end, separately from the agent commit.

| Scenario | Inbox commits | Visible alerts | Reason |
| --- | ---: | ---: | --- |
| Proposal only | 0 | 0 | No permission |
| At the limit, then lower | 1 | 1 | Q at KRW 700,000, with no second alert |
| Sold out, then available | 1 | 1 | Q at KRW 650,000 once in stock |
| Sibling variant | 0 | 0 | Wrong product |
| Above ceiling | 0 | 0 | Total too high |
| Stopped before change | 0 | 0 | Merchant unregistered |
| Exact grant expiry | 0 | 0 | Exclusive end |
| Correction before display | 1 | 0 | Current revision superseded the receipt |
| Withdrawal before display | 1 | 0 | Revocation check |
| Expiry before display | 1 | 0 | Permission timed out |

The process pipe is an instrumented test transport. The merchant and recipient communicate via actual loopback HTTP. The downstream wake queue is volatile and the receipt can become stale after the final check. A production device needs its own idempotent delivery, pending-work recovery and authorization check through the last controllable boundary. The flow demonstrates tab closure with the separate agent alive. It cannot wake a powered-off device.

## Reproduction

Use Python 3.10+, Node.js 20+ and the [optional Playwright setup](bindings.md). We used Playwright 1.62.1 and Chromium 151.0.7922.34 with experimental WebMCP testing enabled in the disposable browser. The script starts a separate Python process per case, binds to loopback and exits after the run. Run the standalone check to compare against the [saved evidence](../results/browser-watch.json). Use the save option only for a deliberate update.

~~~sh
NODE_PATH="$PWD/artifacts/browser/node_modules" node optional/browser-watch.cjs
~~~

For a live provider, follow its own [subscription and delivery instructions](https://developers.openai.com/plugins/build/mcp-events). The local profile uses a finite lease and adds optional local deadline metadata. That field and the test pipe are PAO experiments. No OpenAI task or other hosted personal agent was connected.
