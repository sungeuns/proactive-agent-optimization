# Forward a committed alert to OpenClaw

This optional adapter calls the local [Gateway agent hook](https://docs.openclaw.ai/automation/cron-jobs/webhooks). The OfferWatch client holds the MCP push subscription. OpenClaw receives one agent turn after the client records an eligible alert.

## Enable only on a trusted host

Use an isolated OpenClaw profile with a dedicated main agent. Disable its tools and external channels, and choose a model permitted to see the alert fields. These may appear in its history and model requests. Keep secrets and personal data out of identifiers and status codes.

| Hook name | MCP event | Example model input after the fixed instructions |
| --- | --- | --- |
| OfferWatch | `offer.changed` | `{"merchant":"demo","sku":"Q","currency":"KRW","version":2,"total":700000}` |
| OfferWatch Restock | `offer.changed` | `{"merchant":"demo","sku":"Q","currency":"KRW","version":2,"total":700000,"kind":"restock"}` |
| OfferWatch State | `resource.changed` | `{"kind":"state","subject":"build-42","status":"succeeded","version":2}` |

The adapter accepts only these field sets. Versions and KRW totals are positive safe integers. Merchant, SKU, subject and status each use 1–64 ASCII letters, digits, periods, underscores or hyphens. The values `.` and `..` are reserved. The hook receives no extra message, callback URL, watch grant or price ceiling.

Merge the following settings into that profile. Supply your own random hook token through the OpenClaw environment. Use a separate credential for Gateway administration.

```json
{
  "hooks": {
    "enabled": true,
    "token": "${OW_OPENCLAW_TOKEN}",
    "path": "/hooks",
    "allowedAgentIds": ["main"],
    "allowRequestSessionKey": false
  },
  "tools": { "deny": ["*"] }
}
```

Validate the configuration and restart that Gateway. Keep it on loopback. Pass these two variables to the local OfferWatch agent process only when you want it to submit turns.

| Variable | Value |
| --- | --- |
| `OW_OPENCLAW_PORT` | The trusted Gateway port on 127.0.0.1, for example 18789 |
| `OW_OPENCLAW_TOKEN` | The same dedicated hook token, 32–256 URL-safe letters, digits, underscores or hyphens |

The adapter sends a POST to `/hooks/agent` with a stable idempotency key and `deliver: false`. This suppresses automatic announcements. A successful admission indicates that the Gateway accepted the turn. Execution, model output and any external delivery require their own evidence. If admission fails or times out, check the local receipt and Gateway history before retrying.

## Reproduce the isolated check

From the complete repository on Linux with bubblewrap, OpenClaw 2026.12.12, Node 24 and Python 3.12+ installed, run the following without any real hook credentials.

```sh
python3 -B -S -m optional.offerwatch_push_openclaw --self-test-all
```

The fixture starts a real Gateway in a disposable network namespace. It forwards authenticated local test requests across a private pipe. An isolated model endpoint records the actual user-role input from the Gateway and returns a fixed response. The check compares each of the three receipts above with the expected fields and rejects leakage of the private ceiling field or hook credential. Use `--self-test` for the price case alone. This check starts at the adapter and ends at model input. It involves no live inference, external notification or purchase.
