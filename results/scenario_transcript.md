# Scenario run transcript (offline rules mode, pinned clock)


## 1 ask-only
- **10:15 driver DRV001/SHP1017:** What slots are possible after 1 PM if I reach around 12:45?
  - **DockSaarthi** (offer, tier 0): If you reach by 12:45, these slots are free right now. Nothing is held or booked; your current booking stays as it is.
  - cards: D1 13:25-15:00 T1, D1 14:00-15:00 T1, D1 15:00-16:00 T1

## 4 contention
- **10:16 driver DRV006/SHP1006:** Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 11:20. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D2 12:10-13:00 T1, D1 13:00-14:00 T0, D1 14:00-15:00 T2
- **10:16 driver DRV012/SHP1012:** Tyre repaired. I can reach 11:10. I need to leave before 1:30 PM.
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 11:10. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D2 12:10-13:00 T1
- **10:16 driver DRV014/SHP1014:** Origin released me late. ETA 11:25. This load is urgent.
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 11:25. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D4 12:30-14:00 T0, D2 12:10-14:00 T0, D2 13:00-15:00 T0
- 10:16 DRV012/SHP1012 taps hold+confirm → `{"appointment_id": "APT-DB0C789EED", "dock_id": "DOCK-JAI-D2", "start": "2026-08-04T12:10:00+05:30", "end": "2026-08-04T13:00:00+05:30", "slots": ["SLOT-JAI-019"], "status": "CONFIRMED", "source": "DRIVER_CHAT"}`
- 10:16 DRV006/SHP1006 taps hold → `"SLOT_TAKEN: another driver took this slot a moment ago"`
- **10:16 driver DRV006/SHP1006:** ok what else, reaching 11:20
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 11:20. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D1 13:00-14:00 T0, D2 13:05-14:00 T2, D1 14:00-15:00 T2
- 10:17 DRV006/SHP1006 taps hold+confirm → `{"appointment_id": "APT-135B4293DB", "dock_id": "DOCK-JAI-D1", "start": "2026-08-04T13:00:00+05:30", "end": "2026-08-04T14:00:00+05:30", "slots": ["SLOT-JAI-006"], "status": "CONFIRMED", "source": "DRIVER_CHAT"}`
- 10:17 DRV014/SHP1014 taps hold+confirm → `{"appointment_id": "APT-7FD4EACDB3", "dock_id": "DOCK-JAI-D4", "start": "2026-08-04T12:30:00+05:30", "end": "2026-08-04T14:00:00+05:30", "slots": ["SLOT-JAI-D4L-02"], "status": "CONFIRMED", "source": "DRIVER_CHAT"}`

## 2 missing facts
- **10:17 driver DRV013/SHP1013:** I am late by one hour.
  - **DockSaarthi** (clarify, tier 0): Just to be sure: do you mean you will reach around 12:00? Reply with your arrival time.
- **10:18 driver DRV013/SHP1013:** yes
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 12:00. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D3 13:00-14:00 T1, D2 13:05-14:00 T1, D1 14:00-15:00 T1
- 10:19 DRV013/SHP1013 taps hold+confirm → `{"appointment_id": "APT-C615E34844", "dock_id": "DOCK-JAI-D3", "start": "2026-08-04T13:00:00+05:30", "end": "2026-08-04T14:00:00+05:30", "slots": ["SLOT-JAI-034"], "status": "CONFIRMED", "source": "DRIVER_CHAT"}`

## 3 rules narrow
- **10:20 driver DRV010/SHP1010:** Running late, ETA 11:40
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 11:40. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D5 12:05-13:00 T1, D5 13:00-14:00 T1, D5 14:00-15:00 T1
- **10:20 driver DRV011/SHP1011:** मैं लेट हूँ, 12:30 तक पहुँचूँगा
  - **DockSaarthi** (offer, tier 0): नोट किया: लगभग 12:30 तक पहुँचेंगे। ये स्लॉट सही बैठते हैं। जब तक आप Hold और फिर Confirm नहीं दबाते, कुछ बुक नहीं होगा।
  - *English for staff:* Noted: arriving about 12:30. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D6 12:55-15:30 T0, D6 14:00-15:30 T1, D6 15:30-17:00 T1
