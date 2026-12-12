'use client'

import { useState } from 'react'
import Ean13 from './Ean13'
import { checkDigit } from '@/lib/ean13'

const BASE = 300002222222n

export default function FormulaDemo() {
  const [f1, setF1] = useState(1)
  // Misma regla del Excel: si el producto pasa de 12 dígitos, el factor pierde su último dígito
  let factor = BASE
  while (String(BigInt(f1) * factor).length > 12) factor /= 10n
  const product = String(BigInt(f1) * factor).padStart(12, '0')
  const digit = checkDigit(product)

  return (
    <figure className="sheet">
      <figcaption className="text-sm text-muted">Pruébalo: cambia el correlativo y mira cómo cambia el código.</figcaption>
      <label className="field mt-4" htmlFor="f1">
        Correlativo (F1): <span className="font-mono">{f1}</span>
      </label>
      <input id="f1" type="range" min={1} max={472} value={f1} onChange={(e) => setF1(Number(e.target.value))}
        className="mt-2 w-full accent-primary" />
      <dl className="mt-4 grid grid-cols-[auto_1fr] items-baseline gap-x-4 gap-y-1 text-sm">
        <dt className="text-muted">Factor (F2)</dt>
        <dd className="text-right font-mono">{String(factor)}</dd>
        <dt className="text-muted">F1 × F2</dt>
        <dd className="text-right font-mono text-lg">{product}</dd>
        <dt className="text-muted">Dígito verificador</dt>
        <dd className="text-right font-mono text-lg font-semibold text-teal">{digit}</dd>
      </dl>
      <Ean13 code={`${product}${digit}`} className="mt-4 w-full border-t border-rule pt-3" />
    </figure>
  )
}
