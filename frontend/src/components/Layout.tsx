import { useEffect, useRef, useState } from 'react'
import { Link, NavLink, Outlet, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../auth/AuthContext'
import { useTheme } from './Theme'
import { api } from '../api/client'
import { Icon } from './Icon'

function Bell({ userId }: { userId?: string }) {
  const [n, setN] = useState(0)
  const { pathname } = useLocation()
  const seq = useRef(0)

  useEffect(() => {
    if (!userId) return
    let stop = false
    const load = () => {
      const id = ++seq.current
      api<{ unread: number }>('/notifications')
        .then(d => { if (!stop && seq.current === id) setN(d.unread) })
        .catch(() => {})
    }
    const onChanged = (e: Event) => {
      const unread = (e as CustomEvent<{ unread?: number }>).detail?.unread
      if (typeof unread === 'number') {
        seq.current += 1
        setN(unread)
      } else {
        load()
      }
    }
    const onVisible = () => { if (document.visibilityState === 'visible') load() }
    load()
    const t = setInterval(load, 10000)
    window.addEventListener('notifications:changed', onChanged)
    window.addEventListener('focus', load)
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      stop = true
      clearInterval(t)
      window.removeEventListener('notifications:changed', onChanged)
      window.removeEventListener('focus', load)
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [userId, pathname])
  return (
    <Link to="/notifications" className="btn-secondary relative" title="Уведомления" aria-label="Уведомления">
      <Icon name="bell" />
      {n > 0 && <span className="absolute -right-1.5 -top-1.5 rounded-full bg-rose-600 px-1.5 text-xs text-white">{n}</span>}
    </Link>
  )
}

const link = ({ isActive }: { isActive: boolean }) =>
  `nav-link${isActive ? ' nav-link-active' : ''}`

export default function Layout() {
  const { user, logout } = useAuth()
  const { theme, toggle } = useTheme()
  const nav = useNavigate()
  const { pathname } = useLocation()
  const manager = user?.role === 'MANAGER' || user?.role === 'ADMIN'
  return (
    <div className="min-h-screen">
      <header className="app-header sticky top-0 z-20 border-b">
        <div className="mx-auto flex max-w-7xl items-center gap-4 px-6 py-3">
          <Link to="/" className="text-lg font-bold text-indigo-600 dark:text-indigo-400">3DPrint</Link>
          <nav className="flex gap-1">
            {manager ? (
              <>
                <NavLink to="/manager" className={() => link({ isActive: pathname === '/manager' || pathname.startsWith('/manager/orders') })}>Очередь заказов</NavLink>
                <NavLink to="/manager/load" className={link}>Загрузка оборудования</NavLink>
              </>
            ) : (
              <>
                <NavLink to="/orders/new" className={link}>Новый заказ</NavLink>
                <NavLink to="/orders" end className={link}>Мои заказы</NavLink>
              </>
            )}
            <NavLink to="/notifications" className={link}>Уведомления</NavLink>
            {user?.role === 'ADMIN' && <a href="/admin/" className="nav-link">Админ-панель</a>}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <Bell userId={user?.id} />
            <button className="btn-secondary theme-toggle" onClick={toggle} title="Сменить тему">
              <Icon name={theme === 'dark' ? 'sun' : 'moon'} />
              {theme === 'dark' ? 'Светлая' : 'Тёмная'}
            </button>
            <span className="hidden text-sm text-slate-500 lg:inline">{user?.full_name || user?.email}</span>
            <button className="btn-secondary" onClick={async () => { await logout(); nav('/login') }}>Выйти</button>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-6 py-6"><Outlet /></main>
    </div>
  )
}
