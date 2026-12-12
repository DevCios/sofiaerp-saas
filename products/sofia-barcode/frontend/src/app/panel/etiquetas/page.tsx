'use client'

import { useCallback, useEffect, useState } from 'react'
import Link from 'next/link'
import { api, download } from '@/lib/api'
import { DEFAULT_OPTIONS, DEFAULT_SHEET, number, type Item, type Page, type SheetConfig } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import ImageOptions from '@/components/ImageOptions'
import { Field, Notice, Title } from '@/components/ui'

type Template = { id: number; name: string; system: boolean; sheet: SheetConfig; options: Partial<typeof DEFAULT_OPTIONS> }
type Source = { generation_id?: number; ids?: number[] }

const PAPERS = { a4: [210, 297], letter: [215.9, 279.4] } as const

export default function Labels() {
  const { has } = usePanel()
  const [templates, setTemplates] = useState<Template[]>([])
  const [templateId, setTemplateId] = useState('')
  const [sheet, setSheet] = useState(DEFAULT_SHEET)
  const [options, setOptions] = useState(DEFAULT_OPTIONS)
  const [source, setSource] = useState<Source | null>(null)
  const [codes, setCodes] = useState<Page<Item> | null>(null)
  const [name, setName] = useState('')
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [busy, setBusy] = useState(false)

  const fail = (e: Error) => setMessage({ kind: 'error', text: e.message })
  const loadTemplates = useCallback(() => api<Template[]>('/templates').then(setTemplates).catch(fail), [])

  useEffect(() => {
    if (!has('pdf')) return
    loadTemplates()
    let saved: Source = {}
    try { saved = JSON.parse(sessionStorage.getItem('etiquetas') ?? '{}') } catch { /* sin selección */ }
    setSource(saved)
  }, [has, loadTemplates])

  useEffect(() => {
    if (!source) return
    const query = source.generation_id ? `generation_id=${source.generation_id}&size=100` : 'size=100'
    api<Page<Item>>(`/barcodes?${query}`)
      .then((p) => {
        const chosen = source.ids?.length ? p.items.filter((i) => source.ids!.includes(i.id)) : p.items
        setCodes({ ...p, items: chosen, total: source.ids?.length ?? p.total })
      })
      .catch(fail)
  }, [source])

  if (!has('pdf')) {
    return (
      <>
        <Title>Diseñador de etiquetas</Title>
        <Notice kind="info">
          Las hojas de etiquetas en PDF están desde el plan Emprendedor.{' '}
          <Link className="link" href="/panel/suscripcion">Ver planes</Link>
        </Notice>
      </>
    )
  }

  const set = (patch: Partial<SheetConfig>) => { setSheet((s) => ({ ...s, ...patch })); setMessage(null) }
  const num = (key: keyof SheetConfig, label: string, step: number, min: number) => (
    <Field label={label}>
      <input type="number" className="input" step={step} min={min} value={String(sheet[key])}
        onChange={(e) => e.target.value !== '' && set({ [key]: Number(e.target.value) })} />
    </Field>
  )

  const [width, height] = sheet.paper === 'custom' ? [sheet.width, sheet.height] : PAPERS[sheet.paper]
  const usedW = sheet.margin_left + sheet.columns * sheet.label_width + (sheet.columns - 1) * sheet.gap_x
  const usedH = sheet.margin_top + sheet.rows * sheet.label_height + (sheet.rows - 1) * sheet.gap_y
  const fits = usedW <= width + 0.5 && usedH <= height + 0.5
  const perPage = sheet.columns * sheet.rows
  const total = (codes?.total ?? 0) * sheet.copies
  const query = `options=${encodeURIComponent(JSON.stringify(options))}`
  const slots = Array.from({ length: Math.min(perPage, 200) }, (_, i) =>
    codes?.items.length ? codes.items[Math.floor(i / sheet.copies)] : undefined)

  function pick(id: string) {
    setTemplateId(id)
    const t = templates.find((x) => String(x.id) === id)
    if (!t) return
    setSheet({ ...DEFAULT_SHEET, ...t.sheet })
    setOptions({ ...DEFAULT_OPTIONS, ...t.options })
    setName(t.system ? '' : t.name)
  }

  async function makePdf() {
    setBusy(true)
    setMessage(null)
    try {
      await download('/barcodes/export', { type: 'pdf', ...source, sheet, options }, 'etiquetas.pdf')
    } catch (e) {
      fail(e as Error)
    } finally {
      setBusy(false)
    }
  }

  async function save() {
    const current = templates.find((t) => String(t.id) === templateId && !t.system && t.name === name)
    try {
      const saved = await api<Template>(current ? `/templates/${current.id}` : '/templates',
        { method: current ? 'PUT' : 'POST', body: { name, sheet, options } })
      await loadTemplates()
      setTemplateId(String(saved.id))
      setMessage({ kind: 'ok', text: 'Plantilla guardada.' })
    } catch (e) {
      fail(e as Error)
    }
  }

  async function remove() {
    try {
      await api(`/templates/${templateId}`, { method: 'DELETE' })
      setTemplateId('')
      setName('')
      await loadTemplates()
      setMessage({ kind: 'ok', text: 'Plantilla eliminada.' })
    } catch (e) {
      fail(e as Error)
    }
  }

  const selected = templates.find((t) => String(t.id) === templateId)

  return (
    <>
      <Title note="Ajusta las medidas a tu hoja o rollo. Imprime al 100 %, sin «ajustar a la página».">Diseñador de etiquetas</Title>
      <div className="grid gap-5 xl:grid-cols-[1fr_24rem]">
        <section className="sheet space-y-4">
          <Field label="Plantilla">
            <select className="input" value={templateId} onChange={(e) => pick(e.target.value)}>
              <option value="">Personalizada</option>
              {templates.map((t) => <option key={t.id} value={t.id}>{t.name}{t.system ? '' : ' (mía)'}</option>)}
            </select>
          </Field>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Field label="Papel">
              <select className="input" value={sheet.paper} onChange={(e) => set({ paper: e.target.value as SheetConfig['paper'] })}>
                <option value="a4">A4</option><option value="letter">Carta</option><option value="custom">A medida</option>
              </select>
            </Field>
            {sheet.paper === 'custom' && <>{num('width', 'Ancho del papel (mm)', 1, 20)}{num('height', 'Alto del papel (mm)', 1, 20)}</>}
            {num('columns', 'Columnas', 1, 1)}
            {num('rows', 'Filas', 1, 1)}
            {num('label_width', 'Ancho de etiqueta (mm)', 0.1, 15)}
            {num('label_height', 'Alto de etiqueta (mm)', 0.1, 10)}
            {num('gap_x', 'Separación horizontal (mm)', 0.1, 0)}
            {num('gap_y', 'Separación vertical (mm)', 0.1, 0)}
            {num('margin_left', 'Margen izquierdo (mm)', 0.1, 0)}
            {num('margin_top', 'Margen superior (mm)', 0.1, 0)}
            {num('copies', 'Copias de cada código', 1, 1)}
          </div>
          <div className="flex flex-wrap gap-5 text-sm">
            <label className="flex gap-2"><input type="checkbox" checked={sheet.border} onChange={(e) => set({ border: e.target.checked })} />Dibujar bordes</label>
            <label className="flex gap-2"><input type="checkbox" checked={sheet.show_label} onChange={(e) => set({ show_label: e.target.checked })} />Imprimir el nombre del producto</label>
          </div>
          <ImageOptions value={options} onChange={setOptions} />
          {has('custom_templates') && (
            <div className="flex flex-wrap items-end gap-2 border-t border-rule pt-4">
              <Field label="Nombre de la plantilla">
                <input className="input" value={name} maxLength={80} onChange={(e) => setName(e.target.value)} />
              </Field>
              <button className="btn btn-ghost" disabled={name.trim().length < 2 || !fits} onClick={save}>Guardar plantilla</button>
              {selected && !selected.system && <button className="btn btn-ghost" onClick={remove}>Eliminar</button>}
            </div>
          )}
          {!fits && <Notice>Las etiquetas ocupan {usedW.toFixed(1)} × {usedH.toFixed(1)} mm y el papel mide {width} × {height} mm.</Notice>}
          {message && <Notice kind={message.kind}>{message.text}</Notice>}
          <button className="btn" onClick={makePdf} disabled={busy || !fits || !total}>
            {busy ? 'Preparando…' : 'Descargar PDF'}
          </button>
          <p className="text-sm text-muted">
            {total
              ? `${number(total)} etiquetas en ${number(Math.ceil(total / perPage))} {total > perPage ? 'páginas' : 'página'}.`
              : 'No hay códigos para imprimir. Genera alguno primero.'}{' '}
            {(source?.ids || source?.generation_id) && (
              <button className="link cursor-pointer" onClick={() => { sessionStorage.removeItem('etiquetas'); setSource({}) }}>
                Usar todos mis códigos
              </button>
            )}
          </p>
        </section>

        <section className="sheet">
          <h2 className="mb-3 text-xl font-bold">Vista previa de la página 1</h2>
          <div className="relative w-full border border-ink/30 bg-white" style={{ aspectRatio: `${width} / ${height}` }}>
            {fits && slots.map((item, i) => {
              const col = i % sheet.columns
              const row = Math.floor(i / sheet.columns)
              return (
                <div key={i} className="absolute flex flex-col items-center justify-center overflow-hidden outline-1 outline-dashed outline-rule"
                  style={{
                    left: `${(100 * (sheet.margin_left + col * (sheet.label_width + sheet.gap_x))) / width}%`,
                    top: `${(100 * (sheet.margin_top + row * (sheet.label_height + sheet.gap_y))) / height}%`,
                    width: `${(100 * sheet.label_width) / width}%`,
                    height: `${(100 * sheet.label_height) / height}%`,
                  }}>
                  {item && sheet.show_label && item.label && <span className="w-full truncate text-center text-[6px]">{item.label}</span>}
                  {item && has('svg') && (
                    <img src={`/api/v1/barcodes/${item.id}/image?type=svg&${query}`} alt="" className="min-h-0 max-w-[94%] flex-1 object-contain" />
                  )}
                </div>
              )
            })}
          </div>
        </section>
      </div>
    </>
  )
}
