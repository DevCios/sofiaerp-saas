import type { Metadata } from 'next'
import { Archivo, IBM_Plex_Mono } from 'next/font/google'
import './globals.css'

const archivo = Archivo({ subsets: ['latin'], axes: ['wdth'], variable: '--font-archivo' })
const mono = IBM_Plex_Mono({ subsets: ['latin'], weight: ['400', '600'], variable: '--font-plex-mono' })

export const metadata: Metadata = {
  title: { default: 'SOFIA BARCODE: generador de códigos de barras', template: '%s | SOFIA BARCODE' },
  description:
    'Genera códigos de barras EAN-13, EAN-8, UPC-A, Code 128, Code 39, ITF-14 y Codabar, uno a uno o por lotes, ' +
    'y descarga imágenes, etiquetas en PDF y Excel.',
  metadataBase: new URL('https://barcode.sofiaerp.com'),
}

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="es" className={`${archivo.variable} ${mono.variable}`}>
      <body className="font-sans antialiased">{children}</body>
    </html>
  )
}
