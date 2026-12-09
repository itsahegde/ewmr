const API_BASE_URL = '/api/v1'

export class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

async function errorMessage(response) {
  try {
    const body = await response.json()
    if (typeof body.detail === 'string') return body.detail
  } catch {
    // Use the HTTP status when the response has no JSON error body.
  }
  return `Request failed (${response.status})`
}

export async function apiRequest(path, { token, method = 'GET', body } = {}) {
  const headers = new Headers()
  if (token) headers.set('Authorization', `Bearer ${token}`)
  if (body !== undefined) headers.set('Content-Type', 'application/json')

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
    cache: 'no-store',
  })

  if (!response.ok) {
    const error = new ApiError(await errorMessage(response), response.status)
    if (token && response.status === 401) {
      window.dispatchEvent(new Event('metering-session-expired'))
    }
    throw error
  }
  if (response.status === 204) return null
  return response.json()
}

export async function apiBlob(path, { token } = {}) {
  const headers = new Headers()
  if (token) headers.set('Authorization', `Bearer ${token}`)

  const response = await fetch(`${API_BASE_URL}${path}`, { headers, cache: 'no-store' })
  if (!response.ok) {
    const error = new ApiError(await errorMessage(response), response.status)
    if (token && response.status === 401) {
      window.dispatchEvent(new Event('metering-session-expired'))
    }
    throw error
  }
  return response.blob()
}

export async function fetchAll(path, token, pageSize = 500) {
  const url = new URL(path, window.location.origin)
  const results = []
  let offset = 0

  while (true) {
    url.searchParams.set('limit', String(pageSize))
    url.searchParams.set('offset', String(offset))
    const page = await apiRequest(`${url.pathname}${url.search}`, { token })
    results.push(...page)
    if (page.length < pageSize) return results
    offset += page.length
  }
}
