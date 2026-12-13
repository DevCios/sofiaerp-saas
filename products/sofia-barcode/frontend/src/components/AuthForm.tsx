'use client'

import { useState } from 'react'
import Link from 'next/link'
import { api } from '@/lib/api'
import Logo from './Logo'
import Turnstile from './Turnstile'
import { Field, Notice } from './ui'

type Mode = 'ingresar' | 'registro' | 'recuperar' | 'restablecer'

const TEXT: Record<Mode, { title: string; action: string }> = {
  ingresar: { title: 'Ingresar', action: 'Ingresar' },
  registro: { title: 'Crear cuenta', action: 'Crear cuenta' },
  recuperar: { title: 'Recuperar contraseña', action: 'Enviar enlace' },
  restablecer: { title: 'Nueva contraseña', action: 'Guardar contraseña' },
}

export default function AuthForm({ mode }: { mode: Mode }) {
  const [error, setError] = useState('')
  const [done, setDone] = useState('')
  const [busy, setBusy] = useState(false)
  const [captcha, setCaptcha] = useState('')
  const [attempt, setAttempt] = useState(0)

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const data = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>
    const params = new URLSearchParams(window.location.search)
    setError('')
    setBusy(true)
    try {
      if (mode === 'ingresar') await api('/auth/login', { body: data })
      if (mode === 'registro') await api('/auth/register', { body: { ...data, captcha } })
      if (mode === 'recuperar') {
        await api('/auth/forgot', { body: data })
        setDone('Si el correo tiene una cuenta, recibirás un enlace para cambiar la contraseña.')
      }
      if (mode === 'restablecer') {
        await api('/auth/reset', { body: { ...data, token: params.get('token') ?? '' } })
        setDone('Contraseña guardada. Ya puedes ingresar.')
      }
      if (mode === 'ingresar' || mode === 'registro') {
        const plan = params.get('plan')
        window.location.assign(plan && plan !== 'free' ? '/panel/suscripcion' : '/panel')
      }
    } catch (err) {
      setError((err as Error).message)
      // Cada comprobación sirve una sola vez
      setCaptcha('')
      setAttempt((n) => n + 1)
    } finally {
      setBusy(false)
    }
  }

  return (
    <main className="mx-auto max-w-sm px-5 py-14">
      <Link href="/" className="mx-auto block w-fit"><Logo className="h-10" /></Link>
      <h1 className="mt-6 mb-6 text-3xl font-bold">{TEXT[mode].title}</h1>
      {done ? (
        <Notice kind="ok">{done} <Link href="/ingresar" className="link">Ir a ingresar</Link></Notice>
      ) : (
        <form onSubmit={submit} className="space-y-4">
          {mode === 'registro' && (
            <Field label="Nombre"><input name="full_name" className="input" required minLength={2} autoComplete="name" /></Field>
          )}
          {mode !== 'restablecer' && (
            <Field label="Correo electrónico">
              <input name="email" type="email" className="input" required autoComplete="email" />
            </Field>
          )}
          {mode !== 'recuperar' && (
            <Field label="Contraseña" hint={mode === 'ingresar' ? undefined : 'Mínimo 10 caracteres.'}>
              <input name="password" type="password" className="input" required
                minLength={mode === 'ingresar' ? undefined : 10}
                autoComplete={mode === 'ingresar' ? 'current-password' : 'new-password'} />
            </Field>
          )}
          {mode === 'registro' && <Turnstile key={attempt} onToken={setCaptcha} />}
          {error && <Notice>{error}</Notice>}
          <button className="btn w-full" disabled={busy}>{busy ? 'Un momento…' : TEXT[mode].action}</button>
        </form>
      )}
      <p className="mt-5 flex justify-between gap-3 text-sm">
        {mode === 'ingresar' ? (
          <>
            <Link className="link" href="/registro">Crear cuenta</Link>
            <Link className="link" href="/recuperar">Olvidé mi contraseña</Link>
          </>
        ) : (
          <Link className="link" href="/ingresar">Ya tengo cuenta</Link>
        )}
      </p>
    </main>
  )
}
