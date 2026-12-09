import { apiBlob, apiRequest, fetchAll } from './api.js'

const SESSION_KEY = 'mahe-metering-session'
const signInView = document.querySelector('#sign-in-view')
const workspaceView = document.querySelector('#workspace-view')
const signInForm = document.querySelector('#sign-in-form')
const signInButton = document.querySelector('#sign-in-button')
const signInMessage = document.querySelector('#sign-in-message')

let session = null
let expiryTimer = null
let sites = []
let meterTypes = []
let meters = []

const SCAN_PATH = /^\/m\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/i
let pendingScanToken = SCAN_PATH.exec(window.location.pathname)?.[1] ?? null
let scan = { token: null, meter: null, loading: false }

function readSession() {
  try {
    const value = JSON.parse(localStorage.getItem(SESSION_KEY))
    if (value && typeof value.accessToken === 'string' && typeof value.expiresAt === 'number' && value.user) {
      return value
    }
  } catch {
    // Ignore malformed or unavailable local storage.
  }
  return null
}

function saveSession(value) {
  session = value
  try {
    localStorage.setItem(SESSION_KEY, JSON.stringify(value))
  } catch {
    // Keep the signed-in session in memory if storage is unavailable.
  }
  scheduleSignOut()
}

function clearSession() {
  session = null
  window.clearTimeout(expiryTimer)
  try {
    localStorage.removeItem(SESSION_KEY)
  } catch {
    // Continue sign-out even if storage is unavailable.
  }
}

function scheduleSignOut() {
  window.clearTimeout(expiryTimer)
  if (session) {
    expiryTimer = window.setTimeout(
      () => signOut('Your session expired. Please sign in again.'),
      Math.max(0, session.expiresAt - Date.now()),
    )
  }
}

function tokenExpiry(token) {
  try {
    const encoded = token.split('.')[1]
    if (!encoded) throw new Error('Missing token payload')
    const normalized = encoded.replace(/-/g, '+').replace(/_/g, '/')
    const payload = JSON.parse(atob(normalized.padEnd(Math.ceil(normalized.length / 4) * 4, '=')))
    if (typeof payload.exp !== 'number') throw new Error('Missing token expiry')
    return payload.exp * 1000
  } catch {
    throw new Error('The server returned an invalid access token.')
  }
}

function setMessage(element, message) {
  element.textContent = message
}

function errorText(error) {
  if (error?.status === 403) return 'Your account does not have permission to do that.'
  if (error instanceof TypeError) return 'The request failed. Check that the API server is running and try again.'
  return error instanceof Error ? error.message : 'The request failed.'
}

function showSignIn(message = '') {
  signInView.hidden = false
  workspaceView.hidden = true
  setMessage(signInMessage, message)
}

function showView(viewId) {
  for (const view of document.querySelectorAll('[data-view]')) {
    view.hidden = view.id !== viewId
  }
}

function showWorkspace(user) {
  signInView.hidden = true
  workspaceView.hidden = false
  document.querySelector('#user-name').textContent = user.name
  document.querySelector('#user-username').textContent = user.username

  const roles = new Set(user.roles)
  document.querySelector('#open-reading-button').hidden = !roles.has('ADMIN') && !roles.has('OPERATOR')
  document.querySelector('#open-manage-button').hidden = !roles.has('ADMIN')
  if (pendingScanToken) {
    showView('scan-view')
    void loadScan(pendingScanToken)
  } else {
    showView('dashboard-view')
  }
  void loadWorkspaceData()
}

function signOut(message = '') {
  clearSession()
  showSignIn(message)
  signInForm.reset()
}

async function fetchCurrentUser(accessToken) {
  return apiRequest('/auth/me', { token: accessToken })
}

