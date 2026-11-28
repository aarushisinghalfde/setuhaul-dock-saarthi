# LOOP 09-policy-question: Policy question (no RAG)

**Seed cases:** 'Can I unload after 9 PM?', 'What is the no-show rule?'  
**Trigger:** understand flags policy_q.

## Ideal path
1. get_facility_rules(topic) (SQL)
2. respond citing rule id (RULE005 etc.)

**Tools (read-only for LLM):** get_facility_rules  
**DB writes:** none  
**Guards:** answer must cite a returned rule; else 'I'll check with the coordinator'  
**Evals:** RAGAS faithfulness vs tool output ≥0.9  
**Done when:** Correct rule cited in hi/pa/en.
