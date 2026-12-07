import { useCallback, useEffect, useState } from 'react'
import { api, errMsg } from '../../api/client'
import type { LoadData, PrinterInfo, PrinterLoad, Ref, WorkshopInfo } from '../../api/types'
import { fmtHours, loadBarClass, specializationLabel } from '../../components/manager/managerUtils'
import { ErrorBox, InfoBox, Spinner } from '../../components/ui'
import { fetchAllPages } from '../../utils/catalogCompat'

const REFRESH_MS = 30000

const STATUS_LABELS: Record<string, string> = { ACTIVE: 'В работе', MAINTENANCE: 'Обслуживание', RETIRED: 'Списан' }

interface Snapshot {
  load: LoadData
  printers: PrinterInfo[]
  workshops: WorkshopInfo[]
  materials: Ref[]
}

function Bar({ percent }: { percent: number }) {
  const width = Math.min(100, Math.max(0, percent))
  return (
    <div className="flex items-center gap-2">
      <div className="h-2 w-28 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-700" role="progressbar"
        aria-valuenow={Math.round(percent)} aria-valuemin={0} aria-valuemax={100}>
        <div className={`h-full ${loadBarClass(percent)}`} style={{ width: `${width}%` }} />
      </div>
      <span className="w-12 text-right text-sm tabular-nums">{percent.toLocaleString('ru-RU', { maximumFractionDigits: 1 })}%</span>
    </div>
  )
}

/** Загрузка оборудования и цехов, ограничения принтеров (F-MGR-06, U-M-04, U-M-05, U-M-08). */
export default function ManagerLoad() {
  const [snap, setSnap] = useState<Snapshot | null>(null)
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)

  const load = useCallback((isCancelled?: () => boolean) => {
    setLoading(true)
    return Promise.all([
      api<LoadData>('/load'),
      fetchAllPages<PrinterInfo>(page => api('/printers/', { params: { page } })),
      fetchAllPages<WorkshopInfo>(page => api('/workshops/', { params: { page } })),
      fetchAllPages<Ref>(page => api('/catalog/materials/', { params: { page } })),
    ])
      .then(([loadData, printers, workshops, materials]) => {
        if (!isCancelled?.()) { setSnap({ load: loadData, printers, workshops, materials }); setError('') }
      })
      .catch(e => { if (!isCancelled?.()) setError(errMsg(e)) })
      .finally(() => { if (!isCancelled?.()) setLoading(false) })
  }, [])

  useEffect(() => {
    let stop = false
    const cancelled = () => stop
    void load(cancelled)
    const t = setInterval(() => void load(cancelled), REFRESH_MS)
    return () => { stop = true; clearInterval(t) }
  }, [load])

  if (!snap) return error ? <ErrorBox message={error} /> : <Spinner />

  const { load: data, printers, workshops, materials } = snap
  const loads = new Map<string, PrinterLoad>(data.printers.map(p => [p.printer_id, p]))
  const mainShops = new Set(workshops.filter(w => w.is_main).map(w => w.id))
  const materialName = new Map(materials.map(m => [m.id, m.name]))
  const sorted = [...printers].sort((a, b) => a.workshop_name.localeCompare(b.workshop_name, 'ru') || a.name.localeCompare(b.name, 'ru'))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h1 className="text-2xl font-semibold">Загрузка оборудования</h1>
        <div className="flex items-center gap-3">
          <span className="text-sm text-slate-500">
            Горизонт: {data.horizon_days} сут. · ёмкость принтера {fmtHours(data.capacity_hours)}
          </span>
          <button className="btn-secondary" disabled={loading} onClick={() => void load()}>{loading ? 'Обновление…' : 'Обновить'}</button>
        </div>
      </div>
      <ErrorBox message={error} />

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {data.workshops.map(w => (
          <div key={w.workshop_id} className="card space-y-2">
            <div className="flex items-center justify-between">
              <span className="font-semibold">{w.workshop_name}</span>
              {mainShops.has(w.workshop_id) && <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-xs text-indigo-800 dark:bg-indigo-900/50 dark:text-indigo-200">основной цех</span>}
            </div>
            <Bar percent={w.load_percent} />
            <div className="text-xs text-slate-500">Среднее по принтерам в работе</div>
          </div>
        ))}
        {data.workshops.length === 0 && <InfoBox>Нет принтеров в работе: загрузку считать не по чему.</InfoBox>}
      </div>

      <div className="card overflow-x-auto p-0">
        <table className="w-full">
          <thead className="border-b border-slate-200 dark:border-slate-800">
            <tr>
              <th className="th">Принтер</th><th className="th">Цех</th><th className="th">Технология</th>
              <th className="th">Специализация</th><th className="th">Рабочая зона, мм</th><th className="th">Материалы</th>
              <th className="th">Статус</th><th className="th">Загрузка</th><th className="th">План, ч</th><th className="th">Простой, ч</th>
            </tr>
          </thead>
          <tbody>
            {sorted.map(p => {
              const l = loads.get(p.id)
              return (
                <tr key={p.id} className="border-b border-slate-100 align-top dark:border-slate-800">
                  <td className="td font-medium">{p.name}</td>
                  <td className="td">{p.workshop_name}</td>
                  <td className="td">{p.technology_code}</td>
                  <td className="td">{specializationLabel(p.specialization)}</td>
                  <td className="td whitespace-nowrap">{p.max_x} × {p.max_y} × {p.max_z}</td>
                  <td className="td">{p.materials.map(id => materialName.get(id) ?? '—').join(', ') || '—'}</td>
                  <td className="td">{STATUS_LABELS[p.status] ?? p.status}</td>
                  <td className="td">{l ? <Bar percent={l.load_percent} /> : <span className="text-slate-400">—</span>}</td>
                  <td className="td">{l ? l.planned_hours.toLocaleString('ru-RU') : '—'}</td>
                  <td className="td">{l ? l.idle_hours.toLocaleString('ru-RU') : '—'}</td>
                </tr>
              )
            })}
            {sorted.length === 0 && <tr><td className="td py-6 text-center text-slate-500" colSpan={10}>Принтеров в справочнике нет.</td></tr>}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-slate-500">
        Специализированные принтеры (металл, высокопрочные смолы, крупногабаритные модели) находятся только в основном цеху;
        система не позволит назначить заказ на принтер, не подходящий по технологии, материалу, цвету, габаритам или специализации.
      </p>
    </div>
  )
}
