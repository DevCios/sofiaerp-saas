'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { date, dateTime, money, number, type Page, type Payment, type Plan } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import { FEATURE_NAMES } from '@/components/PlanList'
import { Field, Notice, Pager, Title } from '@/components/ui'

type Tab = 'stats' | 'users' | 'plans' | 'subscriptions' | 'payments' | 'settings' | 'audit'
const TABS: [Tab, string][] = [
  ['stats', 'Estadísticas'], ['users', 'Usuarios'], ['plans', 'Planes y límites'], ['subscriptions', 'Suscripciones'],
  ['payments', 'Pagos'], ['settings', 'Parámetros y formatos'], ['audit', 'Auditoría'],
]

type Run = (action: () => Promise<unknown>, ok: string) => Promise<void>

/** Carga una ruta de administración y permite recargarla tras un cambio. */
function useAdmin<T>(path: string) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const load = useCallback(
    () => api<T>(`/admin${path}`).then((d) => { setData(d); setError('') }).catch((e) => setError(e.message)),
    [path])
  useEffect(() => { load() }, [load])
  return { data, error, load }
}

function Table({ head, children }: { head: string[]; children: React.ReactNode }) {
  return (
    <section className="sheet overflow-x-auto">
      <table className="data">
        <thead><tr>{head.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>{children}</tbody>
      </table>
    </section>
  )
}

type Stats = {
  users: number; users_30d: number; codes: number; codes_30d: number; active_subscriptions: number
  revenue_30d_cents: number; pending_payments: number; by_format: Record<string, number>
}

function Statistics() {
  const { data, error } = useAdmin<Stats>('/stats')
  if (!data) return <p className="text-sm text-muted">{error || 'Cargando…'}</p>
  const rows: [string, string][] = [
    ['Usuarios', number(data.users)], ['Usuarios nuevos (30 días)', number(data.users_30d)],
    ['Códigos guardados', number(data.codes)], ['Unidades consumidas (30 días)', number(data.codes_30d)],
    ['Suscripciones activas', number(data.active_subscriptions)],
    ['Cobrado (30 días, sin pruebas)', money(data.revenue_30d_cents)],
    ['Pagos pendientes', number(data.pending_payments)],
    ...Object.entries(data.by_format).map(([f, n]) => [`Códigos ${f.toUpperCase()}`, number(n)] as [string, string]),
  ]
  return (
    <Table head={['Indicador', 'Valor']}>
      {rows.map(([k, v]) => <tr key={k}><td>{k}</td><td className="font-mono font-semibold">{v}</td></tr>)}
    </Table>
  )
}

type AdminUser = {
  id: number; email: string; full_name: string; role: string; is_active: boolean; verified: boolean
  plan: string; used: number; limit: number | null; created_at: string
}

function Users({ run }: { run: Run }) {
  const [page, setPage] = useState(1)
  const [q, setQ] = useState('')
  const { data, error, load } = useAdmin<Page<AdminUser>>(`/users?page=${page}&q=${encodeURIComponent(q)}`)
  const plans = useAdmin<{ plans: Plan[] }>('/plans')
  const patch = (id: number, body: object) =>
    run(async () => { await api(`/admin/users/${id}`, { method: 'PATCH', body }); await load() }, 'Usuario actualizado.')

  return (
    <>
      <input className="input mt-0 max-w-xs" aria-label="Buscar usuario" placeholder="Buscar por nombre o correo" value={q}
        onChange={(e) => { setQ(e.target.value); setPage(1) }} />
      {error && <Notice>{error}</Notice>}
      <Table head={['Usuario', 'Plan y consumo', 'Estado', 'Rol', 'Asignar plan (1 mes)', '']}>
        {data?.items.map((u) => (
          <tr key={u.id}>
            <td>{u.full_name}<br /><span className="text-muted">{u.email}</span></td>
            <td>{u.plan}<br /><span className="text-muted">{number(u.used)}{u.limit !== null && ` de ${number(u.limit)}`}</span></td>
            <td>{u.is_active ? 'Activo' : 'Desactivado'}<br /><span className="text-muted">{u.verified ? 'Verificado' : 'Sin verificar'}</span></td>
            <td>
              <select className="input mt-0 w-auto" aria-label={`Rol de ${u.email}`} value={u.role} onChange={(e) => patch(u.id, { role: e.target.value })}>
                <option value="user">Usuario</option><option value="admin">Administrador</option>
              </select>
            </td>
            <td>
              <select className="input mt-0 w-auto" aria-label={`Asignar plan a ${u.email}`} value="" onChange={(e) => {
                const plan = e.target.value
                if (plan && window.confirm(`¿Asignar el plan ${plan} a ${u.email} sin cobro?`)) {
                  run(async () => { await api(`/admin/users/${u.id}/grant`, { body: { plan, months: 1 } }); await load() }, 'Plan asignado.')
                }
              }}>
                <option value="">Elegir…</option>
                {plans.data?.plans.map((p) => <option key={p.code} value={p.code}>{p.name}</option>)}
              </select>
            </td>
            <td className="whitespace-nowrap">
              <button className="link mr-3 cursor-pointer" onClick={() => patch(u.id, { is_active: !u.is_active })}>
                {u.is_active ? 'Desactivar' : 'Activar'}
              </button>
              {!u.verified && <button className="link cursor-pointer" onClick={() => patch(u.id, { verified: true })}>Verificar</button>}
            </td>
          </tr>
        ))}
      </Table>
      {data && <Pager page={data.page} size={data.size} total={data.total} onPage={setPage} />}
    </>
  )
}

function PlanEditor({ plan, features, run, reload }: { plan: Plan | null; features: string[]; run: Run; reload: () => Promise<void> }) {
  const submit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const form = e.currentTarget
    const data = new FormData(form)
    const optional = (k: string) => (String(data.get(k)).trim() === '' ? null : Number(data.get(k)))
    const body = {
      name: data.get('name'), price_cents: Math.round(Number(data.get('price')) * 100), period: data.get('period'),
      code_limit: optional('code_limit'), max_batch: Number(data.get('max_batch')), history_days: optional('history_days'),
      features: data.getAll('features'), active: data.get('active') === 'on',
    }
    run(async () => {
      if (plan) await api(`/admin/plans/${plan.code}`, { method: 'PUT', body })
      else {
        await api('/admin/plans', { body: { ...body, code: data.get('code') } })
        form.reset()
      }
      await reload()
    }, 'Plan guardado.')
  }
  return (
    <form className="sheet space-y-3" onSubmit={submit}>
      <h2 className="text-xl font-bold">{plan ? `${plan.name} (${plan.code})` : 'Nuevo plan'}</h2>
      <div className="grid gap-3 md:grid-cols-4">
        {!plan && <Field label="Código interno"><input name="code" className="input" required pattern="[a-z0-9_\-]{2,30}" /></Field>}
        <Field label="Nombre"><input name="name" className="input" required defaultValue={plan?.name} /></Field>
        <Field label="Precio (S/)"><input name="price" type="number" step="0.01" min={0} className="input" required defaultValue={plan ? plan.price_cents / 100 : ''} /></Field>
        <Field label="Periodo">
          <select name="period" className="input" defaultValue={plan?.period ?? 'month'}>
            <option value="month">Mensual</option><option value="year">Anual</option><option value="never">Sin reinicio</option>
          </select>
        </Field>
        <Field label="Límite de códigos" hint="Vacío: ilimitado."><input name="code_limit" type="number" min={0} className="input" defaultValue={plan?.code_limit ?? ''} /></Field>
        <Field label="Máximo por lote"><input name="max_batch" type="number" min={1} max={50000} className="input" required defaultValue={plan?.max_batch ?? 100} /></Field>
        <Field label="Días de historial" hint="Vacío: sin límite."><input name="history_days" type="number" min={1} className="input" defaultValue={plan?.history_days ?? ''} /></Field>
      </div>
      <fieldset className="flex flex-wrap gap-x-4 gap-y-1 text-sm">
        <legend className="mb-1 font-semibold">Funciones</legend>
        {features.map((f) => (
          <label key={f} className="flex gap-1.5">
            <input type="checkbox" name="features" value={f} defaultChecked={plan?.features.includes(f)} />{FEATURE_NAMES[f] ?? f}
          </label>
        ))}
      </fieldset>
      <label className="flex gap-2 text-sm"><input type="checkbox" name="active" defaultChecked={plan?.active ?? true} />Visible y a la venta</label>
      <button className="btn">{plan ? 'Guardar plan' : 'Crear plan'}</button>
    </form>
  )
}

