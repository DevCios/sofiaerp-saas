'use client'

import type { RenderOptions } from '@/lib/types'
import { Field } from './ui'

/** Ajustes de imagen compartidos por el generador y el diseñador de etiquetas. */
export default function ImageOptions({ value, onChange }: { value: RenderOptions; onChange: (v: RenderOptions) => void }) {
  const set = (patch: Partial<RenderOptions>) => onChange({ ...value, ...patch })
  const num = (key: keyof RenderOptions, label: string, step: number, min: number, max: number) => (
    <Field label={label}>
      <input type="number" className="input" step={step} min={min} max={max} value={String(value[key] ?? '')}
        onChange={(e) => e.target.value !== '' && set({ [key]: Number(e.target.value) })} />
    </Field>
  )
  return (
    <details>
      <summary className="cursor-pointer text-sm font-semibold">Personalizar imagen</summary>
      <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-3">
        {num('module_mm', 'Ancho de barra (mm)', 0.01, 0.19, 1.5)}
        {num('height_mm', 'Altura de barras (mm)', 1, 5, 150)}
        {num('margin_mm', 'Margen superior e inferior (mm)', 0.5, 0, 30)}
        {num('dpi', 'Resolución PNG (dpi)', 1, 96, 1200)}
        {num('text_pt', 'Tamaño del texto (pt)', 0.5, 4, 36)}
        <Field label="Orientación">
          <select className="input" value={value.rotate} onChange={(e) => set({ rotate: Number(e.target.value) })}>
            {[0, 90, 180, 270].map((r) => <option key={r} value={r}>{r}°</option>)}
          </select>
        </Field>
        <Field label="Color de barras">
          <input type="color" className="input h-10" value={value.color} onChange={(e) => set({ color: e.target.value })} />
        </Field>
        <Field label="Color de fondo">
          <input type="color" className="input h-10" value={value.background}
            onChange={(e) => set({ background: e.target.value })} />
        </Field>
        <label className="flex items-end gap-2 pb-2 text-sm">
          <input type="checkbox" checked={value.show_text} onChange={(e) => set({ show_text: e.target.checked })} />
          Mostrar el número
        </label>
      </div>
    </details>
  )
}
