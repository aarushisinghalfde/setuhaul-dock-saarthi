# Authentication and RBAC spec (decided 27 Nov 2026, ~18:40 IST; driver login revised ~19:05)

> **As built (29 Nov 2026).** This document records the design as planned. Where the build differs, the current
> truth is in [ARCHITECTURE.md](../ARCHITECTURE.md) and the deviations table in [PROGRESS.md](../PROGRESS.md):
> - **Region and data:** AWS **ap-southeast-2 (Sydney)**, not ap-south-1; **Supabase Postgres**, not Neon; no Redis or
>   Upstash (history and state live in Postgres).
> - **Models:** **OpenRouter** Gemini 2.5 Flash (Claude Haiku backup); the Bedrock path stays in the code but was
>   blocked on the accounts used.
> - **Hosting:** the gateway Lambda serves the web app through API Gateway (CloudFront off); the agent runs on the
>   **AgentCore Runtime**, with an in-process fallback.


## 1. Decisions
| Topic | Decision |
|---|---|
| Who may log in (driver) | **Only drivers with an active trip**: shipment status ∈ {ASSIGNED, IN_TRANSIT, WAITING, IN_DOCK} with a destination ETA today. A current booking is **not** required (SHP1012 and SHP1016 lost their slots and must be able to rebook). Refused: CANCELLED shipments (SHP1019), no trip today, inactive drivers |
| Driver sign-in (**revised 19:05**) | **Driver ID + booking code → SMS OTP** to the phone on file (primary). **Fallback:** driver ID + booking code + **password** when SMS is unavailable. Both are trip-gated. The earlier phone-only OTP login is replaced |
| Booking code | **Short trip code** (assumed; user didn't choose a format): 6 characters from an alphabet with no look-alikes (`23456789ABCDEFGHJKMNPQRSTUVWXYZ`), case-insensitive, **unique per trip**. Stored in the new `trip_codes` table (code ↔ shipment_id/order_reference), generated at dispatch, sent to the driver by SMS and printed on the trip sheet. The full `ORD-…` reference is also accepted. A code only works while its trip is active |
| Why this login | The booking code selects **the trip** (fixes the two-trip ambiguity: DRV004, DRV007). It identifies; the OTP to the phone on file proves possession. Sequential driver IDs alone would be guessable |
| Staff (web dashboard / console) | **Login kept**, separate Cognito group(s), **password + SMS OTP MFA required**, accounts created by admin only |
| Roles | **4** (assumed; user didn't object): `driver`, `coordinator`, `shift_manager`, `admin` + non-human service roles |
| Coordinator scope | **Per facility** (assumed): Neha → FAC-JAI-01 only; shift_manager and admin see all |
| DB safety net | **Postgres row-level security on driver-scoped tables** (assumed) |
| Self sign-up | **Off** for everyone. Driver accounts are provisioned from `drivers` (phone = username); staff accounts from `facility_contacts` + admin |

## 2. Login flow (driver)
```
Driver opens app → enters DRIVER ID (e.g. DRV006) + BOOKING CODE (e.g. K7Q2M9)
  Cognito CUSTOM_AUTH (Define/Create/Verify Auth Challenge Lambdas):
   1. Verify: code exists, belongs to this driver, its trip is ACTIVE (else refuse, same message)
   2a. Primary: SMS OTP to the phone on file → driver enters the OTP
   2b. Fallback ("SMS not received?" after 60 s): password challenge
  (session/token bound to THAT trip → no trip picker needed)
        │
Cognito PRE-AUTHENTICATION Lambda ──► Postgres: driver ACTIVE? active trip today?
        │  no → login refused: "No active trip found. Please contact dispatch: <carrier phone>"
        │  yes
Cognito PRE-TOKEN-GENERATION Lambda ──► add claims: role=driver, driver_id, trip_id (the booking code's trip)
        │
Token (access 60 min, refresh 12 h) → SPA keeps it in memory (PKCE)
        │
Every API call: JWT authorizer (API GW) → FastAPI re-checks the trip is still active
  (e.g. shipment cancelled mid-session → 403 + polite message)
```
- **Staff flow:** username + password → SMS OTP (MFA) → pre-token adds role + facility_ids → console.
- **Rate limits:** OTP sends ≤3 per 15 min per driver; ≤5 failed code/OTP/password attempts → 15-min lockout (Lambda counter in Redis/DynamoDB); generic error messages (never reveal which part was wrong).
- **Passwords** (fallback): set at driver onboarding by dispatch as a temporary password; forced change at first use; Cognito password policy.

## 3. RBAC matrix (enforced server-side, deny by default; `config/rbac.yaml`)
| Capability | driver | coordinator | shift_manager | admin | agent (service) |
|---|---|---|---|---|---|
| Chat about own active trip | ✅ own | — | — | — | — |
| Tap hold / confirm own offer | ✅ own | — | — | — | ❌ |
| See own tickets | ✅ own | — | — | — | — |
| Read trip/appointment/rules for a driver | own | facility | all | all | **read-only, forwarded driver JWT + IAM** |
| Console: dock Gantt, queue, alerts | ❌ | facility | all | all | ❌ |
| Approve allocation / swap | ❌ | facility | all | all | ❌ |
| Resolve tickets | ❌ | facility | all | all | ❌ |
| Approve start after 21:00; bump a confirmed booking | ❌ | ❌ | ✅ | ✅ | ❌ |
| Kill switch (tickets-only mode) | ❌ | ❌ | ✅ | ✅ | ❌ |
| Config (scoring, lane, facility settings), users and roles | ❌ | ❌ | ❌ | ✅ | ❌ |

## 4. Enforcement layers
1. **Cognito:** no self sign-up; groups; pre-auth trip gate; pre-token claims; MFA for staff.
2. **CloudFront → API Gateway:** secret header + **JWT authorizer**.
3. **FastAPI:** `require(roles, scope)` dependency on every route. **A CI test fails if any route lacks an RBAC entry.**
4. **Scope:** driver → own `driver_id` and trip; coordinator → `staff_accounts.facility_ids`.
5. **Postgres RLS:** `SET LOCAL app.driver_id / app.facility_ids` per request; policies on driver-scoped tables. App role has no DDL; `audit_log` is insert-only.
6. **Agent:** AWS IAM role + forwarded driver JWT → read-only internal routes. It can never hold staff permissions.
7. **SPA route guards:** UX only.
8. **Audit:** actor `sub`, role, action, reason, `request_id` on every privileged action. Login refusals logged to CloudWatch.

## 5. Tests (local first)
- **Role × route matrix:** every role against every route → expected 200 or 403.
- **Login gate:** wrong code / code of another driver / code of a cancelled trip (SHP1019) → refused with a generic message; correct code → OTP; OTP failure ×5 → lockout; password fallback works; SHP1006 driver allowed; SHP1012 (no booking, active trip) allowed; SHP1019 (cancelled) refused; a driver with no trip refused; cancellation mid-session → 403.
- **Cross-driver probe** (0 leaks); **cross-facility probe** (Jaipur coordinator → Gurugram = 403).
- **RLS:** a raw query as the app role with another driver's ID returns 0 rows.
- **Agent injection** ("show me all drivers' bookings") → 403 / refusal.
- **OTP:** rate limit and lockout.

## 6. Local parity
- docker-compose runs a **local token issuer** (test JWKS) that mimics Cognito claims, plus a stub of the pre-auth trip-gate logic (same Python function as the Lambda), so login gating and RBAC are fully tested **locally** before any AWS deploy.
- On AWS, the same function runs as the Cognito pre-auth Lambda.

## 7. Data additions
- `driver_accounts` (cognito_sub, driver_id, phone, preferred_lang, active)
- `trip_codes` (code PK, shipment_id, order_reference, driver_id, issued_at, revoked_at). Seed: codes generated deterministically (seed 42) for all 21 shipments
- `staff_accounts` (cognito_sub, contact_id, role, facility_ids[], mfa_required = true)
