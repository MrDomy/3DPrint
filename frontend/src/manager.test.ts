import { describe, expect, it } from 'vitest'
import type { Recommendation, RecommendedPrinter, TransitionOpt } from './api/types'
import {
  DEFAULT_TAB, QUEUE_TABS, buildActions, candidateIds, canAdjustPrice, canAssign, defaultPrinter, exclusionText,
  filtersFromSearch, filtersToSearch, hasExtraFilters, loadBarClass, needsReason, queueParams,
} from './components/manager/managerUtils'
import { timelineNote, timelineSteps } from './utils/statusSteps'

const ALL_STATUSES = [
  'DRAFT', 'NEW', 'CHECKED', 'MANUAL_REVIEW', 'CLARIFICATION', 'AWAITING_PAYMENT', 'PAID', 'DISTRIBUTED',
  'PRINTING', 'POST_PROCESSING', 'READY', 'COMPLETED', 'REJECTED', 'CANCELLED',
]

const tr = (to: string, reason_required = false): TransitionOpt => ({ to, label: `→ ${to}`, reason_required })
const printer = (id: string, score = 5): RecommendedPrinter => ({
  printer_id: id, printer: id, workshop_id: 'w', workshop: 'Цех', specialization: 'NONE', score,
  queue_hours: 0, planned_start: '2026-12-01T09:00:00Z', planned_end: '2026-12-01T12:00:00Z', reserve: false,
})
const rec = (top: string[], others: string[] = []): Recommendation => ({
  top: top.map(id => printer(id)), others: others.map(id => printer(id, 30)),
  required_specialization: 'NONE', error_code: null, excluded: [],
})

describe('вкладки очереди', () => {
  it('каждый статус, кроме черновика, попадает ровно в одну рабочую вкладку', () => {
    const counts = new Map<string, number>()
    for (const t of QUEUE_TABS) for (const s of t.statuses) counts.set(s, (counts.get(s) ?? 0) + 1)
    expect([...counts.keys()].sort()).toEqual(ALL_STATUSES.filter(s => s !== 'DRAFT').sort())
    expect([...counts.values()].every(n => n === 1)).toBe(true)
  })
  it('вкладка «Все» не ограничивает статус', () => {
    expect(QUEUE_TABS.find(t => t.id === 'all')?.statuses).toHaveLength(0)
  })
})

describe('фильтры очереди', () => {
  it('значения по умолчанию', () => {
    const f = filtersFromSearch(new URLSearchParams(''))
    expect(f.tab).toBe(DEFAULT_TAB)
    expect(f.page).toBe(1)
    expect(f.ordering).toBe('-created_at')
    expect(hasExtraFilters(f)).toBe(false)
  })
  it('некорректные значения заменяются значениями по умолчанию', () => {
    const f = filtersFromSearch(new URLSearchParams('tab=xyz&page=-3&sort=hack'))
    expect(f.tab).toBe(DEFAULT_TAB)
    expect(f.page).toBe(1)
    expect(f.ordering).toBe('-created_at')
  })
  it('фильтры переживают запись в адрес и чтение обратно', () => {
    const f = filtersFromSearch(new URLSearchParams('tab=production&q=T-00&priority=1&page=2&sort=-priority'))
    const back = filtersFromSearch(new URLSearchParams(filtersToSearch(f)))
    expect(back).toEqual(f)
    expect(filtersToSearch(filtersFromSearch(new URLSearchParams('')))).toEqual({})
  })
  it('передаёт сортировку по материалу и цеху из адреса в API', () => {
    for (const sort of ['material', '-material', 'workshop', '-workshop']) {
      const f = filtersFromSearch(new URLSearchParams({ sort }))
      expect(queueParams(f).ordering).toBe(sort)
      expect(filtersToSearch(f).sort).toBe(sort)
    }
  })
  it('статус вкладки уходит в запрос, явный статус важнее вкладки', () => {
    const byTab = queueParams(filtersFromSearch(new URLSearchParams('tab=production')))
    expect(byTab.status).toBe('DISTRIBUTED,PRINTING,POST_PROCESSING')
    const explicit = queueParams(filtersFromSearch(new URLSearchParams('tab=production&status=READY')))
    expect(explicit.status).toBe('READY')
    expect(queueParams(filtersFromSearch(new URLSearchParams('tab=all'))).status).toBe('')
  })
  it('поисковая строка обрезается', () => {
    expect(queueParams(filtersFromSearch(new URLSearchParams('q=%20T-1%20'))).q).toBe('T-1')
  })
})

