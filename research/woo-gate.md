# What reaches the agent's inbox after a cart changes?

The [WooCommerce cart measurements](../results/woo-carts.json) include a product priced at 85,000 KRW with 15,000 KRW shipping. The first quote met the user's 100,000 KRW ceiling exactly. Increasing shipping by one won put the delivered amount above that ceiling. When the product later sold out, the [guest cart](woo-cart.md) returned no usable amount.

The [offline replay](../optional/woo/gate.py) feeds these observations to the project's [Agent](../pao/core.py). Each row below uses a separate, explicitly approved one-shot watch for the same synthetic product. The agent begins at 150,000 KRW. The two policies differ in whether they reuse the first quote or require the cart observation available at decision time.

| Final condition | First quote reused | Cart checked again |
|---|---|---|
| Same qualifying quote | One receipt for 100,000 KRW | One receipt for 100,000 KRW |
| Shipping rose by 1 KRW | One stale receipt for 100,000 KRW | No receipt, total 100,001 KRW |
| Stock unavailable | One stale receipt for 100,000 KRW | No receipt, no price supplied |
| Permission revoked before recording | No receipt | No receipt |

Reusing the first quote put three records in the local SQLite inbox, including two stale amounts. Rechecking produced one record with the right amount. A record counts as stale if its amount differs from the final cart total or if the final cart has no usable quote. These are four selected controls, with no estimate of how often such changes occur in practice.

## How permission and timing work

The controlled clock advances five seconds from activation to a change hint. In the revocation control, permission is withdrawn before the agent reopens its database. At second six a valid one-unit KRW cart total can reach the agent's decision transaction. The rechecked policy withholds an unavailable quote before that step. An empty price never becomes zero or the previous amount. After a successful write, another qualifying version at second seven must return inactive. A new agent instance then reads the stored receipts.

The initial price, product binding, event versions, 60-second limits and clock are experimental inputs. The cart observations come from a disposable WooCommerce installation. The unchanged and revoked controls reuse the original quote. No external notification, device display, purchase or payment occurs. A final read still leaves time for changes before a user sees an offer.

## Reproduce

Run `python3 -B -m unittest discover -s tests -p test_woo_gate.py`. The [tests](../tests/test_woo_gate.py) replay the frozen `controls.cart` and `controls.rest` observations separately. Both the direct cart and [Store API](woo-rest.md) paths reproduce `gate` in the [cart report](../results/woo-carts.json). These paths use the same pricing engine. Other tests cover invalid quote fields, a leftover amount on an unavailable item and a changed total that still qualifies. No PHP runtime or network connection is required for this replay.
