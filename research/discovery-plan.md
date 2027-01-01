# Finding a sale created after a watch

The [prior minute](woo.md) used a known clock. This extension removes that information from the buyer. We inspected WooCommerce 11.4.1's price reconciliation, sale filter and price index implementation first. Our hypothesis is that an exact price read can see a live price before a filtered search includes the product. The frequencies of these conditions in production are unknown.

## Endpoint probe

Use a published simple item in the Seoul store. Change the sale schedule only after the initial guest check. The regular price is 150,000 KRW, sale 100,000, guest coupon 10,000, standard delivery 15,000, free from 100,000 before coupon. Include one ordinary 100,000 item and an 80,000 active sale as controls. Read a WooCommerce price fragment and native JSON-LD, Store API products by ID, the same list with on_sale=true or max_price=110000 and the on_sale response property. Record the same guest cart independently. Observe before opening, before and after the product's start action and on both sides of a delayed end action. Inspect the product list only as a hint. Never rely on a candidate without checking the basket.

## Blind run

After registration, independently choose sale times from a bounded range. Give only the seller the schedule. Compare independent, restarted buyer workers reading the same HTML price with and without native markup, an unfiltered ID list, on_sale membership, max_price membership, and the response-level on_sale flag. Give polling workers the same cadence and time budget. Two additional workers receive only the product identifier after the store action or from an extra seller alarm set on product save. Each qualifying candidate requires a fresh WooCommerce guest cart. The buyer already has a synthetic one-shot approval and knows the configured item, coupon and price ceiling. No automatic purchase. Use a prompt action and an action delayed beyond expiry. Include a nonqualifying price with shipping. Grade local inbox and virtual screen independently using the recorded sale bounds, retain all failures and count reads. A timing improvement from a dedicated trigger is a change in delivery mechanism and seller work. Only the two HTML variants isolate representation.

The main comparison measures feasibility in a lab. The number of timed runs is too small for an effect estimate. Follow up on sparse and dense workloads with varying poll phase, activation lag, missed events and the actual costs of alternate observations.