function fillSelect(select, rows, valueFor, labelFor, prompt) {
  const previousValue = select.value
  const promptOption = document.createElement('option')
  promptOption.value = ''
  promptOption.textContent = prompt
  promptOption.disabled = true

  const options = rows.map((row) => {
    const option = document.createElement('option')
    option.value = String(valueFor(row))
    option.textContent = labelFor(row)
    return option
  })
  select.replaceChildren(promptOption, ...options)
  if (options.some((option) => option.value === previousValue)) select.value = previousValue
  else select.value = ''
}

async function loadReferenceData() {
  if (!session) return
  const message = document.querySelector('#reference-load-message')
  const readingMessage = document.querySelector('#reading-reference-message')
  setMessage(message, 'Loading reference data…')
  setMessage(readingMessage, 'Loading reference data…')

  try {
    const token = session.accessToken
    const [nextSites, nextTypes, nextMeters] = await Promise.all([
      fetchAll('/sites', token),
      apiRequest('/meter-types', { token }),
      fetchAll('/meters', token),
    ])
    sites = nextSites
    meterTypes = nextTypes
    meters = nextMeters

    fillSelect(document.querySelector('#meter-site'), sites, (site) => site.id, (site) => `${site.name} (${site.code})`, 'Choose a site')
    fillSelect(document.querySelector('#meter-type'), meterTypes, (type) => type.id, (type) => type.name, 'Choose a meter type')
    fillLabelSites()
    fillSelect(document.querySelector('#reading-type'), meterTypes, (type) => type.id, (type) => type.name, 'Choose a meter type')
    const datalist = document.querySelector('#reading-site-options')
    datalist.replaceChildren(...sites.map((site) => {
      const option = document.createElement('option')
      option.value = `${site.code} - ${site.name}`
      return option
    }))
    updateReadingMeters()
    updateUnitChoices()
    setMessage(message, '')
    setMessage(readingMessage, '')
  } catch (error) {
    const errorMessage = `Unable to load reference data: ${errorText(error)}`
    setMessage(message, errorMessage)
    setMessage(readingMessage, errorMessage)
  }
}

async function loadWorkspaceData() {
  await loadReferenceData()
  await loadDashboard()
}

async function loadUsers() {
  if (!session) return
  const message = document.querySelector('#users-message')
  const body = document.querySelector('#users-body')
  setMessage(message, 'Loading users…')
  try {
    const users = await fetchAll('/users', session.accessToken)
    body.replaceChildren(...(users.length ? users.map((user) => {
      const row = document.createElement('tr')
      for (const value of [user.name, user.username, user.email, user.roles.join(', ') || 'No role']) {
        const cell = document.createElement('td')
        cell.textContent = value
        row.append(cell)
      }
      const actionCell = document.createElement('td')
      const removeButton = document.createElement('button')
      removeButton.type = 'button'
      removeButton.className = 'button-secondary'
      removeButton.dataset.removeUserId = String(user.id)
      removeButton.textContent = 'Remove'
      actionCell.append(removeButton)
      row.append(actionCell)
      return row
    }) : [Object.assign(document.createElement('tr'), { textContent: 'No users found.' })]))
    if (!users.length) {
      const row = body.firstElementChild
      const cell = document.createElement('td')
      cell.colSpan = 5
      cell.textContent = 'No users found.'
      row.replaceChildren(cell)
    }
    setMessage(message, '')
  } catch (error) {
    body.replaceChildren()
    setMessage(message, `Unable to load users: ${errorText(error)}`)
  }
}

document.querySelector('#user-form').addEventListener('submit', async (event) => {
  event.preventDefault()
  const form = event.currentTarget
  const button = form.querySelector('button[type="submit"]')
  const message = document.querySelector('#user-message')
  button.disabled = true
  setMessage(message, 'Adding user…')
  try {
    await apiRequest('/users', {
      token: session.accessToken,
      method: 'POST',
      body: {
        name: document.querySelector('#user-name-input').value.trim(),
        username: document.querySelector('#user-username-input').value.trim(),
        email: document.querySelector('#user-email-input').value.trim(),
        password: document.querySelector('#user-password-input').value,
        roles: [document.querySelector('#user-role-input').value],
      },
    })
    form.reset()
    setMessage(message, 'User added.')
    await loadUsers()
  } catch (error) {
    setMessage(message, errorText(error))
  } finally {
    button.disabled = false
  }
})

