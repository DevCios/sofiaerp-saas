'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import { money, number, periodName, type Plan } from '@/lib/types'

export const FEATURE_NAMES: Record<string, string> = {
  png: 'Descarga PNG', svg: 'Descarga SVG', pdf: 'Etiquetas en PDF', excel: 'Exportación a Excel',
  history: 'Historial de generaciones', templates: 'Plantillas de etiquetas',
  custom_templates: 'Plantillas propias', api: 'API para tus sistemas',
}

export default function PlanList() {
  const [plans, setPlans] = useState<Plan[]>([])
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    api<Plan[]>('/plans').then(setPlans).catch(() => setFailed(true))
  }, [])

  if (failed) return <p className="text-sm text-muted">No se pudieron cargar los planes. Recarga la página.</p>
  return (
    <ul className="divide-y divide-rule border-y border-rule">
      {plans.map((p) => (
        <li key={p.code} className="grid gap-3 py-6 md:grid-cols-[12rem_14rem_1fr_auto] md:items-center">
          <h3 className="text-2xl font-bold">{p.name}</h3>
          <p>
            <span className="font-mono text-2xl font-semibold">{money(p.price_cents)}</span>{' '}
            <span className="text-sm text-muted">{p.price_cents ? periodName[p.period] : ''}</span>
          </p>
          <p className="text-sm text-muted">
            <strong className="text-ink">
              {p.code_limit === null ? 'Códigos ilimitados' : `${number(p.code_limit)} códigos`}
            </strong>
            {p.code_limit !== null && p.period !== 'never' && (p.period === 'year' ? ' cada año' : ' cada mes')}.{' '}
            {p.features.map((f) => FEATURE_NAMES[f] ?? f).join(', ')}.
          </p>
          <Link href={`/registro?plan=${p.code}`} className={p.price_cents ? 'btn btn-ghost' : 'btn'}>
            {p.price_cents ? `Elegir ${p.name}` : 'Crear cuenta gratis'}
          </Link>
        </li>
      ))}
    </ul>
  )
}
