'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { date, dateTime, money, number, periodName, type Payment, type Plan } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import { FEATURE_NAMES } from '@/components/PlanList'
import { Meter, Notice, Title } from '@/components/ui'

type Info = {
  plan: Plan; sandbox: boolean; payments: Payment[]
  subscription: { status: string; period_end: string; cancel_at_period_end: boolean } | null
}

const STATUS = { pending: 'Pendiente', paid: 'Pagado', failed: 'Rechazado' }

export default function Billing() {
  const { usage, refresh } = usePanel()
  const [info, setInfo] = useState<Info | null>(null)
  const [plans, setPlans] = useState<Plan[]>([])
  const [error, setError] = useState('')

  const load = useCallback(async () => {
    const [i, p] = await Promise.all([api<Info>('/subscriptions'), api<Plan[]>('/plans')])
    setInfo(i)
    setPlans(p)
  }, [])
  useEffect(() => { load().catch((e) => setError(e.message)) }, [load])

  async function act(path: string, body?: object) {
    setError('')
    try {
      await api(path, { method: 'POST', body })
      await Promise.all([load(), refresh()])
    } catch (e) {
      setError((e as Error).message)
    }
  }

  if (!info) return error ? <Notice>{error}</Notice> : <p className="text-sm text-muted">Cargando…</p>
  const sub = info.subscription
  const pending = info.payments.filter((p) => p.status === 'pending')

  return (
    <>
      <Title>Mi suscripción</Title>
      {error && <Notice>{error}</Notice>}
      <section className="sheet grid gap-5 md:grid-cols-2">
        <div>
          <p className="text-2xl font-bold">Plan {info.plan.name}</p>
          <p className="mt-1 text-sm text-muted">
            {sub
              ? sub.cancel_at_period_end
                ? `Cancelada: se mantiene hasta el ${date(sub.period_end)}.`
                : `Vence el ${date(sub.period_end)}. La renovación no es automática.`
              : 'Sin suscripción de pago.'}
          </p>
          {sub && !sub.cancel_at_period_end && (
            <button className="link mt-2 cursor-pointer text-sm"
              onClick={() => window.confirm('¿Cancelar la suscripción al final del periodo?') && act('/subscriptions/cancel')}>
              Cancelar suscripción
            </button>
          )}
        </div>
        <Meter used={usage.used} limit={usage.plan.code_limit} />
      </section>

      {pending.map((p) => (
        <Notice key={p.id} kind="warn">
          <p><strong>Pago pendiente: {p.plan}, {money(p.amount_cents)}.</strong> {p.instructions}</p>
          {info.sandbox && p.provider === 'sandbox' && (
            <div className="mt-2 flex gap-2">
              <button className="btn btn-sm" onClick={() => act(`/subscriptions/sandbox/${p.id}`, { result: 'paid' })}>Simular pago aprobado</button>
              <button className="btn btn-ghost btn-sm" onClick={() => act(`/subscriptions/sandbox/${p.id}`, { result: 'failed' })}>Simular rechazo</button>
            </div>
          )}
        </Notice>
      ))}

      <section className="sheet overflow-x-auto">
        <table className="data">
          <thead><tr><th>Plan</th><th>Precio</th><th>Códigos</th><th>Incluye</th><th></th></tr></thead>
          <tbody>
            {plans.map((p) => (
              <tr key={p.code}>
                <td className="font-semibold">{p.name}</td>
                <td className="whitespace-nowrap">{money(p.price_cents)} {p.price_cents ? periodName[p.period] : ''}</td>
                <td>{p.code_limit === null ? 'Ilimitados' : number(p.code_limit)}</td>
                <td className="text-muted">{p.features.map((f) => FEATURE_NAMES[f] ?? f).join(', ')}</td>
                <td>
                  {p.price_cents > 0 && (
                    <button className="btn btn-sm whitespace-nowrap" onClick={() => act('/subscriptions', { plan: p.code })}>
                      {p.code === info.plan.code ? 'Renovar' : 'Contratar'}
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="sheet overflow-x-auto">
        <h2 className="mb-3 text-xl font-bold">Pagos</h2>
        {info.payments.length === 0 ? <p className="text-sm text-muted">No hay pagos registrados.</p> : (
          <table className="data">
            <thead><tr><th>Fecha</th><th>Plan</th><th>Importe</th><th>Estado</th></tr></thead>
            <tbody>
              {info.payments.map((p) => (
                <tr key={p.id}><td>{dateTime(p.created_at)}</td><td>{p.plan}</td><td>{money(p.amount_cents)}</td><td>{STATUS[p.status]}</td></tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}