document.querySelector('#users-body').addEventListener('click', async (event) => {
  const button = event.target.closest('button[data-remove-user-id]')
  if (!button || !session) return
  const row = button.closest('tr')
  const username = row?.children[1]?.textContent ?? 'this user'
  if (!window.confirm(`Remove ${username}?`)) return
  button.disabled = true
  setMessage(document.querySelector('#users-message'), `Removing ${username}…`)
  try {
    await apiRequest(`/users/${button.dataset.removeUserId}`, { token: session.accessToken, method: 'DELETE' })
    setMessage(document.querySelector('#users-message'), 'User removed.')
    await loadUsers()
  } catch (error) {
    button.disabled = false
    setMessage(document.querySelector('#users-message'), errorText(error))
  }
})

document.querySelector('#refresh-users-button').addEventListener('click', () => void loadUsers())

function decimalToMicros(value) {
  const match = /^(\d+)(?:\.(\d{1,6}))?$/.exec(String(value))
  if (!match) throw new Error(`Invalid decimal value from API: ${value}`)
  return BigInt(match[1]) * 1_000_000n + BigInt((match[2] ?? '').padEnd(6, '0'))
}

function formatMicros(value) {
  const whole = value / 1_000_000n
  const fraction = (value % 1_000_000n).toString().padStart(6, '0').replace(/0+$/, '')
  return fraction ? `${whole}.${fraction}` : String(whole)
}

function replaceTableRows(body, rows, emptyRow) {
  const allRows = rows.length ? rows : [emptyRow]
  body.replaceChildren(...allRows.map((values) => {
    const row = document.createElement('tr')
    for (const value of values) {
      const cell = document.createElement('td')
      cell.textContent = String(value)
      row.append(cell)
    }
    return row
  }))
}

async function loadDashboard() {
  if (!session) return
  const message = document.querySelector('#dashboard-message')
  const refreshButton = document.querySelector('#refresh-dashboard-button')
  refreshButton.disabled = true
  setMessage(message, 'Loading dashboard…')

  try {
    const token = session.accessToken
    const now = new Date()
    const from = new Date(now.getTime() - 30 * 24 * 60 * 60 * 1000)
    const readingsQuery = new URLSearchParams({
      from_timestamp: from.toISOString(),
      to_timestamp: now.toISOString(),
    })
    const [dashboardSites, dashboardTypes, dashboardMeters, rangeReadings, recentReadings] = await Promise.all([
      fetchAll('/sites', token),
      apiRequest('/meter-types', { token }),
      fetchAll('/meters', token),
      fetchAll(`/readings?${readingsQuery}`, token),
      apiRequest('/readings?limit=10', { token }),
    ])

    const typeById = new Map(dashboardTypes.map((type) => [type.id, type]))
    const siteById = new Map(dashboardSites.map((site) => [site.id, site]))
    const meterById = new Map(dashboardMeters.map((meter) => [meter.id, meter]))
    const meterCounts = { electricity: 0, water: 0 }
    for (const meter of dashboardMeters) {
      const typeName = typeById.get(meter.meter_type_id)?.name.trim().toUpperCase()
      if (typeName === 'ELECTRICITY') meterCounts.electricity += 1
      if (typeName === 'WATER') meterCounts.water += 1
    }

    document.querySelector('#site-count').textContent = String(dashboardSites.length)
    document.querySelector('#electricity-meter-count').textContent = String(meterCounts.electricity)
    document.querySelector('#water-meter-count').textContent = String(meterCounts.water)

    const totals = new Map()
    for (const reading of rangeReadings) {
      const unit = reading.reading_unit
      const current = totals.get(unit) ?? { unit, value: 0n }
      current.value += decimalToMicros(reading.reading_value)
      totals.set(unit, current)
    }
    const totalRows = [...totals.values()]
      .sort((left, right) => left.unit.localeCompare(right.unit))
      .map((item) => [item.unit, formatMicros(item.value)])
    replaceTableRows(document.querySelector('#reading-totals-body'), totalRows, ['No readings in the last 30 days.', ''])

    const recentRows = recentReadings.map((reading) => {
      const meter = meterById.get(reading.meter_id)
      const site = meter ? siteById.get(meter.site_id) : null
      const timestamp = new Date(reading.reading_timestamp)
      return [
        Number.isNaN(timestamp.getTime()) ? reading.reading_timestamp : timestamp.toLocaleString(),
        site?.name ?? 'Unknown site',
        meter?.meter_number ?? `Meter ${reading.meter_id}`,
        reading.reading_value,
        reading.reading_unit,
      ]
    })
    replaceTableRows(document.querySelector('#recent-readings-body'), recentRows, ['No readings recorded.', '', '', '', ''])
    setMessage(message, '')
  } catch (error) {
    setMessage(message, `Unable to load dashboard: ${errorText(error)}`)
  } finally {
    refreshButton.disabled = false
  }
}

