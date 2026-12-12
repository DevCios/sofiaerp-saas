export type User = {
  id: number; email: string; full_name: string; role: 'admin' | 'user'
  email_verified: boolean; verification_required: boolean
}
export type Plan = {
  code: string; name: string; price_cents: number; currency: string; period: 'month' | 'year' | 'never'
  code_limit: number | null; max_batch: number; history_days: number | null; features: string[]; active: boolean
}
export type Usage = {
  plan: Plan; used: number; remaining: number | null; percent: number | null; warning: boolean
  total_generated: number; period_end: string | null
  history: { units: number; created_at: string; generation_id: number | null }[]
}
export type FormatInfo = { key: string; name: string; hint: string; gs1: boolean; enabled: boolean }
export type Item = {
  id: number; code: string; format: string; label: string; correlative: number | null; created_at: string
}
export type Page<T> = { total: number; page: number; size: number; items: T[] }
export type RenderOptions = {
  module_mm: number; height_mm: number; quiet_mm: number | null; margin_mm: number; dpi: number
  color: string; background: string; show_text: boolean; text_pt: number; rotate: number
}
export type SheetConfig = {
  paper: 'a4' | 'letter' | 'custom'; width: number; height: number; columns: number; rows: number
  label_width: number; label_height: number; gap_x: number; gap_y: number
  margin_left: number; margin_top: number; copies: number; border: boolean; show_label: boolean
}
export type Payment = {
  id: number; plan: string; amount_cents: number; currency: string; status: 'pending' | 'paid' | 'failed'
  provider: string; created_at: string; paid_at: string | null; instructions: string | null; email?: string
}

export const DEFAULT_OPTIONS: RenderOptions = {
  module_mm: 0.33, height_mm: 22, quiet_mm: null, margin_mm: 2, dpi: 300,
  color: '#000000', background: '#FFFFFF', show_text: true, text_pt: 9, rotate: 0,
}

export const DEFAULT_SHEET: SheetConfig = {
  paper: 'a4', width: 210, height: 297, columns: 3, rows: 8, label_width: 63.5, label_height: 33.9,
  gap_x: 2.5, gap_y: 0, margin_left: 7.2, margin_top: 13, copies: 1, border: false, show_label: true,
}

export const money = (cents: number) => `S/ ${(cents / 100).toFixed(2)}`
export const number = (n: number) => n.toLocaleString('es-PE')
export const periodName = { month: 'al mes', year: 'al año', never: 'pago único' } as const
export const date = (iso: string | null) =>
  iso ? new Date(`${iso}Z`).toLocaleDateString('es-PE', { day: '2-digit', month: 'short', year: 'numeric' }) : '—'
export const dateTime = (iso: string) =>
  new Date(`${iso}Z`).toLocaleString('es-PE', { dateStyle: 'medium', timeStyle: 'short' })
