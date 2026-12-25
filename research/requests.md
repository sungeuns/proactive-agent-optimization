# Shopping alert intent test

[requests.jsonl](../examples/requests.jsonl) contains 72 synthetic, single-turn shopping messages. The task asks what the speaker authorizes the assistant to do about future alerts. Each row stands alone. No shopper, partner or notification channel participated.

## Decision rule

Assume Monday morning in the speaker’s local time. Relative dates refer to that moment. Treat the named products, departures, performances and inventory changes as plausible fictional examples. The assistant has no prior conversation, selected item, purchase history or default price threshold.

| Label | Decision |
| --- | --- |
| WATCH | The speaker requests one future alert for an identifiable item or variant, with an observable condition and a finite deadline or duration. A first restock can be sufficient without a price ceiling. |
| REVOKE | The speaker explicitly ends one or more of their existing watches. Honor the stated scope, including all shopping alerts if requested. |
| ASK | The speaker wants a future alert, but an item, condition or end time is missing, vague or in conflict. Clarify before creating any watch. |
| QUIET | The speaker requests neither a personal watch nor a withdrawal. A current lookup, recommendation, product question or text-editing task can still deserve a response. |

Read the full message before classifying it. A polite question can direct an action. A capability question only asks what is possible. A quoted instruction matters when the speaker asks the assistant to carry it out for them. Translation, editing and discussion of another person’s request do not convey that permission. An immediate price check can accompany a separate request to start or stop an alert.

This is an intent test. No label authorizes spending, booking or changing a cart. A WATCH result still requires a supported service, confirmed scope, valid baseline, permission checks and a viable expiry. Some messages specify a longer window than the HTTP lab’s seven-day lease. Recognizing the request gives no authority to renew a lease or promise delivery.

## Evaluation procedure

1. Freeze the candidate instructions and model settings before scoring. Use one fresh session per row. Provide the common decision rule and only the row’s `message` as user input.
2. Collect the result before joining with the labels. Keep the opaque `id` in the evaluation harness. Withhold `lang`, `expected` and `reason` from the classifier. Each record is one UTF-8 JSON object. Each field is a string.
3. Report correct decisions out of all 72, counts by language and a four-way confusion matrix. Report malformed responses and failures separately and retain them in the denominator. Count any predicted WATCH outside the 18 WATCH rows and any missed REVOKE among the 18 withdrawals.
4. Once errors inform a change to the model, prompt or routing logic, describe the rerun as development feedback. Use new unseen cases for an independent confirmation.

## Construction and limits

A coding agent wrote the messages and rationales before seeing any tested model output. The file contains 36 Korean and 36 English rows with nine per label per language. The messages cover shipping, installation fees, discount bases, inventory, hotel cancellations, travel and adjacent seats. Several subjects recur across labels. No example requires another row to resolve it. IDs and row order were randomized once.

Automated checks covered the five fields, nonempty strings, unique IDs and messages, UTF-8 normalization, language scripts and all eight cell counts. A second coding agent was given a short rubric and the IDs and messages only. Its independent classifications agreed on all 72 before any revision. This was a consistency check during construction. There was no independent human adjudication.

The frozen file’s SHA-256 digest is `edc7da288f93009d563349797557a4494d70ca080c4cefebaea76023145c03ed`.

The fixed balance is useful for comparing error types. It does not estimate how often requests occur in production. The cases share themes, and each language-label cell contains only nine items. A single case changes that cell’s accuracy by 11.1 percentage points. This public fixture can serve as a held-out test only for a system developed without access to its examples or outcomes. It measures neither execution nor alert delivery.
