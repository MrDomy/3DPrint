import type { Order } from '../api/types'
import { fmtDate, fmtDay, rub } from './ui'

export function QuoteBlock({ order }: { order: Order }) {
  const q = order.quote
  if (!q) return <p className="text-sm text-slate-500">Расчёт стоимости пока недоступен.</p>
  const manual = q.manual_amount != null
  const rows: [string, string][] = q.manual_amount != null ? [
    ['Назначенная цена с учётом доставки', rub(q.manual_amount)],
  ] : [
    ['Материал', rub(q.cost_material)], ['Работа оборудования', rub(q.cost_machine)],
  ]
  const tariff = q.tariff_details
  if (tariff) {
    rows.push(['Подготовка к печати', rub(tariff.setup)])
    if (tariff.quality_factor !== 1) rows.push([
      `Качество печати (×${tariff.quality_factor.toLocaleString('ru-RU')})`, rub(tariff.quality_cost),
    ])
  } else if (q.legacy_tariff_cost) {
    rows.push(['Тарифные начисления по архивной смете', rub(q.legacy_tariff_cost)])
  }
  if (!manual) {
    rows.push(['Постобработка', rub(q.cost_post)])
    if (tariff?.minimum_surcharge) rows.push(['Доплата до минимальной стоимости', rub(tariff.minimum_surcharge)])
    rows.push(['Доставка', rub(q.cost_delivery)])
  }
  if (q.adjustment) rows.push(['Корректировка', rub(q.adjustment)])
  if (q.rounding) rows.push(['Округление', rub(q.rounding)])
  const mass = q.mass_g > 0 ? q.mass_g.toLocaleString('ru-RU', { maximumFractionDigits: 6 }) + ' г' : '< 0,01 г'
  const duration = q.print_hours >= 0.01 ? q.print_hours.toLocaleString('ru-RU', { maximumFractionDigits: 2 }) + ' ч'
    : q.print_hours > 0 ? Math.ceil(q.print_hours * 3600) + ' с' : '< 0,01 ч'
  return (
    <div>
      <table className="w-full text-sm">
        <tbody>{rows.map(([k, v]) => <tr key={k}><td className="py-0.5 text-slate-500">{k}</td><td className="py-0.5 text-right">{v}</td></tr>)}</tbody>
      </table>
      <div className="mt-2 flex items-baseline justify-between border-t border-slate-200 pt-2 dark:border-slate-700">
        <span className="font-medium">Итого</span><span className="text-2xl font-bold">{rub(q.total)}</span>
      </div>
      <div className="mt-1 text-sm text-slate-500">
        Срок: {q.estimated_days} дн.{!manual && ` · масса ${mass}`} · время печати {duration}
      </div>
    </div>
  )
}

export function ParamsBlock({ order }: { order: Order }) {
  const rows: [string, string][] = [
    ['Технология', order.technology?.code ?? '—'], ['Материал', order.material?.name ?? '—'],
    ['Качество', order.quality_profile?.name ?? '—'], ['Цвет', order.color?.name ?? '—'],
    ['Количество', String(order.quantity)],
    ['Постобработка', order.post_processing.map(p => p.name).join(', ') || 'нет'],
    ['Получение', order.delivery_method?.name ?? '—'],
  ]
  if (order.pickup_point) rows.push(['Пункт выдачи', order.pickup_point.name])
  if (order.delivery_address) rows.push(['Адрес доставки', order.delivery_address])
  if (order.planned_date) rows.push(['Плановая дата', fmtDay(order.planned_date)])
  if (order.assignment) {
    rows.push(['Принтер', `${order.assignment.printer} (${order.assignment.workshop})`])
    rows.push(['Окно печати', `${fmtDate(order.assignment.planned_start)} — ${fmtDate(order.assignment.planned_end)}`])
  }
  if (order.model) rows.push(['Модель', `${order.model.file_name} (${order.model.format}, ${(order.model.size_bytes / 1048576).toFixed(1)} МБ, v${order.model.version})`])
  if (order.model) rows.push(['Габариты, мм', order.model.bbox.map(x => x.toFixed(1)).join(' × ') + ` · ${order.model.volume_cm3.toLocaleString('ru-RU', { maximumFractionDigits: 4 })} см³ · тел: ${order.model.body_count}`])
  return (
    <table className="w-full text-sm">
      <tbody>{rows.map(([k, v]) => <tr key={k}><td className="w-40 py-1 align-top text-slate-500">{k}</td><td className="py-1">{v}</td></tr>)}</tbody>
    </table>
  )
}
