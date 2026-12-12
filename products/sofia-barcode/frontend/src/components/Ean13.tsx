import { modules } from '@/lib/ean13'

/** Dibujo de un EAN-13 con sus zonas de silencio y los dígitos debajo. */
export default function Ean13({ code, className }: { code: string; className?: string }) {
  const bits = modules(code)
  const guards = new Set([0, 2, 46, 48, 92, 94])
  return (
    <svg viewBox="0 0 113 66" className={className} role="img" aria-label={`Código de barras ${code}`}
      shapeRendering="crispEdges">
      <rect width="113" height="66" fill="#fff" />
      {[...bits].map((bit, i) =>
        bit === '1' ? <rect key={i} x={11 + i} y={3} width={1} height={guards.has(i) ? 55 : 50} fill="#000" /> : null,
      )}
      <g fontFamily="var(--font-plex-mono), monospace" fontSize="8" textAnchor="middle">
        <text x="5" y="62">{code[0]}</text>
        <text x="35" y="62" textLength="39">{code.slice(1, 7)}</text>
        <text x="81" y="62" textLength="39">{code.slice(7)}</text>
      </g>
    </svg>
  )
}
