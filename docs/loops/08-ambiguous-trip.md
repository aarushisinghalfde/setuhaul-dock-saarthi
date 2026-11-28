# LOOP 08-ambiguous-trip: Driver with two active trips

**Seed cases:** THR010/DRV004, DRV007  
**Trigger:** Login or message from a driver with >1 in-progress trip.

## Ideal path
1. gateway resolves trip: if one is already at the yard (SHP1004), propose the other (SHP1020) as likely; ask driver to tap trip chip
2. thread keyed to chosen trip

**Tools (read-only for LLM):** (gateway) trips  
**DB writes:** conversation_state  
**Guards:** no tool runs before trip chosen  
**Evals:** 0 cross-trip actions  
**Done when:** THR010 resolves in 1 tap.
