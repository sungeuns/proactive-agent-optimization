# Can OpenClaw skip a model call on a quiet check?

**Yes, in two controlled runs of three checks each.** The installed OpenClaw 2026.12.12 scheduler evaluated a condition on a 30-second schedule in a fresh Gateway for each run. The [recorded counts](../results/woo-trigger.json) show one request per run to a local deterministic provider. The provider received the expected synthetic 650,000 KRW message, with no tool schemas. Delivery was disabled. A second run with tighter read-only source mounts reproduced the report.

| Persisted evaluation | Script result | Cumulative provider requests |
|---|---|---:|
| 1 | Quiet | 0 |
| 2 | Fire | 1 |
| 3 | Quiet | 1 |

The [experiment](../optional/woo/trigger.py) uses an [OpenClaw condition watcher](https://docs.openclaw.ai/automation/cron-jobs/schedules). Its entire input is a counter and the fixed message from the [earlier Gateway fixture](openclaw.md). Only the second check returns `fire: true`. The runner waits for natural evaluations and uses `automations get` to observe the saved counter. Polling the same saved state twice counts once. A missed counter value invalidates the run.

**Merchant reads were zero.** The script already contains the price and the firing rule. The experiment tests the scheduler's ability to avoid a model request on quiet checks. It gives no evidence of autonomous discovery, sale timing, cost savings at scale, consent, model quality or a person's receipt. A real [unannounced discount monitor](woo-discovery-adoption.md) would also pay for the underlying observations and need a fresh eligibility check after any queue delay.

## Reproduce

The [unit tests](../tests/test_woo_trigger.py) use fake Gateway responses and the frozen report. They never start a service.

```sh
python3 -B -m unittest discover -s tests -p test_woo_trigger.py
```

For the optional live scheduler check use a Linux host with Bubblewrap, permission to create a network namespace, a merged `/usr` layout, system Python 3.10 or newer, and the installed Node.js and OpenClaw executables in the same bin directory. The recorded version is part of the comparison. Allow several minutes for startup and scheduled checks.

```sh
python3 -B -m optional.woo.trigger --check
```

The runner exposes the runtime and necessary sources read-only. The Gateway and command client share a fresh profile in a temporary filesystem. The only network interface is loopback. No personal home, existing Gateway, channel, external model or store is needed. The report excludes tokens, IDs, paths, prompts and logs. The runner fails if the isolation step fails.
