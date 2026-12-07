import { useCallback, useEffect, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { API_BASE, api, errMsg, notifyNotificationsChanged } from '../../api/client'
import type { Order } from '../../api/types'
import { useAuth } from '../../auth/AuthContext'
import ActionsPanel from '../../components/manager/ActionsPanel'
import AssignmentPanel from '../../components/manager/AssignmentPanel'
import { canAssign, clientTypeLabel, priorityLabel } from '../../components/manager/managerUtils'
import Chat from '../../components/Chat'
import ModelViewer from '../../components/ModelViewerLazy'
import { ParamsBlock, QuoteBlock } from '../../components/OrderSummary'
import StatusTimeline from '../../components/StatusTimeline'
import { ErrorBox, InfoBox, Spinner, StatusBadge, eventLabel, fmtDate, fmtDay } from '../../components/ui'

const VERDICT_TITLE: Record<string, string> = {
  OK: 'Замечаний нет',
  WARNING: 'Есть предупреждения',
  ERROR: 'Есть ошибки: решение принимает менеджер',
}
const VERDICT_TONE: Record<string, string> = {
  OK: 'border-emerald-400 bg-emerald-50 dark:bg-emerald-950/40',
  WARNING: 'border-amber-400 bg-amber-50 dark:bg-amber-950/40',
  ERROR: 'border-rose-400 bg-rose-50 dark:bg-rose-950/40',
}

/** Результат автоматической проверки с точки зрения менеджера (U-M-03, U-M-09, U-M-15). */
function ChecksPanel({ order }: { order: Order }) {
  const v = order.validation
  return (
    <div className="card space-y-2">
      <h2 className="text-lg font-semibold">Проверка выполнимости</h2>
      {order.status === 'MANUAL_REVIEW' && (
        <InfoBox>Заказ не прошёл автоматическую проверку. Изучите замечания ниже и решите: одобрить, запросить уточнение у клиента или отклонить.</InfoBox>
      )}
      {!order.model && <p className="text-sm text-slate-500">Модель не загружена.</p>}
      {order.model && !v && <p className="text-sm text-slate-500">Проверка модели ещё выполняется…</p>}
      {v && (
        <div className={`rounded-lg border p-3 ${VERDICT_TONE[v.verdict] ?? ''}`}>
          <div className="mb-1 text-sm font-semibold">{VERDICT_TITLE[v.verdict] ?? v.verdict}</div>
          {v.issues.length === 0 ? <p className="text-sm">Замечаний по модели и параметрам нет.</p> : (
            <ul className="space-y-1 text-sm">
              {v.issues.map((i, k) => (
                <li key={k}><span className="mr-2 rounded bg-black/10 px-1.5 py-0.5 font-mono text-xs dark:bg-white/10">{i.code}</span>{i.message}</li>
              ))}
            </ul>
          )}
          {v.needs_support && <p className="mt-2 text-sm">Нужны поддерживающие структуры: это учтено в расчёте стоимости и времени печати.</p>}
        </div>
      )}
    </div>
  )
}

function ClientBlock({ order }: { order: Order }) {
  const c = order.client_details ?? { ...order.client, phone: '', company_name: '', client_type: '' }
  const rows: [string, JSX.Element | string][] = [
    ['Клиент', c.full_name || '—'],
    ['E-mail', <a key="m" className="text-indigo-600 underline dark:text-indigo-400" href={`mailto:${c.email}`}>{c.email}</a>],
    ['Телефон', c.phone || '—'],
    ['Тип', clientTypeLabel(c.client_type)],
  ]
  if (c.company_name) rows.push(['Организация', c.company_name])
  if (order.desired_date) rows.push(['Желаемая дата', fmtDay(order.desired_date)])
  if (order.comment) rows.push(['Комментарий клиента', order.comment])
  return (
    <table className="w-full text-sm">
      <tbody>{rows.map(([k, v]) => <tr key={k}><td className="w-40 py-1 align-top text-slate-500">{k}</td><td className="whitespace-pre-wrap py-1">{v}</td></tr>)}</tbody>
    </table>
  )
}

/** Карточка заказа менеджера (F-MGR-02, 03, 04, 05, 07). */
export default function ManagerOrder() {
  const { id } = useParams()
  const { user } = useAuth()
  const [o, setO] = useState<Order | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const load = useCallback((isCancelled?: () => boolean) =>
    api<Order>(`/orders/${id}`)
      .then(d => { if (!isCancelled?.()) { setO(d); setError('') } })
      .catch(e => { if (!isCancelled?.()) setError(errMsg(e)) }), [id])

  useEffect(() => {
    let stop = false
    const cancelled = () => stop
    void load(cancelled)
    const t = setInterval(() => void load(cancelled), 15000)
    return () => { stop = true; clearInterval(t) }
  }, [load])

  /** POST действия; возвращает true при успехе. Ответ API — актуальная карточка заказа. */
  async function act(path: string, body: Record<string, unknown>): Promise<boolean> {
    setBusy(true); setError('')
    try {
      setO(await api<Order>(`/orders/${id}/${path}`, { method: 'POST', body }))
      notifyNotificationsChanged()
      return true
    } catch (e) {
      setError(errMsg(e))
      return false
    } finally { setBusy(false) }
  }

  if (!o) return error ? <div className="space-y-3"><ErrorBox message={error} /><Link className="btn-secondary" to="/manager">К очереди</Link></div> : <Spinner />
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-3">
        <Link to="/manager" className="btn-secondary">← К очереди</Link>
        <h1 className="text-2xl font-semibold">Заказ {o.number}</h1>
        <StatusBadge status={o.status} />
        {o.priority > 0 && <span className="rounded-full bg-rose-100 px-2.5 py-0.5 text-xs font-medium text-rose-800 dark:bg-rose-900/50 dark:text-rose-200">{priorityLabel(o.priority)}</span>}
        <span className="text-sm text-slate-500">создан {fmtDate(o.created_at)} · обновлён {fmtDate(o.updated_at)}</span>
      </div>
      <ErrorBox message={error} />
      {o.reject_reason && <ErrorBox message={`Причина: ${o.reject_reason}`} />}
      <StatusTimeline order={o} />

      <div className="grid gap-4 lg:grid-cols-2">
        <div className="space-y-4">
          <ActionsPanel order={o} role={user?.role} busy={busy} onAct={act} />
          {canAssign(o) && <AssignmentPanel order={o} onAssigned={setO} />}
          {!canAssign(o) && o.assignment && (
            <div className="card text-sm">
              <h2 className="mb-1 text-lg font-semibold">Назначение</h2>
              <div>{o.assignment.printer} ({o.assignment.workshop})</div>
              <div className="text-slate-500">{fmtDate(o.assignment.planned_start)} — {fmtDate(o.assignment.planned_end)}</div>
            </div>
          )}
          <ChecksPanel order={o} />
          <div className="card"><h2 className="mb-2 text-lg font-semibold">Стоимость и срок</h2><QuoteBlock order={o} /></div>
        </div>
        <div className="space-y-4">
          {o.model && (
            <div className="space-y-2">
              <ModelViewer orderId={o.id} version={o.model.version} format={o.model.format}
                colorHex={o.color?.hex} transparent={o.color?.is_transparent} />
              <a className="btn-secondary inline-flex" href={`${API_BASE.replace(/\/$/, '')}/orders/${o.id}/model/${o.model.version}/download`}>
                Скачать модель ({o.model.file_name})
              </a>
            </div>
          )}
          <div className="card"><h2 className="mb-2 text-lg font-semibold">Клиент</h2><ClientBlock order={o} /></div>
          <div className="card"><h2 className="mb-2 text-lg font-semibold">Параметры заказа</h2><ParamsBlock order={o} /></div>
        </div>
      </div>

      <Chat orderId={o.id} onChanged={() => { void load(); notifyNotificationsChanged() }} />

      <div className="card">
        <h2 className="mb-2 text-lg font-semibold">История</h2>
        <ul className="space-y-1 text-sm">
          {[...o.events].reverse().map(e => (
            <li key={e.id}><span className="text-slate-500">{fmtDate(e.created_at)}</span> — {e.actor}: {eventLabel(e)}{e.reason ? ` (${e.reason})` : ''}</li>
          ))}
        </ul>
      </div>
    </div>
  )
}
