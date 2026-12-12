'use client'

import { useCallback, useEffect, useState } from 'react'
import { api } from '@/lib/api'
import { dateTime } from '@/lib/types'
import { usePanel } from '@/components/PanelShell'
import { Field, Notice, Title } from '@/components/ui'

type Session = { id: number; ip: string; user_agent: string; created_at: string; current: boolean }
type Key = { id: number; name: string; prefix: string; created_at: string }

export default function Account() {
  const { user, has, refresh } = usePanel()
  const [sessions, setSessions] = useState<Session[]>([])
  const [keys, setKeys] = useState<Key[]>([])
  const [newKey, setNewKey] = useState('')
  const [message, setMessage] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)

  const load = useCallback(async () => {
    const [s, k] = await Promise.all([api<Session[]>('/users/me/sessions'), api<Key[]>('/users/me/api-keys')])
    setSessions(s)
    setKeys(k)
  }, [])
  const fail = (e: Error) => setMessage({ kind: 'error', text: e.message })
  useEffect(() => { load().catch(fail) }, [load])

  async function run(action: () => Promise<unknown>, ok: string) {
    setMessage(null)
    try {
      await action()
      await load()
      setMessage({ kind: 'ok', text: ok })
    } catch (e) {
      fail(e as Error)
    }
  }

  const submit = (handler: (data: Record<string, string>, form: HTMLFormElement) => void) =>
    (e: React.FormEvent<HTMLFormElement>) => {
      e.preventDefault()
      handler(Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>, e.currentTarget)
    }

  return (
    <>
      <Title note={user.email}>Mi cuenta</Title>
      {message && <Notice kind={message.kind}>{message.text}</Notice>}
      <div className="grid gap-5 xl:grid-cols-2">
        <form className="sheet space-y-3" onSubmit={submit((d) => run(async () => {
          await api('/users/me', { method: 'PATCH', body: d })
          await refresh()
        }, 'Perfil guardado.'))}>
          <h2 className="text-xl font-bold">Perfil</h2>
          <Field label="Nombre"><input name="full_name" className="input" defaultValue={user.full_name} required minLength={2} /></Field>
          <button className="btn">Guardar perfil</button>
        </form>

        <form className="sheet space-y-3" onSubmit={submit((d, form) => run(async () => {
          await api('/users/me/password', { body: d })
          form.reset()
        }, 'Contraseña cambiada. Se cerraron las demás sesiones.'))}>
          <h2 className="text-xl font-bold">Contraseña</h2>
          <Field label="Contraseña actual"><input name="current" type="password" className="input" required autoComplete="current-password" /></Field>
          <Field label="Contraseña nueva" hint="Mínimo 10 caracteres.">
            <input name="new" type="password" className="input" required minLength={10} autoComplete="new-password" />
          </Field>
          <button className="btn">Cambiar contraseña</button>
        </form>
      </div>

      <section className="sheet overflow-x-auto">
        <h2 className="mb-3 text-xl font-bold">Sesiones abiertas</h2>
        <table className="data">
          <thead><tr><th>Inicio</th><th>Dirección IP</th><th>Navegador</th><th></th></tr></thead>
          <tbody>
            {sessions.map((s) => (
              <tr key={s.id}>
                <td className="whitespace-nowrap">{dateTime(s.created_at)}</td>
                <td>{s.ip}</td>
                <td className="max-w-md truncate">{s.user_agent}</td>
                <td className="whitespace-nowrap">
                  {s.current ? 'Esta sesión' : (
                    <button className="link cursor-pointer" onClick={() => run(() => api(`/users/me/sessions/${s.id}`, { method: 'DELETE' }), 'Sesión cerrada.')}>
                      Cerrar
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="sheet space-y-3">
        <h2 className="text-xl font-bold">API</h2>
        {!has('api') ? <p className="text-sm text-muted">La API está en el plan Avanzado.</p> : (
          <>
            <p className="text-sm text-muted">
              Envía la clave en la cabecera <code className="font-mono">X-API-Key</code>.{' '}
              <a className="link" href="/api/docs" target="_blank" rel="noreferrer">Documentación de la API</a>
            </p>
            {newKey && <Notice kind="ok">Cópiala ahora, no se volverá a mostrar: <code className="font-mono break-all">{newKey}</code></Notice>}
            <ul className="divide-y divide-rule text-sm">
              {keys.map((k) => (
                <li key={k.id} className="flex flex-wrap justify-between gap-2 py-2">
                  <span>{k.name} <code className="font-mono text-muted">{k.prefix}…</code></span>
                  <button className="link cursor-pointer" onClick={() => window.confirm(`¿Revocar la clave «${k.name}»?`)
                    && run(() => api(`/users/me/api-keys/${k.id}`, { method: 'DELETE' }), 'Clave revocada.')}>Revocar</button>
                </li>
              ))}
            </ul>
            <form className="flex flex-wrap items-end gap-2" onSubmit={submit((d, form) => run(async () => {
              const r = await api<{ key: string }>('/users/me/api-keys', { body: d })
              setNewKey(r.key)
              form.reset()
            }, 'Clave creada.'))}>
              <Field label="Nombre de la clave"><input name="name" className="input" required minLength={2} maxLength={60} /></Field>
              <button className="btn">Crear clave</button>
            </form>
          </>
        )}
      </section>
    </>
  )
}
