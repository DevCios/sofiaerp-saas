/** Logo de la marca. Va siempre sobre fondo claro. */
export default function Logo({ className = 'h-8' }: { className?: string }) {
  return <img src="/logo.png" alt="SOFIA BARCODE" width={826} height={120} className={`w-auto ${className}`} />
}