function Plans({ run }: { run: Run }) {
  const { data, error, load } = useAdmin<{ plans: Plan[]; features: string[] }>('/plans')
  if (!data) return <p className="text-sm text-muted">{error || 'Cargando…'}</p>
  return (
    <>
      {data.plans.map((p) => <PlanEditor key={p.code} plan={p} features={data.features} run={run} reload={load} />)}
      <PlanEditor plan={null} features={data.features} run={run} reload={load} />
    </>
  )
}

type Sub = { id: number; email: string; plan: string; status: string; period_end: string | null; cancel_at_period_end: boolean }

function Subscriptions() {
  const [page, setPage] = useState(1)
  const { data, error } = useAdmin<Page<Sub>>(`/subscriptions?page=${page}`)
  const names: Record<string, string> = { active: 'Activa', canceled: 'Cancelada', expired: 'Vencida' }
  return (
    <>
      {error && <Notice>{error}</Notice>}
      <Table head={['Usuario', 'Plan', 'Estado', 'Vence']}>
        {data?.items.map((s) => (
          <tr key={s.id}>
            <td>{s.email}</td><td>{s.plan}</td>
            <td>{names[s.status] ?? s.status}{s.cancel_at_period_end && ' (no renueva)'}</td><td>{date(s.period_end)}</td>
          </tr>
        ))}
      </Table>
      {data && <Pager page={data.page} size={data.size} total={data.total} onPage={setPage} />}
    </>
  )
}