- 10:20 DRV011/SHP1011 taps hold+confirm → `{"appointment_id": "APT-8BBDD62E7A", "dock_id": "DOCK-JAI-D6", "start": "2026-08-04T12:55:00+05:30", "end": "2026-08-04T15:30:00+05:30", "slots": ["SLOT-JAI-074", "SLOT-JAI-075"], "status": "CONFIRMED", "source": "DRIVER_CHAT"}`

## 5 world changes
- **10:21 driver DRV006/SHP1006:** Traffic after Shahpura. Reaching around 11:20. Any slot after 12?
  - **DockSaarthi** (duplicate, tier 0): Got it, I already have this message. Noted: arriving about 11:20. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D2 12:10-13:00 T1, D1 13:00-14:00 T0, D1 14:00-15:00 T2
- **10:21 driver DRV001/SHP1017:** running late, reaching 13:20
  - **DockSaarthi** (offer, tier 0): Noted: arriving about 13:20. These slots fit. Nothing is booked until you tap Hold and then Confirm.
  - cards: D2 13:30-15:00 T0, D1 14:00-15:00 T0, D3 14:10-15:00 T1
- 10:21 note: breakdown on D2 after the driver held 13:30; 1 existing booking(s) re-offered (LOOP 15)
  - `[{"shipment_id": "SHP1012", "offers": 3}]`
- 10:21 note: confirm refused: dock became unavailable (breakdown); driver re-offered
- **10:21 driver DRV001/SHP1017:** ok, other options? reaching 13:20
  - **DockSaarthi** (offer, tier 0): If you reach by 13:20, these slots are free right now. Nothing is held or booked; your current booking stays as it is.
  - cards: D1 14:00-15:00 T0, D3 14:10-15:00 T1, D1 15:00-16:00 T0
- 10:22 DRV001/SHP1017 taps hold+confirm → `{"appointment_id": "APT-5C3DCEC64D", "dock_id": "DOCK-JAI-D1", "start": "2026-08-04T14:00:00+05:30", "end": "2026-08-04T15:00:00+05:30", "slots": ["SLOT-JAI-007"], "status": "CONFIRMED", "source": "DRIVER_CHAT"}`

## 7 scheduling tool
- 10:22 note: replay on the seed contention case at 10:15 (before any rebooking)
  - `{"fcfs": {"requests": 6, "served": 6, "unserved": 0, "unserved_high_priority": 0, "avg_wait_min": 21.7, "max_wait_min": 55.0, "priority_weighted_wait": 370.0, "needs_approval": 0, "lane_used_by_normal": 0, "idle_dock_min": 50.0, "critical_wait_min": 55.0}, "greedy": {"requests": 6, "served": 6, "unserved": 0, "unserved_high_priority": 0, "avg_wait_min": 25.8, "max_wait_min": 80.0, "priority_weighted_wait": 230.0, "needs_approval": 0, "lane_used_by_normal": 0, "idle_dock_min": 35.0, "critical_wait_min": 0.0}, "cpsat": {"requests": 6, "served": 6, "unserved": 0, "unserved_high_priority": 0, "avg_wait_min": 25.8, "max_wait_min": 80.0, "priority_weighted_wait": 230.0, "needs_approval": 0, "lane_used_by_normal": 0, "idle_dock_min": 35.0, "critical_wait_min": 0.0}}`

## 6 no feasible slot
- **10:23 driver DRV015/SHP1015:** Evening traffic. ETA 6:30. Can the reefer unload tonight?
  - **DockSaarthi** (offer, tier 3): I can't find a slot that fits today. I've passed your details to the coordinator; they will contact you by 10:38.
  - ticket: TKT-8D13D106BF
