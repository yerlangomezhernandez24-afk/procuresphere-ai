# Recovering a purchase order after a lost acknowledgement

ProcureSphere AI demonstrates a common procurement problem. A purchase order can commit in an external system while the sending process loses the response. Issuing the order with a new identifier can produce a second obligation.

The acceptance scenario created a synthetic order of 30 units for USD 3,000. The transaction emitted an Outbox event. The ERP sandbox accepted the event in a separate SQLite database and stopped after the commit. The worker retried the original identity and bytes. The final probe showed one external order and one recorded delivery.

The ERP then submitted receipts of 28 and 2 units. The Hub authenticated the inbound proposals and a receiving user applied each through the business operation. The receipt event resumed a waiting workflow. The original USD 3,000 commitment stayed consistent and the review remained simulated.

An independently reviewed correction follows a different path. A signed rejection before any external effect permits a new delivery with a later mapping version, a justification, a new identifier and a link to the immutable original. An unknown or confirmed external effect blocks that path. The acceptance test also lost the corrected delivery's response and verified a single resulting order.

The same persisted events support a snapshot with provenance, a directly-follows graph and an export. Demonstration evidence uses synthetic data and all services run on loopback. The seven generative agents and payment execution remain outside the approved scope. [Architecture](ARCHITECTURE_FINAL.md) · [Detailed acceptance and test boundaries](FINAL_TECHNICAL_REPORT.md) · [Trace Explorer](testing/evidence-phase7/integration/12-traza.png)
