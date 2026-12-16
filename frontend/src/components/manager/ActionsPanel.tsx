import { useEffect, useState, type FormEvent } from 'react'
import type { Order } from '../../api/types'
import { ErrorBox, Field } from '../ui'
import {
  buildActions, canAdjustPrice, canChangePriority, priorityLabel, type ManagerAction,
} from './managerUtils'

interface Props {
  order: Order
  role?: string
  busy: boolean
  /** Выполняет запрос к API; возвращает true, если действие прошло. */
  onAct: (path: string, body: Record<string, unknown>) => Promise<boolean>
}

const BUTTON: Record<ManagerAction['tone'], string> = {
  primary: 'btn-primary',
  secondary: 'btn-secondary',
  danger: 'btn-danger',
}

/** Решения по заказу, смена статуса, приоритет и (для администратора) корректировка цены. */
export default function ActionsPanel({ order, role, busy, onAct }: Props) {
  const actions = buildActions(order)
  const [pending, setPending] = useState<ManagerAction | null>(null)
  const [reason, setReason] = useState('')
  const [formError, setFormError] = useState('')
  const [amount, setAmount] = useState('')
  const [adjReason, setAdjReason] = useState('')
  const [adjError, setAdjError] = useState('')
  const canSetManualQuote = role === 'ADMIN' && order.status === 'MANUAL_REVIEW' && !!order.model && !order.quote

  useEffect(() => {
    setPending(null)
    setReason('')
    setFormError('')
  }, [order.id, order.status])

  function choose(a: ManagerAction) {
    setPending(a)
    setReason('')
    setFormError('')
  }

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!pending) return
    if (pending.reasonRequired && !reason.trim()) {
      setFormError('Укажите причину: она сохранится в истории заказа.')
      return
    }
    const ok = await onAct(pending.endpoint, { ...pending.payload, reason: reason.trim() })
    if (ok) { setPending(null); setReason('') }
  }

  async function adjust(e: FormEvent) {
    e.preventDefault()
    const value = Number(amount.replace(',', '.'))
    if (amount.trim() === '' || !Number.isFinite(value)) { setAdjError('Введите сумму корректировки числом.'); return }
    if (!adjReason.trim()) { setAdjError('Укажите причину корректировки.'); return }
    setAdjError('')
    const ok = await onAct('adjustment', { adjustment: value, reason: adjReason.trim() })
    if (ok) { setAmount(''); setAdjReason('') }
  }

  const urgent = order.priority > 0
  return (
    <div className="card space-y-4">
      <h2 className="text-lg font-semibold">Действия</h2>

      {actions.length === 0 && (
        <p className="text-sm text-slate-500">Для текущего статуса действий по статусной модели нет.</p>
      )}
      {!pending && actions.length > 0 && (
        <div className="flex flex-wrap gap-2">
          {actions.map(a => (
            <button key={a.key} className={BUTTON[a.tone]} disabled={busy} onClick={() => choose(a)}>{a.label}</button>
          ))}
        </div>
      )}

      {pending && (
        <form onSubmit={submit} className="space-y-3 rounded-lg border border-slate-200 p-3 dark:border-slate-700">
          <div className="font-medium">{pending.label}</div>
          <ErrorBox message={formError} />
          <Field label={pending.reasonRequired ? 'Причина (обязательно)' : 'Комментарий (необязательно)'}>
            <textarea
              className="input" rows={3} autoFocus value={reason}
              onChange={e => setReason(e.target.value)}
              placeholder={pending.hint ?? 'Запись попадёт в историю заказа'}
            />
          </Field>
          {pending.hint && <p className="text-xs text-slate-500">{pending.hint}</p>}
          <div className="flex gap-2">
            <button className={BUTTON[pending.tone]} disabled={busy}>{busy ? 'Выполняется…' : 'Подтвердить'}</button>
            <button type="button" className="btn-secondary" disabled={busy} onClick={() => setPending(null)}>Отмена</button>
          </div>
        </form>
      )}

      {canChangePriority(order) && (
        <div className="flex items-center justify-between gap-2 border-t border-slate-200 pt-3 dark:border-slate-700">
          <span className="text-sm text-slate-500">Приоритет: <b className="text-slate-900 dark:text-slate-100">{priorityLabel(order.priority)}</b></span>
          <button className="btn-secondary" disabled={busy} onClick={() => void onAct('priority', { priority: urgent ? 0 : 1 })}>
            {urgent ? 'Снять срочность' : 'Сделать срочным'}
          </button>
        </div>
      )}

      {canAdjustPrice(order, role) && (
        <form onSubmit={adjust} className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-700">
          <div className="text-sm font-medium">Корректировка стоимости (администратор)</div>
          <ErrorBox message={adjError} />
          <div className="grid gap-2 sm:grid-cols-[10rem_1fr]">
            <Field label="Сумма, ₽">
              <input className="input" inputMode="decimal" placeholder="-200" value={amount} onChange={e => setAmount(e.target.value)} />
            </Field>
            <Field label="Причина">
              <input className="input" value={adjReason} onChange={e => setAdjReason(e.target.value)} placeholder="Скидка постоянному клиенту" />
            </Field>
          </div>
          <p className="text-xs text-slate-500">Отрицательное число — скидка. Корректировка возможна до отправки на оплату.</p>
          <button className="btn-secondary" disabled={busy}>Применить корректировку</button>
        </form>
      )}
      {canSetManualQuote && (
        <form key={order.model?.version} className="space-y-2 border-t border-slate-200 pt-3 dark:border-slate-700"
          onSubmit={async e => {
            e.preventDefault()
            const fields = new FormData(e.currentTarget)
            await onAct('manual-quote', { ...Object.fromEntries(fields), model_version: order.model?.version })
          }}>
          <div className="text-sm font-medium">Назначить смету вручную</div>
          <p className="text-xs text-slate-500">Укажите полную цену с доставкой и оценку времени печати для подбора принтера.</p>
          <div className="grid gap-2 sm:grid-cols-3">
            <Field label="Полная цена, ₽">
              <input className="input" name="amount" type="number" required min="0" max="9999999999" step="0.01" />
            </Field>
            <Field label="Время печати, ч">
              <input className="input" name="print_hours" type="number" required min="0.01" max="999999.99" step="0.01" />
            </Field>
            <Field label="Срок заказа, дн.">
              <input className="input" name="estimated_days" type="number" required min="1" max="36500" />
            </Field>
          </div>
          <Field label="Причина">
            <textarea className="input" name="reason" required maxLength={2000} rows={2} />
          </Field>
          <button className="btn-secondary" disabled={busy}>Сохранить смету</button>
        </form>
      )}
      {role === 'MANAGER' && order.status === 'MANUAL_REVIEW' && order.model && !order.quote && (
        <p className="text-sm text-slate-600 dark:text-slate-400">Авторасчёт недоступен. Смету может назначить администратор.</p>
      )}
    </div>
  )
}
