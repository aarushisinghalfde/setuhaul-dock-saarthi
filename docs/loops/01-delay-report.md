# LOOP 01-delay-report: Delay report → new slot (core flow)

**Seed cases:** THR001/SHP1006, THR002/SHP1012, THR004/SHP1014  
**Trigger:** Driver reports a delay or new ETA (any language).

## Ideal path
1. load_context (trip, current appt, latest ETA, lang)
2. understand → intent=REPORT_DELAY, facts{eta|range, reason, latest_finish?}, missing[]
3. clarify if missing ETA or latest-finish matters (≤2 questions)
4. record_eta (eta_updates row, confidence from wording)
5. search_options (capacity.feasibility + ranking) → ≤3 opaque offer cards
6. present_cards (i18n template facts + LLM wording) → END
7. TAP hold → gateway hold txn → HELD (180 s)
8. TAP confirm → confirm txn (old appt cancelled, new CONFIRMED) → respond confirmation

**Tools (read-only for LLM):** get_trip_status, get_current_appointment, search_options  
**DB writes:** eta_updates, driver_exceptions, offers, appointments(HELD→CONFIRMED), slot_claims, audit_log  
**Guards:** no ETA invented; facts only from tools; offer ownership+expiry; lazy expiry; idempotency hold:{offer}/confirm:{hold}  
**Evals:** ideal path match; questions ≤2; fact-match; final DB state = 1 current CONFIRMED appt; time to outcome  
**Done when:** SHP1006 ends CONFIRMED on a feasible slot ≥ 11:20+buffer; audit+CW event+trace linked.
