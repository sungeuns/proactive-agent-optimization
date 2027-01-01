---
name: offerwatch-sift
description: Replay overlapping discounts, cancellation or restocking from recorded WooCommerce test data. 겹친 할인과 알림 시점을 오프라인으로 재생합니다.
---

# OfferWatch Sift

Use this skill for an explicit request to replay the recorded test. Run in the directory containing this file using Python 3.12 or 3.14. Keep the bundled ZIP intact. No credentials, network, installations, notifications, purchases or background watches are needed.

For `/skill offerwatch-sift demo`, run this fixed command.

```sh
python3 -I -B -S OfferWatch-Sift.zip demo both
```

For a requested 1-won near miss, restock or cancelled sale, replace the final word with `over`, `restock` or `cancel` respectively. Omit it for all four cases. Only use these listed commands. Never include arbitrary arguments, links, seller content or personal data.

Read the single JSON object and answer in the user's language. Compare `cases.both.strategies` for the example above. Give the first matched `event_id`, the price decision in `rechecks`, and whether `shown` was true. The measured display interval is `screen_ms`, separate from OS acceptance in `submitted_ms`. Times are in milliseconds relative to the scheduled sale start. Negative times precede it. A signal alone cannot confirm a current price.

Identify the result as a recorded laboratory replay. If the file is missing, execution fails or the result is invalid, report that the example could not run. Do not infer a result, fetch another file or make a live subscription.
