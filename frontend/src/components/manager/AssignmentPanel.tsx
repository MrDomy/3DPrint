import { useEffect, useState, type FormEvent } from 'react'
import { api, errMsg, notifyNotificationsChanged } from '../../api/client'
import type { Order, Recommendation, RecommendedPrinter } from '../../api/types'
import { ErrorBox, InfoBox, Spinner, fmtDate } from '../ui'
import { Icon } from '../Icon'
import {
  candidateIds, defaultPrinter, exclusionText, fmtHours, needsReason, specializationLabel,
} from './managerUtils'

interface Props {
  order: Order
  /** Получает обновлённый заказ после назначения. */
  onAssigned: (order: Order) => void
}

const SCORE_HINT =
  'Score — оценка срока: ожидание очереди + время печати + штрафы (смена материала на принтере, ' +
  'использование специализированного принтера «про запас»). Чем меньше, тем лучше.'

function Window({ p }: { p: RecommendedPrinter }) {
  return <>{fmtDate(p.planned_start)} — {fmtDate(p.planned_end)}</>
}

/** Рекомендация принтера и цеха, ручное назначение с причиной (F-MGR-05). */
export default function AssignmentPanel({ order, onAssigned }: Props) {
  const [rec, setRec] = useState<Recommendation | null>(null)
  const [loadError, setLoadError] = useState('')
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState('')
  const [reason, setReason] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const assignedId = order.assignment?.printer_id ?? null

  useEffect(() => {
    let stop = false
    setLoading(true)
    api<Recommendation>(`/orders/${order.id}/recommendation`)
      .then(r => {
        if (stop) return
        setRec(r)
        setLoadError('')
        setSelected(prev => (prev && candidateIds(r).includes(prev) ? prev : defaultPrinter(r, assignedId)))
      })
      .catch(e => { if (!stop) { setRec(null); setLoadError(errMsg(e)) } })
      .finally(() => { if (!stop) setLoading(false) })
    return () => { stop = true }
  }, [order.id, order.version, assignedId])

  const manual = rec ? needsReason(rec, selected) : false

  async function submit(e: FormEvent) {
    e.preventDefault()
    if (!selected) { setError('Выберите принтер.'); return }
    if (manual && !reason.trim()) { setError('Выбор принтера вне тройки рекомендаций требует причины.'); return }
    setBusy(true); setError('')
    try {
      const updated = await api<Order>(`/orders/${order.id}/assignment`, {
        method: 'POST', body: { printer_id: selected, reason: reason.trim() },
      })
      setReason('')
      onAssigned(updated)
      notifyNotificationsChanged()
    } catch (err) { setError(errMsg(err)) } finally { setBusy(false) }
  }

  const a = order.assignment
  return (
    <div className="card space-y-3">
      <h2 className="text-lg font-semibold">Распределение на оборудование</h2>

      {a && (
        <div className="rounded-lg border border-emerald-300 bg-emerald-50 p-3 text-sm dark:border-emerald-800 dark:bg-emerald-950/40">
          <div className="font-medium">Назначено: {a.printer} ({a.workshop})</div>
          <div>Окно печати: {fmtDate(a.planned_start)} — {fmtDate(a.planned_end)}</div>
          {a.is_manual && <div>Выбрано вручную{a.reason ? `: ${a.reason}` : ''}</div>}
        </div>
      )}

      {loading && !rec && <Spinner text="Подбираем принтеры…" />}
      <ErrorBox message={loadError} />

      {rec && rec.error_code && (
        <ErrorBox message={`${rec.error_code}: подходящих принтеров нет. Верните заказ на уточнение или отклоните его.`} />
      )}
      {rec && rec.required_specialization !== 'NONE' && (
        <InfoBox>Для этого заказа нужен специализированный принтер: «{specializationLabel(rec.required_specialization)}».</InfoBox>
      )}

      {rec && (rec.top.length > 0 || rec.others.length > 0) && (
        <form onSubmit={submit} className="space-y-3">
          <div className="flex items-center gap-1.5 text-sm font-medium" title={SCORE_HINT}>
            Рекомендации системы (лучшие по Score) <Icon name="info" size={15} />
          </div>
          <div className="space-y-2">
            {rec.top.map((p, i) => (
              <label key={p.printer_id}
                className={`flex cursor-pointer items-start gap-3 rounded-lg border p-3 ${selected === p.printer_id ? 'border-indigo-500 bg-indigo-50 dark:bg-indigo-950/30' : 'border-slate-200 dark:border-slate-700'}`}>
                <input type="radio" name="printer" className="mt-1" checked={selected === p.printer_id} onChange={() => setSelected(p.printer_id)} />
                <div className="flex-1 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="font-semibold">{p.printer}</span>
                    <span className="text-slate-500">{p.workshop}</span>
                    {i === 0 && <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-xs text-emerald-800 dark:bg-emerald-900/50 dark:text-emerald-200">лучший вариант</span>}
                    {p.reserve && <span className="rounded bg-amber-100 px-1.5 py-0.5 text-xs text-amber-800 dark:bg-amber-900/50 dark:text-amber-200" title="Специализированный принтер, которому этот заказ не требуется: использование «про запас»">резервный</span>}
                    {p.specialization !== 'NONE' && <span className="rounded bg-slate-200 px-1.5 py-0.5 text-xs dark:bg-slate-700">{specializationLabel(p.specialization)}</span>}
                  </div>
                  <div className="text-slate-500">
                    Score {p.score} · очередь {fmtHours(p.queue_hours)} · окно <Window p={p} />
                  </div>
                </div>
              </label>
            ))}
          </div>

          {rec.others.length > 0 && (
            <details>
              <summary className="cursor-pointer text-sm text-slate-600 dark:text-slate-300">Другие подходящие принтеры ({rec.others.length})</summary>
              <table className="mt-2 w-full text-sm">
                <thead><tr><th className="th">Выбор</th><th className="th">Принтер</th><th className="th">Цех</th><th className="th">Score</th><th className="th">Окно печати</th></tr></thead>
                <tbody>
                  {rec.others.map(p => (
                    <tr key={p.printer_id} className="border-t border-slate-100 dark:border-slate-800">
                      <td className="td"><input type="radio" name="printer" checked={selected === p.printer_id} onChange={() => setSelected(p.printer_id)} aria-label={`Выбрать ${p.printer}`} /></td>
                      <td className="td">{p.printer}</td><td className="td">{p.workshop}</td><td className="td">{p.score}</td><td className="td"><Window p={p} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}

          {manual && (
            <div>
              <label className="label" htmlFor="assign-reason">Причина выбора принтера вне тройки рекомендаций (обязательно)</label>
              <textarea id="assign-reason" className="input" rows={2} value={reason} onChange={e => setReason(e.target.value)}
                placeholder="Например: срочный заказ, клиент просил этот цех" />
            </div>
          )}
          <ErrorBox message={error} />
          <button className="btn-primary" disabled={busy || !selected}>
            {busy ? 'Назначение…' : order.status === 'PAID' ? 'Назначить и распределить' : 'Изменить назначение'}
          </button>
        </form>
      )}

      {rec && rec.excluded.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm text-slate-600 dark:text-slate-300">
            Почему не подходят остальные принтеры ({rec.excluded.length})
          </summary>
          <ul className="mt-2 space-y-1 text-sm">
            {rec.excluded.map(x => (
              <li key={x.printer_id}>
                <span className="font-medium">{x.printer}</span>
                <span className="text-slate-500">: {x.reasons.map(c => exclusionText(c, rec.required_specialization)).join('; ')}</span>
              </li>
            ))}
          </ul>
          <p className="mt-2 text-xs text-slate-500">Неподходящие принтеры назначить нельзя: ограничения проверяются и на сервере.</p>
        </details>
      )}
    </div>
  )
}