function Payments({ run }: { run: Run }) {
  const [page, setPage] = useState(1)
  const { data, error, load } = useAdmin<Page<Payment>>(`/payments?page=${page}`)
  const names = { pending: 'Pendiente', paid: 'Pagado', failed: 'Rechazado' }
  return (
    <>
      {error && <Notice>{error}</Notice>}
      <Table head={['Fecha', 'Usuario', 'Plan', 'Importe', 'Proveedor', 'Estado', '']}>
        {data?.items.map((p) => (
          <tr key={p.id}>
            <td>{dateTime(p.created_at)}</td><td>{p.email}</td><td>{p.plan}</td><td>{money(p.amount_cents)}</td>
            <td>{p.provider}</td><td>{names[p.status]}</td>
            <td>
              {p.status === 'pending' && p.provider === 'manual' && (
                <button className="btn btn-sm" onClick={() => window.confirm(`¿Confirmas que recibiste ${money(p.amount_cents)} de ${p.email}?`)
                  && run(async () => { await api(`/admin/payments/${p.id}/confirm`, { method: 'POST' }); await load() }, 'Pago confirmado.')}>
                  Confirmar pago
                </button>
              )}
            </td>
          </tr>
        ))}
      </Table>
      {data && <Pager page={data.page} size={data.size} total={data.total} onPage={setPage} />}
    </>
  )
}

type Params = {
  disabled_formats: string[]; fair_use_daily: number; warn_percent: number; payment_instructions: string
  formats: { key: string; name: string }[]
}

