# DockSaarthi UI spec: based on PayNest's web app, improved

Updated 27 Nov 2026 19:50 IST. Reference: `github.com/aarushisinghalfde/paynest` → `web/` (React 18 + Vite; `App.jsx`, `theme.jsx`, `pages/{Chat,Dashboard,Review,Console,Knowledge}.jsx`).

## 1. What we reuse from PayNest (proven, already familiar)
| PayNest pattern | Where it lives there | DockSaarthi use |
|---|---|---|
| **No router dependency:** plain path matching in `App.jsx`, one top nav | `App.jsx` | `/driver`, `/console`, `/console/approvals`, `/console/tickets`, `/console/assist`, `/console/metrics`, `/console/engineering` |
| **One theme module:** colour tokens, `Page` frame (dark header band + tabs + light canvas), `Card`, `Note` | `theme.jsx` | Same API (`Page/Card/Note`), new tokens (§3) |
| **Control-room widgets:** `Tile`, `StatStrip`, `Panel` drawers, `Bars`, `Table` | `Console.jsx` | Reused for metrics, queues, alerts |
| **`River` flow chart** (where tickets went) | `Console.jsx` | **Exception flow by tier** (0 normal → 1 FYI → 2 approval → 3 human) |
| **`Waterfall` step timings** (engineer view) | `Console.jsx` | Agent turn timeline: PII mask → lang ID → understand → engine → respond (admin only) |
| **`Trail`: per-item timeline + "Show English and why"** | `Console.jsx`, `Review.jsx` | Booking/ticket trail: messages (original + English), ETA updates, options offered, taps, approvals, audit rows, trace link |
| **Polling instead of WebSockets** (API Gateway HTTP APIs have none) | `Chat.jsx` | Driver `/events` poll 2 s (10 s when idle); console queues 3–5 s |
| **`Idempotency-Key` on every POST** | `Chat.jsx` | Every tap, approval and booking |
| **sessionStorage keeps the conversation across reloads** | `Chat.jsx` | Driver thread survives reload (no tokens stored there) |
| **Role-based tabs** (lead vs admin) | `Dashboard.jsx` | coordinator / shift_manager / admin tabs from Cognito groups |
| **"Did this solve it?" feedback** | `Chat.jsx` | After confirm: 👍/👎 + reason → metrics |
| **`Simulate` panel** (inject sample tickets) | `Console.jsx` | **Scenario runner in the console (admin, local/demo only):** fire must-show cases (SHP1006 delay, 10-driver race, SHP1005 breakdown, SHP1015 no-slot) live during the demo |
| **`ApiStatus` pill** (version, region) | `ApiStatus.jsx` | Same, plus the pinned scenario-clock time |
| Accessibility basics (`:focus-visible`, reduced motion, `dir="auto"`, tabular numbers) | `index.html` | Kept |

