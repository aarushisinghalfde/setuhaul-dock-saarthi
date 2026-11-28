# BUILD-LOOP: how every slice is built

1. Re-read: HANDOFF §5–6, blueprint v2 section, the relevant LOOP file(s).
2. Write or extend tests first: unit, API, race, and golden cases for the flow.
3. Implement the smallest coherent change, keeping the capacity package free of LLM code.
4. Run `ruff`, `pytest`, the relevant `scenarios/run.py --case`, and the evals subset. Record numbers.
5. Review the diff for secrets, identity flow (no IDs from the LLM) and the guardrail table.
6. Update docs (blueprint, decision register evidence links, README versions).
7. Ask the user about any design change before making it. Update ADRs.
8. Commit on a feature branch. Ask before pushing or deploying paid resources.

**A slice is done when:** its tests are green, its gates are met with recorded evidence, docs are updated, and the user has seen the result.