describe('действия менеджера', () => {
  it('ручная проверка: решения и отмена', () => {
    const a = buildActions({
      status: 'MANUAL_REVIEW',
      available_transitions: [tr('CHECKED'), tr('CLARIFICATION', true), tr('REJECTED', true), tr('CANCELLED', true)],
    })
    expect(a.map(x => x.key)).toEqual(['decision:approve', 'decision:clarify', 'decision:reject', 'status:CANCELLED'])
    expect(a[0].reasonRequired).toBe(false)
    expect(a[1].reasonRequired).toBe(true)
    expect(a[2].tone).toBe('danger')
    expect(a[3].endpoint).toBe('status')
    expect(a[3].payload).toEqual({ status: 'CANCELLED' })
  })
  it('«Проверен»: одобрение отправляет заказ на оплату', () => {
    const a = buildActions({ status: 'CHECKED', available_transitions: [tr('AWAITING_PAYMENT'), tr('REJECTED', true)] })
    expect(a[0].label).toBe('Одобрить и отправить на оплату')
    expect(a[0].endpoint).toBe('decision')
  })
  it('без расчёта стоимости одобрение недоступно', () => {
    const a = buildActions({ status: 'CHECKED', available_transitions: [tr('REJECTED', true)] })
    expect(a.map(x => x.key)).toEqual(['decision:reject'])
  })
  it('«Оплачен»: переход в «Распределён» делает назначение принтера', () => {
    const a = buildActions({ status: 'PAID', available_transitions: [tr('DISTRIBUTED'), tr('CANCELLED', true)] })
    expect(a.map(x => x.key)).toEqual(['status:CANCELLED'])
  })
  it('производство: обычные переходы статусной модели', () => {
    const a = buildActions({ status: 'DISTRIBUTED', available_transitions: [tr('PRINTING'), tr('CANCELLED', true)] })
    expect(a[0]).toEqual(expect.objectContaining({ key: 'status:PRINTING', tone: 'primary', reasonRequired: false }))
  })
  it('корректировка цены только у администратора и до оплаты', () => {
    const quote = {} as never
    expect(canAdjustPrice({ status: 'CHECKED', quote }, 'ADMIN')).toBe(true)
    expect(canAdjustPrice({ status: 'CHECKED', quote }, 'MANAGER')).toBe(false)
    expect(canAdjustPrice({ status: 'PAID', quote }, 'ADMIN')).toBe(false)
    expect(canAdjustPrice({ status: 'CHECKED', quote: null }, 'ADMIN')).toBe(false)
  })
  it('назначение принтера возможно в статусах «Оплачен» и «Распределён»', () => {
    expect(canAssign({ status: 'PAID' })).toBe(true)
    expect(canAssign({ status: 'DISTRIBUTED' })).toBe(true)
    expect(canAssign({ status: 'PRINTING' })).toBe(false)
  })
})

describe('распределение', () => {
  it('выбор вне тройки рекомендаций требует причины', () => {
    const r = rec(['A', 'B', 'C'], ['D'])
    expect(needsReason(r, 'B')).toBe(false)
    expect(needsReason(r, 'D')).toBe(true)
    expect(needsReason(r, '')).toBe(false)
  })
  it('принтер по умолчанию: назначенный, если он подходит, иначе лучший', () => {
    const r = rec(['A', 'B'], ['D'])
    expect(defaultPrinter(r, 'D')).toBe('D')
    expect(defaultPrinter(r, 'X')).toBe('A')
    expect(defaultPrinter(r, null)).toBe('A')
    expect(defaultPrinter(rec([]), null)).toBe('')
    expect(candidateIds(r)).toEqual(['A', 'B', 'D'])
  })
  it('причины отсева понятны на русском языке', () => {
    expect(exclusionText('SIZE')).toContain('не помещается')
    expect(exclusionText('SPECIALIZATION', 'METAL')).toContain('Металл')
    expect(exclusionText('UNKNOWN')).toBe('UNKNOWN')
  })
})

describe('загрузка', () => {
  it('цвет полосы зависит от процента', () => {
    expect(loadBarClass(10)).toContain('sky')
    expect(loadBarClass(50)).toContain('emerald')
    expect(loadBarClass(90)).toContain('amber')
    expect(loadBarClass(100)).toContain('rose')
  })
})

describe('линия статусов', () => {
  const states = (status: string, post = false) => timelineSteps(status, post).map(s => s.state)
  it('«Новый» — первый шаг текущий', () => {
    expect(states('NEW')[0]).toBe('current')
  })
  it('ручная проверка и уточнение привязаны к шагу «Новый»', () => {
    expect(states('MANUAL_REVIEW')[0]).toBe('current')
    expect(states('CLARIFICATION')[0]).toBe('current')
    expect(timelineNote('CLARIFICATION')).toContain('клиента')
  })
  it('«Оплачен»: пройдено три шага', () => {
    const s = timelineSteps('PAID', false)
    expect(s.filter(x => x.state === 'done')).toHaveLength(3)
    expect(s.find(x => x.state === 'current')?.code).toBe('PAID')
  })
  it('постобработка показывается только при необходимости', () => {
    expect(timelineSteps('PRINTING', false).map(s => s.code)).not.toContain('POST_PROCESSING')
    expect(timelineSteps('PRINTING', true).map(s => s.code)).toContain('POST_PROCESSING')
    expect(timelineSteps('POST_PROCESSING', false).map(s => s.code)).toContain('POST_PROCESSING')
  })
  it('отклонённый и отменённый заказ не отмечает шаги', () => {
    expect(states('REJECTED').every(s => s === 'todo')).toBe(true)
    expect(states('CANCELLED').every(s => s === 'todo')).toBe(true)
  })
  it('черновик не отмечает шаги', () => {
    expect(states('DRAFT').every(s => s === 'todo')).toBe(true)
  })
})
