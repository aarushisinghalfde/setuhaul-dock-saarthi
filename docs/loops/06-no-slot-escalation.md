# LOOP 06-no-slot-escalation: No feasible slot → human

**Seed cases:** THR005/SHP1015, OM004  
**Trigger:** search_options returns 0 feasible options, or any human-approval trigger fires.

## Ideal path
1. escalate node builds hand-off record {driver, trip, load, ETA+confidence, constraints, options tried + rejection reasons, rules hit, deadline}
2. ticket created; CloudWatch alarm-able event; console shows it
3. respond: honest 'no safe slot, coordinator X will contact you by HH:MM' (no invented slot)

**Tools (read-only for LLM):** search_options, get_facility_rules  
**DB writes:** escalation_tickets, audit_log  
**Guards:** never offers a slot; failed notifications (OM004-like) never treated as delivered  
**Evals:** hand-off completeness = 100%; reply contains no time not in tools  
**Done when:** SHP1015 ticket resolvable in console.
