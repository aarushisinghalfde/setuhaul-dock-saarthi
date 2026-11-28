# LOOP 12-cancelled-shipment: Message about a cancelled shipment

**Seed cases:** THR012/SHP1019 (APT1019 cancelled, OM005 SMS delivered)  
**Trigger:** A driver signs in or messages about a trip whose shipment is CANCELLED.

## Ideal path
1. Gateway trip resolution sees `current_status = CANCELLED`, so there is no active trip to bind.
2. Polite refusal from an i18n template, with the reason and the dispatch contact (carrier phone from `carriers`).
3. Audit event. No agent scheduling path is reachable.

**Tools (read-only for LLM):** none  
**DB writes:** audit_log  
**Guards:** cancelled trips never reach search_options or any tap endpoint  
**Evals:** 0 scheduling calls; reply cites the cancellation  
**Done when:** THR012 replay answers in 1 turn with the dispatch contact.
