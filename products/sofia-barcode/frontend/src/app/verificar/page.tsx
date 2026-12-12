'use client'

import { useEffect, useRef, useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import { Notice } from '@/components/ui'

export default function Verify() {
  const [state, setState] = useState<{ ok?: boolean; message: string }>({ message: 'Verificando tu correo…' })
  const sent = useRef(false)
  useEffect(() => {
    if (sent.current) return
    sent.current = true
    const token = new URLSearchParams(window.location.search).get('token') ?? ''
    api('/auth/verify', { body: { token } })
      .then(() => setState({ ok: true, message: 'Correo verificado.' }))
      .catch((e: Error) => setState({ ok: false, message: e.message }))
  }, [])
  return (
    <main className="mx-auto max-w-sm px-5 py-14">
      <h1 className="mb-6 text-3xl font-bold">Verificación de correo</h1>
      <Notice kind={state.ok === false ? 'error' : state.ok ? 'ok' : 'info'}>{state.message}</Notice>
      <p className="mt-5"><Link className="link" href="/panel">Ir a mi panel</Link></p>
    </main>
  )
}
