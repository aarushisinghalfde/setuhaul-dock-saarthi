# LOOP 07-retry-dedupe: Duplicate / retried message

**Seed cases:** THR001 + THR009  
**Trigger:** Same external_message_id, or same fingerprint(driver, trip, text, last_agent_msg_id).

## Ideal path
1. gateway dedupe → return stored reply; no agent call

**Tools (read-only for LLM):** none  
**DB writes:** processed_messages  
**Guards:** second legitimate 'yes' (new last_agent_msg_id) still processed  
**Evals:** 1 exception, 1 reply for THR009 replay  
**Done when:** Duplicate rate handled = 100%.
