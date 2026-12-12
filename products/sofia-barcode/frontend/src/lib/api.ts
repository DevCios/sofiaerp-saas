export class ApiError extends Error {
  constructor(message: string, public status: number, public code: string) {
    super(message)
  }
}

type Options = { method?: string; body?: unknown; form?: FormData }

async function request(path: string, { method, body, form }: Options = {}): Promise<Response> {
  const headers: Record<string, string> = { 'X-Requested-With': 'sofia-barcode' }
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  let res: Response
  try {
    res = await fetch(`/api/v1${path}`, {
      method: method ?? (body !== undefined || form ? 'POST' : 'GET'),
      headers,
      body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
      credentials: 'same-origin',
    })
  } catch {
    throw new ApiError('No hay conexión con el servidor. Inténtalo de nuevo.', 0, 'sin_conexion')
  }
  if (!res.ok) {
    const data = await res.json().catch(() => null)
    throw new ApiError(data?.error?.message ?? 'El servidor no pudo completar la solicitud.', res.status,
      data?.error?.code ?? 'error')
  }
  return res
}

export async function api<T>(path: string, options?: Options): Promise<T> {
  return (await request(path, options)).json() as Promise<T>
}

export async function download(path: string, body: unknown, filename: string): Promise<void> {
  const blob = await (await request(path, { body })).blob()
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  a.click()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}
