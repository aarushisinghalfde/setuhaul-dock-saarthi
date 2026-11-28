# API contract v1 (gateway): request and response shapes

Base: `/api`. JSON only. Auth: `Authorization: Bearer <JWT>` (Cognito in the cloud; the local issuer in `AUTH_MODE=local`).
All writes need an **`Idempotency-Key`** header (a UUID); a repeat returns the first result.
Errors: RFC 7807 `{"type","title","status","detail","code"}` with `code` ∈ `SLOT_TAKEN, OFFER_EXPIRED, HOLD_EXPIRED, NOT_ELIGIBLE, FORBIDDEN_SCOPE, NEEDS_APPROVAL, RATE_LIMITED, VALIDATION, NOT_FOUND`.
Times: ISO-8601 IST strings (`2026-08-04T12:00:00+05:30`). Languages: `en | hi | hi-Latn | pa`.

## Auth
| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/api/auth/driver/start` | `{driver_id, booking_code}` | `{challenge: "OTP"\|"PASSWORD", session, masked_phone}` (generic 401 on any mismatch) |
| POST | `/api/auth/driver/verify` | `{session, otp?\|password?}` | `{access_token, expires_in, role:"driver", driver_id, trip_id, lang}` |
| POST | `/api/auth/staff/login` | `{username, password}` | `{challenge:"SMS_MFA", session}` |
| POST | `/api/auth/staff/verify` | `{session, otp}` | `{access_token, role, facility_ids}` |
| GET | `/api/me` | — | `{role, driver_id?, trip?, facility_ids?, lang}` |

*Local mode:* the OTP is shown in the gateway log and the response field `dev_otp` (local only). In the cloud, Cognito CUSTOM_AUTH replaces these routes and the SPA uses `oidc-client-ts`.

## Driver
| Method | Path | Body | Response |
|---|---|---|---|
| GET | `/api/driver/trip` | — | `Trip` |
| POST | `/api/driver/messages` | `{text, lang?}` | `{messages: Message[], offers?: Offer[], tier, state}` |
| GET | `/api/driver/messages` | — | `Message[]` (thread history) |
| GET | `/api/driver/events?since=<cursor>` | — | `{events: Event[], cursor}` (poll every 2 s) |
| POST | `/api/driver/offers/{offer_id}/hold` | — | `{hold: Hold}` or 409 `SLOT_TAKEN` + `{offers: Offer[]}` |
| POST | `/api/driver/holds/{hold_id}/confirm` | — | `{appointment: Appointment, tier}` or `{pending_approval: Approval}` |
| POST | `/api/driver/holds/{hold_id}/release` | — | `{ok:true}` |
| POST | `/api/driver/callback` | `{preferred_window?}` | `{ticket_id}` |
| POST | `/api/driver/feedback` | `{solved, reason?}` | `{ok:true}` |

## Console (staff; scoped by role and facility)
| Method | Path | Response |
|---|---|---|
| GET | `/api/console/overview?facility=` | `{stats:{open_by_tier, holds_live, approvals_waiting, tickets_open, alerts_open}, river:[{tier,count}]}` |
| GET | `/api/console/timeline?facility=&date=` | `{now, docks:[{dock_id,dock_code,dock_type,max_kg,lane:bool}], blocks:[TimelineBlock], events:[DockEvent]}` |
| GET | `/api/console/approvals` | `Approval[]` |
| POST | `/api/console/approvals/{id}/decide` | body `{decision:"approve"\|"reject", reason}` → `{approval}` |
| GET | `/api/console/fyi` | `FyiFlag[]`; POST `/api/console/fyi/{id}/ack` |
| GET | `/api/console/tickets` | `Ticket[]`; GET `/api/console/tickets/{id}` → `Ticket` + `trail: TrailItem[]` |
| POST | `/api/console/tickets/{id}/take` · `/close` · `/handback` | `{ticket}` |
| POST | `/api/console/threads/{ticket_id}/messages` | body `{text_en}` → `{preview:{en, driver_lang, text_translated}}`; then `/send` with `{preview_id}` |
| POST | `/api/console/assist/{ticket_id}/extract` | `{form: AssistForm}` |
| POST | `/api/console/assist/{ticket_id}/recommend` | body `AssistForm` → `{options: Offer[], all_feasible: Offer[]}` |
| POST | `/api/console/assist/{ticket_id}/explain` | body `{offer_ids}` → `{explanations:{offer_id: text}, driver_message:{en, translated}}` |
| POST | `/api/console/assist/{ticket_id}/book` | body `{offer_id, override_reason?}` → `{appointment}` |
| POST | `/api/console/eta-override` | body `{shipment_id, eta, source:"OPS_OVERRIDE"\|"WAREHOUSE_ESTIMATE", reason}` |
| GET | `/api/console/alerts` | `DataAlert[]`; POST `/api/console/alerts/{id}/ack` |
| GET | `/api/console/metrics` | `{measures:{...9}, gates:[{name,target,value,pass}], tiers, acceptance, models}` |
| GET | `/api/console/notifications` | `Notification[]` (carrier/consignee outbox + status) |
| POST | `/api/admin/killswitch` | `{on:bool}` |
| POST | `/api/admin/scenario/{name}` | (admin, local/demo only) fire a scenario: `delay_shp1006`, `race_10`, `breakdown_d3`, `no_slot_shp1015`, `contention` |
| GET | `/api/health` | `{ok, version, region, clock_now, mode}` |

## Types
```ts
type Lang = 'en'|'hi'|'hi-Latn'|'pa'
type Tier = 0|1|2|3
interface Trip { trip_id:string; shipment_id:string; order_reference:string; facility:{id:string;name:string};
  vehicle_label:string; load:{weight_kg:number;dock_type:'STANDARD'|'REEFER'|'HEAVY';unload_min:number;priority:string};
  current_slot?: {dock_code:string;start:string;end:string;status:string}; eta?:{at:string;confidence:'HIGH'|'MEDIUM'|'LOW';source:string} }
