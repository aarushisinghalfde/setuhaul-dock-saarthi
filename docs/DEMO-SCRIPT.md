# Demo video script (about 10 minutes)

**Audience:** the SetuHaul Head of Operations (plus the warehouse planner).
**Rule of thumb:** problem in under 2 minutes; most of the time on the working system.
**Recording:** OBS or the Windows Game Bar (Win+Alt+R), 1080p, browser zoom 110%.

## Before recording (10 min)
- [ ] Release green; `/api/health` shows `"agent":"agentcore"`.
- [ ] Tabs open, in order:
  1. this script (second screen);
  2. driver app `/driver` (normal window, phone-width via DevTools 400 px);
  3. **a second** driver app in an incognito window;
  4. console `/console` signed in as `neha`;
  5. console as `admin` (another profile);
  6. GitHub repo README;
  7. `docs/ARCHITECTURE.md` on GitHub;
  8. LangSmith project;
  9. CloudWatch dashboard `docksaarthi-pilot-ops`;
  10. AgentCore agent page.
- [ ] Pick fresh drivers that are not yet booked or escalated (see `DEMO-LOGINS.md`). Suggested:
  - **DRV013** (simple delay);
  - **DRV006** (Hindi, contention);
  - **DRV015** (no slot → human);
  - **DRV014** (CRITICAL → approval / swap).
- [ ] Close notifications; hide bookmarks; never show `.env*`, tokens or passwords on screen.

## 0:00 – 1:30 · The problem (slides or README top)
> "SetuHaul runs 280–360 loads a day across 6 facilities and 32 docks, with no GPS. When a truck is late, the driver
> phones a coordinator, who re-plans by hand: 15–25 times a day, and 20–35 messages in half an hour during a spike.
> Two things break: drivers wait for an answer, and under pressure the same dock slot gets promised twice.
> Their own data shows it: we found 11 kinds of problems, like overweight dock bookings, breakdowns that never closed
> their slots, and one driver recorded on two trucks."

Show briefly: console → **Data alerts** (the list with "how it is guarded").

## 1:30 – 2:30 · The design in one picture
Open `docs/ARCHITECTURE.md` → the system diagram, then the "one driver turn" diagram.
> "The AI only understands the driver and writes the reply. A deterministic engine decides which slots are feasible,
> ranks them and books them. Code decides when a human must step in. The agent runs on Amazon Bedrock AgentCore and
> falls back in-process if needed."

## 2:30 – 4:30 · A late driver, end to end
1. Driver app as **DRV013** → send *"traffic hai, 11:40 tak pahunchunga"*.
   > "Hinglish in, Hinglish out. Three real options with the wait for each. Nothing is booked until the driver taps."
2. Tap **Share location** (or skip): the route-based ETA.
3. **Hold** → countdown → **Confirm** → booked.
4. Console → **Control room**: the truck appears on the dock Gantt.
5. Console → **Conversations** → open the turn:
   > "What the driver said and its translation, what the model understood, the masked phone number, the confidence
   > score and why, each option and why it was ranked, step timings, cost: less than a tenth of a cent."
6. Click **LangSmith ↗** (the run tree), then **CloudWatch logs ↗** (the same request ID).

## 4:30 – 5:45 · The integrity proof (contention)
1. Driver **DRV006** (normal window) and a second driver (incognito) both report the same ETA.
2. Both tap **Hold** on the **same** dock and time.
   > "Only one can win. The database enforces it with a unique index, not app logic. The other driver instantly
   > gets fresh options."
3. Show `results/race_50.json` or Metrics → Targets:
   > "50 simultaneous requests for one slot: exactly 1 winner, 0 double bookings. With the guard removed (the
   > negative control), double bookings appear, so the guard is what works."

## 5:45 – 7:30 · When a person must decide
1. **DRV015** (reefer load) reports a delay → no feasible slot → ticket + reference + contact time.
   Send *"jaldi karo"* → **the same** reference and time (one promise per driver).
2. Console → **Tickets** → open it: the hand-off record (ETA, load, constraints, rejected docks and why).
   **Take** → the agent goes silent → type an English reply → **Preview** (English + Hindi, numbers checked) → send →
   show it arriving in the driver app in their language → **Close**.
3. **Approvals:** a CRITICAL load (DRV014) whose best slot is late → "needs coordinator approval"; approve it.
   Optionally **Propose a swap** SHP1014 ↔ SHP1013 → approval → both bookings swap atomically.

## 7:30 – 8:45 · Is it working? (measures and testing)
1. Console → **Metrics**: live measures (handled without a coordinator, turn time, cost), gates (0 conflicts),
   who decided (system vs people), model calls.
2. **Engineering → Test runs** → upload `evals/samples/portal_test_location.csv` → rows go through the real pipeline
   with distance, route ETA, confidence and pass/fail.
3. Quick cut: the CloudWatch dashboard (latency, hand-offs, cost) and the AgentCore agent page.

## 8:45 – 10:00 · Results, limits, next steps
Show `docs/READOUT.md` §3–§6.
> "0 conflicting allocations; 88% of scenario cases and about 79% of live conversations resolved without a coordinator;
> answers in about 3 seconds; under a tenth of a cent per message. The priority rule cut priority-weighted waiting by
> 38% versus first-come-first-served.
> Honest limits: the pilot runs on the August snapshot plus synthetic Mumbai sites. Bedrock models were blocked on our
> accounts, so we use OpenRouter (the code supports both). Specialised docks stay reserved; lending them is your
> warehouse team's call.
> Next: a two-week shadow run at Jaipur, live GPS where it exists, and fixing the data issues at source."

## After recording
- [ ] Trim dead time; add captions for the 4 sections; export MP4 under 200 MB.
- [ ] Rotate the demo passwords (`python -m scripts.set_passwords`) once the video is final.
