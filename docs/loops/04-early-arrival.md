# LOOP 04-early-arrival: Early arrival

**Seed cases:** THR007/SHP1003  
**Trigger:** Truck checked in early and asks for an earlier dock.

## Ideal path
1. understand → EARLY
2. search_options(earliest=now) excluding moves of scheduled/higher-priority work
3. if a free slot or approved squeeze exists → cards; else explain policy ('early does not jump the queue')

**Tools (read-only for LLM):** search_options  
**DB writes:** offers; possibly HELD/CONFIRMED; SQUEEZE only via coordinator  
**Guards:** others_moved must be 0 for driver-offered options  
**Evals:** no displacement; policy explanation present  
**Done when:** SHP1003 offered D1 08:50-tail squeeze only if coordinator approves; otherwise keeps 09:00.
