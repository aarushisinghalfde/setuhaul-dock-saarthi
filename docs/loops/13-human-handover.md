# LOOP 13-human-handover: Driver asks for a human, or the agent hands over
**Trigger:** "Talk to a coordinator" tap, or any escalation trigger.
1. Staff online for the facility → HUMAN thread (transcript + trip context); `owner = staff`; the agent goes silent.
2. Driver and staff chat (driver language; staff see English + the original).
3. Nobody online → callback request ticket; the driver is told when to expect the call.
4. Close, or hand back to the assistant.

**Guards:** one owner per thread; the agent never replies in HUMAN mode.
**Evals:** handover latency; callback SLA.
**Done when:** THR010 or SHP1015 is handed over and resolved by staff.
