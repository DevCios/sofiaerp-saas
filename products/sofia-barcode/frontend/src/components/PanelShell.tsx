'use client'

import { createContext, useCallback, useContext, useEffect, useState } from 'react'
import Link from 'next/link'
import { usePathname } from 'next/navigation'
import { api, ApiError } from '@/lib/api'
import type { FormatInfo, Usage, User } from '@/lib/types'
import { Notice } from './ui'

type Panel = {
  user: User; usage: Usage; formats: FormatInfo[]
  has: (feature: string) => boolean
  refresh: () => Promise<void>
}

const Context = createContext<Panel | null>(null)
export const usePanel = () => useContext(Context)!

const MENU = [
  ['/panel', 'Dashboard'],
  ['/panel/numeros', 'Generar números'],
  ['/panel/generar', 'Código con imagen'],
  ['/panel/masivo', 'Generación masiva'],
  ['/panel/codigos', 'Mis códigos'],
  ['/panel/etiquetas', 'Diseñador de etiquetas'],
  ['/panel/historial', 'Historial'],
  ['/panel/suscripcion', 'Mi suscripción'],
  ['/panel/cuenta', 'Mi cuenta'],
]

export default function PanelShell({ children }: { children: React.ReactNode }) {
  const path = usePathname()
  const [data, setData] = useState<{ user: User; usage: Usage; formats: FormatInfo[] } | null>(null)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [user, usage, formats] = await Promise.all([
        api<User>('/users/me'), api<Usage>('/usage'), api<FormatInfo[]>('/barcodes/formats'),
      ])
      setData({ user, usage, formats })
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) window.location.assign('/ingresar')
      else setError((e as Error).message)
    }
  }, [])

  useEffect(() => { refresh() }, [refresh])

  async function logout() {
    await api('/auth/logout', { method: 'POST' }).catch(() => {})
    window.location.assign('/')
  }

  if (error) return <main className="p-6"><Notice>{error}</Notice></main>
  if (!data) return <main className="p-6 text-sm text-muted">Cargando tu panel…</main>

  const menu = data.user.role === 'admin' ? [...MENU, ['/panel/admin', 'Administración']] : MENU
  const pending = data.user.verification_required && !data.user.email_verified

  return (
    <Context.Provider value={{ ...data, refresh, has: (f) => data.usage.plan.features.includes(f) }}>
      <div className="min-h-screen lg:grid lg:grid-cols-[15rem_1fr]">
        <aside className="bg-nav text-white">
          <div className="flex items-center justify-between px-4 py-3">
            <Link href="/panel" className="text-lg font-bold" style={{ fontStretch: '75%' }}>SOFIA BARCODE</Link>
            <button onClick={logout} className="cursor-pointer text-sm underline lg:hidden">Salir</button>
          </div>
          <nav aria-label="Panel" className="flex gap-1 overflow-x-auto px-2 pb-2 lg:block lg:space-y-0.5">
            {menu.map(([href, label]) => (
              <Link key={href} href={href} aria-current={path === href ? 'page' : undefined}
                className={`block rounded-md px-3 py-2 text-sm whitespace-nowrap ${
                  path === href ? 'bg-white font-semibold text-ink' : 'hover:bg-white/15'}`}>
                {label}
              </Link>
            ))}
          </nav>
          <div className="hidden px-4 py-4 text-sm lg:block">
            <p className="truncate">{data.user.full_name}</p>
            <p className="truncate text-white/80">Plan {data.usage.plan.name}</p>
            <button onClick={logout} className="mt-2 cursor-pointer underline">Cerrar sesión</button>
          </div>
        </aside>
        <main className="min-w-0 space-y-5 p-4 sm:p-8">
          {pending && (
            <Notice kind="warn">
              Verifica tu correo ({data.user.email}) para generar códigos.{' '}
              {sent ? 'Enlace enviado.' : (
                <button className="link cursor-pointer" onClick={() =>
                  api('/auth/resend-verification', { method: 'POST' }).then(() => setSent(true)).catch((e) => setError(e.message))}>
                  Reenviar enlace
                </button>
              )}
            </Notice>
          )}
          {data.usage.warning && (
            <Notice kind="warn">
              Has usado el {data.usage.percent}% de tu plan. <Link className="link" href="/panel/suscripcion">Ver planes</Link>
            </Notice>
          )}
          {children}
        </main>
      </div>
    </Context.Provider>
  )
}