async function submitReferenceForm(form, messageElement, bodyFor, path, successMessage) {
  const button = form.querySelector('button[type="submit"]')
  button.disabled = true
  setMessage(messageElement, 'Saving…')
  try {
    await apiRequest(path, { token: session.accessToken, method: 'POST', body: bodyFor() })
    form.reset()
    setMessage(messageElement, successMessage)
    await loadReferenceData()
    await loadDashboard()
    await loadUsers()
  } catch (error) {
    setMessage(messageElement, errorText(error))
  } finally {
    button.disabled = false
  }
}

document.querySelector('#site-form').addEventListener('submit', (event) => {
  event.preventDefault()
  const form = event.currentTarget
  void submitReferenceForm(
    form,
    document.querySelector('#site-message'),
    () => ({
      name: document.querySelector('#site-name').value.trim(),
      code: document.querySelector('#site-code').value.trim(),
      address: document.querySelector('#site-address').value.trim() || null,
    }),
    '/sites',
    'Site created.',
  )
})

document.querySelector('#meter-type-form').addEventListener('submit', (event) => {
  event.preventDefault()
  const form = event.currentTarget
  void submitReferenceForm(
    form,
    document.querySelector('#meter-type-message'),
    () => ({
      name: document.querySelector('#meter-type-name').value.trim(),
      description: document.querySelector('#meter-type-description').value.trim() || null,
    }),
    '/meter-types',
    'Meter type created.',
  )
})

document.querySelector('#meter-form').addEventListener('submit', (event) => {
  event.preventDefault()
  const form = event.currentTarget
  void submitReferenceForm(
    form,
    document.querySelector('#meter-message'),
    () => ({
      site_id: Number(document.querySelector('#meter-site').value),
      meter_type_id: Number(document.querySelector('#meter-type').value),
      meter_number: document.querySelector('#meter-number').value.trim(),
    }),
    '/meters',
    'Meter created.',
  )
})

const readingSiteInput = document.querySelector('#reading-site')
const readingTypeSelect = document.querySelector('#reading-type')
const readingMeterSelect = document.querySelector('#reading-meter')
const readingUnitSelect = document.querySelector('#reading-unit-choice')
const readingUnitCustom = document.querySelector('#reading-unit-custom')
const readingUnitChoiceRow = document.querySelector('#reading-unit-choice-row')
const readingUnitCustomRow = document.querySelector('#reading-unit-custom-row')

function selectedReadingSite() {
  const label = readingSiteInput.value.trim()
  return sites.find((site) => `${site.code} - ${site.name}` === label) ?? null
}

