export type Role = 'CLIENT' | 'MANAGER' | 'ADMIN'

export interface User {
  id: string
  email: string
  role: Role
  full_name: string
  phone: string
  client_type: string
  company_name: string
  is_senior: boolean
}

export interface Ref { id: string; name: string }
export interface ColorRef extends Ref { hex?: string; is_transparent?: boolean }
export interface Issue { code: string; message: string }
export interface Validation { verdict: 'OK' | 'WARNING' | 'ERROR'; issues: Issue[]; needs_support: boolean }
export interface Quote {
  manual_amount?: number | null
  tariff_details: { setup: number; quality_factor: number; quality_cost: number; minimum_surcharge: number } | null
  legacy_tariff_cost: number | null; rounding: number
  total: number; cost_material: number; cost_machine: number; cost_post: number; cost_delivery: number
  adjustment: number; print_hours: number; mass_g: number; estimated_days: number
}
export interface ModelInfo {
  version: number; file_name: string; format: string; size_bytes: number
  bbox: number[]; volume_cm3: number; body_count: number
}
export interface TransitionOpt { to: string; label: string; reason_required: boolean }
export interface OrderEvent {
  id: string; type: string; from_status: string; to_status: string; reason: string; actor: string; created_at: string
}
export interface Assignment {
  printer: string; printer_id: string; workshop: string; planned_start: string; planned_end: string
  is_manual: boolean; reason: string
}
export interface Order {
  id: string; number: string; status: string; status_label: string; priority: number; quantity: number
  material: Ref | null; technology: { id: string; code: string } | null
  quality_profile: Ref | null; color: ColorRef | null; delivery_method: Ref | null; pickup_point: Ref | null
  post_processing: Ref[]; delivery_address: string; comment: string; desired_date: string | null
  planned_date: string | null; reject_reason: string; version: number
  total: number | null; created_at: string; updated_at: string
  client: { id: string; full_name: string; email: string }
  client_details?: { id: string; full_name: string; email: string; phone: string; company_name: string; client_type: string }
  model: ModelInfo | null; quote: Quote | null; validation: Validation | null; ready: boolean
  assignment: Assignment | null; events: OrderEvent[]; available_transitions: TransitionOpt[]; can_edit: boolean
}
/** Краткая форма заказа в списках (GET /orders). */
export interface OrderSummary {
  id: string; number: string; status: string; status_label: string; priority: number; quantity: number
  material: Ref | null; technology: { id: string; code: string } | null
  total: number | null; created_at: string; updated_at: string
  workshop_name?: string | null
  client: { id: string; full_name: string; email: string; role: string }
}
export interface OrderList { count: number; page: number; page_size: number; results: OrderSummary[] }
export interface Message {
  id: string; text: string; created_at: string; model_version: number | null
  author: { id: string; full_name: string; role: string }
}
export interface NotificationItem {
  id: string; order_id: string | null; order_number: string | null; text: string; is_read: boolean; created_at: string
}
/** Принтер из рекомендации распределения (GET /orders/{id}/recommendation). */
export interface RecommendedPrinter {
  printer_id: string; printer: string; workshop_id: string; workshop: string
  specialization: string; score: number; queue_hours: number
  planned_start: string; planned_end: string; reserve: boolean
}
export interface ExcludedPrinter { printer_id: string; printer: string; reasons: string[] }
export interface Recommendation {
  top: RecommendedPrinter[]; others: RecommendedPrinter[]
  required_specialization: string; error_code: string | null; excluded: ExcludedPrinter[]
}

/** Плановая загрузка (GET /load/). */
export interface PrinterLoad {
  printer_id: string; printer_name: string; workshop_id: string; workshop_name: string
  planned_hours: number; load_percent: number; idle_hours: number
}
export interface WorkshopLoad { workshop_id: string; workshop_name: string; load_percent: number }
export interface LoadData {
  horizon_days: number; capacity_hours: number; printers: PrinterLoad[]; workshops: WorkshopLoad[]
}

/** Оборудование (GET /printers/, /workshops/). */
export interface PrinterInfo {
  id: string; name: string; workshop: string; workshop_name: string
  technology: string; technology_code: string
  max_x: number; max_y: number; max_z: number
  specialization: string; status: string; materials: string[]
}
export interface WorkshopInfo { id: string; name: string; address: string; is_main: boolean; is_active: boolean }
