'use client'

import { number } from '@/lib/types'

export function Notice({ kind = 'error', children }: { kind?: 'error' | 'ok' | 'warn' | 'info'; children: React.ReactNode }) {
  const style = {
    error: 'border-red-300 bg-red-50 text-red-900',
    ok: 'border-green-300 bg-green-50 text-green-900',
    warn: 'border-amber-300 bg-amber-50 text-amber-900',
    info: 'border-rule bg-white text-ink',
  }[kind]
  return (
    <div role={kind === 'error' ? 'alert' : 'status'} className={`rounded-md border px-4 py-3 text-sm ${style}`}>
      {children}
    </div>
  )
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="field">
      {label}
      {children}
      {hint && <span className="mt-1 block text-xs font-normal text-muted">{hint}</span>}
    </label>
  )
}

export function Title({ children, note }: { children: React.ReactNode; note?: React.ReactNode }) {
  return (
    <header className="mb-6">
      <h1 className="text-3xl font-bold">{children}</h1>
      {note && <p className="mt-1 max-w-2xl text-sm text-muted">{note}</p>}
    </header>
  )
}

export function Pager({ page, size, total, onPage }: { page: number; size: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / size))
  return (
    <div className="mt-3 flex items-center justify-between gap-3 text-sm text-muted">
      <span>{number(total)} en total. Página {page} de {pages}</span>
      <span className="flex gap-2">
        <button className="btn btn-ghost btn-sm" disabled={page <= 1} onClick={() => onPage(page - 1)}>Anterior</button>
        <button className="btn btn-ghost btn-sm" disabled={page >= pages} onClick={() => onPage(page + 1)}>Siguiente</button>
      </span>
    </div>
  )
}

export function Meter({ used, limit }: { used: number; limit: number | null }) {
  const percent = limit === null ? 0 : Math.min(100, limit === 0 ? 100 : (100 * used) / limit)
  return (
    <div>
      <p className="text-sm">
        <strong className="font-mono text-2xl">{number(used)}</strong>{' '}
        <span className="text-muted">{limit === null ? 'usados, sin límite' : `de ${number(limit)} usados`}</span>
      </p>
      {limit !== null && (
        <div role="progressbar" aria-label="Consumo del plan" aria-valuenow={Math.round(percent)} aria-valuemin={0}
          aria-valuemax={100} className="mt-2 h-2 rounded bg-rule">
          <div className={`h-2 rounded ${percent >= 80 ? 'bg-amber-500' : 'bg-teal'}`} style={{ width: `${percent}%` }} />
        </div>
      )}
    </div>
  )
}
