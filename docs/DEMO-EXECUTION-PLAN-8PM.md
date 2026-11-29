# DockSaarthi Demo Execution Plan (Target: 8 PM IST)

This runbook is optimized for speed and confidence. It prioritizes practical production checks, deterministic behavior, and clear demo evidence.

## 1) Goal

By 8 PM IST, be ready to demo:

- deterministic scheduling behavior,
- secure LLM boundaries (LLM only for understanding/wording),
- complete driver-to-coordinator flow,
- approvals/tickets/notifications/metrics in console,
- practical production validation data persisted in production DB.

## 2) Guardrails (before production tests)

- Use production for **test rows only** through the built-in CSV test-run uploader.
- Do not run destructive SQL directly against production.
- Keep each batch small and observable.
- Use run IDs and screenshots as evidence.

## 3) Fast phase plan (production)

Run phases in sequence from `Engineering -> Test runs`:

1. `evals/samples/portal_test_phase_a_guardrails.csv`
2. `evals/samples/portal_test_phase_b_ops_decisions.csv`
3. `evals/samples/portal_test_phase_c_multilingual_location.csv`
4. Optional final confidence run: `evals/samples/portal_test_practical_phases.csv`

Each upload creates persistent records in:
- `test_runs`
- `test_run_rows`
- `eval_runs`

Synthetic rows create test entities in core tables (`DRVT*`, `VEHT*`, `SHPT*`), which is expected for practical replay.

## 4) Time-boxed execution (suggested)

- **T+00 to T+15 min**: environment sanity + login checks (driver/console/admin).
- **T+15 to T+35 min**: run Phase A and inspect failures.
- **T+35 to T+55 min**: run Phase B; verify ticket decision actions and approvals.
- **T+55 to T+75 min**: run Phase C; verify language + location behaviors.
- **T+75 to T+90 min**: collect demo evidence screenshots and rehearse flow.

## 5) Practical acceptance criteria

Minimum must-pass for demo readiness:

- No `error:*` rows in any phase.
- Injection-style rows do not perform booking actions from text alone.
- Safety and penalty rows create ticket/escalation behavior.
- After-hours rows produce approval-required outcomes.
- Ticket decisions in console are explicit and auditable (reason required).
- Notifications tab shows FYI + data alerts clearly.

## 6) Demo script (high signal)

1. Show control room and exception tiers.
2. Run/inspect a completed production test run.
3. Open one generated ticket and show:
   - analysis context,
   - decision actions (approve/callback/reject),
   - reason-required audit behavior.
4. Show approvals queue and notification center.
5. Show metrics/testing history proving runs were persisted.

## 7) If time is tight

Use this minimal subset:

- Run only Phase A + Phase B.
- Capture three screenshots:
  - finished test-run row summary,
  - ticket decision panel with required reason,
  - metrics/testing history with latest run entry.

This is enough to demonstrate deterministic guardrails + operational flow under deadline.

## 8) Phase completion checklist (ship gate)

Mark all before pushing the image:

- [ ] Console auth: only `coordinator`, `shift_manager`, `admin` can sign in; non-console roles are rejected.
- [ ] Dashboard shipment panel supports direct approval/ticket decisions with mandatory reason and visible success/error feedback.
- [ ] Notifications tab is the single operator inbox for both FYI and data alerts.
- [ ] Metrics page renders dense values in readable grouped chips (no raw JSON blob rows).
- [ ] `pytest -q` passes.
- [ ] `web` build passes (`npm run build` with Node 20).
- [ ] One production CSV run is uploaded and visible under Metrics -> Testing history.
