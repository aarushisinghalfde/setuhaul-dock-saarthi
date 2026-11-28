# LOOP 05-contention-batch: Contention (many drivers, few slots)

**Seed cases:** SHP1006, SHP1012, SHP1013, SHP1014 (+ synthetic spike)  
**Trigger:** ≥2 open requests target overlapping dock windows within W minutes.

## Ideal path
1. requests queued in booking_requests; drivers get immediate 'deciding by HH:MM'
2. contention tick (EventBridge 1 min / demo 1 min) → capacity.allocate(order: priority, planning ETA, request time)
3. proposal → console queue; coordinator approves/overrides (bump of CONFIRMED needs reason)
4. results pushed to /events; each driver gets cards for their allocated option (tap to hold)

**Tools (read-only for LLM):** (agent) search_options; (gateway) allocate  
**DB writes:** booking_requests, offers, audit_log, tickets for bumps  
**Guards:** priority-policy check; bump only with coordinator approval; legacy overlaps flagged  
**Evals:** priority violations = 0; replay vs FCFS (wait, utilisation)  
**Done when:** SHP1014 (CRITICAL) gets D2/D4 ~11:30; SHP1013 (LOW-confidence) next feasible; documented.
