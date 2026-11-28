# DockSaarthi web (driver app + operations console)

React 19 + Vite + TypeScript. No router library (path matching like PayNest's `App.jsx`): `/driver` (default) and `/console`.

| Command | What it does |
|---|---|
| `npm install` | install (generates `package-lock.json`) |
| `npm run dev` | dev server on :5173, `/api` proxied to the gateway on :8000 |
| `npm run dev:mock` | **demo mode**: no backend; replays responses recorded from the real engine (`src/mock/fixtures.json`) |
| `npm run build` | `tsc --noEmit` + production build to `dist/` (S3 + CloudFront in the cloud) |
| `npm run test:e2e` | Playwright: driver flow on a Pixel 5 viewport, console on desktop, against demo mode |

**Demo logins (mock and local backend):** driver `DRV006` + booking code from `fixtures.json` (`driver.booking_code`), OTP shown on screen
(`123456` in mock); staff `neha` (coordinator), `anita` (shift manager) or `admin`, password `change-me-staff`, SMS code shown on screen
(`654321` in mock). These are dummy local values; the cloud uses Cognito (`VITE_AUTH_MODE=cognito`) and real SMS.

**Refresh the demo data** after changing the engine: `python -m scripts.export_mock_fixtures` (from the repo root).

## Design notes
- Theme: deep teal header band `#1F3B38`, sage-teal accent `#3F8A84`, Noto Sans (+ Devanagari, Gurmukhi), Manrope headings,
  dark mode via `prefers-color-scheme`, 44 px targets, focus rings, reduced motion. Plain CSS variables (`src/styles.css`).
- **Deviation from UI-SPEC:** no Tailwind/shadcn. Fewer dependencies and build risk; the PayNest components (Page, Card, Note,
  Tile, StatStrip, Panel, Bars, Table, River, Trail) are ported to small TSX components in `src/ui/kit.tsx`.
- The access token is kept in memory only; every POST sends an `Idempotency-Key`; errors are RFC 7807.
- Server text is rendered as text (no `dangerouslySetInnerHTML`); chat bubbles use `dir="auto"` for mixed scripts.

## Verification status
- Bundled with esbuild and run in Chromium: **8/8 Playwright specs pass** in demo mode (sandbox, 28 Nov 2026).
  They caught one real bug: Chrome's `scrollIntoView()` now returns a Promise, which crashed an effect cleanup.
- Not yet run here: `tsc --noEmit` (no `@types/react` in the sandbox) and `vite build`. Run `npm run build` once locally.
