import { useEffect, useMemo, useState } from 'react'
import { Link, useNavigate, useSearchParams } from 'react-router-dom'
import { api, errMsg } from '../../api/client'
import type { OrderList, Ref, WorkshopInfo } from '../../api/types'
import {
  DEFAULT_TAB, EMPTY_FILTERS, ORDERING_OPTIONS, QUEUE_TABS, filtersFromSearch, filtersToSearch, hasExtraFilters,
  queueParams, type QueueFilters,
} from '../../components/manager/managerUtils'
import { ErrorBox, Spinner, StatusBadge, STATUSES, fmtDate, rub } from '../../components/ui'
import { fetchAllPages } from '../../utils/catalogCompat'

const REFRESH_MS = 20000

/** Очередь заказов менеджера (F-MGR-01): вкладки, фильтры, сортировка, поиск. */
export default function ManagerQueue() {
  const nav = useNavigate()
  const [sp, setSp] = useSearchParams()
  const filters = useMemo(() => filtersFromSearch(sp), [sp])
  const [qInput, setQInput] = useState(filters.q)
  const [data, setData] = useState<OrderList | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [materials, setMaterials] = useState<Ref[]>([])
  const [workshops, setWorkshops] = useState<WorkshopInfo[]>([])

  const update = (patch: Partial<QueueFilters>) =>
    setSp(filtersToSearch({ ...filters, ...patch, page: patch.page ?? 1 }), { replace: true })

  // Справочники для фильтров: ошибка загрузки не блокирует очередь
  useEffect(() => {
    fetchAllPages<Ref>(page => api('/catalog/materials/', { params: { page } })).then(setMaterials).catch(() => {})
    fetchAllPages<WorkshopInfo>(page => api('/workshops/', { params: { page } })).then(setWorkshops).catch(() => {})
  }, [])

  // Поиск с задержкой, чтобы не слать запрос на каждую букву
  useEffect(() => {
    if (qInput === filters.q) return
    const t = setTimeout(() => update({ q: qInput }), 300)
    return () => clearTimeout(t)
  }, [qInput])
  useEffect(() => { setQInput(filters.q) }, [filters.q])

  const queryKey = JSON.stringify(queueParams(filters))
  useEffect(() => {
    let stop = false
    const load = () => {
      setLoading(true)
      api<OrderList>('/orders', { params: queueParams(filters) })
        .then(d => { if (!stop) { setData(d); setError('') } })
        .catch(e => { if (!stop) setError(errMsg(e)) })
        .finally(() => { if (!stop) setLoading(false) })
    }
    load()
    const t = setInterval(load, REFRESH_MS)
    return () => { stop = true; clearInterval(t) }
  }, [queryKey])

  const pages = data ? Math.max(1, Math.ceil(data.count / data.page_size)) : 1
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold">Очередь заказов</h1>
        <span className="text-sm text-slate-500">
          {data ? `Найдено: ${data.count}` : ''}{loading && data ? ' · обновление…' : ''}
        </span>
      </div>

      <div role="tablist" className="flex flex-wrap gap-1">
        {QUEUE_TABS.map(t => (
          <button key={t.id} role="tab" aria-selected={filters.tab === t.id}
            className={`rounded-lg px-3 py-1.5 text-sm font-medium ${filters.tab === t.id ? 'bg-indigo-600 text-white' : 'bg-slate-200 text-slate-700 hover:bg-slate-300 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700'}`}
            onClick={() => update({ tab: t.id, status: '' })}>
            {t.label}
          </button>
        ))}
      </div>

      <div className="card grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <input className="input" type="search" placeholder="Номер, клиент, e-mail…" aria-label="Поиск"
          value={qInput} onChange={e => setQInput(e.target.value)} />
        <select className="input" aria-label="Статус" value={filters.status} onChange={e => update({ status: e.target.value })}>
          <option value="">Статус: по вкладке</option>
          {STATUSES.filter(s => s.code !== 'DRAFT').map(s => <option key={s.code} value={s.code}>{s.label}</option>)}
        </select>
        <select className="input" aria-label="Срочность" value={filters.priority} onChange={e => update({ priority: e.target.value })}>
          <option value="">Любая срочность</option>
          <option value="1">Срочные</option>
          <option value="0">Обычные</option>
        </select>
        <select className="input" aria-label="Материал" value={filters.material} onChange={e => update({ material: e.target.value })}>
          <option value="">Любой материал</option>
          {materials.map(m => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select>
        <select className="input" aria-label="Цех" value={filters.workshop} onChange={e => update({ workshop: e.target.value })}>
          <option value="">Любой цех</option>
          {workshops.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
        </select>
        <label className="flex items-center gap-2 text-sm"><span className="shrink-0 text-slate-500">с</span>
          <input className="input" type="date" value={filters.dateFrom} onChange={e => update({ dateFrom: e.target.value })} />
        </label>
        <label className="flex items-center gap-2 text-sm"><span className="shrink-0 text-slate-500">по</span>
          <input className="input" type="date" value={filters.dateTo} onChange={e => update({ dateTo: e.target.value })} />
        </label>
        <select className="input" aria-label="Сортировка" value={filters.ordering} onChange={e => update({ ordering: e.target.value })}>
          {ORDERING_OPTIONS.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
        </select>
        {(hasExtraFilters(filters) || filters.tab !== DEFAULT_TAB || filters.ordering !== EMPTY_FILTERS.ordering) && (
          <button className="btn-secondary sm:col-span-2 lg:col-span-4" onClick={() => setSp({}, { replace: true })}>Сбросить фильтры</button>
        )}
      </div>

      <ErrorBox message={error} />
      {!data ? <Spinner /> : (
        <div className={`card overflow-x-auto p-0 ${loading ? 'opacity-70' : ''}`}>
          <table className="w-full">
            <thead className="border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="th">Номер</th><th className="th">Статус</th><th className="th">Клиент</th>
                <th className="th">Материал</th><th className="th">Цех</th><th className="th">Кол-во</th><th className="th">Стоимость</th>
                <th className="th">Создан</th><th className="th">Обновлён</th>
              </tr>
            </thead>
            <tbody>
              {data.results.map(o => (
                <tr key={o.id} className="cursor-pointer border-b border-slate-100 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                  onClick={() => nav(`/manager/orders/${o.id}`)}>
                  <td className="td font-medium">
                    <Link className="hover:underline" to={`/manager/orders/${o.id}`} onClick={e => e.stopPropagation()}>{o.number}</Link>
                    {o.priority > 0 && <span className="ml-2 rounded bg-rose-100 px-1.5 py-0.5 text-xs text-rose-800 dark:bg-rose-900/50 dark:text-rose-200">срочно</span>}
                  </td>
                  <td className="td"><StatusBadge status={o.status} /></td>
                  <td className="td"><div>{o.client.full_name}</div><div className="text-xs text-slate-500">{o.client.email}</div></td>
                  <td className="td">{o.material?.name ?? '—'}{o.technology ? <span className="text-slate-500"> · {o.technology.code}</span> : null}</td>
                  <td className="td">{o.workshop_name ?? '—'}</td>
                  <td className="td">{o.quantity}</td>
                  <td className="td">{rub(o.total)}</td>
                  <td className="td">{fmtDate(o.created_at)}</td>
                  <td className="td">{fmtDate(o.updated_at)}</td>
                </tr>
              ))}
              {data.results.length === 0 && (
                <tr><td className="td py-6 text-center text-slate-500" colSpan={9}>Заказов по выбранным условиям нет.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      )}
      {data && pages > 1 && (
        <div className="flex items-center justify-center gap-3">
          <button className="btn-secondary" disabled={filters.page <= 1} onClick={() => update({ page: filters.page - 1 })}>Назад</button>
          <span className="text-sm">Стр. {filters.page} из {pages}</span>
          <button className="btn-secondary" disabled={filters.page >= pages} onClick={() => update({ page: filters.page + 1 })}>Вперёд</button>
        </div>
      )}
    </div>
  )
}
