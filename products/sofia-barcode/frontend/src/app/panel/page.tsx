'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import { date, dateTime, number, type Item, type Page } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import { Meter, Notice, Title } from '@/components/ui'

export default function Dashboard() {
  const { usage, user } = usePanel()
  const [items, setItems] = useState<Item[] | null>(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api<Page<Item>>('/barcodes?size=8').then((p) => setItems(p.items)).catch((e) => setError(e.message))
  }, [])

  return (
    <>
      <Title>Hola, {user.full_name.split(' ')[0]}</Title>
      <div className="flex flex-wrap gap-3">
        <Link href="/panel/numeros" className="btn">Generar números</Link>
        <Link href="/panel/generar" className="btn btn-ghost">Código con imagen</Link>
        <Link href="/panel/masivo" className="btn btn-ghost">Generación masiva</Link>
      </div>

      <section className="sheet grid gap-6 md:grid-cols-[2fr_1fr_1fr_1fr]">
        <Meter used={usage.used} limit={usage.plan.code_limit} />
        <div>
          <p className="font-mono text-2xl font-semibold">{usage.remaining === null ? 'Sin límite' : number(usage.remaining)}</p>
          <p className="text-sm text-muted">Códigos restantes</p>
        </div>
        <div>
          <p className="font-mono text-2xl font-semibold">{number(usage.total_generated)}</p>
          <p className="text-sm text-muted">Generados en total</p>
        </div>
        <div>
          <p className="text-2xl font-semibold">{usage.plan.name}</p>
          <p className="text-sm text-muted">
            {usage.period_end ? `El consumo se reinicia el ${date(usage.period_end)}` : 'Plan actual'}
          </p>
        </div>
      </section>

      <section className="sheet">
        <h2 className="mb-3 text-xl font-bold">Últimos códigos</h2>
        {error && <Notice>{error}</Notice>}
        {items?.length === 0 && (
          <p className="text-sm text-muted">Todavía no tienes códigos. <Link className="link" href="/panel/generar">Genera el primero</Link>.</p>
        )}
        {!!items?.length && (
          <div className="overflow-x-auto">
            <table className="data">
              <thead><tr><th>Código</th><th>Formato</th><th>Etiqueta</th><th>Creado</th></tr></thead>
              <tbody>
                {items.map((i) => (
                  <tr key={i.id}>
                    <td className="font-mono">{i.code}</td><td>{i.format.toUpperCase()}</td>
                    <td>{i.label}</td><td>{dateTime(i.created_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  )
}
