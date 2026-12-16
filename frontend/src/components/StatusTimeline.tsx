import type { Order } from '../api/types'
import { timelineNote, timelineSteps } from '../utils/statusSteps'
import { statusLabel } from './ui'
import { Icon } from './Icon'

const DOT: Record<string, string> = {
  done: 'bg-emerald-500 text-white',
  current: 'bg-indigo-600 text-white ring-4 ring-indigo-200 dark:ring-indigo-900',
  todo: 'bg-slate-200 text-slate-500 dark:bg-slate-700 dark:text-slate-400',
}
const LABEL: Record<string, string> = {
  done: 'text-slate-600 dark:text-slate-300',
  current: 'font-semibold text-slate-900 dark:text-white',
  todo: 'text-slate-400 dark:text-slate-500',
}

/** Линия статусов заказа: путь от «Новый» до «Выполнен» и пояснение к особым статусам. */
export default function StatusTimeline({ order }: { order: Order }) {
  const steps = timelineSteps(order.status, order.post_processing.length > 0)
  const note = timelineNote(order.status)
  const rejected = order.status === 'REJECTED' || order.status === 'CANCELLED'
  return (
    <div className="card">
      <ol className="flex flex-wrap items-start gap-x-2 gap-y-3">
        {steps.map((s, i) => (
          <li key={s.code} className="flex items-start gap-2" aria-current={s.state === 'current' ? 'step' : undefined}>
            <div className="flex w-24 flex-col items-center gap-1 text-center">
              <span className={`flex h-7 w-7 items-center justify-center rounded-full text-xs font-medium ${DOT[s.state]}`}>
                {s.state === 'done' ? <Icon name="check" size={15} /> : i + 1}
              </span>
              <span className={`text-xs leading-tight ${LABEL[s.state]}`}>{statusLabel(s.code)}</span>
            </div>
            {i < steps.length - 1 && <span className="mt-3 hidden h-0.5 w-4 bg-slate-300 dark:bg-slate-600 sm:block" />}
          </li>
        ))}
      </ol>
      {note && (
        <div className={`mt-3 text-sm ${rejected ? 'text-rose-600 dark:text-rose-400' : 'text-amber-700 dark:text-amber-300'}`}>{note}</div>
      )}
    </div>
  )
}
