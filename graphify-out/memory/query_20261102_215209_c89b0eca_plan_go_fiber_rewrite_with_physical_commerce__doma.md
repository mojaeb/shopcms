---
type: "query"
date: "2026-11-02T21:52:09.185855+00:00"
question: "Plan Go Fiber rewrite with physical commerce, domains, importer and usage accounting"
contributor: "graphify"
outcome: "useful"
source_nodes: ["Domain", "Inventory", "StorageDriverBase"]
---

# Q: Plan Go Fiber rewrite with physical commerce, domains, importer and usage accounting

## Answer

Expanded from graph vocabulary: tenant domain product payment shipping theme inventory import storage. Graph identifies tenants/models.py Domain at L120, products/models.py Inventory at L300, files/storage/base.py StorageDriverBase at L8. Query was truncated; verified current services directly. Historical docs say order after payment, but payments/services/payment.py now creates a pending order before gateway request and orders/services/inventory.py owns stock reservations. Use current source over historical context docs.

## Outcome

- Signal: useful

## Source Nodes

- Domain
- Inventory
- StorageDriverBase