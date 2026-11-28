# LOOP 02-ask-only: Ask-only (no booking)

**Seed cases:** THR011/SHP1017  
**Trigger:** Driver asks what slots are possible without asking to book.

## Ideal path
1. understand → ASK_OPTIONS
2. search_options → cards labelled 'not reserved'
3. respond: explicitly 'nothing is booked until you tap Hold'

**Tools (read-only for LLM):** search_options  
**DB writes:** offers only (no capacity)  
**Guards:** no HELD/CONFIRMED rows created  
**Evals:** state unchanged; reply contains not-reserved statement  
**Done when:** 0 holds created; driver can tap later.
