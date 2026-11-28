# LOOP 15-dock-event-replan: The world changes (dock event or overrun)

**Seed cases:** SHP1005 (confirmed on D3; D3 breakdown 09:15–13:00, DEVT001); SHP1002 overrun on D2 (DEVT003) pushing SHP1004  
**Trigger:** a new or updated `dock_status_events` row, or an unload overrun (gate/dock data), that overlaps active claims.

## Ideal path
1. Engine finds the affected CONFIRMED/HELD claims (lazy check + event hook).
2. For an overrun: extend occupancy and shift the planning ETAs of dependent bookings on that dock.
3. For each affected truck: re-run feasibility → best options (tier 1 if same-day feasible without moving others; tier 2 if it needs a swap/bump; tier 3 if none).
4. Proactive message to the driver with option cards; outbox to carrier + consignee; console data alert.
5. The old claim is released only when the new booking confirms (or on escalation).

**Tools (read-only for LLM):** search_options (engine)  
**DB writes:** offers, approvals/tickets, operational_messages, data_alerts, audit_log  
**Guards:** never silently keep an infeasible confirmed booking; legacy flags respected  
**Evals:** SHP1005 re-planned within 1 tick; SHP1004 planning ETA shifted; notifications sent  
**Done when:** the replay shows the SHP1005 + SHP1002/SHP1004 story end to end.
