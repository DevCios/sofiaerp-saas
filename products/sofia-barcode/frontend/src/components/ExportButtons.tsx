'use client'

import { useState } from 'react'
import Link from 'next/link'
import { download } from '@/lib/api'
import { number } from '@/lib/types'
import { usePanel } from './PanelShell'
import { Notice } from './ui'

const ZIP_MAX = 2000

/** Exporta una generación o una selección de códigos. Volver a descargar no consume. */
export default function ExportButtons({ generationId, ids, total }: { generationId?: number; ids?: number[]; total: number }) {
  const { has } = usePanel()
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const [part, setPart] = useState(0)
  const source = generationId ? { generation_id: generationId } : { ids: ids ?? [] }
  const parts = Math.max(1, Math.ceil(total / ZIP_MAX))

  async function run(key: string, body: object, name: string) {
    setBusy(key)
    setError('')
    try {
      await download('/barcodes/export', { ...source, ...body }, name)
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusy('')
    }
  }

  const labels = () => {
    sessionStorage.setItem('etiquetas', JSON.stringify(source))
  }

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        {(['png', 'svg'] as const).filter(has).map((image) => (
          <button key={image} className="btn btn-ghost" disabled={!!busy}
            onClick={() => run(image, { type: 'zip', image, offset: part * ZIP_MAX, limit: ZIP_MAX }, `codigos-${image}.zip`)}>
            {busy === image ? 'Preparando…' : `ZIP ${image.toUpperCase()}`}
          </button>
        ))}
        {has('excel') && (
          <button className="btn btn-ghost" disabled={!!busy} onClick={() => run('xlsx', { type: 'xlsx' }, 'codigos.xlsx')}>
            {busy === 'xlsx' ? 'Preparando…' : 'Excel'}
          </button>
        )}
        {has('pdf') && <Link className="btn btn-ghost" href="/panel/etiquetas" onClick={labels}>Etiquetas PDF</Link>}
        {parts > 1 && (
          <label className="flex items-center gap-2 text-sm">
            ZIP por partes
            <select className="input mt-0 w-auto" value={part} onChange={(e) => setPart(Number(e.target.value))}>
              {Array.from({ length: parts }, (_, i) => (
                <option key={i} value={i}>
                  {number(i * ZIP_MAX + 1)} a {number(Math.min(total, (i + 1) * ZIP_MAX))}
                </option>
              ))}
            </select>
          </label>
        )}
      </div>
      {!has('pdf') && (
        <p className="text-xs text-muted">
          PDF y Excel están desde el plan Emprendedor. <Link className="link" href="/panel/suscripcion">Ver planes</Link>
        </p>
      )}
      {error && <Notice>{error}</Notice>}
    </div>
  )
}
