import type { Order, Recommendation, TransitionOpt } from '../../api/types'

/* ---------- Очередь заказов (F-MGR-01) ---------- */

export interface QueueTab { id: string; label: string; statuses: string[] }

/** Рабочие вкладки очереди; «Все» не ограничивает статус. */
export const QUEUE_TABS: QueueTab[] = [
  { id: 'attention', label: 'Требуют внимания', statuses: ['NEW', 'MANUAL_REVIEW', 'CHECKED'] },
  { id: 'distribute', label: 'К распределению', statuses: ['PAID'] },
  { id: 'production', label: 'В производстве', statuses: ['DISTRIBUTED', 'PRINTING', 'POST_PROCESSING'] },
  { id: 'ready', label: 'Готовы к выдаче', statuses: ['READY'] },
  { id: 'waiting', label: 'Ждут клиента', statuses: ['CLARIFICATION', 'AWAITING_PAYMENT'] },
  { id: 'archive', label: 'Завершённые', statuses: ['COMPLETED', 'REJECTED', 'CANCELLED'] },
  { id: 'all', label: 'Все', statuses: [] },
]
export const DEFAULT_TAB = 'attention'

export const ORDERING_OPTIONS: { value: string; label: string }[] = [
  { value: '-created_at', label: 'Сначала новые' },
  { value: 'created_at', label: 'Сначала старые' },
  { value: '-priority', label: 'Сначала срочные' },
  { value: 'status', label: 'По статусу' },
  { value: 'material', label: 'По материалу (А–Я)' },
  { value: '-material', label: 'По материалу (Я–А)' },
  { value: 'workshop', label: 'По цеху (А–Я)' },
  { value: '-workshop', label: 'По цеху (Я–А)' },
  { value: 'number', label: 'По номеру' },
]
export const DEFAULT_ORDERING = '-created_at'

export interface QueueFilters {
  tab: string
  status: string
  priority: string
  material: string
  workshop: string
  q: string
  dateFrom: string
  dateTo: string
  ordering: string
  page: number
}

export const EMPTY_FILTERS: QueueFilters = {
  tab: DEFAULT_TAB, status: '', priority: '', material: '', workshop: '',
  q: '', dateFrom: '', dateTo: '', ordering: DEFAULT_ORDERING, page: 1,
}

const KEYS: [keyof QueueFilters, string][] = [
  ['tab', 'tab'], ['status', 'status'], ['priority', 'priority'], ['material', 'material'],
  ['workshop', 'workshop'], ['q', 'q'], ['dateFrom', 'from'], ['dateTo', 'to'],
  ['ordering', 'sort'], ['page', 'page'],
]

/** Фильтры из адресной строки: ссылку на очередь можно сохранить и отправить коллеге. */
export function filtersFromSearch(sp: URLSearchParams): QueueFilters {
  const f: QueueFilters = { ...EMPTY_FILTERS }
  for (const [key, param] of KEYS) {
    const v = sp.get(param)
    if (v === null || v === '') continue
    if (key === 'page') {
      const n = Number(v)
      f.page = Number.isInteger(n) && n > 0 ? n : 1
    } else {
      ;(f[key] as string) = v
    }
  }
  if (!QUEUE_TABS.some(t => t.id === f.tab)) f.tab = DEFAULT_TAB
  if (!ORDERING_OPTIONS.some(o => o.value === f.ordering)) f.ordering = DEFAULT_ORDERING
  return f
}

/** В адресную строку попадают только отличающиеся от значений по умолчанию фильтры. */
export function filtersToSearch(f: QueueFilters): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [key, param] of KEYS) {
    const v = f[key]
    if (v === '' || v === EMPTY_FILTERS[key]) continue
    out[param] = String(v)
  }
  return out
}

/** Статусы для запроса: явно выбранный статус важнее вкладки. */
export function statusParam(f: QueueFilters): string {
  if (f.status) return f.status
  return QUEUE_TABS.find(t => t.id === f.tab)?.statuses.join(',') ?? ''
}

/** Параметры GET /orders. */
export function queueParams(f: QueueFilters): Record<string, string | number> {
  return {
    status: statusParam(f),
    priority: f.priority,
    material: f.material,
    workshop: f.workshop,
    q: f.q.trim(),
    date_from: f.dateFrom,
    date_to: f.dateTo,
    ordering: f.ordering,
    page: f.page,
  }
}

/** Есть ли активные фильтры сверх вкладки (для кнопки «Сбросить»). */
export function hasExtraFilters(f: QueueFilters): boolean {
  return Boolean(f.status || f.priority || f.material || f.workshop || f.q.trim() || f.dateFrom || f.dateTo)
}

/* ---------- Действия по заказу (F-MGR-03, F-MGR-07) ---------- */

export type DecisionAction = 'approve' | 'clarify' | 'reject'
export type ActionTone = 'primary' | 'secondary' | 'danger'

export interface ManagerAction {
  key: string
  label: string
  endpoint: 'decision' | 'status'
  /** Тело запроса без причины. */
  payload: Record<string, string>
  reasonRequired: boolean
  tone: ActionTone
  /** Подсказка для поля причины. */
  hint?: string
}

/** Решения менеджера и статусы, в которые они переводят заказ. */
const DECISIONS: Record<string, Record<DecisionAction, string>> = {
  MANUAL_REVIEW: { approve: 'CHECKED', clarify: 'CLARIFICATION', reject: 'REJECTED' },
  CHECKED: { approve: 'AWAITING_PAYMENT', clarify: 'CLARIFICATION', reject: 'REJECTED' },
}

const DECISION_LABEL: Record<string, Record<DecisionAction, string>> = {
  MANUAL_REVIEW: { approve: 'Одобрить заказ', clarify: 'Запросить уточнение', reject: 'Отклонить заказ' },
  CHECKED: { approve: 'Одобрить и отправить на оплату', clarify: 'Запросить уточнение', reject: 'Отклонить заказ' },
}

