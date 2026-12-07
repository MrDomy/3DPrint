/** Основной путь заказа (спецификация 5.2.4): шаги для линии статусов. */
export const MAIN_PATH: string[] = [
  'NEW', 'CHECKED', 'AWAITING_PAYMENT', 'PAID', 'DISTRIBUTED',
  'PRINTING', 'POST_PROCESSING', 'READY', 'COMPLETED',
]

/** Статусы вне основного пути привязываются к ближайшему шагу. */
const POSITION: Record<string, string> = {
  DRAFT: '',
  MANUAL_REVIEW: 'NEW',
  CLARIFICATION: 'NEW',
}

export type StepState = 'done' | 'current' | 'todo'

export interface TimelineStep { code: string; state: StepState }

/**
 * Шаги линии статусов. «Постобработка» показывается только если выбрана
 * постобработка или заказ уже в этом статусе. Для конечных статусов
 * REJECTED и CANCELLED шаги не отмечаются (пройденный путь виден в истории).
 */
export function timelineSteps(status: string, hasPostProcessing: boolean): TimelineStep[] {
  const path = MAIN_PATH.filter(c => c !== 'POST_PROCESSING' || hasPostProcessing || status === 'POST_PROCESSING')
  if (status === 'REJECTED' || status === 'CANCELLED') {
    return path.map(code => ({ code, state: 'todo' as StepState }))
  }
  const anchor = status in POSITION ? POSITION[status] : status
  const current = anchor ? path.indexOf(anchor) : -1
  return path.map((code, i) => ({
    code,
    state: i < current ? 'done' : i === current ? 'current' : 'todo',
  }))
}

/** Пояснение к особым статусам, которые лежат вне основного пути. */
export function timelineNote(status: string): string {
  switch (status) {
    case 'MANUAL_REVIEW': return 'Заказ на ручной проверке у менеджера'
    case 'CLARIFICATION': return 'Менеджер ждёт ответа клиента'
    case 'REJECTED': return 'Заказ отклонён'
    case 'CANCELLED': return 'Заказ отменён'
    default: return ''
  }
}