## 2. What we improve
| # | Improvement | Why |
|---|---|---|
| I1 | **Real login** (Cognito via `oidc-client-ts`, PKCE, tokens in memory) replaces PayNest's pasted admin token | RBAC + security plan; no shared secrets in browsers |
| I2 | **Mobile-first driver app** (PayNest chat was a desktop column): full-height chat, thumb-zone input, 44 px targets, works on 360 px | Drivers use phones in cabs |
| I3 | **Option cards with tap Hold / Confirm** + a **countdown ring** for the 180 s hold; "pending approval" state for tier 2; "just taken" re-offer state | Taps are the only writes (ADR-003) |
| I4 | **Language chips + Indic fonts:** Noto Sans + **Noto Sans Devanagari + Noto Sans Gurmukhi** (IBM Plex has no Gurmukhi) | Hindi/Punjabi must render properly |
| I5 | **Dock timeline (Gantt)** like the brief's p.6 figure: one row per dock, the brief's legend (completed/in progress, confirmed, pending, cancelled, no-show, slot blocked, breakdown, maintenance, reduced capacity, open), **D4 lane band**, live holds (pulsing outline), legacy conflicts (hatched red), "now" line from the scenario clock; click a block → Trail | The core picture of capacity; "find the gaps a truck can use" |
| I6 | **Approvals inbox (tier 2)** with one-tap Approve/Reject, a countdown to the 10-min system-hold expiry, and **swap proposals shown before → after** | Brief p.9 boundaries; mentor's swap example |
| I7 | **Assisted booking panel (tier 3):** extracted form (editable) │ engine top 3 with reasons │ LLM explanation │ two-version message preview (English + driver language) │ Book | Human-in-the-loop with engine-ranked options |
| I8 | **Staff translation everywhere:** English + original + language badge + "machine translation" label; staff replies previewed in both languages | User decision 19:35 |
| I9 | **Data alerts panel** (planted defects) with an action per alert | Brief p.8: data is evidence |
| I10 | **Metrics tab:** the brief's 9 measures + our gates (pass/fail) + model comparison + links to LangSmith | Evidence for grading |
| I11 | **Calm visual theme** (§3), dark-mode ready via CSS variables instead of inline hex | User preference: minimal, soothing |
| I12 | TypeScript + small component files (PayNest's `Console.jsx` grew to 50 KB) | Maintainability |
| I13 | **Playwright smoke tests** (login → delay → hold → confirm; approve; assisted book) | Local-first gate (M6) |

## 3. Visual theme (tokens in `web/src/theme.ts`)
- **Feel:** calm, minimal, soothing (matches the docs viewer).
- **Colour:**
  - canvas `#F4F7F6`; card `#FFFFFF`; ink `#22302E`; muted `#6F7E7B`; line `#E3EAE8`;
  - header band **deep teal `#1F3B38`** (PayNest used navy);
  - accent **sage-teal `#3F8A84`**;
  - status: ok `#2E8B57`, warn `#C98A1B`, bad `#C2453D`, info `#3F8A84`.
- **Tier chips:** T0 grey · T1 teal (FYI) · T2 amber (approval) · T3 red (human).
- **Gantt:** status colours follow the brief's legend: dark = completed/in progress, accent = confirmed, amber = pending, dashed = cancelled, grey hatched = blocked, red hatched = breakdown, navy hatched = maintenance, light amber = reduced capacity.
- **Type:** Noto Sans (UI), Noto Sans Devanagari / Gurmukhi (fallbacks), Manrope 600 for headings; tabular numbers for times.
- **Dark mode:** same tokens via CSS variables (`prefers-color-scheme`).
- **Motion:** only the hold countdown and a gentle fade; off under reduced motion.

## 4. Screens
### 4.1 Driver app (`/driver`, mobile-first)
1. **Login:** driver ID + booking code → OTP (6 boxes, resend timer) · "Use password instead" link · generic error · language chips on the first screen.
2. **Trip header:** truck, facility, current slot (or "no slot"), status chip, language chip.
3. **Chat:** bubbles (`dir="auto"`); agent messages may carry **option cards** (dock, start time, "until", reason line, tier note); **Hold** → countdown ring (3:00) → **Confirm** / Release; tier 2 → "Waiting for coordinator approval (≤10 min)".
4. **Events strip:** "Slot at risk" (ETA-slip model), "Dock D3 unavailable, new options" (LOOP 15), approval result.
5. **Footer:** text input · quick replies ("Running late", "I'm on time", "Show options") · **Request a call**.

### 4.2 Staff console (`/console`, role-scoped)
| Tab | Content | Roles |
|---|---|---|
| **Control room** | StatStrip (open exceptions by tier, holds live, approvals waiting, tickets, alerts); **dock timeline**; exception **River** by tier | All staff (facility-scoped) |
| **Approvals** | Tier-2 inbox; swap before/after; countdown; approve/reject with reason | coordinator+ (bump/after-hours: shift_manager+) |
| **FYI** | Tier-1 auto-bookings feed; acknowledge | coordinator+ |
| **Tickets** | Tier-3 queue, callback requests, live human threads (translation both ways), hand-off record, **Assisted booking** | coordinator+ |
| **Data alerts** | Planted defects + runtime alerts with actions | coordinator+ |
| **Metrics** | 9 measures, gates, model comparison, recommendation acceptance, tier distribution, ETA-slip model card, LangSmith links | shift_manager+ |
| **Engineering** | Waterfall of turn steps, slowest/failed runs, model cost, release/region, kill switch, **Scenario runner** | admin |

## 5. Tech
- React 18 + Vite + **TypeScript**; Tailwind (tokens mapped to CSS variables); a few shadcn/ui primitives (Dialog, Tabs, Toast) vetted and copied in, not installed as a runtime dependency.
- Gantt as a custom SVG component (no chart library); Bars/Tile/Panel ported from PayNest.
- Static build → S3 + CloudFront (OAC); `/api/*` → API Gateway. Locally: `vite dev` with a proxy to the gateway.
- Tests: Vitest for components; **Playwright** e2e on docker-compose.

## 6. UI decisions (27 Nov 19:31)
1. **No mockups. Straight to code** (M6), following this spec.
2. Header band **deep teal `#1F3B38`**.

## 7. As built (28 Nov 2026)
Verified in demo mode: esbuild bundle + **8/8 Playwright specs** in Chromium (driver flow on Pixel 5; console on desktop).
| Spec item | As built |
|---|---|
| §1 reuse | No-router shell, Page/band + tabs, Card/Note, Tile/StatStrip, Panel drawer, Bars, Table, River (4 tiers), polling, Idempotency-Key, role tabs, feedback, scenario runner, kill switch |
| I1 login | **Local login only** (driver ID + booking code → OTP or password; staff password + SMS code). `oidc-client-ts` is a dependency but the Cognito flow is **not wired yet** |
| I2–I4 driver | Mobile-first, 44 px targets, fits 360 px; option cards with Hold → countdown ring → Confirm/Release; approval wait; slot-taken re-offer; language chips; Noto Sans + Devanagari + Gurmukhi |
| I5 Gantt | Custom SVG: brief legend, D4 lane band, holds pulsing, legacy overrun conflicts hatched red, dock events, "now" line, click → details drawer |
| I6–I10 | Approvals (reason required, role check), FYI, tickets with hand-off + English/original/language badge + machine-translation label, two-language reply preview with facts-match block, assisted booking (form → engine top 3 → explanation → book with override reason), data alerts, metrics + gates + replay + model results |
| I11–I12 | Calm theme via CSS variables + dark mode; TypeScript, small files |
| Not built yet | Waterfall of turn steps (engineering tab), sessionStorage thread cache (thread reloads from the server instead), Vitest component tests, ApiStatus pill |
| Deviation | Plain CSS instead of Tailwind + shadcn (ADR-018) |
| Demo mode | `npm run dev:mock` replays responses recorded from the real engine (ADR-019) |
