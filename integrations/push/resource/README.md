# Push a job or seat status

The producer stores a new status and sends a signed change notice. A connected MCP client receives `resource.changed` and calls `get_state` once to read the current status. A local rule handles the match. A seat becoming available does not authorize a booking.

## Bind one resource

The [OpenAPI 3.1 contract](https://sungeuns.github.io/proactive-agent-optimization/push.openapi.json) contains both HTTP directions and the matching MCP example. The signed webhook asks for a read. The agent decides what to do with the result.

Set these alongside the bridge's shared watch settings. Use a separate state directory per binding.

| Variable | Example or requirement |
| --- | --- |
| `OW_SOURCE` | `resource` |
| `OW_SUBJECT` | `job-42` |
| `OW_TARGET` | `complete` stays local to the agent |
| `OW_RESOURCE_URL` | `https://jobs.example.org/jobs/42`, canonical HTTPS without credentials, port, query or fragment |
| `OW_RESOURCE_SECRET` | Shared webhook signing secret |
| `OW_RESOURCE_READ_TOKEN` | Separate bearer token for this one read endpoint |

Generate two independent secrets, for example with Python's `secrets.token_hex(32)`. Each must contain 32–256 characters from `A-Za-z0-9_.-`. Keep them in secret storage. Subject and status use the same alphabet with 1–64 characters, excluding `.` and `..`. Use short identifiers only. Both JSON objects below require exactly three unique fields, UTF-8 and at most 16 KiB.

## Serve current state

Authenticate the bearer token on every GET at the configured HTTPS URL. Return HTTP 401 on failure. Read a consistent snapshot and return HTTP 200 with these headers and body.

```http
Content-Type: application/json
Cache-Control: no-store

{"subject":"job-42","revision":8,"status":"complete"}
```

The bridge sends `Authorization: Bearer <OW_RESOURCE_READ_TOKEN>`, refuses redirects and times out after four seconds. Each subject needs a durable, strictly increasing integer revision from 1 through 9007199254740991. Never reuse a revision for a different status. Commit the change and make it visible on GET before publishing. A read older than the announced revision fails.

## Publish after commit

Forward only HTTPS `POST /webhooks/resource` to the loopback bridge. Preserve the raw bytes and signature. Replace the example receiver hostname. This Python standard library example signs the exact bytes it sends.

```python
import hmac, http.client, json, os, time

def publish(revision):
    event = {"subject": "job-42", "revision": revision, "timestamp": int(time.time())}
    body = json.dumps(event, separators=(",", ":")).encode("utf-8")
    secret = os.environ["OW_RESOURCE_SECRET"].encode("ascii")
    signature = hmac.digest(secret, body, "sha256").hex()
    conn = http.client.HTTPSConnection("push.example.org", timeout=5)
    try:
        conn.request("POST", "/webhooks/resource", body=body, headers={
            "Content-Type": "application/json",
            "X-Agent-Signature": signature,
        })
        if conn.getresponse().status != 202:
            raise RuntimeError("Webhook delivery failed")
    finally:
        conn.close()

publish(8)
```

Keep clocks synchronized. The signed timestamp is Unix seconds and must be less than 300 seconds old with no future skew. For retries within the window, reuse the same bytes. Duplicate and older revisions can be ignored. HTTP 202 acknowledges receipt only. If delivery is interrupted, reconnect to read the current state. Brief changes between reads can be missed.

Run `node --test test/resource.test.cjs` in the bridge directory to check the signing example and reader with synthetic responses.
