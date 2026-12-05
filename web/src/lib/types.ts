// Mirrors docs/architecture/API-CONTRACT.md
export type Lang = 'en' | 'hi' | 'hi-Latn' | 'pa'
export type Tier = 0 | 1 | 2 | 3
export type Role = 'driver' | 'coordinator' | 'shift_manager' | 'admin'

export interface Slot { dock_code: string; start: string; end: string; status: string }
export interface Trip {
  trip_id: string; shipment_id: string; order_reference: string; facility: { id: string; name: string }
  vehicle_label: string; load: { weight_kg: number; dock_type: string; unload_min: number; priority: string }
  current_slot?: Slot | null; eta?: { at: string; confidence: 'HIGH' | 'MEDIUM' | 'LOW'; source: string }
  callback?: CallbackStatus | null
}
export interface CallbackStatus {
  ticket_id: string; sla_due: string; overdue: boolean; minutes_left: number
  desk?: { name?: string; phone?: string; tel?: string }
}
export interface Offer {
  offer_id: string; dock_code: string; start: string; end: string; slots: number; reason: string; tier: Tier
  needs_approval: boolean; lane: boolean; expires_at: string; title?: string; note?: string; approval_kind?: string | null
  wait_min?: number; buffer_min?: number; block_end?: string; reason_en?: string; reason_detail?: string
}
export interface Hold { hold_id: string; offer_id: string; dock_code: string; start: string; end: string; expires_at: string; needs_approval?: boolean }
export interface Message { id?: string; sender: 'driver' | 'agent' | 'staff' | 'system'; text: string; text_en?: string | null
  lang: Lang; at: string; offers?: Offer[]; machine_translation?: boolean }
export interface DriverEvent { id: string; kind: string; at: string; payload: any }
export interface Me { role: Role; driver_id?: string; facility_ids?: string[]; name?: string; trip?: Trip; lang?: Lang }
export interface TimelineBlock { dock_code: string; start: string; end: string; kind: string; shipment_id?: string; label?: string; source?: string }
export interface Dock { dock_id: string; dock_code: string; dock_type: string; max_kg: number; lane: boolean }
export interface Timeline { now: string; docks: Dock[]; blocks: TimelineBlock[]; events: any[] }
export interface Approval { approval_id: string; kind: string; shipment_id: string; status: string; requested_at: string
  expires_at: string; summary: string; before?: any; after?: any; reason?: any; min_role: string; decided_by?: string }
export interface Fyi { id: string; reason: string; shipment_id: string; detail: any; at: string; acknowledged: boolean }
export interface TicketAnalysis {
  source: string; intent?: string; eta_hhmm?: string; confidence?: string; recommendation: string
  recommendation_note: string; suggested_offer?: { offer_id?: string; dock_code?: string; start?: string; end?: string
  needs_approval?: boolean; approval_kind?: string | null } | null; reason_lines: string[]
  top_options?: { offer_id?: string; dock_code?: string; start?: string; end?: string; needs_approval?: boolean
  approval_kind?: string | null; reason?: string[] }[]
  rejected_docks: Record<string, string>; contradictory: string[]
}
export interface Ticket { ticket_id: string; tier: number; reason_code: string; shipment_id: string; driver_id: string; priority: string
  status: string; owner?: string; created_at: string; sla_due: string; overdue_escalated_at?: string | null; driver_lang: Lang; handoff: any; analysis?: TicketAnalysis
  in_progress?: boolean; booked_appointment?: string | null; booked_at?: string | null; driver_phone?: string | null
  thread?: Message[]; audit?: any[] }
export interface DataAlert { id: string; code: string; severity: string; entities: string[]; detail: string; action: string; status: string
  outcome?: string | null; handled?: string | null; ticket_id?: string | null; handled_at?: string | null }
