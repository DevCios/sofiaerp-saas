/** El cálculo de una fila, paso a paso: F1 × F2 = P, dígito N y código final. */
export default function Calculation({ f1, f2, p }: { f1: number; f2: string; p: string }) {
  const digits = [...p].map(Number)
  const weights = digits.map((_, i) => (i % 2 === 0 ? 1 : 3))
  const products = digits.map((d, i) => d * weights[i])
  const sum = products.reduce((a, b) => a + b, 0)
  const next = Math.ceil(sum / 10) * 10
  const n = next - sum
  const rows: [string, number[]][] = [['Dígito de P', digits], ['Se multiplica por', weights], ['Resultado', products]]

  return (
    <div className="sheet">
      <ol className="list-decimal space-y-4 pl-5 text-sm marker:font-semibold">
        <li>
          Multiplica F1 por F2:{' '}
          <span className="font-mono break-all">{f1} × {f2} = <strong>{BigInt(f1) * BigInt(f2) + ''}</strong></span>
          {String(BigInt(f1) * BigInt(f2)) !== p && <span className="font-mono"> → P = <strong>{p}</strong></span>}
        </li>
        <li>
          Multiplica los 12 dígitos de P por 1 y 3, alternando:
          <div className="mt-2 overflow-x-auto">
            <table className="border-collapse text-center font-mono text-sm">
              <tbody>
                {rows.map(([label, values]) => (
                  <tr key={label}>
                    <th scope="row" className="border border-rule px-2 py-1 text-left font-sans font-medium whitespace-nowrap">{label}</th>
                    {values.map((v, i) => <td key={i} className="w-8 border border-rule px-1 py-1">{v}</td>)}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </li>
        <li>Suma los resultados: <span className="font-mono font-semibold">{sum}</span></li>
        <li>
          Resta la suma al siguiente múltiplo de 10:{' '}
          <span className="font-mono">{next} − {sum} = <strong className="text-teal">{n}</strong></span> (ese es N)
        </li>
        <li>
          Pega N detrás de P:{' '}
          <span className="font-mono text-lg font-semibold">{p}<span className="text-teal">{n}</span></span>
        </li>
      </ol>
      <details className="mt-4 text-sm">
        <summary className="cursor-pointer font-semibold">Fórmulas para hacerlo en Excel (fila 2)</summary>
        <p className="mt-2 text-muted">A2 es F1 y B2 es F2.</p>
        <dl className="mt-1 space-y-1 font-mono text-xs break-all">
          <div><dt className="inline font-semibold">C2 (P): </dt><dd className="inline">=A2*B2</dd></div>
          <div>
            <dt className="inline font-semibold">D2 (N): </dt>
            <dd className="inline">{`=CEILING((${TERMS}),10)-(${TERMS})`}</dd>
          </div>
          <div><dt className="inline font-semibold">E2 (CODIGOS): </dt><dd className="inline">=CONCATENATE(C2,D2)</dd></div>
        </dl>
      </details>
    </div>
  )
}

const TERMS = Array.from({ length: 12 }, (_, i) => `MID(C2,${i + 1},1)*${i % 2 === 0 ? 1 : 3}`).join('+')
