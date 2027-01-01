# SPDX-License-Identifier: Apache-2.0
from offerwatch_sdk import evaluate, example, make_hint, make_quote

# Shop. Send the hint and serve the quote separately.
hint = make_hint(
    merchant="demo",
    sku="Q",
    version=2,
    event_id="evt_01",
    timestamp="2030-01-01T00:00:00Z",
)
quote = make_quote(
    merchant="demo",
    sku="Q",
    version=2,
    total=700000,
    stock=True,
    valid_until=1893458700,
)

# Agent. Only the demo uses a simulated clock and grant.
local = example()
result = evaluate(hint, quote, local["watch"], local["now"])
print(result["decision"], result["reason"])
