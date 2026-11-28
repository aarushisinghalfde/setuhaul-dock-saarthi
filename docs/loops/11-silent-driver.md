# LOOP 11-silent-driver: Driver goes silent after options/hold

**Seed cases:** synthetic  
**Trigger:** No tap/response within 10 min (5 min in spike).

## Ideal path
1. hold expires (lazy + sweeper)
2. nudge 1 via /events (+ Telegram if P1)
3. nudge 2
4. ticket to coordinator with context

**Tools (read-only for LLM):** none  
**DB writes:** appointments(EXPIRED), escalation_tickets  
**Guards:** expired hold never blocks capacity  
**Evals:** capacity released within 1 min of TTL  
**Done when:** Ticket after 2 nudges.