function Parameters({ run }: { run: Run }) {
  const { data, error } = useAdmin<Params>('/settings')
  if (!data) return <p className="text-sm text-muted">{error || 'Cargando…'}</p>
  return (
    <form className="sheet space-y-4" onSubmit={(e) => {
      e.preventDefault()
      const form = new FormData(e.currentTarget)
      const enabled = form.getAll('format')
      run(() => api('/admin/settings', {
        method: 'PUT',
        body: {
          disabled_formats: data.formats.map((f) => f.key).filter((k) => !enabled.includes(k)),
          fair_use_daily: Number(form.get('fair_use_daily')), warn_percent: Number(form.get('warn_percent')),
          payment_instructions: form.get('payment_instructions'),
        },
      }), 'Parámetros guardados.')
    }}>
      <fieldset className="flex flex-wrap gap-x-5 gap-y-1 text-sm">
        <legend className="mb-1 font-semibold">Formatos habilitados</legend>
        {data.formats.map((f) => (
          <label key={f.key} className="flex gap-1.5">
            <input type="checkbox" name="format" value={f.key} defaultChecked={!data.disabled_formats.includes(f.key)} />{f.name}
          </label>
        ))}
      </fieldset>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Tope de uso razonable (códigos en 24 horas)" hint="También para planes ilimitados.">
          <input name="fair_use_daily" type="number" min={100} className="input" defaultValue={data.fair_use_daily} required />
        </Field>
        <Field label="Avisar al llegar al (% del límite)">
          <input name="warn_percent" type="number" min={1} max={100} className="input" defaultValue={data.warn_percent} required />
        </Field>
      </div>
      <Field label="Instrucciones de pago" hint="Se muestran en los pagos pendientes del proveedor manual.">
        <textarea name="payment_instructions" rows={3} maxLength={1000} className="input" defaultValue={data.payment_instructions} />
      </Field>
      <button className="btn">Guardar parámetros</button>
    </form>
  )
}

type Log = { id: number; email: string | null; action: string; detail: object; ip: string; created_at: string }

function Audit() {
  const [page, setPage] = useState(1)
  const { data, error } = useAdmin<Page<Log>>(`/audit?page=${page}`)
  return (
    <>
      {error && <Notice>{error}</Notice>}
      <Table head={['Fecha', 'Usuario', 'Operación', 'Detalle', 'IP']}>
        {data?.items.map((r) => (
          <tr key={r.id}>
            <td className="whitespace-nowrap">{dateTime(r.created_at)}</td><td>{r.email}</td><td>{r.action}</td>
            <td className="max-w-md truncate font-mono text-xs">{JSON.stringify(r.detail)}</td><td>{r.ip}</td>
          </tr>
        ))}
      </Table>
      {data && <Pager page={data.page} size={data.size} total={data.total} onPage={setPage} />}
    </>
  )
}

export default function Admin() {
  const { user } = usePanel()
  const [tab, setTab] = useState<Tab>('stats')
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)

  const run: Run = async (action, ok) => {
    setMessage(null)
    try {
      await action()
      setMessage({ kind: 'ok', text: ok })
    } catch (e) {
      setMessage({ kind: 'error', text: (e as Error).message })
    }
  }

  if (user.role !== 'admin') return <Notice>No tienes permiso para esta sección.</Notice>
  return (
    <>
      <Title>Administración</Title>
      <div role="tablist" aria-label="Secciones" className="flex flex-wrap gap-2">
        {TABS.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={tab === key} onClick={() => { setTab(key); setMessage(null) }}
            className={`btn btn-sm ${tab === key ? '' : 'btn-ghost'}`}>{label}</button>
        ))}
      </div>
      {message && <Notice kind={message.kind}>{message.text}</Notice>}
      {tab === 'stats' && <Statistics />}
      {tab === 'users' && <Users run={run} />}
      {tab === 'plans' && <Plans run={run} />}
      {tab === 'subscriptions' && <Subscriptions />}
      {tab === 'payments' && <Payments run={run} />}
      {tab === 'settings' && <Parameters run={run} />}
      {tab === 'audit' && <Audit />}
    </>
  )
}