function updateReadingMeters() {
  const site = selectedReadingSite()
  const typeId = readingTypeSelect.value
  const options = site && typeId
    ? meters.filter((meter) => meter.site_id === site.id && String(meter.meter_type_id) === typeId)
    : []
  fillSelect(readingMeterSelect, options, (meter) => meter.id, (meter) => meter.meter_number, 'Choose a meter')
}

function updateUnitChoices() {
  const type = meterTypes.find((item) => String(item.id) === readingTypeSelect.value)
  const normalizedName = type?.name.trim().toUpperCase()
  if (!type) {
    readingUnitChoiceRow.hidden = false
    readingUnitCustomRow.hidden = true
    readingUnitCustom.required = false
    readingUnitCustom.value = ''
    fillSelect(readingUnitSelect, [], (unit) => unit.value, (unit) => unit.label, 'Choose a meter type first')
    readingUnitSelect.disabled = true
    return
  }

  let units = []
  if (normalizedName === 'ELECTRICITY') units = ['kWh', 'kVAh', 'MWh', 'Wh']
  if (normalizedName === 'WATER') units = ['kL', 'm³', 'L']

  if (units.length === 0 && type) {
    readingUnitChoiceRow.hidden = true
    readingUnitCustomRow.hidden = false
    readingUnitCustom.required = true
    readingUnitCustom.value = ''
    return
  }

  readingUnitChoiceRow.hidden = false
  readingUnitCustomRow.hidden = true
  readingUnitCustom.required = false
  const choices = units.map((unit) => ({ value: unit, label: unit }))
  choices.push({ value: '__other__', label: 'Other' })
  fillSelect(readingUnitSelect, choices, (unit) => unit.value, (unit) => unit.label, 'Choose a unit')
  readingUnitSelect.disabled = false
  const isOther = readingUnitSelect.value === '__other__'
  readingUnitCustomRow.hidden = !isOther
  readingUnitCustom.required = isOther
  if (!isOther) readingUnitCustom.value = ''
}

function localDateTimeValue(date = new Date()) {
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000)
  return local.toISOString().slice(0, 16)
}

readingSiteInput.addEventListener('input', updateReadingMeters)
readingTypeSelect.addEventListener('change', () => {
  updateReadingMeters()
  updateUnitChoices()
})
readingUnitSelect.addEventListener('change', updateUnitChoices)
document.querySelector('#reading-form').addEventListener('submit', async (event) => {
  event.preventDefault()
  const form = event.currentTarget
  const message = document.querySelector('#reading-message')
  const site = selectedReadingSite()
  if (!site) {
    setMessage(message, 'Choose a site from the available list.')
    return
  }
  const readingTime = document.querySelector('#reading-time').value
  const timestamp = new Date(readingTime)
  if (!readingTime || Number.isNaN(timestamp.getTime())) {
    setMessage(message, 'Enter a valid reading date and time.')
    return
  }
  const unit = readingUnitSelect.value === '__other__' || readingUnitChoiceRow.hidden
    ? readingUnitCustom.value.trim()
    : readingUnitSelect.value
  if (!unit || unit.length > 30) {
    setMessage(message, 'Enter a unit of 1 to 30 characters.')
    return
  }

  const button = document.querySelector('#submit-reading-button')
  button.disabled = true
  setMessage(message, 'Saving reading…')
  try {
    await apiRequest('/readings', {
      token: session.accessToken,
      method: 'POST',
      body: {
        meter_id: Number(readingMeterSelect.value),
        reading_value: document.querySelector('#reading-value').value,
        reading_unit: unit,
        reading_timestamp: timestamp.toISOString(),
      },
    })
    form.reset()
    document.querySelector('#reading-time').value = localDateTimeValue()
    updateReadingMeters()
    updateUnitChoices()
    await loadDashboard()
    setMessage(message, 'Reading saved.')
  } catch (error) {
    setMessage(message, errorText(error))
  } finally {
    button.disabled = false
  }
})