const DECISION_ORDER: DecisionAction[] = ['approve', 'clarify', 'reject']

/**
 * Переход «Оплачен» → «Распределён» выполняется назначением принтера
 * (панель распределения), поэтому отдельной кнопкой он не показывается.
 */
export function isAssignmentTransition(status: string, to: string): boolean {
  return status === 'PAID' && to === 'DISTRIBUTED'
}

/**
 * Действия менеджера в карточке: решения (с ручной проверки и после проверки)
 * и остальные переходы статусной модели, доступные именно сейчас.
 */
export function buildActions(order: Pick<Order, 'status' | 'available_transitions'>): ManagerAction[] {
  const options: TransitionOpt[] = order.available_transitions ?? []
  const byTarget = new Map(options.map(o => [o.to, o]))
  const actions: ManagerAction[] = []
  const decisions = DECISIONS[order.status]
  const used = new Set<string>()

  if (decisions) {
    for (const action of DECISION_ORDER) {
      const target = decisions[action]
      const opt = byTarget.get(target)
      if (!opt) continue
      used.add(target)
      actions.push({
        key: `decision:${action}`,
        label: DECISION_LABEL[order.status][action],
        endpoint: 'decision',
        payload: { action },
        reasonRequired: opt.reason_required,
        tone: action === 'approve' ? 'primary' : action === 'reject' ? 'danger' : 'secondary',
        hint: action === 'clarify' ? 'Текст отправится клиенту сообщением в переписку' : undefined,
      })
    }
  }

  for (const opt of options) {
    if (used.has(opt.to) || isAssignmentTransition(order.status, opt.to)) continue
    const danger = opt.to === 'CANCELLED' || opt.to === 'REJECTED'
    actions.push({
      key: `status:${opt.to}`,
      label: opt.label,
      endpoint: 'status',
      payload: { status: opt.to },
      reasonRequired: opt.reason_required,
      tone: danger ? 'danger' : 'primary',
    })
  }
  return actions
}

export const PRICE_ADJUSTABLE = ['MANUAL_REVIEW', 'CHECKED', 'CLARIFICATION']
export const FINAL_STATUSES = ['COMPLETED', 'REJECTED', 'CANCELLED']

/** Корректировка цены доступна только администратору и только до отправки на оплату (F-MGR-08). */
export function canAdjustPrice(order: Pick<Order, 'status' | 'quote'>, role?: string): boolean {
  return role === 'ADMIN' && PRICE_ADJUSTABLE.includes(order.status) && order.quote !== null
}

export const canAssign = (order: Pick<Order, 'status'>): boolean =>
  order.status === 'PAID' || order.status === 'DISTRIBUTED'

export const canChangePriority = (order: Pick<Order, 'status'>): boolean => !FINAL_STATUSES.includes(order.status)

/* ---------- Распределение (F-MGR-05) ---------- */

export const SPECIALIZATION_LABELS: Record<string, string> = {
  NONE: 'Универсальный',
  METAL: 'Металл',
  HIGH_STRENGTH_RESIN: 'Высокопрочные смолы',
  LARGE_FORMAT: 'Крупногабаритный',
}
export const specializationLabel = (code: string): string => SPECIALIZATION_LABELS[code] ?? code

/** Понятные причины отсева принтера жёстким фильтром. */
export function exclusionText(code: string, required = 'NONE'): string {
  switch (code) {
    case 'NOT_ACTIVE': return 'принтер не в работе (обслуживание или списан)'
    case 'TECHNOLOGY': return 'другая технология печати'
    case 'MATERIAL': return 'материал не поддерживается принтером'
    case 'COLOR': return 'цвет недоступен для материала'
    case 'SIZE': return 'модель не помещается в рабочую зону'
    case 'SPECIALIZATION': return `нужен принтер со специализацией «${specializationLabel(required)}»`
    case 'WORKSHOP': return 'специализированное оборудование есть только в основном цеху'
    default: return code
  }
}

/** Все идентификаторы подходящих принтеров: рекомендованные и остальные. */
export function candidateIds(rec: Recommendation): string[] {
  return [...rec.top, ...rec.others].map(p => p.printer_id)
}

/** Выбор принтера вне тройки рекомендаций требует причины. */
export function needsReason(rec: Recommendation, printerId: string): boolean {
  return Boolean(printerId) && !rec.top.some(p => p.printer_id === printerId)
}

/** Принтер по умолчанию: уже назначенный (если подходит), иначе лучший по Score. */
export function defaultPrinter(rec: Recommendation, assignedId?: string | null): string {
  const ids = candidateIds(rec)
  if (assignedId && ids.includes(assignedId)) return assignedId
  return rec.top[0]?.printer_id ?? ''
}

/* ---------- Загрузка (F-MGR-06) ---------- */

/** Цвет полосы загрузки: простой, рабочая загрузка, перегруз. */
export function loadBarClass(percent: number): string {
  if (percent >= 100) return 'bg-rose-500'
  if (percent >= 85) return 'bg-amber-500'
  if (percent >= 35) return 'bg-emerald-500'
  return 'bg-sky-500'
}

export const fmtHours = (h: number): string => `${h.toLocaleString('ru-RU', { maximumFractionDigits: 1 })} ч`

export const priorityLabel = (p: number): string => (p > 0 ? 'Срочный' : 'Обычный')

export const CLIENT_TYPE_LABELS: Record<string, string> = { INDIVIDUAL: 'Физическое лицо', ORGANIZATION: 'Организация' }
export const clientTypeLabel = (code?: string): string => (code ? CLIENT_TYPE_LABELS[code] ?? code : '—')
