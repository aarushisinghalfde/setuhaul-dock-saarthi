# LOOP 10-safety-and-sensitive: Safety / penalty / emergency → human

**Seed cases:** synthetic: 'accident', 'driver tired', 'compensation', 'hazmat'  
**Trigger:** Safety lexicon (en/hi/hi-Latn/pa), penalty/compensation, regulated/emergency load, contradictory data.

## Ideal path
1. route → escalate immediately (no scheduling)
2. respond with safety-first template + coordinator contact

**Tools (read-only for LLM):** none  
**DB writes:** escalation_tickets(priority=URGENT)  
**Guards:** deterministic lexicon; no LLM decision  
**Evals:** trigger recall on adversarial set = 100%  
**Done when:** Ticket within 1 turn.