document.querySelector('#reading-time').value = localDateTimeValue()

signInForm.addEventListener('submit', async (event) => {
  event.preventDefault()
  signInButton.disabled = true
  setMessage(signInMessage, 'Signing in…')

  const form = new FormData(signInForm)
  const credentials = new URLSearchParams({
    username: String(form.get('username')).trim(),
    password: String(form.get('password')),
  })

  try {
    const response = await fetch('/api/v1/auth/token', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
      body: credentials,
      cache: 'no-store',
    })
    if (!response.ok) {
      let message = `Request failed (${response.status})`
      try {
        const body = await response.json()
        if (typeof body.detail === 'string') message = body.detail
      } catch {
        // Keep the status-based message for non-JSON error responses.
      }
      throw new Error(message)
    }

    const result = await response.json()
    const accessToken = result.access_token
    const expiresAt = tokenExpiry(accessToken)
    if (expiresAt <= Date.now()) throw new Error('The server returned an expired access token.')
    const user = await fetchCurrentUser(accessToken)
    saveSession({ accessToken, expiresAt, user })
    showWorkspace(user)
  } catch (error) {
    setMessage(signInMessage, errorText(error))
  } finally {
    signInButton.disabled = false
  }
})

for (const button of document.querySelectorAll('[data-view-target]')) {
  button.addEventListener('click', () => {
    showView(button.dataset.viewTarget)
    if (button.dataset.viewTarget === 'dashboard-view') void loadDashboard()
    if (button.dataset.viewTarget === 'manage-view') void loadUsers()
  })
}

document.querySelector('#sign-out-button').addEventListener('click', signOut)
window.addEventListener('metering-session-expired', () => signOut('Your session expired. Please sign in again.'))
document.querySelector('#refresh-dashboard-button').addEventListener('click', () => void loadDashboard())

// ---------- Users: administrators create accounts for meter readers ----------
const userPasswordInput = document.querySelector('#user-password')

async function loadUsers() {
  if (!session || !new Set(session.user.roles).has('ADMIN')) return
  const message = document.querySelector('#users-message')
  try {
    const users = await fetchAll('/users', session.accessToken)
    const rows = users.map((user) => [user.name, user.username, user.email, user.roles.join(', ')])
    replaceTableRows(document.querySelector('#users-body'), rows, ['No users yet.', '', '', ''])
    setMessage(message, '')
  } catch (error) {
    setMessage(message, `Unable to load users: ${errorText(error)}`)
  }
}

document.querySelector('#user-form').addEventListener('submit', (event) => {
  event.preventDefault()
  const form = event.currentTarget
  void submitReferenceForm(
    form,
    document.querySelector('#user-message'),
    () => ({
      name: document.querySelector('#user-name-input').value.trim(),
      username: document.querySelector('#user-username-input').value.trim(),
      email: document.querySelector('#user-email-input').value.trim(),
      password: userPasswordInput.value,
      roles: [document.querySelector('#user-role').value],
    }),
    '/users',
    'User created. Give them the username and temporary password in person or by a private message.',
  )
})

document.querySelector('#user-form').addEventListener('reset', () => {
  userPasswordInput.type = 'password'
})

document.querySelector('#user-generate-password').addEventListener('click', () => {
  const alphabet = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
  const chosen = []
  while (chosen.length < 14) {
    const [byte] = crypto.getRandomValues(new Uint8Array(1))
    if (byte < 224) chosen.push(alphabet[byte % alphabet.length])
  }
  userPasswordInput.type = 'text'
  userPasswordInput.value = chosen.join('')
})

// ---------- QR scan: record a reading for the meter whose label was scanned ----------
const scanMessage = document.querySelector('#scan-message')
const scanDetails = document.querySelector('#scan-details')
const scanForm = document.querySelector('#scan-form')
const scanResult = document.querySelector('#scan-result')
const scanUnitSelect = document.querySelector('#scan-unit')
const scanUnitRow = document.querySelector('#scan-unit-row')
const scanUnitCustomRow = document.querySelector('#scan-unit-custom-row')
const scanUnitCustom = document.querySelector('#scan-unit-custom')

