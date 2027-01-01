=== OfferWatch Prices · Local trial ===
Requires at least: 7.2
Requires PHP: 8.2
Stable tag: 0.1.0
License: GPL-2.0-or-later

Use a network-isolated local single site with synthetic WooCommerce 11.4.1 products.
Only the WordPress local environment enables the menu and route. The environment
label cannot isolate the store. Never relabel a real store or expose it to try this.
Use one guest catalog with no tax, zero-decimal KRW, no membership, pricing,
access-control, session or cache extensions. Disable shared caches in the lab.

Activate after WooCommerce. Go to WooCommerce > OfferWatch Prices, enter exact
SKUs on separate lines and choose Share for 30 minutes. Only use published,
password-free, visible simple products with positive integer KRW prices.
Copy the address into a credential-free reader. No query filters or cookies.
The JSON and plain text (.txt) addresses return the same JSON structure.
Use the latter for readers that expand JSON. Parse it strictly as data.
Every visitor with network access can see the same IDs, SKUs, prices and availability.
An unsupported or missing row can suspend the entire response. Stop sharing to
replace the list. Deactivation removes the site option. Expiry stops responses
but leaves the selection until replacement or deactivation. Requests in progress
and previously delivered copies cannot be recalled. Logs and backups may persist.

The experimental ow-lab/1 document is for one trusted site and lab-kr market.
Reject incomplete, future or expired documents, including cached copies.
Recheck after 30 seconds at most. Select candidates privately. Confirm stock,
total, consent and time separately before any action. No alert or checkout here.
