import Link from 'next/link'
import Calculation from '@/components/Calculation'
import FormulaDemo from '@/components/FormulaDemo'
import PlanList from '@/components/PlanList'

const NAV = [
  ['#como-funciona', 'Cómo funciona'],
  ['#calculo', 'El cálculo'],
  ['#formatos', 'Formatos'],
  ['#planes', 'Planes'],
  ['#preguntas', 'Preguntas'],
]

const FORMATS = [
  ['EAN-13', '13 dígitos', 'Productos de venta al público.'],
  ['EAN-8', '8 dígitos', 'Envases pequeños.'],
  ['UPC-A', '12 dígitos', 'Venta en Estados Unidos y Canadá.'],
  ['ITF-14', '14 dígitos', 'Cajas y bultos de distribución.'],
  ['Code 128', 'Letras, números y signos', 'Almacén, envíos y control interno.'],
  ['Code 39', 'Mayúsculas y números', 'Activos, inventario e industria.'],
  ['Codabar', 'Números y algunos signos', 'Bibliotecas, laboratorios y mensajería.'],
]

const FAQ = [
  ['¿Un código generado aquí sirve para vender en tiendas?',
    'La imagen es técnicamente válida y cualquier lector la lee. Para vender en comercios, el número de EAN, UPC o ITF ' +
    'debe estar asignado a tu empresa por GS1. SOFIA BARCODE genera y dibuja el código; no asigna identificadores oficiales.'],
  ['¿Qué cuenta como un código usado?',
    'Cada código nuevo y distinto. Descargarlo otra vez, en cualquier formato, no descuenta. Las vistas previas tampoco.'],
  ['¿Puedo imprimir en una impresora térmica?',
    'Sí. Hay una plantilla de rollo de 50 × 30 mm, puedes definir tus medidas y las barras se dibujan en píxeles enteros.'],
  ['¿Puedo traer mi lista desde Excel?',
    'Sí. Pon el código en la columna A y, si quieres, el nombre del producto en la columna B. Verás un resumen con errores ' +
    'y repetidos antes de generar.'],
  ['¿La fórmula es la misma de la hoja de cálculo de SOFIA ERP?',
    'Sí: F1 × F2 más el dígito verificador EAN-13. Cuando el producto no cabe en 12 dígitos, ajusta el factor igual que ' +
    'la hoja y te lo informa, o se detiene si prefieres el modo estricto.'],
]

export default function Home() {
  return (
    <>
      <header className="bg-nav text-white">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-6 gap-y-2 px-5 py-3">
          <Link href="/" className="text-lg font-bold" style={{ fontStretch: '75%' }}>SOFIA BARCODE</Link>
          <nav aria-label="Principal" className="ml-auto flex flex-wrap items-center gap-x-5 gap-y-1 text-sm">
            {NAV.map(([href, label]) => <a key={href} href={href} className="hover:underline">{label}</a>)}
            <Link href="/ingresar" className="rounded-md border border-white/60 px-3 py-1.5 font-semibold">Ingresar</Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="mx-auto grid max-w-6xl gap-10 px-5 py-14 lg:grid-cols-[1.1fr_1fr] lg:items-center">
          <div>
            <h1 className="text-5xl leading-[1.05] font-extrabold sm:text-6xl" style={{ fontStretch: '75%' }}>
              Códigos de barras para todo tu catálogo, sin armar la hoja de cálculo
            </h1>
            <p className="mt-5 max-w-xl text-lg text-muted">
              Genera uno o miles, revisa los repetidos antes de gastar tu saldo y llévate las imágenes, las etiquetas
              en PDF y la lista en Excel.
            </p>
            <div className="mt-7 flex flex-wrap gap-3">
              <Link href="/registro" className="btn">Crear cuenta gratis</Link>
              <a href="#planes" className="btn btn-ghost">Ver planes</a>
            </div>
            <p className="mt-3 text-sm text-muted">El plan gratuito incluye 100 códigos al mes.</p>
          </div>
          <FormulaDemo />
        </section>

        <section id="como-funciona" className="border-y border-rule bg-white">
          <div className="mx-auto max-w-6xl px-5 py-14">
            <h2 className="text-3xl font-bold">De tu lista a las etiquetas pegadas</h2>
            <ol className="mt-8 grid gap-8 md:grid-cols-3">
              {[
                ['Indica los códigos', 'Escribe un número, un rango, tu fórmula F1 × F2 o sube un Excel.'],
                ['Revisa antes de generar', 'Ves cuántos son nuevos, cuántos ya tienes, los errores y el saldo que quedará.'],
                ['Imprime o integra', 'Imágenes PNG y SVG, hojas A4, carta o rollo térmico, Excel y API.'],
              ].map(([title, text], i) => (
                <li key={title} className="border-t-4 border-ink pt-3">
                  <h3 className="text-xl font-bold">{i + 1}. {title}</h3>
                  <p className="mt-2 text-sm text-muted">{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="calculo" className="mx-auto max-w-4xl px-5 pt-14">
          <h2 className="mb-2 text-3xl font-bold">Cómo se calcula cada número</h2>
          <p className="mb-6 text-muted">La primera fila de la hoja de SOFIA ERP, paso a paso.</p>
          <Calculation f1={1} f2="300002222222" p="300002222222" />
        </section>

        <section id="formatos" className="mx-auto max-w-6xl px-5 py-14">
          <h2 className="text-3xl font-bold">Siete formatos, validados</h2>
          <p className="mt-2 max-w-2xl text-muted">
            El dígito verificador se calcula solo y los datos que no corresponden al formato se rechazan antes de generar.
          </p>
          <table className="data mt-6">
            <thead><tr><th>Formato</th><th>Contenido</th><th>Uso habitual</th></tr></thead>
            <tbody>
              {FORMATS.map(([name, content, use]) => (
                <tr key={name}><td className="font-mono font-semibold">{name}</td><td>{content}</td><td>{use}</td></tr>
              ))}
            </tbody>
          </table>
        </section>

        <section id="planes" className="mx-auto max-w-6xl px-5 pb-14">
          <h2 className="mb-6 text-3xl font-bold">Planes en soles</h2>
          <PlanList />
        </section>

        <section id="preguntas" className="border-t border-rule bg-white">
          <div className="mx-auto max-w-3xl px-5 py-14">
            <h2 className="mb-4 text-3xl font-bold">Preguntas frecuentes</h2>
            {FAQ.map(([q, a]) => (
              <details key={q} className="border-b border-rule py-3">
                <summary className="cursor-pointer font-semibold">{q}</summary>
                <p className="mt-2 text-sm text-muted">{a}</p>
              </details>
            ))}
          </div>
        </section>
      </main>

      <footer className="mx-auto flex max-w-6xl flex-wrap justify-between gap-3 px-5 py-8 text-sm text-muted">
        <span>SOFIA BARCODE es parte del ecosistema SOFIA ERP. No es GS1 ni asigna identificadores oficiales.</span>
        <a className="link" href="https://sofiaerp.com">sofiaerp.com</a>
      </footer>
    </>
  )
}
