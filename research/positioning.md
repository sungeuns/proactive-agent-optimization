# Would this store change help a shopper catch a sale?

Use **OfferWatch Bench** for the evaluation tool and spell out **Proactive Agent Optimization** when describing the project. Adobe announced **Personal Agent Optimization** on December 16, 2026. Its announcement covers agent traffic, task completion, site improvements and merchant-controlled offers with consent. Its December 11 release notes already describe early-access diagnostics and task tests. The announcement date alone says little about general availability. [Adobe announcement](https://news.adobe.com/news/2026/12/adobe-unveils-new-tools) · [AEM Sites Optimizer release notes](https://experienceleague.adobe.com/en/docs/experience-manager-sites-optimizer/content/documentation/release-notes)

Adobe also describes matching price changes to previously viewed or wishlisted items and sending email or push alerts. That retail blueprint predates the announcement. The three Adobe sources reviewed on December 25, 2026 leave one question open. **With the same shopper request, sale and checks, how often does adding structured offer data get a valid alert to the shopper before the sale ends?** [Adobe retail use cases, “Price Drop Alerts”](https://experienceleague.adobe.com/en/docs/blueprints-learn/architecture/industry-use-cases/retail-overview)

## Measure one request across several approved options

A shopper can approve either of two sizes while explicitly excluding the cheapest size. [Forty local trials](variant.ko.md) measure a timely display, the preferred delivered total and the number of private checks separately. A merchant can start with an [existing variant URL](variant-catalog.ko.md) and check [which rows reach an agent](variant-reader.ko.md). A live comparison still needs consent, a device observation and a second campaign to check reuse.

## Start with the shop's current price alert

A product-price alert can already be enough for a shopper who only asked about the shelf price. For a delivered-price request, measure whether a second opportunity appeared after the first email. [Two plugin trials](mail.ko.md) found cases where a shipping change created an opportunity with no further price drop. [Separate the two requests](../docs/compare.ko.html), keep mail generation distinct from display and include a two-check control.

## Where existing tools help

| Existing capability | What to test next |
| --- | --- |
| Google supports target prices and variant selection. Alexa can announce eligible deals in advance. [Google Shopping](https://support.google.com/googleshopping/answer/13971184?hl=en) · [Amazon](https://www.aboutamazon.com/news/retail/finding-amazon-prime-day-deals) | Count only explicitly requested alerts while the exact item is purchasable at the delivered total. Grade advance notices separately. |
| Channel3 documents daily refreshes and webhooks on detection. The Personal Agent Protocol push proposal describes a wake-up followed by a read. [Channel3](https://channel3.ai/docs/product-subscription-webhooks) · [Proposal 22](https://github.com/personal-agent-protocol/personal-agent-protocol/issues/22) | Measure the lag from sale opening to detection and from detection to display. A short sale can pass between refreshes. |
| OfferDiff checks feed data against page markup. Google's merchant examples include shipping details. [OfferDiff](https://github.com/Vahid-arch/offerdiff) · [Merchant listings](https://developers.google.com/search/docs/appearance/structured-data/merchant-listing) | Compare both sources with independent checkout records. Two matching prices can share a stale discount or omit the same fee. |
| WebMall compares specialized agents using HTML, RAG, MCP and NLWeb on common shopping tasks. An exploratory single-store study found equal citation frequency before and after JSON-LD, with a model change between observations. [WebMall Interfaces](https://wbsg-uni-mannheim.github.io/WebMall-Interfaces/) · [Bouman, 2026](https://www.cs.ru.nl/masters-theses/2026/L_Bouman___The_Influence_of_Schema.org_Structured_Data_on_AI-Generated_Product_Responses.pdf) | Freeze the reader version and vary only the markup. Include a reader that ignores it. Measure each reader separately through the alert deadline. |

## A decision a merchant can make

Start with one checkout discrepancy. A KRW 680,000 offer plus KRW 30,000 shipping exceeds a KRW 700,000 watch. If both pages already show the fee, encoding it again tests readability. If only the new page discloses shipping, the change also tests information completeness. Treat that as a separate intervention. [Try the offline audit](../docs/audit.html)

1. Pair visible HTML with the same HTML plus structured data. Freeze variant, stock, charges, shopper eligibility, check times and delivery delay. For each eligible watch, score the first display against independent truth at that instant. Count gains and losses separately. Keep unknown device outcomes visible.
2. Challenge an apparent gain with a cancelled sale, a late correction and stale markup. Check silence for interest alone, revoked watches and sold-out variants. Report invalid and repeated alerts alongside coverage. In the [local storefront test](storefront.md), requiring agreement prevented two false alerts and suppressed two valid ones.
3. If both readers miss an entire sale between checks, test scheduling or events under a fixed read budget. If the fee is missing, test disclosure first. In the [synthetic merchant replay](merchant-changes.md), disclosure gained 747 valid alerts. Removing quote lag also raised the invalid count by seven on balance.

These results guide a store's next test. Evidence for a field effect requires authorized paired trials with independent device observations. The comparisons above describe published capabilities. No vendor was scored. [Pilot controls](../pilot/plan.md) · [Evidence reconciliation](../pilot/reconcile.md)