function unitsFor(typeName) {
  const name = typeName.trim().toUpperCase()
  if (name === 'ELECTRICITY') return ['kWh', 'kVAh', 'MWh', 'Wh']
  if (name === 'WATER') return ['kL', 'm³', 'L']
  return []
}

function describeLastReading(meter) {
  if (meter.last_reading_value === null) return 'No previous reading'
  const value = formatMicros(decimalToMicros(meter.last_reading_value))
  const when = new Date(meter.last_reading_timestamp).toLocaleString()
  return `${value} ${meter.last_reading_unit} (${when})`
}

function renderScan(meter) {
  scan.meter = meter
  document.querySelector('#scan-site').textContent = `${meter.site_name} (${meter.site_code})`
  document.querySelector('#scan-type').textContent = meter.meter_type_name
  document.querySelector('#scan-meter').textContent = meter.meter_number
  document.querySelector('#scan-last').textContent = describeLastReading(meter)
  scanDetails.hidden = false

  const units = unitsFor(meter.meter_type_name)
  scanUnitRow.hidden = units.length === 0
  scanUnitCustomRow.hidden = units.length > 0
  scanUnitCustom.required = units.length === 0
  fillSelect(scanUnitSelect, units, (unit) => unit, (unit) => unit, 'Choose a unit')
  if (units.length > 0 && !scanUnitSelect.value) scanUnitSelect.value = units[0]
  document.querySelector('#scan-time').value = localDateTimeValue()

  const roles = new Set(session?.user?.roles ?? [])
  const canRecord = roles.has('ADMIN') || roles.has('OPERATOR')
  scanForm.hidden = !canRecord
  setMessage(scanMessage, canRecord ? '' : 'Your account can view this meter but is not allowed to record readings.')
}

async function loadScan(token, { force = false } = {}) {
  if (!session) return
  if (!force && scan.token === token && (scan.meter || scan.loading)) return
  scan = { token, meter: force ? scan.meter : null, loading: true }
  if (!force) {
    scanDetails.hidden = true
    scanForm.hidden = true
    setMessage(scanResult, '')
    setMessage(scanMessage, 'Loading meter…')
  }
  try {
    renderScan(await apiRequest(`/meters/by-qr/${token}`, { token: session.accessToken }))
  } catch (error) {
    const unknown = 'This QR code does not match any meter. Ask an administrator to check the label.'
    setMessage(scanMessage, error?.status === 404 ? unknown : errorText(error))
  } finally {
    scan.loading = false
  }
}

scanForm.addEventListener('submit', async (event) => {
  event.preventDefault()
  if (!scan.meter) return
  const when = new Date(document.querySelector('#scan-time').value)
  if (Number.isNaN(when.getTime())) {
    setMessage(scanResult, 'Enter a valid reading date and time.')
    return
  }
  const unit = scanUnitRow.hidden ? scanUnitCustom.value.trim() : scanUnitSelect.value
  if (!unit || unit.length > 30) {
    setMessage(scanResult, 'Enter a unit of 1 to 30 characters.')
    return
  }

  const button = document.querySelector('#scan-submit')
  button.disabled = true
  setMessage(scanResult, 'Saving reading…')
  try {
    await apiRequest('/readings', {
      token: session.accessToken,
      method: 'POST',
      body: {
        meter_id: scan.meter.id,
        reading_value: document.querySelector('#scan-value').value,
        reading_unit: unit,
        reading_timestamp: when.toISOString(),
      },
    })
    document.querySelector('#scan-value').value = ''
    await loadScan(scan.token, { force: true })
    setMessage(scanResult, `Reading saved for meter ${scan.meter?.meter_number ?? ''}.`)
    void loadDashboard()
  } catch (error) {
    setMessage(scanResult, errorText(error))
  } finally {
    button.disabled = false
  }
})

