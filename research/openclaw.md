# A real agent runtime after a signed price change

For actual generations with two local Qwen models see the [paired gateway runs](agent-experiments.md). This page documents the earlier connection test.

**Observed 25 December 2026.** The [optional experiment](../optional/openclaw.py) ran a disposable OpenClaw 2026.12.12 Gateway on Linux with Node.js 24.19.0 and Python 3.14.6. One qualifying receipt started one completed agent run. A replay of the same hook returned the same run ID. We disabled delivery to people. The language-model endpoint was a deterministic HTTP test fixture on loopback.

## Which part was real?

| Stage | Evidence | Limit |
| --- | --- | --- |
| Subscription | The PAO receiver proved control of its callback and accepted signed changes from the PAO shop. | Only the lab participates in the subscription. |
| Quote | A second local read used MCP 2026-07-28 discovery and the merchant's authenticated get_offer tool before handing off a receipt. | Both reads use the lab ledger. The call cannot detect an incorrect ledger. |
| Gateway | An installed OpenClaw process accepted a direct [agent hook](https://docs.openclaw.ai/automation/cron-jobs/webhooks). The handler waited for its terminal result. | A local bridge initiated the hook. The OpenClaw MCP Events plugin was not the webhook receiver. |
| Provider | The Gateway sent one chat completion request containing the verified ₩650,000 quote. The private ceiling was absent. No tool schemas were sent. | A local stub returned a fixed reply. No reasoning or recommendation quality was measured. |
| Delivery | Completion indicated success and a visible reply disposition. Delivery was disabled and reported false. | No user, notification device or messaging service was contacted. |

[OpenClaw's native events plugin](https://docs.openclaw.ai/automation/mcp-events) requires a public HTTPS callback origin, credentials and a reachable merchant. A plain loopback demo cannot satisfy these conditions. Keep the native plugin as a separate pilot. Never disable endpoint or certificate validation.

## Reproduce

Use an already installed OpenClaw CLI on a trusted POSIX development host. The optional test uses the executable found on PATH. It starts a separate foreground process with a new home, state, config, log, workspace and ephemeral ports inside the ignored artifacts directory. It does not install, reconfigure, restart or connect to any managed personal service. See the [multiple gateway guidance](https://docs.openclaw.ai/gateway/multiple-gateways).

~~~sh
python3 -B -m unittest discover -s tests -p test_relay.py -v
python3 -B -m optional.openclaw
~~~

The first command mocks the final hook and needs no OpenClaw installation. The second actually starts the Gateway. Expect startup to take several seconds. A normal exit removes the temporary profile. If interrupted abruptly, treat any leftover files under artifacts as sensitive. The test does not inherit account keys, send messages through linked channels, enable browser control, or permit model-directed tools. The local provider is not a network sandbox for the CLI. The installed Gateway may refresh its own public model catalog during startup.

## Interpreting a run

1. Three explicit watches register at ₩1,000,000. The first change to ₩800,000 produces three webhook attempts with no matching receipt.
2. The shop commits ₩650,000. The operator withdraws one grant before dispatch. Two more signed attempts reach the receiver. The ₩600,000 watch stays silent. The ₩700,000 watch gets one local inbox entry.
3. The bridge checks for a withdrawal and calls the current quote tool. It drops expired, revoked or superseded evidence. The only outgoing offer fields are the verified test SKU, currency, total and stock. Provider endpoints, hook path and instructions are fixed by the test.
4. The bridge asks for an isolated agent turn with external delivery disabled and waits for completion. It submits the same message again using the same event ID as the idempotency key. Both replies must report the same run ID, and the provider must see exactly one request. A bare admission result fails the test.
5. [The regression suite](../tests/test_relay.py) also withdraws the watch after inbox commit, withdraws it during the final price read, and changes the price before handoff. Each of these cases must prevent the outgoing hook.

The experiment drains the lab queue synchronously. A separate production bridge would need a durable outgoing queue with explicit expiry, failure recovery, a current cancellation check and reconciliation. A later change can still race the Gateway handoff. A real device sender needs its own final check and its own delivery evidence. An unconfirmed channel is unknown in the [pilot ledger](../pilot/import.md).
