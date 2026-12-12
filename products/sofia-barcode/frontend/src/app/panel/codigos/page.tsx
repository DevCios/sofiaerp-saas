'use client'

import { useEffect, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import { dateTime, type Item, type Page } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import ExportButtons from '@/components/ExportButtons'
import { Notice, Pager, Title } from '@/components/ui'

export default function Codes() {
  const { formats, has } = usePanel()
  const [data, setData] = useState<Page<Item> | null>(null)
  const [page, setPage] = useState(1)
  const [q, setQ] = useState('')
  const [format, setFormat] = useState('')
  const [generation, setGeneration] = useState<string | null>(null)
  const [ready, setReady] = useState(false)
  const [selected, setSelected] = useState<number[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    setGeneration(new URLSearchParams(window.location.search).get('generacion'))
    setReady(true)
  }, [])

  useEffect(() => {
    if (!ready) return
    const params = new URLSearchParams({ page: String(page), size: '25', q, format })
    if (generation) params.set('generation_id', generation)
    let current = true
    api<Page<Item>>(`/barcodes?${params}`)
      .then((d) => { if (current) setData(d) })
      .catch((e) => setError(e.message))
    return () => { current = false }
  }, [ready, page, q, format, generation])

  const toggle = (id: number) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]))
  const pageIds = data?.items.map((i) => i.id) ?? []
  const allChecked = pageIds.length > 0 && pageIds.every((id) => selected.includes(id))

  return (
    <>
      <Title note="Descargar de nuevo no descuenta unidades.">Mis códigos</Title>
      <div className="flex flex-wrap gap-3">
        <input className="input mt-0 max-w-xs" placeholder="Buscar código o etiqueta" aria-label="Buscar" value={q}
          onChange={(e) => { setQ(e.target.value); setPage(1) }} />
        <select className="input mt-0 w-auto" aria-label="Formato" value={format}
          onChange={(e) => { setFormat(e.target.value); setPage(1) }}>
          <option value="">Todos los formatos</option>
          {formats.map((f) => <option key={f.key} value={f.key}>{f.name}</option>)}
        </select>
        {generation && (
          <button className="btn btn-ghost" onClick={() => { setGeneration(null); setPage(1) }}>Quitar filtro de generación</button>
        )}
      </div>

      {error && <Notice>{error}</Notice>}
      {selected.length > 0 && (
        <section className="sheet space-y-2">
          <p className="text-sm font-semibold">
            {selected.length} seleccionados{' '}
            <button className="link cursor-pointer" onClick={() => setSelected([])}>Quitar selección</button>
          </p>
          <ExportButtons ids={selected} total={selected.length} />
        </section>
      )}

      <section className="sheet overflow-x-auto">
        {data?.total === 0 ? (
          <p className="text-sm text-muted">No hay códigos con ese filtro. <Link className="link" href="/panel/generar">Generar código</Link></p>
        ) : (
          <table className="data">
            <thead>
              <tr>
                <th>
                  <input type="checkbox" aria-label="Seleccionar la página" checked={allChecked}
                    onChange={() => setSelected((s) => allChecked
                      ? s.filter((id) => !pageIds.includes(id)) : [...new Set([...s, ...pageIds])])} />
                </th>
                <th>Código</th><th>Formato</th><th>Etiqueta</th><th>Creado</th><th>Descargar</th>
              </tr>
            </thead>
            <tbody>
              {data?.items.map((i) => (
                <tr key={i.id}>
                  <td><input type="checkbox" aria-label={`Seleccionar ${i.code}`} checked={selected.includes(i.id)} onChange={() => toggle(i.id)} /></td>
                  <td className="font-mono">{i.code}</td>
                  <td>{i.format.toUpperCase()}</td>
                  <td>{i.label}</td>
                  <td className="whitespace-nowrap">{dateTime(i.created_at)}</td>
                  <td className="whitespace-nowrap">
                    {(['png', 'svg', 'pdf'] as const).filter(has).map((type) => (
                      <a key={type} className="link mr-3" href={`/api/v1/barcodes/${i.id}/download?type=${type}`}>{type.toUpperCase()}</a>
                    ))}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {data && <Pager page={data.page} size={data.size} total={data.total} onPage={setPage} />}
      </section>
    </>
  )
}