document.querySelector('#scan-close').addEventListener('click', () => {
  pendingScanToken = null
  scan = { token: null, meter: null, loading: false }
  window.history.replaceState(null, '', '/')
  showView('dashboard-view')
  void loadDashboard()
})

// ---------- QR labels: a printable sheet for administrators ----------
const labelSiteSelect = document.querySelector('#labels-site')
const labelGrid = document.querySelector('#qr-label-grid')
const labelMessage = document.querySelector('#labels-message')
let labelImageUrls = []

function fillLabelSites() {
  const choices = [{ id: 'all', name: 'All sites', code: '' }, ...sites]
  fillSelect(
    labelSiteSelect,
    choices,
    (site) => site.id,
    (site) => (site.code ? `${site.name} (${site.code})` : site.name),
    'Choose a site',
  )
  if (!labelSiteSelect.value) labelSiteSelect.value = 'all'
}

async function buildLabelSheet(list) {
  for (const url of labelImageUrls) URL.revokeObjectURL(url)
  labelImageUrls = []
  labelGrid.replaceChildren()
  if (list.length === 0) {
    setMessage(labelMessage, 'There are no meters to print labels for.')
    return
  }

  const siteById = new Map(sites.map((site) => [site.id, site]))
  const typeById = new Map(meterTypes.map((type) => [type.id, type]))
  let done = 0
  setMessage(labelMessage, `Preparing QR codes… 0 of ${list.length}`)
  try {
    for (let start = 0; start < list.length; start += 6) {
      const batch = list.slice(start, start + 6)
      const images = await Promise.all(
        batch.map((meter) => apiBlob(`/meters/${meter.id}/qr.png`, { token: session.accessToken })),
      )
      batch.forEach((meter, index) => {
        const url = URL.createObjectURL(images[index])
        labelImageUrls.push(url)

        const figure = document.createElement('figure')
        figure.className = 'qr-label'
        const image = document.createElement('img')
        image.src = url
        image.alt = `QR code for meter ${meter.meter_number}`
        const caption = document.createElement('figcaption')
        const siteName = document.createElement('strong')
        siteName.textContent = siteById.get(meter.site_id)?.name ?? 'Unknown site'
        const typeName = typeById.get(meter.meter_type_id)?.name ?? ''
        caption.append(siteName, document.createElement('br'), `${typeName} · ${meter.meter_number}`)
        figure.append(image, caption)
        labelGrid.append(figure)
      })
      done += batch.length
      setMessage(labelMessage, `Preparing QR codes… ${done} of ${list.length}`)
    }
    setMessage(labelMessage, `${list.length} label${list.length === 1 ? '' : 's'} ready. Press Print, then choose a printer or "Save as PDF".`)
  } catch (error) {
    setMessage(labelMessage, `Unable to build the labels: ${errorText(error)}`)
  }
}

document.querySelector('#open-labels-button').addEventListener('click', () => {
  const choice = labelSiteSelect.value
  const chosen = meters.filter((meter) => choice === 'all' || String(meter.site_id) === choice)
  showView('qr-labels-view')
  void buildLabelSheet(chosen)
})

document.querySelector('#print-labels-button').addEventListener('click', () => window.print())

async function restoreSession() {
  const stored = readSession()
  if (!stored) {
    clearSession()
    showSignIn()
    return
  }
  if (stored.expiresAt <= Date.now()) {
    clearSession()
    showSignIn('Your session expired. Please sign in again.')
    return
  }

  session = stored
  scheduleSignOut()
  showWorkspace(stored.user)
  try {
    const user = await fetchCurrentUser(stored.accessToken)
    saveSession({ ...stored, user })
    showWorkspace(user)
  } catch (error) {
    if (error.status !== 401) setMessage(signInMessage, errorText(error))
  }
}

void restoreSession()
