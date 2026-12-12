'use client'

import { useState } from 'react'
import { api } from '@/lib/api'
import { number } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import ExportButtons from '@/components/ExportButtons'
import { Field, Notice, Title } from '@/components/ui'

type Method = 'formula' | 'range' | 'list' | 'import'
type Preview = {
  total: number; new: number; already_owned: number; repeated_in_batch: number; error_count: number
  errors: { row: number; value: string; message: string }[]; remaining: number | null; max_batch: number
  enough: boolean; sample: { code: string; correlative: number | null; label: string }[]
}
type Done = { generation_id: number; total: number; new: number; already_owned: number }

const TABS: [Method, string][] = [
  ['formula', 'Fórmula F1 × F2'], ['range', 'Rango correlativo'], ['list', 'Pegar lista'], ['import', 'Importar Excel'],
]

export default function Bulk() {
  const { formats, usage, refresh } = usePanel()
  const [method, setMethod] = useState<Method>('formula')
  const [format, setFormat] = useState('ean13')
  const [preview, setPreview] = useState<Preview | null>(null)
  const [done, setDone] = useState<Done | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [form, setForm] = useState<HTMLFormElement | null>(null)
  const current = method === 'formula' ? 'ean13' : format

  const reset = () => { setPreview(null); setDone(null); setError('') }

  async function send(element: HTMLFormElement, dry: boolean) {
    const data = new FormData(element)
    const text = (k: string) => String(data.get(k) ?? '').trim()
    const int = (k: string) => (text(k) ? Number(text(k)) : null)
    if (method === 'import') {
      const body = new FormData()
      body.set('file', data.get('file') as File)
      body.set('format', current)
      body.set('dry_run', String(dry))
      return api('/barcodes/bulk/import', { form: body })
    }
    return api('/barcodes/bulk', {
      body: {
        method, format: current, dry_run: dry,
        values: method === 'list' ? text('values').split(/\r?\n/) : [],
        start: int('start') ?? 1, end: int('end'), quantity: int('quantity'), prefix: text('prefix'),
        pad: int('pad') ?? 0, factor: int('factor'),
        auto_adjust: data.get('strict') !== 'on', pad_zeros: data.get('pad_zeros') === 'on',
      },
    })
  }

  async function run(dry: boolean) {
    if (!form?.reportValidity()) return
    setBusy(true)
    setError('')
    setDone(null)
    try {
      const result = await send(form, dry)
      if (dry) setPreview(result as Preview)
      else {
        setDone(result as Done)
        setPreview(null)
        await refresh()
      }
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <>
      <Title note={`Hasta ${number(usage.plan.max_batch)} códigos por lote en tu plan. Primero previsualiza: no descuenta.`}>
        Generación masiva
      </Title>

      <div role="tablist" aria-label="Método" className="flex flex-wrap gap-2">
        {TABS.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={method === key} onClick={() => { setMethod(key); reset() }}
            className={`btn ${method === key ? '' : 'btn-ghost'}`}>{label}</button>
        ))}
      </div>

      <form ref={setForm} key={method} className="sheet space-y-4" onChange={reset}
        onSubmit={(e) => { e.preventDefault(); run(true) }}>
        <div className="grid gap-4 md:grid-cols-3">
          {method !== 'formula' && (
            <Field label="Formato">
              <select className="input" value={format} onChange={(e) => setFormat(e.target.value)}>
                {formats.filter((f) => f.enabled).map((f) => <option key={f.key} value={f.key}>{f.name}</option>)}
              </select>
            </Field>
          )}
          {(method === 'formula' || method === 'range') && (
            <>
              <Field label={method === 'formula' ? 'Correlativo inicial (F1)' : 'Número inicial'}>
                <input name="start" type="number" min={method === 'formula' ? 1 : 0} defaultValue={1} required className="input" />
              </Field>
              <Field label="Cantidad de códigos">
                <input name="quantity" type="number" min={1} max={usage.plan.max_batch} defaultValue={10} className="input" />
              </Field>
              <Field label="Correlativo final (opcional)" hint="Si lo indicas, reemplaza a la cantidad.">
                <input name="end" type="number" min={0} className="input" />
              </Field>
              <Field label="Prefijo (opcional)" hint={method === 'formula' ? 'Ocupa parte de los 12 dígitos.' : undefined}>
                <input name="prefix" className="input font-mono" maxLength={40} />
              </Field>
            </>
          )}
          {method === 'formula' && (
            <Field label="Factor o base (F2)">
              <input name="factor" type="number" min={1} max={999999999999999} defaultValue={300002222222} required
                className="input font-mono" />
            </Field>
          )}
          {method === 'range' && (
            <Field label="Rellenar con ceros hasta" hint="Ancho total del número, sin el prefijo.">
              <input name="pad" type="number" min={0} max={40} defaultValue={0} className="input" />
            </Field>
          )}
        </div>
        {method === 'formula' && (
          <fieldset className="space-y-1 text-sm">
            <legend className="sr-only">Ajustes de la fórmula</legend>
            <label className="flex gap-2">
              <input type="checkbox" name="strict" />
              Modo estricto: detenerse si F1 × F2 supera 12 dígitos (sin ajustar el factor)
            </label>
            <label className="flex gap-2">
              <input type="checkbox" name="pad_zeros" />
              Completar con ceros a la izquierda si tiene menos de 12 dígitos
            </label>
          </fieldset>
        )}
        {method === 'list' && (
          <Field label="Un código por línea">
            <textarea name="values" rows={8} required className="input font-mono" />
          </Field>
        )}
        {method === 'import' && (
          <Field label="Archivo .xlsx" hint="Columna A: código. Columna B (opcional): nombre del producto. Máximo 5 MB.">
            <input name="file" type="file" accept=".xlsx" required className="input" />
          </Field>
        )}
        <button className="btn" disabled={busy}>{busy && !preview ? 'Revisando…' : 'Previsualizar'}</button>
      </form>

      {error && <Notice>{error}</Notice>}

      {preview && (
        <section className="sheet space-y-4" aria-live="polite">
          <h2 className="text-xl font-bold">Antes de generar</h2>
          <p className="text-sm">
            <strong>{number(preview.new)}</strong> nuevos, {number(preview.already_owned)} que ya tienes,{' '}
            {number(preview.repeated_in_batch)} repetidos en la lista y {number(preview.error_count)} con error.
            {preview.remaining !== null && ` Te quedan ${number(preview.remaining)} códigos.`}
          </p>
          {preview.errors.length > 0 && (
            <Notice>
              <ul>{preview.errors.slice(0, 8).map((e) => <li key={e.row}>Fila {e.row} ({e.value}): {e.message}</li>)}</ul>
              Corrige las filas con error para poder generar.
            </Notice>
          )}
          {!preview.enough && <Notice kind="warn">Tu saldo no alcanza para este lote.</Notice>}
          {preview.sample.length > 0 && (
            <div className="overflow-x-auto">
              <table className="data">
                <thead><tr><th>Correlativo</th><th>Código</th><th>Etiqueta</th></tr></thead>
                <tbody>
                  {preview.sample.map((s) => (
                    <tr key={s.code}><td>{s.correlative}</td><td className="font-mono">{s.code}</td><td>{s.label}</td></tr>
                  ))}
                </tbody>
              </table>
              {preview.total > preview.sample.length && (
                <p className="mt-2 text-xs text-muted">Se muestran los primeros {preview.sample.length} de {number(preview.total)}.</p>
              )}
            </div>
          )}
          <button className="btn" onClick={() => run(false)}
            disabled={busy || !preview.enough || preview.error_count > 0 || preview.total === 0 || preview.total > preview.max_batch}>
            {busy ? 'Generando…' : `Generar ${number(preview.total)} códigos`}
          </button>
          {preview.total > preview.max_batch && (
            <p className="text-sm text-red-800">Supera el máximo por lote de tu plan ({number(preview.max_batch)}).</p>
          )}
        </section>
      )}

      {done && (
        <section className="sheet space-y-3" aria-live="polite">
          <Notice kind="ok">
            Listo: {number(done.total)} códigos. Se descontaron {number(done.new)} y {number(done.already_owned)} ya los tenías.
          </Notice>
          <ExportButtons generationId={done.generation_id} total={done.total} />
        </section>
      )}
    </>
  )
}
