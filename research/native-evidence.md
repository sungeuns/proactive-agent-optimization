# What counts as a Linux notification receipt?

For the [paired pilot](../pilot/paired.py), use independent observation of the intended device's screen. Define receipt as the first visible alert with readable content. Keep a separate record of incomplete alerts. The [private display experiment](native.md) exercises part of this proposed protocol. Physical receipt remains unmeasured.

## What each signal establishes

| Evidence | Defensible claim |
| --- | --- |
| [Freedesktop `Notify` reply](https://specifications.freedesktop.org/notification/latest/protocol.html) | The server accepted a request. Replacements reuse the ID. Log the server instance, version and capabilities, since body text can be unsupported. The protocol has no first-display signal. |
| [`CloseNotification` and `NotificationClosed`](https://specifications.freedesktop.org/notification/latest/protocol.html) | An explicit close targets an existing ID. Close reasons distinguish expiry, dismissal, explicit closure and other causes. None dates the first visible frame. |
| [Dunst counters and actions](https://dunst-project.org/documentation/dunstctl/) | Waiting and displayed counts describe aggregate daemon state. A command can invoke an action. [Dunst rules](https://dunst-project.org/documentation/) can save an unseen alert in history, omit a displayed alert from history, merge duplicates or truncate the price. |
| Independently decoded screen frames | The captured surface showed specific text at a bounded time. A [virtual framebuffer](https://www.x.org/X11R6/) supports a rendering test only. Physical screen evidence still leaves attention unknown. Measure acknowledgment separately with an opt-in response to a visible test code. |

## Challenge the measurement first

Use a [private session bus](https://dbus.freedesktop.org/doc/dbus-run-session.1.html), isolated virtual display, dedicated Dunst configuration and invented offers. Compare normal display, `skip_display`, duplicate requests and a paused queue released after offer expiry. Repeat with explicit closure before release. Check pause overrides. The [protocol timeout](https://specifications.freedesktop.org/notification/latest/protocol.html) runs from display, so a queued alert can surface stale. Verify cancellation races on the screen. Never infer the text from a pixel change or the sender's payload.

## Field admission and scoring

1. Follow the [pilot gates](../pilot/plan.md). Obtain route approval, observation consent and separate watch permission. Require exactly one correct positive receipt before expiry and verified silence for unchanged and revoked controls through grace. Pause on any suspected post-revocation alert.
2. Have an independent observer read a dedicated physical display or review authorized, timestamped crops confined to the test area. Keep unrelated notifications out. Freeze monitor, clock calibration, capture cadence and coverage checks. Bracket onset between the last absent and first visible frames, including clock error. Flag gaps or boundary ambiguity for review.
3. Follow the [ledger rules](../pilot/import.md). Record actual SKU and integer KRW total, including wrong values and distinct duplicates. Keep send time separate. Reserve `silent` for continuous verified absence. Use `unknown` for unresolved evidence and retain partial alerts for safety review. Split at withdrawal and track late arrivals through follow-up.
4. Report [paired results](../pilot/paired.md) before exclusive expiry and strictly under 15 minutes from eligibility, with missingness bounds, invalid alerts, duplicates and permission violations. Keep virtual runs out of field denominators.

## Run a local A/B preflight

The [CLI](../pilot/display_cli.py) reads classified samples offline and prints aggregate JSON. It never accesses a display. Keep this study separate from the field ledger. Try the [invented example](../pilot/sample-display.json) from the repository root.

```sh
python3 -B -m pilot.display_cli pilot/sample-display.json
```

Use a private path or `-` for stdin. Freeze one route, device configuration, reference classifier, observation horizon and A/B intervention per study. Save the original plan before collecting traces. The CLI checks the supplied plan and cannot detect pairs removed from both lists or verify matching content.

- Use UTF-8 JSON up to 8 MiB with exactly `max_gap`, `plan` and `observations`. Use safe integer milliseconds on matched relative clocks. Set a positive maximum sampling gap in advance.
- Plan 1–10,000 pairs. Each row specifies a synthetic `id` (P followed by 1–6 digits), inclusive `start`, exclusive `end`, boolean price `eligible` and `revoked` time or null. Each observation repeats those fields exactly and adds `arm` (A or B) and `samples`. Omit missing observations. Duplicate arms and unplanned observations fail validation.
- Supply strictly increasing `[ms, state]` samples from before start through at least end. Use `blank` for verified absence in the frame, `exact` for matching content, `wrong` for a confirmed mismatch and `unknown` for unreadable or uncertain frames. A verified blank separates observed episodes. A sampled blank trace can miss appearances between frames.

One timely hit requires complete [sample coverage](../pilot/display.py), one correct episode, a preceding blank at or after start and a first visible frame strictly before expiry, revocation and 15 minutes. Continued visibility at or after a boundary is flagged separately. Ineligible pairs and pairs revoked by start are controls. Flags count affected traces across both kinds of mission within each arm.

Missing, ambiguous and incomplete eligible traces count as unresolved unless an observed failure already rules out success. Bounds assign unresolved outcomes both ways over all planned eligible pairs. They quantify missingness and timing ambiguity only. In the example each arm has one confirmed hit among three eligible pairs. B's hit remains visible at expiry. With one unresolved A outcome and two unresolved B outcomes, B minus A ranges from −33.333 to +66.667 percentage points.