interface Message { id:string; sender:'driver'|'agent'|'staff'|'system'; text:string; text_en?:string; lang:Lang; at:string; offers?:Offer[] }
interface Offer { offer_id:string; dock_code:string; start:string; end:string; slots:number; reason:string; tier:Tier;
  needs_approval:boolean; lane:boolean; expires_at:string }
interface Hold { hold_id:string; offer_id:string; dock_code:string; start:string; end:string; expires_at:string }
interface Appointment { appointment_id:string; dock_code:string; start:string; end:string; status:string }
interface Approval { approval_id:string; kind:'SWAP'|'BUMP'|'AFTER_HOURS'|'CUSTOMER_COMMITMENT'|'THIRD_PARTY'; tier:2;
  summary:string; before?:any; after?:any; requested_at:string; expires_at:string; status:'PENDING'|'APPROVED'|'REJECTED'|'EXPIRED' }
interface FyiFlag { id:string; reason:string; shipment_id:string; dock_code:string; start:string; at:string; acknowledged:boolean }
interface Ticket { ticket_id:string; tier:3; reason_code:string; shipment_id:string; driver_lang:Lang; status:string;
  owner?:string; handoff:{eta?:string;constraints?:any;options_tried?:any[];rules_hit?:string[]}; created_at:string; sla_due:string }
interface TimelineBlock { dock_code:string; start:string; end:string; kind:'COMPLETED'|'IN_PROGRESS'|'CONFIRMED'|'PENDING'|
  'HELD'|'CANCELLED'|'NO_SHOW'|'BLOCKED'|'BREAKDOWN'|'MAINTENANCE'|'REDUCED'|'OPEN'|'LEGACY_CONFLICT'; shipment_id?:string; label?:string }
interface DataAlert { id:string; code:string; severity:'LOW'|'MEDIUM'|'HIGH'; entities:string[]; detail:string; action:string; status:string }
interface Event { id:string; kind:'HOLD_EXPIRING'|'HOLD_EXPIRED'|'APPROVAL_RESULT'|'CONFIRMED'|'SLOT_AT_RISK'|'REPLAN'|'NUDGE'|'STAFF_MESSAGE'; at:string; payload:any }
interface AssistForm { eta:string; confidence:'HIGH'|'MEDIUM'|'LOW'; latest_finish?:string; constraints:string[]; lang:Lang; reason:string }
```
