# LOOP 14-assisted-booking: Staff book for a driver with engine recommendations
1. Extract (LLM → editable form).
2. Staff review.
3. Recommend (engine, top 3 + all feasible).
4. Explain (LLM, placeholders).
5. Staff select (override reason if not #1).
6. Atomic book (`MANUAL_OVERRIDE`, key `assist:{id}`).
7. Notify the driver.

**Guards:** server re-checks feasibility; RBAC (coordinator facility-scoped; bump or after-21:00 → shift_manager/admin).
**Evals:** acceptance rate; extract field accuracy; explanation faithfulness; time to book.
**Done when:** SHP1015 next-morning D5 booking by the shift manager, with a reason, shows in the audit log.
