'use client'

import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { number } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import Calculation from '@/components/Calculation'
import ExportButtons from '@/components/ExportButtons'
import { Field, Notice, Pager, Title } from '@/components/ui'

type Row = { f1: number; f2: number; p: string; n: number; code: string }
const SIZE = 50

/** P y F2 de un correlativo, con la regla de la hoja (solo para mostrar el ejemplo). */
function example(f1: number, factor: string, prefix: string) {
  if (!(f1 >= 1) || !/^[1-9]\d{0,14}$/.test(factor) || !/^\d{0,11}$/.test(prefix)) return null
  const room = 12 - prefix.length
  let f2 = BigInt(factor)
  while (String(BigInt(f1) * f2).length > room) f2 /= 10n
  const product = String(BigInt(f1) * f2)
  if (f2 === 0n || product.length < room) return null
  return { f1, f2: String(f2), p: prefix + product }
}

export default function Numbers() {
  const { usage, refresh } = usePanel()
  const [start, setStart] = useState('1')
  const [quantity, setQuantity] = useState('50')
  const [factor, setFactor] = useState('300002222222')
  const [prefix, setPrefix] = useState('')
  const [rows, setRows] = useState<Row[]>([])
  const [generation, setGeneration] = useState<number | null>(null)
  const [selected, setSelected] = useState<Row | null>(null)
  const [page, setPage] = useState(1)
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  async function show(id: number) {
    const data = await api<{ rows: Row[] }>(`/barcodes/generations/${id}/rows`)
    setRows(data.rows)
    setGeneration(id)
    setSelected(null)
    setPage(1)
  }

  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get('generacion'))
    if (id) show(id).catch((e) => setMessage({ kind: 'error', text: e.message }))
  }, [])

  async function generate(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setMessage(null)
    try {
      const done = await api<{ generation_id: number; total: number; new: number }>('/barcodes/bulk', {
        body: { method: 'formula', format: 'ean13', start: Number(start), quantity: Number(quantity), factor: Number(factor), prefix },
      })
      await show(done.generation_id)
      await refresh()
      setMessage({ kind: 'ok', text: `${number(done.total)} números generados. Se descontaron ${number(done.new)}.` })
    } catch (err) {
      setMessage({ kind: 'error', text: (err as Error).message })
    } finally {
      setBusy(false)
    }
  }

  async function copy() {
    const text = ['F1\tF2\tP\tN\tCODIGOS', ...rows.map((r) => `${r.f1}\t${r.f2}\t${r.p}\t${r.n}\t${r.code}`)].join('\n')
    try {
      await navigator.clipboard.writeText(text)
      setMessage({ kind: 'ok', text: 'Tabla copiada. Pégala en Excel o en tu sistema.' })
    } catch {
      setMessage({ kind: 'error', text: 'El navegador no permitió copiar.' })
    }
  }

  const sample = selected
    ? { f1: selected.f1, f2: String(selected.f2), p: selected.p }
    : rows.length
      ? { f1: rows[0].f1, f2: String(rows[0].f2), p: rows[0].p }
      : example(Number(start), factor, prefix)

  return (
    <>
      <Title note="Como en la hoja de SOFIA ERP: F1 es el correlativo, F2 el factor, P su producto, N el dígito verificador.">
        Generar números
      </Title>

      <form onSubmit={generate} className="sheet">
        <div className="grid gap-4 md:grid-cols-4">
          <Field label="Desde el correlativo (F1)">
            <input type="number" min={1} required className="input" value={start} onChange={(e) => setStart(e.target.value)} />
          </Field>
          <Field label="¿Cuántos números?" hint={`Máximo ${number(usage.plan.max_batch)} por vez.`}>
            <input type="number" min={1} max={usage.plan.max_batch} required className="input" value={quantity}
              onChange={(e) => setQuantity(e.target.value)} />
          </Field>
          <Field label="Factor o base (F2)">
            <input type="number" min={1} max={999999999999999} required className="input font-mono" value={factor}
              onChange={(e) => setFactor(e.target.value)} />
          </Field>
          <Field label="Prefijo (opcional)" hint="Por ejemplo 775. Ocupa parte de los 12 dígitos.">
            <input className="input font-mono" pattern="\d{0,11}" value={prefix} onChange={(e) => setPrefix(e.target.value)} />
          </Field>
        </div>
        <div className="mt-4 flex flex-wrap items-center gap-3">
          <button className="btn" disabled={busy}>{busy ? 'Generando…' : 'Generar números'}</button>
          <span className="text-sm text-muted">
            Cada número nuevo descuenta 1 de tu saldo{usage.remaining !== null && ` (te quedan ${number(usage.remaining)})`}.
          </span>
        </div>
      </form>

      {message && <Notice kind={message.kind}>{message.text}</Notice>}

      {rows.length > 0 && (
        <section className="sheet space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <button className="btn" onClick={copy}>Copiar tabla</button>
            {generation && <ExportButtons generationId={generation} total={rows.length} />}
          </div>
          <div className="overflow-x-auto">
            <table className="data font-mono">
              <thead><tr><th>F1</th><th>F2</th><th>P</th><th>N</th><th>CODIGOS</th><th></th></tr></thead>
              <tbody>
                {rows.slice((page - 1) * SIZE, page * SIZE).map((r) => (
                  <tr key={r.f1} className={selected?.f1 === r.f1 ? 'bg-bg' : undefined}>
                    <td>{r.f1}</td><td>{r.f2}</td><td>{r.p}</td><td>{r.n}</td><td className="font-semibold">{r.code}</td>
                    <td className="font-sans">
                      <button className="link cursor-pointer" onClick={() => {
                        setSelected(r)
                        document.getElementById('calculo')?.scrollIntoView({ behavior: 'smooth' })
                      }}>
                        Ver cálculo
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <Pager page={page} size={SIZE} total={rows.length} onPage={setPage} />
        </section>
      )}

      <section id="calculo">
        <h2 className="mb-3 text-xl font-bold">Cómo se hace{sample && `, con el correlativo ${sample.f1}`}</h2>
        {sample
          ? <Calculation {...sample} />
          : <Notice kind="info">Con ese factor y prefijo el producto no completa los 12 dígitos. Usa un factor mayor.</Notice>}
      </section>
    </>
  )
}
