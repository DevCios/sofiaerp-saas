'use client'

import { useEffect, useRef, useState } from 'react'
import { api } from '@/lib/api'
import { Notice } from './ui'

type Api = { render: (el: HTMLElement, options: object) => string; remove: (id: string) => void }
declare global {
  interface Window { turnstile?: Api }
}

const SRC = 'https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit'
let loading: Promise<void> | null = null

function load(): Promise<void> {
  loading ??= new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = SRC
    script.async = true
    script.onload = () => resolve()
    script.onerror = () => {
      loading = null
      script.remove()
      reject(new Error('sin script'))
    }
    document.head.appendChild(script)
  })
  return loading
}

/** Comprobación de Cloudflare contra bots. No muestra nada si el servidor no la tiene configurada. */
export default function Turnstile({ onToken }: { onToken: (token: string) => void }) {
  const box = useRef<HTMLDivElement>(null)
  const [failed, setFailed] = useState(false)

  useEffect(() => {
    let widget: string | undefined
    let gone = false
    api<{ turnstile_site_key: string | null }>('/auth/config')
      .then(async ({ turnstile_site_key }) => {
        if (!turnstile_site_key) return
        await load()
        if (gone || !box.current || !window.turnstile) return
        widget = window.turnstile.render(box.current, {
          sitekey: turnstile_site_key,
          language: 'es',
          theme: 'light',
          callback: onToken,
          'expired-callback': () => onToken(''),
          'error-callback': () => setFailed(true),
        })
      })
      .catch(() => setFailed(true))
    return () => {
      gone = true
      if (widget) window.turnstile?.remove(widget)
    }
  }, [onToken])

  return (
    <>
      <div ref={box} />
      {failed && <Notice>No se pudo cargar la comprobación de seguridad. Recarga la página.</Notice>}
    </>
  )
}
