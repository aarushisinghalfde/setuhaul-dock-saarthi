# LOOP 03-on-time-and-status: On-time / status check (no scheduling)

**Seed cases:** THR008/SHP1004, '24-Nov on-time bug', THR012  
**Trigger:** Driver says on time, or asks status.

## Ideal path
1. understand → ON_TIME | CHECK_STATUS
2. answer_status (read tools) → respond

**Tools (read-only for LLM):** get_trip_status, get_current_appointment, get_ticket_status  
**DB writes:** none  
**Guards:** scheduling path unreachable from these intents (code route)  
**Evals:** unnecessary-scheduling = 0 on these cases  
**Done when:** No search_options call in trace.
