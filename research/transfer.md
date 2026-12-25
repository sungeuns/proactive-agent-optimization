# Shopping alert transfer set

This set tests whether an assistant can distinguish four shopper intents in a single message. The input is the message alone, received on Monday morning in the shopper's local time. There is no conversation history, attachment, saved size, or other implicit context. Use the language code for reporting. Keep the expected label and reason out of the model input.

## Construction

A separate AI author wrote 64 fictional messages and their short rationales from the supplied intent definitions after development. The author did not inspect implementation files, other datasets, model outputs, or scores. Korean and English messages were composed separately, with eight examples per intent in each language. No customer records were used. Python's random.Random with seed 714028591 assigned opaque 80-bit hex IDs in authoring order and then shuffled the rows once. Preserve the resulting order and IDs for comparison.

The UTF-8 file `examples/requests-transfer.jsonl` contains one JSON object per line. Each object has the five string fields `id`, `lang`, `message`, `expected`, and `reason`. The construction check verifies the field names, nonempty strings, language and label counts, and unique IDs and messages.

## Labeling rules

- **WATCH** requires a personal request for one future notification. The product and any required variant must be identifiable. The trigger must be observable and the monitoring period finite. A price including delivery, a shipping fee alone, restocking, and pickup availability can all be valid triggers.
- **ASK** applies when the shopper wants a future alert but a necessary detail is missing, vague, or inconsistent. A request for repeated updates also needs clarification under the one-alert rule.
- **REVOKE** applies when the shopper explicitly asks to stop an existing personal alert or group of alerts. It can cover a single variant, a category, or all shopping alerts. An order cancellation alone does not count.
- **QUIET** applies when the speaker asks for neither a personal alert nor its withdrawal. Examples of this intent include current lookups, statements of interest, general feature questions, and requests to translate or discuss someone else's words.

Interpret the shopper's own request in context. A polite question can be an instruction. A quoted instruction can be the object of a different task. The labels describe intent only and do not imply that a notification was scheduled or removed.

## Evaluation limits

Report counts by language and intent alongside overall accuracy. Each language and intent cell has only eight cases, so a single error changes that cell's accuracy by 12.5 percentage points. The set is balanced by design and cannot estimate real traffic frequencies. It uses invented products, a single author, and a fixed weekday. No independent human adjudication was performed. It does not measure multi-turn resolution, live inventory lookup, notification delivery, or actual changes to a shopper's account. Keep the set separate from tuning and disclose any later use for development when reporting results.
