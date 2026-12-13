'use client'

import { useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { DEFAULT_OPTIONS, type Item } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import ImageOptions from '@/components/ImageOptions'
import { Field, Notice, Title } from '@/components/ui'

type Result = { new: number; items: Item[]; remaining: number | null }

export default function Generate() {
  const { formats, refresh, has } = usePanel()
  const enabled = formats.filter((f) => f.enabled)
  const [format, setFormat] = useState(enabled[0]?.key ?? 'ean13')
  const [value, setValue] = useState('')
  const [label, setLabel] = useState('')
  const [options, setOptions] = useState(DEFAULT_OPTIONS)
  const [preview, setPreview] = useState<{ code: string; image: string } | null>(null)
  const [hint, setHint] = useState('')
  const [result, setResult] = useState<Result | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const info = formats.find((f) => f.key === format)

  useEffect(() => {
    setResult(null)
    setError('')
    if (!value.trim()) { setPreview(null); setHint(''); return }
    let current = true
    const timer = setTimeout(() => {
      api<{ code: string; image: string }>('/barcodes/preview', { body: { format, value, options } })
        .then((p) => { if (current) { setPreview(p); setHint('') } })
        .catch((e) => { if (current) { setPreview(null); setHint(e.message) } })
    }, 400)
    return () => { current = false; clearTimeout(timer) }
  }, [format, value, options])

  async function submit(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      setResult(await api<Result>('/barcodes', { body: { format, value, label } }))
      await refresh()
    } catch (err) {
      setError((err as Error).message)
    } finally {
      setBusy(false)
    }
  }

  const item = result?.items[0]
  const query = `options=${encodeURIComponent(JSON.stringify(options))}`

  return (
    <>
      <Title note="La vista previa no descuenta. Se descuenta una unidad al generar un código nuevo.">Código con imagen</Title>
      <div className="grid gap-5 xl:grid-cols-2">
        <form onSubmit={submit} className="sheet space-y-4">
          <Field label="Formato">
            <select className="input" value={format} onChange={(e) => setFormat(e.target.value)}>
              {enabled.map((f) => <option key={f.key} value={f.key}>{f.name}</option>)}
            </select>
          </Field>
          <Field label="Número o texto" hint={info?.hint}>
            <input className="input font-mono" value={value} onChange={(e) => setValue(e.target.value)} required maxLength={64} />
          </Field>
          <Field label="Etiqueta o producto (opcional)">
            <input className="input" value={label} onChange={(e) => setLabel(e.target.value)} maxLength={120} />
          </Field>
          <ImageOptions value={options} onChange={setOptions} />
          {info?.gs1 && (
            <p className="text-xs text-muted">
              Para vender en comercios, este número debe estar asignado a tu empresa por GS1.
            </p>
          )}
          {error && <Notice>{error}</Notice>}
          <button className="btn" disabled={busy || !preview}>{busy ? 'Generando…' : 'Generar código'}</button>
        </form>

        <section className="sheet" aria-live="polite">
          <h2 className="mb-3 text-xl font-bold">{item ? 'Tu código' : 'Vista previa'}</h2>
          {item ? (
            <>
              <img src={`/api/v1/barcodes/${item.id}/image?type=svg&${query}`} alt={`Código ${item.code}`}
                className="mx-auto max-h-64 max-w-full" />
              <p className="mt-2 text-center font-mono text-lg">{item.code}</p>
              <p className="mt-2 text-center text-sm text-muted">
                {result!.new ? 'Guardado. Se descontó 1 unidad.' : 'Ya lo tenías: no se descontó nada.'}
              </p>
              <div className="mt-4 flex flex-wrap justify-center gap-2">
                {(['png', 'svg', 'pdf'] as const).filter(has).map((type) => (
                  <a key={type} className="btn btn-ghost" href={`/api/v1/barcodes/${item.id}/download?type=${type}&${query}`}>
                    Descargar {type.toUpperCase()}
                  </a>
                ))}
              </div>
            </>
          ) : preview ? (
            <>
              <img src={preview.image} alt={`Muestra del código ${preview.code}`} className="mx-auto max-h-64 max-w-full" />
              <p className="mt-2 text-center font-mono">{preview.code}</p>
              <p className="mt-1 text-center text-xs text-muted">Muestra no legible. Genera el código para descargarlo.</p>
            </>
          ) : (
            <p className="text-sm text-muted">{hint || 'Escribe un número para ver cómo quedará.'}</p>
          )}
        </section>
      </div>
    </>
  )
}
