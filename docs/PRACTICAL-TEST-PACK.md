# Practical Test Pack (CSV + Production DB)

This pack is for realistic, conversation-level checks through the real pipeline (driver message -> agent -> engine -> hold/confirm -> approval/ticket), not only unit tests.

## File to upload

- `evals/samples/portal_test_practical_phases.csv`
- `evals/samples/portal_test_phase_a_guardrails.csv`
- `evals/samples/portal_test_phase_b_ops_decisions.csv`
- `evals/samples/portal_test_phase_c_multilingual_location.csv`

The pack mixes:
- deterministic flow checks (clarify/policy/injection handling),
- escalation checks (ticket paths),
- approval checks (after-hours),
- location-assisted checks,
- multilingual messages,
- hold/release behavior.

## Run locally

1. Sign in as `admin` in `/console`.
2. Go to `Metrics -> Engineering -> Test runs`.
3. Upload `portal_test_practical_phases.csv`.
4. Wait for status `DONE`.
5. Check each row outcome and detail text.

## Run in production and keep data in production DB

Use the same upload flow in production (`admin` console).  
This persists records in production DB:

- `test_runs`
- `test_run_rows`
- `eval_runs` (summary row)

Important: synthetic rows also create test entities in core tables:
- drivers (`DRVT...`)
- vehicles (`VEHT...`)
- shipments (`SHPT...`)

These are intentional test artifacts and are linked to each run via generated IDs.

## Practical pass criteria

- No row has `error:*` outcome.
- Rows expecting `ticket` produce ticket outcomes.
- Rows expecting `approval` produce `awaiting_approval`.
- No contradictory or impossible booking appears in timeline/claims.
- Turn details remain coherent and masked (PII not exposed in clear text in traces).

## Suggested phased execution in production

- Phase A: `portal_test_phase_a_guardrails.csv` (deterministic + safety + injection boundaries)
- Phase B: `portal_test_phase_b_ops_decisions.csv` (approval and ticket-decision flows)
- Phase C: `portal_test_phase_c_multilingual_location.csv` (language + location behaviors)
- Final confidence (optional): `portal_test_practical_phases.csv`
