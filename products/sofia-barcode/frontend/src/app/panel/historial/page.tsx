'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import { dateTime, number, type Page } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import ExportButtons from '@/components/ExportButtons'
import { Notice, Pager, Title } from '@/components/ui'

type Generation = { id: number; method: string; format: string; total: number; new_units: number; created_at: string }

const METHODS: Record<string, string> = {
  single: 'Individual', list: 'Lista', range: 'Rango', formula: 'Fórmula', import: 'Excel',
}

export default function History() {
  const { has, usage } = usePanel()
  const [data, setData] = useState<Page<Generation> | null>(null)
  const [page, setPage] = useState(1)
  const [open, setOpen] = useState<number | null>(null)
  const [error, setError] = useState('')
  const allowed = has('history')

  useEffect(() => {
    if (allowed) api<Page<Generation>>(`/barcodes/history?page=${page}`).then(setData).catch((e) => setError(e.message))
  }, [page, allowed])

  return (
    <>
      <Title note={usage.plan.history_days ? `Tu plan conserva ${usage.plan.history_days} días de historial.` : undefined}>
        Historial
      </Title>
      {error && <Notice>{error}</Notice>}
      {allowed ? (
        <section className="sheet overflow-x-auto">
          <h2 className="mb-3 text-xl font-bold">Generaciones</h2>
          {data?.total === 0 ? <p className="text-sm text-muted">Aún no hay generaciones.</p> : (
            <table className="data">
              <thead><tr><th>Fecha</th><th>Método</th><th>Formato</th><th>Códigos</th><th>Descontados</th><th></th></tr></thead>
              <tbody>
                {data?.items.map((g) => (
                  <tr key={g.id}>
                    <td className="whitespace-nowrap">{dateTime(g.created_at)}</td>
                    <td>{METHODS[g.method] ?? g.method}</td>
                    <td>{g.format.toUpperCase()}</td>
                    <td>{number(g.total)}</td>
                    <td>{number(g.new_units)}</td>
                    <td>
                      <Link className="link mr-3" href={`/panel/codigos?generacion=${g.id}`}>Ver códigos</Link>
                      {g.method === 'formula' && (
                        <Link className="link mr-3" href={`/panel/numeros?generacion=${g.id}`}>Ver cálculo</Link>
                      )}
                      <button className="link cursor-pointer" onClick={() => setOpen(open === g.id ? null : g.id)}>Exportar</button>
                      {open === g.id && <div className="mt-2"><ExportButtons generationId={g.id} total={g.total} /></div>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {data && <Pager page={data.page} size={data.size} total={data.total} onPage={setPage} />}
        </section>
      ) : (
        <Notice kind="info">
          El historial de generaciones está desde el plan Emprendedor. <Link className="link" href="/panel/suscripcion">Ver planes</Link>
        </Notice>
      )}

      <section className="sheet overflow-x-auto">
        <h2 className="mb-3 text-xl font-bold">Consumo</h2>
        {usage.history.length === 0 ? <p className="text-sm text-muted">Sin consumo todavía.</p> : (
          <table className="data">
            <thead><tr><th>Fecha</th><th>Unidades</th></tr></thead>
            <tbody>
              {usage.history.map((h, i) => <tr key={i}><td>{dateTime(h.created_at)}</td><td>{number(h.units)}</td></tr>)}
            </tbody>
          </table>
        )}
      </section>
    </>
  )
}
