/**
 * Focus modes — a lightweight iOS/Android-style Focus switch for Hermes Desktop.
 *
 * A mode is a named whitelist of agents (Hermes profiles / bots) and plugins.
 * While a mode is active:
 *   - Bot Mode roster rows and profile-rail squares for unselected agents are hidden.
 *   - Sidebar entries contributed by unselected plugins are hidden.
 * "No mode" is a first-class choice and shows everything.
 *
 * The switch lives in the status bar so it is present on every page. The
 * management page (/focus-modes) is reachable from the switch, the sidebar row,
 * and the command palette.
 *
 * Visibility is presentation-only: this plugin never disables a plugin or stops
 * an agent. The app's contribution registry has no read/unregister door for
 * another plugin's entries, so the filter tags the rendered rows/CSS rather than
 * mutating the registry. The sidebar row for this plugin is exempt so the mode
 * manager can never hide its own way back.
 */

import {
  atom,
  Badge,
  Button,
  Checkbox,
  Codicon,
  cn,
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
  EmptyState,
  haptic,
  host,
  Input,
  PALETTE_AREA,
  ROUTES_AREA,
  SIDEBAR_NAV_AREA,
  Separator,
  usePluginI18n,
  useValue
} from '@hermes/plugin-sdk'
import { useEffect, useMemo, useState } from 'react'
import { jsx, jsxs } from 'react/jsx-runtime'

const ID = 'focus-modes'
const STORAGE_KEY = `hermes.plugin.${ID}.state`
const ROUTE = '/focus-modes'
const HIDE_ATTR = 'data-focus-hidden'

// Desktop DOM hooks used for presentation-only filtering. Kept as constants so
// the selectors live in one place if Desktop markup changes.
const SEL = {
  sidebarNav: '[data-tour^="sidebar-nav-"]',
  rosterRow: '[data-roster-key]',
  profileRail: '[data-slot="profile-rail"]',
  agentGroup: '[data-slot="agent-group"]',
  gatewayGroup: '[data-slot="gateway-group"]',
  gatewayHeading: '[data-slot="gateway-heading"]'
}
const STYLE_ID = 'focus-modes-style'

export const ICONS = [
  'target',
  'flame',
  'home',
  'book',
  'rocket',
  'heart',
  'globe',
  'zap',
  'beaker',
  'coffee',
  'moon',
  'briefcase'
]

const EN = {
  name: 'Focus modes',
  nav: 'Focus',
  switcherAll: 'All',
  switcherTitle: 'Focus mode — choose what is visible',
  noMode: 'No mode',
  noModeHint: 'Show every agent and plugin',
  manage: 'Manage modes…',
  newMode: 'New mode…',
  pageTitle: 'Focus modes',
  pageSubtitle:
    'Choose which agents and plugins belong to a moment. Anything outside the active mode is hidden; No mode shows everything.',
  modes: 'Modes',
  noModeRowHint: 'Everything visible',
  emptyTitle: 'No focus modes yet',
  emptyDescription:
    'Create a mode for the work in front of you, then choose the agents and plugins it keeps on screen.',
  createFirst: 'Create a mode',
  agents: 'Agents',
  agentsHint: 'Profiles and bots that stay visible. A machine disappears when none of its profiles are selected.',
  machines: 'Machines',
  machinesHint: 'Only checked machines appear in the sidebar. All checked means no machine restriction.',
  allMachines: 'Show all',
  noMachines: 'No machines found yet. Open a workspace with a connected gateway.',
  plugins: 'Plugins',
  pluginsHint: 'Plugin entries in the sidebar. Discovered from the plugins currently on screen.',
  noAgents: 'No agents found yet. Open a workspace with a profile or connect a gateway.',
  noPlugins: 'No plugin sidebar entries found. Add a plugin id below if it has no sidebar entry.',
  addPluginPlaceholder: 'Add plugin id (e.g. kanban)',
  add: 'Add',
  activeNow: 'Active now',
  activate: 'Activate',
  deactivate: 'Turn off',
  modeName: 'Mode name',
  namePlaceholder: 'e.g. Deep work',
  icon: 'Icon',
  deleteMode: 'Delete mode',
  confirmDelete: name => `Click again to delete “${name}”`,
  selectedCount: count => `${count} selected`,
  agentCount: count => `${count} ${count === 1 ? 'agent' : 'agents'}`,
  pluginCount: count => `${count} ${count === 1 ? 'plugin' : 'plugins'}`,
  activeBadge: 'Active',
  untitled: 'Untitled mode',
  footerNote:
    'No mode always shows everything. Focus modes only change visibility — they never disable plugins or stop agents.',
  openCommand: 'Focus modes: manage modes',
  clearCommand: 'Focus modes: no mode (show everything)'
}

const $state = atom(createDefaultState())
const $machines = atom([])
const $agents = atom([])
const $discoveredPlugins = atom([])
const $pageSelectedModeId = atom(null)

let api = null
let currentStyle = null
let observer = null
let applyPending = false
let mounted = false
let directoryRefresh = null
let unknownMachineSignature = ''
let retryTimers = []

function cx(...parts) {
  return cn(...parts)
}

function displayModeName(mode, t) {
  return (mode?.name || '').trim() || t('untitled')
}

/** Let the whole checkbox row toggle, not just the 16px box. A click that
 *  lands on the SDK Checkbox itself is left to its own onCheckedChange (so the
 *  two paths never double-toggle); text/caption clicks are handled here. */
function toggleFromRowClick(event, checked, onToggle) {
  const target = event?.target

  if (target && typeof target.closest === 'function' && target.closest('[data-slot="checkbox"]')) {
    return
  }

  event?.preventDefault?.()
  onToggle(!checked)
}

// ── pure state helpers (exported for headless tests) ───────────────────────

export function createDefaultState() {
  return { version: 1, modes: [], activeModeId: null }
}

function cleanStrings(value) {
  if (!Array.isArray(value)) {
    return []
  }

  const seen = new Set()
  const out = []

  for (const item of value) {
    if (typeof item !== 'string' || !item.trim()) {
      continue
    }

    const next = item.trim()

    if (!seen.has(next)) {
      seen.add(next)
      out.push(next)
    }
  }

  return out
}

export function normalizeMode(raw, index = 0) {
  if (!raw || typeof raw !== 'object') {
    return null
  }

  const id = typeof raw.id === 'string' && raw.id.trim() ? raw.id.trim() : `mode-${index + 1}`
  const name = typeof raw.name === 'string' && raw.name.trim() ? raw.name.trim() : 'Untitled mode'
  const icon = ICONS.includes(raw.icon) ? raw.icon : 'target'

  return {
    id,
    name,
    icon,
    // `null` means "no machine restriction" (all machines visible). An array is
    // an explicit whitelist; `[]` hides every machine. Legacy modes stored before
    // machines existed normalize to null, so existing modes keep working.
    machines: raw.machines === null || raw.machines === undefined ? null : cleanStrings(raw.machines),
    agents: cleanStrings(raw.agents),
    plugins: cleanStrings(raw.plugins).filter(id => id !== ID)
  }
}

export function normalizeState(raw) {
  if (!raw || typeof raw !== 'object') {
    return createDefaultState()
  }

  const modes = []
  const ids = new Set()

  if (Array.isArray(raw.modes)) {
    raw.modes.forEach((entry, index) => {
      const mode = normalizeMode(entry, index)

      if (mode && !ids.has(mode.id)) {
        ids.add(mode.id)
        modes.push(mode)
      }
    })
  }

  const activeModeId = modes.some(mode => mode.id === raw.activeModeId) ? raw.activeModeId : null

  return { version: 1, modes, activeModeId }
}

export function activeModeOf(state) {
  const safe = normalizeState(state)

  return safe.modes.find(mode => mode.id === safe.activeModeId) || null
}

export function nextModeId(modes) {
  const taken = new Set((Array.isArray(modes) ? modes : []).map(mode => mode?.id))
  let n = 1

  while (taken.has(`mode-${n}`)) {
    n += 1
  }

  return `mode-${n}`
}

export function createMode(state, overrides = {}) {
  const safe = normalizeState(state)
  const n = safe.modes.length + 1
  const mode = normalizeMode(
    {
      name: `Focus ${n}`,
      icon: 'target',
      machines: null,
      agents: [],
      plugins: [],
      ...overrides,
      id: overrides.id || nextModeId(safe.modes)
    },
    n
  )

  return {
    state: { ...safe, modes: [...safe.modes, mode] },
    mode
  }
}

export function updateMode(state, id, patch) {
  const safe = normalizeState(state)
  const modes = safe.modes.map(mode => {
    if (mode.id !== id) {
      return mode
    }

    const next = { ...mode, ...patch }

    return {
      ...next,
      name: typeof patch.name === 'string' ? patch.name : mode.name || 'Untitled mode',
      icon: ICONS.includes(next.icon) ? next.icon : mode.icon,
      machines:
        patch.machines === undefined
          ? mode.machines
          : patch.machines === null
            ? null
            : cleanStrings(patch.machines),
      agents: patch.agents !== undefined ? cleanStrings(patch.agents) : mode.agents,
      plugins: patch.plugins !== undefined ? cleanStrings(patch.plugins).filter(item => item !== ID) : mode.plugins
    }
  })

  return { ...safe, modes }
}

export function deleteMode(state, id) {
  const safe = normalizeState(state)
  const modes = safe.modes.filter(mode => mode.id !== id)

  return {
    ...safe,
    modes,
    activeModeId: safe.activeModeId === id ? null : safe.activeModeId
  }
}

export function setActiveModeInState(state, id) {
  const safe = normalizeState(state)

  return {
    ...safe,
    activeModeId: safe.modes.some(mode => mode.id === id) ? id : null
  }
}

export function toggleInList(list, item, force) {
  const source = Array.isArray(list) ? list : []
  const next = new Set(source)
  const add = typeof force === 'boolean' ? force : !next.has(item)

  if (add) {
    next.add(item)
  } else {
    next.delete(item)
  }

  return [...next]
}

export function parseAgentKey(key) {
  const raw = typeof key === 'string' ? key : ''
  const split = raw.indexOf('::')

  if (split < 0) {
    return { connectionId: 'legacy', profile: raw }
  }

  return {
    connectionId: raw.slice(0, split) || 'legacy',
    profile: raw.slice(split + 2)
  }
}

function localConnection(id) {
  return !id || id === 'legacy' || id === 'local'
}

export function sameAgent(left, right) {
  if (!left || !right) {
    return false
  }

  if (left === right) {
    return true
  }

  const a = parseAgentKey(left)
  const b = parseAgentKey(right)

  if (!a.profile || a.profile !== b.profile) {
    return false
  }

  if (a.connectionId === b.connectionId) {
    return true
  }

  // A profile-list fallback stores `legacy::<profile>` because it cannot know
  // the real connection id. Let that bridge to a local row, but never to a
  // different (remote) gateway.
  if (a.connectionId === 'legacy' && localConnection(b.connectionId)) {
    return true
  }

  if (b.connectionId === 'legacy' && localConnection(a.connectionId)) {
    return true
  }

  return false
}

export function toggleAgentSelection(selected, key, checked) {
  const withoutEquivalent = cleanStrings(selected).filter(existing => !sameAgent(existing, key))

  if (checked !== true) {
    return withoutEquivalent
  }

  return withoutEquivalent.includes(key) ? withoutEquivalent : [...withoutEquivalent, key]
}

export function agentSelected(key, selected) {
  const list = selected instanceof Set ? [...selected] : Array.isArray(selected) ? selected : []

  return list.some(candidate => sameAgent(candidate, key))
}

export function navPluginId(navId) {
  const value = String(navId || '')
  const split = value.indexOf(':')

  return split > 0 ? value.slice(0, split) : null
}

export function pluginVisibleForMode(pluginId, mode, ownId = ID) {
  if (!mode) {
    return true
  }

  if (!pluginId || pluginId === ownId) {
    return true
  }

  return Array.isArray(mode.plugins) && mode.plugins.includes(pluginId)
}

export function isNavRowVisible(navId, mode, ownId = ID) {
  const pluginId = navPluginId(navId)

  if (!pluginId) {
    return true
  }

  return pluginVisibleForMode(pluginId, mode, ownId)
}

/** A portal machine group is hidden only when it actually contains agent cards
 *  and every one of them was hidden by the active focus mode. An empty machine
 *  (no cards yet) is left alone so the app's own empty state still renders. */
export function machineHiddenByFocus(cardHiddenStates) {
  const states = Array.isArray(cardHiddenStates) ? cardHiddenStates : []

  return states.length > 0 && states.every(Boolean)
}

/** Explicit machine whitelist: null/undefined = all machines allowed. */
export function machineVisibleForMode(machineId, mode) {
  if (!mode || mode.machines === null || mode.machines === undefined) {
    return true
  }

  return Array.isArray(mode.machines) && mode.machines.includes(machineId)
}

/** Next `machines` value after toggling one machine in the editor. `null`
 *  means unrestricted/all checked; toggling back to every known machine
 *  collapses to null so machines added later are visible by default too. */
export function machinesPatchAfterToggle(mode, machineId, checked, allMachineIds) {
  const all = cleanStrings(allMachineIds)
  const current = !mode || mode.machines === null || mode.machines === undefined ? all : mode.machines
  const next = toggleInList(current, machineId, checked === true)

  if (all.length > 0 && all.every(id => next.includes(id))) {
    return null
  }

  return next
}

export function mergePluginRows(discovered, modes) {
  const map = new Map()

  for (const plugin of discovered || []) {
    if (plugin?.id && plugin.id !== ID) {
      map.set(plugin.id, plugin.label || plugin.id)
    }
  }

  for (const mode of modes || []) {
    for (const pluginId of mode.plugins || []) {
      if (pluginId !== ID && !map.has(pluginId)) {
        map.set(pluginId, pluginId)
      }
    }
  }

  return [...map.entries()].map(([id, label]) => ({ id, label }))
}

// ── persistence + live atoms ───────────────────────────────────────────────

function loadState() {
  if (!api) {
    return createDefaultState()
  }

  try {
    return normalizeState(api.storage.get('state', null))
  } catch {
    return createDefaultState()
  }
}

function stateForSave(next) {
  const safe = normalizeState(next)

  return {
    ...safe,
    modes: safe.modes.map(mode => ({
      ...mode,
      name: (next?.modes || []).find(entry => entry?.id === mode.id)?.name ?? mode.name
    }))
  }
}

function saveState(next) {
  const safe = stateForSave(next)
  $state.set(safe)

  if (api) {
    api.storage.set('state', safe)
  }

  scheduleApply()
  refreshPlugins()
}

function addModeFromUi(overrides) {
  const result = createMode($state.get(), overrides)
  saveState(result.state)
  $pageSelectedModeId.set(result.mode.id)

  return result.mode
}

function updateModeFromUi(id, patch) {
  saveState(updateMode($state.get(), id, patch))
}

function removeModeFromUi(id) {
  const next = deleteMode($state.get(), id)
  saveState(next)
  $pageSelectedModeId.set(next.modes[0]?.id || null)
}

function setActiveFromUi(id) {
  const current = normalizeState($state.get())
  const nextId = current.modes.some(mode => mode.id === id) ? id : null
  saveState({ ...current, activeModeId: nextId })
  haptic('tap')
}

// ── agent + plugin discovery ───────────────────────────────────────────────

function defaultAgentDisplay(name) {
  const clean = String(name || '').trim()

  return clean.toLowerCase() === 'default' ? 'Hermes' : clean
}

function uniqueLabels(values) {
  const out = []

  for (const value of values) {
    const clean = typeof value === 'string' ? value.trim() : ''

    if (clean && !out.includes(clean)) {
      out.push(clean)
    }
  }

  return out
}

function profileLabels(profile) {
  return uniqueLabels([profile.bot_title, profile.display_name, defaultAgentDisplay(profile.name), profile.name])
}

export function agentDefaultAlias(profile, agent, profileRow, machineLabel) {
  if (profile !== 'default' || !machineLabel) {
    return ''
  }

  const handle = String(agent.handle || '').toLowerCase()
  const rowTitle = String(profileRow?.bot_title || profileRow?.display_name || '').toLowerCase()
  const titled =
    Boolean(agent.profileMetadata?.title || agent.profileMetadata?.display_name) ||
    Boolean(handle && handle !== 'default' && handle !== 'hermes') ||
    Boolean(rowTitle && rowTitle !== 'default' && rowTitle !== 'hermes')

  return titled ? '' : machineLabel
}

function activeConnectionId() {
  try {
    const value = host.state?.connectionId?.get?.()

    return typeof value === 'string' && value.trim() ? value.trim() : null
  } catch {
    return null
  }
}

async function refreshAgentsNow() {
  const rows = []
  const seen = new Set()
  const machineMap = new Map()
  const sameConnection = (left, right) =>
    left === right || (localConnection(left) && localConnection(right))

  const addMachine = (rawId, label, aliases = []) => {
    const id = !rawId || rawId === 'legacy' || rawId === 'local' ? 'local' : String(rawId)
    const existing = machineMap.get(id) || {
      id,
      label: '',
      labels: []
    }
    const nextLabels = uniqueLabels([
      existing.label,
      ...existing.labels,
      label,
      ...aliases,
      id,
      ...(id === 'local' ? ['This device'] : [])
    ])

    existing.label = existing.label || nextLabels[0] || id
    existing.labels = nextLabels
    machineMap.set(id, existing)
  }

  const hasRosterApi = typeof host.agents === 'function'
  let roster = null

  try {
    if (hasRosterApi) {
      roster = await host.agents()
    }
  } catch {
    // Older Desktop builds or a transiently unavailable roster fall through to
    // a connection-scoped profile list when the owner is known.
  }

  for (const source of roster?.sources || []) {
    if (source?.connectionId) {
      addMachine(source.connectionId, source.label || source.connectionId, [source.label, source.connectionId])
    }
  }

  const rosterConnections = new Set()
  const sourceLabelByConnection = new Map()

  for (const agent of roster?.agents || []) {
    if (agent.connectionId) {
      rosterConnections.add(agent.connectionId)
    }
  }

  for (const source of roster?.sources || []) {
    if (source?.connectionId) {
      rosterConnections.add(source.connectionId)
      if (source.label) {
        sourceLabelByConnection.set(source.connectionId, source.label)
      }
    }
  }

  const active = activeConnectionId()
  const rosterIds = [...rosterConnections]
  let profileConnectionId = active

  if (!profileConnectionId) {
    if (!hasRosterApi) {
      profileConnectionId = 'local'
    } else if (rosterIds.length === 1) {
      profileConnectionId = rosterIds[0]
    } else {
      profileConnectionId = null
    }
  }

  const profiles = []

  if (profileConnectionId && typeof host.profiles?.list === 'function') {
    try {
      const response =
        hasRosterApi && profileConnectionId
          ? await host.profiles.list({ connectionId: profileConnectionId })
          : await host.profiles.list()
      const fetched = Array.isArray(response)
        ? response
        : Array.isArray(response?.profiles)
          ? response.profiles
          : []

      profiles.push(...fetched)
    } catch {
      // The gateway may still be dialing; the roster route below is the fallback.
    }
  }

  const profileByName = new Map(profiles.map(profile => [profile.name, profile]))

  for (const agent of roster?.agents || []) {
    const profile = agent.targetProfile || agent.profile || agent.name

    if (!profile) {
      continue
    }

    const connectionId = agent.connectionId || profileConnectionId || 'legacy'
    const key = `${connectionId}::${profile}`
    const profileRow = sameConnection(connectionId, profileConnectionId) ? profileByName.get(profile) : null
    const machineLabel =
      sourceLabelByConnection.get(connectionId) ||
      agent.connectionLabel ||
      (connectionId !== 'legacy' && connectionId !== 'local' ? connectionId : '')
    const defaultAlias = agentDefaultAlias(profile, agent, profileRow, machineLabel)
    const labels = uniqueLabels([
      profileRow?.bot_title,
      agent.profileMetadata?.title,
      profileRow?.display_name,
      agent.profileMetadata?.display_name,
      agent.handle,
      defaultAlias,
      defaultAgentDisplay(profile),
      profile
    ])

    addMachine(connectionId, agent.connectionLabel || connectionId, [agent.connectionLabel, connectionId])

    if (seen.has(key)) {
      continue
    }

    seen.add(key)
    rows.push({
      key,
      profile,
      label: labels[0] || profile,
      labels,
      detail: agent.connectionLabel || (agent.connectionId && agent.connectionId !== 'legacy' ? agent.connectionId : '')
    })
  }

  if (profiles.length > 0 && profileConnectionId) {
    addMachine(
      profileConnectionId,
      profileConnectionId === 'local' ? 'This device' : profileConnectionId,
      [profileConnectionId]
    )
  }

  for (const profile of profiles) {
    if (!profileConnectionId) {
      break
    }

    const key = `${profileConnectionId}::${profile.name}`

    if (
      rows.some(row => {
        const existingConnection = parseAgentKey(row.key).connectionId

        return row.profile === profile.name && sameConnection(existingConnection, profileConnectionId)
      })
    ) {
      continue
    }

    if (!seen.has(key)) {
      seen.add(key)
      const labels = profileLabels(profile)
      rows.push({
        key,
        profile: profile.name,
        label: labels[0] || profile.name,
        labels,
        detail: profileConnectionId === 'local' ? '' : profileConnectionId
      })
    }
  }

  for (const mode of $state.get().modes) {
    for (const key of mode.agents) {
      if (rows.some(row => row.key === key)) {
        continue
      }

      const parsed = parseAgentKey(key)
      const labels = uniqueLabels([defaultAgentDisplay(parsed.profile), parsed.profile])
      rows.push({
        key,
        profile: parsed.profile,
        label: labels[0] || key,
        labels,
        detail: parsed.connectionId === 'legacy' ? '' : parsed.connectionId
      })
    }

    for (const machineId of mode.machines || []) {
      addMachine(machineId, machineId, [machineId])
    }
  }

  rows.sort((a, b) => a.label.localeCompare(b.label))
  $agents.set(rows)

  const machines = [...machineMap.values()].sort((a, b) => a.label.localeCompare(b.label))
  $machines.set(machines)
}

function refreshAgents() {
  if (directoryRefresh) {
    return directoryRefresh
  }

  directoryRefresh = refreshAgentsNow().finally(() => {
    directoryRefresh = null
    scheduleApply()
  })

  return directoryRefresh
}

/** At app boot the roster/gateway can still be settling when a disk plugin
 *  registers, and the portal sidebar matches agents by display label (not by
 *  profile key). Retry a few times while a mode is active or the directory is
 *  still empty, so the cards are filtered as soon as the roster lands. */
function scheduleDirectoryRefreshes() {
  if (typeof window === 'undefined' || typeof window.setTimeout !== 'function') {
    return
  }

  for (const delay of [1200, 3500, 8000]) {
    const timer = window.setTimeout(() => {
      if (!mounted) {
        return
      }

      if ($agents.get().length === 0 || $state.get().activeModeId) {
        void refreshAgents()
      }
    }, delay)

    retryTimers.push(timer)
  }
}

function discoverPluginRows() {
  const map = new Map()

  if (typeof document !== 'undefined') {
    for (const element of document.querySelectorAll(SEL.sidebarNav)) {
      const tour = element.getAttribute('data-tour') || ''
      const navId = tour.slice('sidebar-nav-'.length)
      const pluginId = navPluginId(navId)

      if (!pluginId || pluginId === ID) {
        continue
      }

      const label = (element.textContent || '').trim() || pluginId

      if (!map.has(pluginId)) {
        map.set(pluginId, label)
      }
    }
  }

  try {
    const decisions = typeof host.pluginDecisions?.get === 'function' ? host.pluginDecisions.get() : {}

    for (const pluginId of Object.keys(decisions || {})) {
      if (pluginId !== ID && !map.has(pluginId)) {
        map.set(pluginId, pluginId)
      }
    }
  } catch {
    // Discovery is best-effort.
  }

  const rows = mergePluginRows([...map.entries()].map(([id, label]) => ({ id, label })), $state.get().modes)
  const previous = $discoveredPlugins.get()
  const changed =
    previous.length !== rows.length ||
    previous.some((row, index) => row.id !== rows[index]?.id || row.label !== rows[index]?.label)

  if (changed) {
    $discoveredPlugins.set(rows)
  }
}

function refreshPlugins() {
  if (typeof document === 'undefined') {
    return
  }

  discoverPluginRows()
}

// ── visibility filter (tag rendered rows; CSS hides marked nodes) ──────────

function markHidden(element, hide) {
  if (!element) {
    return
  }

  if (hide) {
    element.setAttribute(HIDE_ATTR, 'true')
  } else {
    element.removeAttribute(HIDE_ATTR)
  }
}

function clearHiddenMarks(root) {
  if (!root) {
    return
  }

  for (const element of root.querySelectorAll(`[${HIDE_ATTR}]`)) {
    element.removeAttribute(HIDE_ATTR)
  }
}

function directoryLabels(agent) {
  return uniqueLabels([...(agent.labels || []), agent.label, agent.profile])
}

export function directoryLabelForButton(ariaLabel, agents) {
  if (!ariaLabel) {
    return null
  }

  for (const agent of agents) {
    for (const label of directoryLabels(agent)) {
      if (
        ariaLabel === label ||
        ariaLabel.startsWith(`${label} ·`) ||
        ariaLabel.startsWith(`${label}·`) ||
        ariaLabel.startsWith(`${label},`) ||
        ariaLabel.startsWith(`${label} —`) ||
        ariaLabel.startsWith(`${label} -`)
      ) {
        return agent
      }
    }
  }

  return null
}

function machineLabelMatch(ariaLabel, machines) {
  if (!ariaLabel) {
    return null
  }

  let best = null

  for (const machine of machines) {
    for (const label of uniqueLabels([...(machine.labels || []), machine.label, machine.id])) {
      if (!label) {
        continue
      }

      let score = 0

      if (ariaLabel === label || ariaLabel.startsWith(`${label},`)) {
        score = label.length * 2
      } else if (
        ariaLabel.startsWith(`${label} ·`) ||
        ariaLabel.startsWith(`${label} —`) ||
        ariaLabel.startsWith(`${label} -`)
      ) {
        score = label.length
      }

      if (score > 0 && (!best || score > best.score)) {
        best = { machine, score }
      }
    }
  }

  return best
}

function machinesForExactLabel(ariaLabel, machines) {
  const label = String(ariaLabel || '').trim()

  if (!label) {
    return []
  }

  return machines.filter(machine =>
    uniqueLabels([...(machine.labels || []), machine.label, machine.id]).includes(label)
  )
}

/** The redesigned ("portal") sidebar wraps each machine's agents in a
 *  `data-slot="gateway-group"` whose heading carries the machine label. */
function directoryLabelForMachine(ariaLabel, machines) {
  return machinesForExactLabel(ariaLabel, machines)[0] || null
}

function agentMachineMatches(agent, machine) {
  const parsed = parseAgentKey(agent.key || '')
  const connection = parsed.connectionId
  const machineId = machine?.id

  if (connection === machineId || (localConnection(connection) && localConnection(machineId))) {
    return true
  }

  if (machineId) {
    return false
  }

  return Boolean(
    agent.detail &&
      uniqueLabels([machine?.label, ...(machine?.labels || [])]).includes(agent.detail)
  )
}

function agentLabelMatch(agent, ariaLabel) {
  let best = 0

  for (const label of directoryLabels(agent)) {
    if (!label) {
      continue
    }

    if (
      ariaLabel === label ||
      ariaLabel.startsWith(`${label} ·`) ||
      ariaLabel.startsWith(`${label}·`) ||
      ariaLabel.startsWith(`${label},`) ||
      ariaLabel.startsWith(`${label} —`) ||
      ariaLabel.startsWith(`${label} -`)
    ) {
      best = Math.max(best, label.length)
    }
  }

  return best
}

function agentsForLabel(ariaLabel, agents) {
  let bestScore = 0
  let best = []

  for (const agent of agents) {
    const score = agentLabelMatch(agent, ariaLabel)

    if (score === 0) {
      continue
    }

    if (score > bestScore) {
      bestScore = score
      best = [agent]
    } else if (score === bestScore) {
      best.push(agent)
    }
  }

  return best
}

export function machineAllowedForHeading(mode, headingMatches) {
  if (!mode || !Array.isArray(mode.machines)) {
    return true
  }

  const matches = Array.isArray(headingMatches) ? headingMatches : []

  if (matches.length === 0) {
    return false
  }

  return matches.every(machine => machineVisibleForMode(machine.id, mode))
}

/** The redesigned ("portal") sidebar renders one `data-slot="agent-group"` card
 *  per agent, labelled `${agent.label} · ${gateway}`. There is no profile id on
 *  the node, so match complete agent labels plus the owning gateway label,
 *  preferring the longest exact combination instead of splitting on the first
 *  separator. When the card sits inside a known gateway group, that parent
 *  machine is authoritative over the visible suffix. */
export function directoryLabelForAgentGroup(ariaLabel, agents, machines = [], ownerMachine = null) {
  if (!ariaLabel) {
    return null
  }

  if (ownerMachine) {
    let bestOwned = null
    let bestAny = null

    for (const agent of agents) {
      const score = agentLabelMatch(agent, ariaLabel)

      if (score === 0) {
        continue
      }

      if (agentMachineMatches(agent, ownerMachine)) {
        if (!bestOwned || score > bestOwned.score) {
          bestOwned = { agent, score }
        }
      }

      if (!bestAny || score > bestAny.score) {
        bestAny = { agent, score }
      }
    }

    if (bestOwned) {
      return bestOwned.agent
    }

    return ownerMachine.id ? null : bestAny?.agent || null
  }

  const matches = []

  for (const agent of agents) {
    for (const label of directoryLabels(agent)) {
      if (!label) {
        continue
      }

      if (ariaLabel === label) {
        matches.push({ agent, score: label.length * 2 })
      } else if (
        ariaLabel.startsWith(`${label},`) ||
        ariaLabel.startsWith(`${label} —`) ||
        ariaLabel.startsWith(`${label} -`)
      ) {
        matches.push({ agent, score: label.length + 1 })
      }

      for (const separator of [' · ', '·']) {
        const prefix = `${label}${separator}`

        if (!ariaLabel.startsWith(prefix)) {
          continue
        }

        const suffix = ariaLabel.slice(prefix.length).trim()

        if (!suffix) {
          continue
        }

        const machineMatch = machineLabelMatch(suffix, machines)

        if (machineMatch) {
          if (agentMachineMatches(agent, machineMatch.machine)) {
            matches.push({ agent, score: label.length + machineMatch.score + 10 })
          }
        } else if (agent.detail && suffix === agent.detail) {
          matches.push({ agent, score: label.length + suffix.length })
        }
      }
    }
  }

  if (matches.length === 0) {
    return null
  }

  matches.sort((a, b) => b.score - a.score)

  return matches[0].agent
}

function applyVisibility() {
  if (!mounted || typeof document === 'undefined' || !document.documentElement) {
    return
  }

  const root = document.documentElement
  const state = normalizeState($state.get())
  const mode = state.modes.find(entry => entry.id === state.activeModeId) || null

  if (!mode) {
    root.removeAttribute('data-focus-mode')
    unknownMachineSignature = ''
    clearHiddenMarks(document)
    return
  }

  root.setAttribute('data-focus-mode', mode.id)
  const selectedAgents = new Set(mode.agents)
  const agents = $agents.get()
  const machines = $machines.get()

  for (const row of document.querySelectorAll(SEL.rosterRow)) {
    const key = row.getAttribute('data-roster-key') || ''

    markHidden(row, !agentSelected(key, selectedAgents))
  }

  const rail = document.querySelector(SEL.profileRail)

  if (rail) {
    for (const button of rail.querySelectorAll('button[aria-label]')) {
      const profile = button.getAttribute('data-profile') || ''
      const connectionId = button.getAttribute('data-connection-id') || ''
      let agent = null

      if (profile && connectionId) {
        const railKey = `${connectionId}::${profile}`
        agent = agents.find(row => sameAgent(row.key, railKey)) || { key: railKey }
      } else {
        agent = directoryLabelForButton(button.getAttribute('aria-label') || '', agents)
      }

      if (agent) {
        markHidden(button, !agentSelected(agent.key, selectedAgents))
      } else {
        button.removeAttribute(HIDE_ATTR)
      }
    }
  }

  const hasMachineWhitelist = Array.isArray(mode.machines)
  const unknownMachineLabels = new Set()
  const handledAgentCards = new Set()

  for (const machine of document.querySelectorAll(SEL.gatewayGroup)) {
    const cards = typeof machine.querySelectorAll === 'function' ? [...machine.querySelectorAll(SEL.agentGroup)] : []
    const heading =
      typeof machine.querySelector === 'function' ? machine.querySelector(SEL.gatewayHeading) : null
    const headingLabel = heading?.getAttribute('aria-label') || machine.getAttribute('aria-label') || ''
    const headingMatches = machinesForExactLabel(headingLabel, machines)
    const ambiguousHeading = headingMatches.length > 1
    const directoryMachine = headingMatches.length === 1 ? headingMatches[0] : null
    const ownerMachine =
      directoryMachine ||
      (headingLabel && !ambiguousHeading ? { id: null, label: headingLabel, labels: [headingLabel] } : null)

    if (!directoryMachine && hasMachineWhitelist && headingLabel) {
      unknownMachineLabels.add(headingLabel)
    }

    for (const card of cards) {
      handledAgentCards.add(card)
      const ariaLabel = card.getAttribute('aria-label') || ''

      if (ambiguousHeading) {
        const candidates = agentsForLabel(ariaLabel, agents)

        if (candidates.length > 0) {
          markHidden(card, !candidates.every(agent => agentSelected(agent.key, selectedAgents)))
        } else {
          card.removeAttribute(HIDE_ATTR)
        }
      } else {
        const agent = directoryLabelForAgentGroup(ariaLabel, agents, machines, ownerMachine)

        if (agent) {
          markHidden(card, !agentSelected(agent.key, selectedAgents))
        } else {
          card.removeAttribute(HIDE_ATTR)
        }
      }
    }

    const allowed = machineAllowedForHeading(mode, headingMatches)
    const hide = !allowed || machineHiddenByFocus(cards.map(card => card.getAttribute(HIDE_ATTR) === 'true'))

    markHidden(machine, hide)
  }

  for (const group of document.querySelectorAll(SEL.agentGroup)) {
    if (handledAgentCards.has(group)) {
      continue
    }

    const agent = directoryLabelForAgentGroup(group.getAttribute('aria-label') || '', agents, machines)

    if (agent) {
      markHidden(group, !agentSelected(agent.key, selectedAgents))
    } else {
      group.removeAttribute(HIDE_ATTR)
    }
  }

  // Refresh the directory once per distinct set of unmatched headings. Repeating
  // the same refresh after every apply would loop on a persistently unknown row.
  const nextUnknownSignature = [...unknownMachineLabels].sort().join('\u0000')

  if (nextUnknownSignature !== unknownMachineSignature) {
    unknownMachineSignature = nextUnknownSignature

    if (nextUnknownSignature) {
      void refreshAgents()
    }
  }

  for (const label of document.querySelectorAll(SEL.sidebarNav)) {
    const tour = label.getAttribute('data-tour') || ''
    const navId = tour.slice('sidebar-nav-'.length)
    const visible = isNavRowVisible(navId, mode, ID)
    const row = label.closest('li') || label.closest('button') || label

    markHidden(row, !visible)
  }
}

function scheduleApply() {
  if (!mounted || applyPending || typeof window === 'undefined' || typeof window.requestAnimationFrame !== 'function') {
    return
  }

  applyPending = true
  window.requestAnimationFrame(() => {
    applyPending = false

    if (mounted) {
      applyVisibility()
    }
  })
}

// ── styles ────────────────────────────────────────────────────────────────

const CSS = `
[${HIDE_ATTR}="true"] { display: none !important; }

.fm-switcher {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  height: 100%;
  max-width: 190px;
  padding: 0 6px;
  border: 0;
  border-radius: 0;
  background: transparent;
  color: var(--ui-text-tertiary);
  font: inherit;
  font-size: 0.6875rem;
  line-height: 1;
  cursor: pointer;
  transition: background-color 120ms ease, color 120ms ease;
}
.fm-switcher:hover {
  background: var(--ui-control-hover-background);
  color: var(--ui-text-primary);
}
.fm-switcher-active {
  color: var(--ui-text-primary);
}
.fm-switcher-label {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fm-switcher-dot {
  width: 5px;
  height: 5px;
  flex: none;
  border-radius: 50%;
  background: var(--ui-accent);
}
.fm-menu {
  min-width: 230px;
}
.fm-menu-item {
  display: flex;
  align-items: center;
  gap: 8px;
}
.fm-menu-copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 2px;
}
.fm-menu-title {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fm-menu-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ui-text-tertiary);
  font-size: 0.6875rem;
}
.fm-menu-check {
  margin-left: auto;
  color: var(--ui-accent);
}

.fm-page {
  box-sizing: border-box;
  height: 100%;
  overflow: auto;
  padding: 22px 24px 32px;
  color: var(--ui-text-primary);
}
.fm-shell {
  display: flex;
  width: 100%;
  max-width: 1020px;
  margin: 0 auto;
  flex-direction: column;
  gap: 18px;
}
.fm-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: 16px;
}
.fm-title {
  margin: 0;
  font-size: 1.35rem;
  font-weight: 600;
  letter-spacing: -0.02em;
}
.fm-subtitle {
  max-width: 66ch;
  margin: 6px 0 0;
  color: var(--ui-text-tertiary);
  font-size: 0.8125rem;
  line-height: 1.5;
}
.fm-layout {
  display: grid;
  grid-template-columns: minmax(210px, 280px) minmax(0, 1fr);
  align-items: start;
  gap: 16px;
}
@media (max-width: 780px) {
  .fm-layout { grid-template-columns: minmax(0, 1fr); }
  .fm-page { padding: 16px; }
  .fm-head { flex-direction: column; }
}
.fm-card {
  box-sizing: border-box;
  border: 1px solid var(--ui-stroke-tertiary);
  border-radius: 10px;
  background: var(--ui-panel-background, var(--ui-sidebar-surface-background));
  padding: 14px;
}
.fm-section-label {
  padding: 2px 6px 7px;
  color: var(--ui-text-quaternary);
  font-size: 0.6875rem;
  font-weight: 600;
  letter-spacing: 0.06em;
  text-transform: uppercase;
}
.fm-mode-list {
  display: flex;
  flex-direction: column;
  gap: 3px;
}
.fm-mode-row {
  display: flex;
  width: 100%;
  align-items: center;
  gap: 9px;
  box-sizing: border-box;
  border: 1px solid transparent;
  border-radius: 7px;
  background: transparent;
  padding: 8px 8px;
  color: var(--ui-text-secondary, var(--ui-text-primary));
  font: inherit;
  text-align: left;
  cursor: pointer;
}
.fm-mode-row:hover {
  background: var(--ui-control-hover-background);
  color: var(--ui-text-primary);
}
.fm-mode-row-selected {
  border-color: var(--ui-stroke-tertiary);
  background: var(--ui-control-active-background);
  color: var(--ui-text-primary);
}
.fm-mode-row-copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 2px;
}
.fm-mode-row-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-size: 0.8125rem;
  font-weight: 500;
}
.fm-mode-row-sub {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  color: var(--ui-text-tertiary);
  font-size: 0.6875rem;
}
.fm-mode-row-dot {
  width: 6px;
  height: 6px;
  flex: none;
  border-radius: 50%;
  background: var(--ui-accent);
}
.fm-editor {
  display: flex;
  min-width: 0;
  flex-direction: column;
  gap: 14px;
}
.fm-editor-head {
  display: flex;
  align-items: flex-start;
  gap: 12px;
}
.fm-icon-badge {
  display: grid;
  width: 34px;
  height: 34px;
  flex: none;
  place-items: center;
  border: 1px solid var(--ui-stroke-tertiary);
  border-radius: 9px;
  background: var(--ui-control-active-background);
  color: var(--ui-text-primary);
}
.fm-editor-name {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 6px;
}
.fm-field-label {
  color: var(--ui-text-tertiary);
  font-size: 0.6875rem;
  font-weight: 500;
}
.fm-editor-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.fm-icon-picker {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
}
.fm-icon-choice {
  display: grid;
  width: 28px;
  height: 28px;
  place-items: center;
  border: 1px solid transparent;
  border-radius: 6px;
  background: transparent;
  color: var(--ui-text-tertiary);
  cursor: pointer;
}
.fm-icon-choice:hover {
  background: var(--ui-control-hover-background);
  color: var(--ui-text-primary);
}
.fm-icon-choice-selected {
  border-color: var(--ui-stroke-tertiary);
  background: var(--ui-control-active-background);
  color: var(--ui-text-primary);
}
.fm-columns {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  align-items: start;
  gap: 14px;
}
@media (max-width: 940px) {
  .fm-columns { grid-template-columns: minmax(0, 1fr); }
}
.fm-card-title {
  margin: 0;
  font-size: 0.875rem;
  font-weight: 600;
}
.fm-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}
.fm-machine-list {
  max-height: 170px;
}
.fm-hint {
  margin: 4px 0 10px;
  color: var(--ui-text-tertiary);
  font-size: 0.75rem;
  line-height: 1.45;
}
.fm-list {
  display: flex;
  max-height: 310px;
  flex-direction: column;
  gap: 2px;
  overflow-y: auto;
  padding-right: 3px;
}
.fm-check-row {
  display: flex;
  align-items: flex-start;
  gap: 9px;
  border-radius: 6px;
  padding: 6px 6px;
  cursor: pointer;
}
.fm-check-row:hover {
  background: var(--ui-control-hover-background);
}
.fm-check-copy {
  display: flex;
  min-width: 0;
  flex: 1;
  flex-direction: column;
  gap: 1px;
}
.fm-check-title {
  overflow: hidden;
  color: var(--ui-text-primary);
  font-size: 0.8125rem;
  line-height: 1.35;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fm-check-sub {
  overflow: hidden;
  color: var(--ui-text-tertiary);
  font-size: 0.6875rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.fm-empty-inline {
  padding: 8px 4px;
  color: var(--ui-text-tertiary);
  font-size: 0.75rem;
  line-height: 1.45;
}
.fm-add-row {
  display: flex;
  gap: 6px;
  margin-top: 10px;
}
.fm-add-row > :first-child {
  min-width: 0;
  flex: 1;
}
.fm-editor-foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}
.fm-foot-note {
  max-width: 62ch;
  margin: 0;
  color: var(--ui-text-quaternary);
  font-size: 0.6875rem;
  line-height: 1.45;
}
.fm-empty {
  display: flex;
  min-height: 300px;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 12px;
  text-align: center;
}
`

function mountDom() {
  mounted = true

  if (typeof document === 'undefined' || !document.head) {
    return
  }

  currentStyle = document.getElementById(STYLE_ID)

  if (!currentStyle) {
    currentStyle = document.createElement('style')
    currentStyle.id = STYLE_ID
    currentStyle.textContent = CSS
    document.head.appendChild(currentStyle)
  }

  if (typeof MutationObserver === 'function' && document.body) {
    const observedRoot = document.body
    observer = new MutationObserver(scheduleApply)
    observer.observe(observedRoot, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ['aria-label']
    })
  }

  scheduleApply()
}

function unmountDom() {
  mounted = false

  if (observer) {
    observer.disconnect()
    observer = null
  }

  if (typeof document !== 'undefined') {
    clearHiddenMarks(document)
    document.documentElement?.removeAttribute('data-focus-mode')

    if (currentStyle) {
      currentStyle.remove()
    }
  }

  currentStyle = null
}

// ── UI ────────────────────────────────────────────────────────────────────

function modeSummary(mode, t) {
  return `${t('agentCount', mode.agents.length)} · ${t('pluginCount', mode.plugins.length)}`
}

function ModeSwitcher() {
  const t = usePluginI18n(ID)
  const state = useValue($state)
  const active = activeModeOf(state)
  const modes = state.modes

  return jsxs(DropdownMenu, {
    children: [
      jsx(DropdownMenuTrigger, {
        asChild: true,
        children: jsxs('button', {
          className: cx('fm-switcher', active && 'fm-switcher-active'),
          'data-slot': 'focus-mode-switcher',
          title: active ? `${t('switcherTitle')} — ${displayModeName(active, t)}` : t('switcherTitle'),
          type: 'button',
          children: [
            jsx(Codicon, { name: active ? active.icon : 'layers', size: '0.75rem' }),
            jsx('span', { className: 'fm-switcher-label', children: active ? displayModeName(active, t) : t('switcherAll') }),
            active ? jsx('span', { className: 'fm-switcher-dot' }) : null
          ].filter(Boolean)
        })
      }),
      jsxs(DropdownMenuContent, {
        align: 'end',
        className: 'fm-menu',
        side: 'top',
        sideOffset: 8,
        children: [
          jsxs(DropdownMenuItem, {
            className: 'fm-menu-item',
            onSelect: () => setActiveFromUi(null),
            children: [
              jsx(Codicon, { name: 'layers', size: '0.85rem' }),
              jsxs('span', {
                className: 'fm-menu-copy',
                children: [
                  jsx('span', { className: 'fm-menu-title', children: t('noMode') }),
                  jsx('span', { className: 'fm-menu-sub', children: t('noModeHint') })
                ]
              }),
              !active ? jsx(Codicon, { className: 'fm-menu-check', name: 'check', size: '0.85rem' }) : null
            ].filter(Boolean)
          }),
          jsx(DropdownMenuSeparator, {}),
          ...(modes.length
            ? modes.map(mode =>
                jsxs(
                  DropdownMenuItem,
                  {
                    className: 'fm-menu-item',
                    onSelect: () => setActiveFromUi(mode.id),
                    children: [
                      jsx(Codicon, { name: mode.icon, size: '0.85rem' }),
                      jsxs('span', {
                        className: 'fm-menu-copy',
                        children: [
                          jsx('span', { className: 'fm-menu-title', children: displayModeName(mode, t) }),
                          jsx('span', { className: 'fm-menu-sub', children: modeSummary(mode, t) })
                        ]
                      }),
                      active?.id === mode.id
                        ? jsx(Codicon, { className: 'fm-menu-check', name: 'check', size: '0.85rem' })
                        : null
                    ].filter(Boolean)
                  },
                  mode.id
                )
              )
            : [jsx(DropdownMenuItem, { className: 'fm-menu-item', disabled: true, children: jsx('span', { className: 'fm-menu-sub', children: t('emptyTitle') }) }, 'empty')]),
          jsx(DropdownMenuSeparator, {}),
          jsx(DropdownMenuItem, {
            className: 'fm-menu-item',
            onSelect: () => {
              addModeFromUi({})
              host.navigate(ROUTE)
            },
            children: [
              jsx(Codicon, { name: 'add', size: '0.85rem' }),
              jsx('span', { children: t('newMode') })
            ]
          }),
          jsx(DropdownMenuItem, {
            className: 'fm-menu-item',
            onSelect: () => host.navigate(ROUTE),
            children: [
              jsx(Codicon, { name: 'sliders', size: '0.85rem' }),
              jsx('span', { children: t('manage') })
            ]
          })
        ]
      })
    ]
  })
}

function ModeListRow({ active, mode, selected, t, onSelect }) {
  return jsxs('button', {
    className: cx('fm-mode-row', selected && 'fm-mode-row-selected'),
    'data-slot': 'focus-mode-row',
    onClick: onSelect,
    type: 'button',
    children: [
      jsx(Codicon, { name: mode ? mode.icon : 'layers', size: '0.9rem' }),
      jsxs('span', {
        className: 'fm-mode-row-copy',
        children: [
          jsx('span', { className: 'fm-mode-row-name', children: mode ? displayModeName(mode, t) : t('noMode') }),
          jsx('span', { className: 'fm-mode-row-sub', children: mode ? modeSummary(mode, t) : t('noModeRowHint') })
        ]
      }),
      mode && active ? jsx('span', { className: 'fm-mode-row-dot', title: t('activeBadge') }) : null
    ].filter(Boolean)
  })
}

function FocusModesPage() {
  const t = usePluginI18n(ID)
  const state = useValue($state)
  const agents = useValue($agents)
  const machines = useValue($machines)
  const discoveredPlugins = useValue($discoveredPlugins)
  const selectedId = useValue($pageSelectedModeId)
  const [pluginDraft, setPluginDraft] = useState('')
  const [confirmDelete, setConfirmDelete] = useState(false)

  const active = activeModeOf(state)
  const selected = state.modes.find(mode => mode.id === selectedId) || active || state.modes[0] || null
  const machineRows = useMemo(() => {
    const map = new Map((machines || []).map(machine => [machine.id, machine]))

    for (const mode of state.modes) {
      for (const machineId of mode.machines || []) {
        if (!map.has(machineId)) {
          map.set(machineId, { id: machineId, label: machineId, labels: [machineId] })
        }
      }
    }

    return [...map.values()].sort((a, b) => (a.label || a.id).localeCompare(b.label || b.id))
  }, [machines, state.modes])
  const pluginRows = useMemo(
    () => mergePluginRows(discoveredPlugins, state.modes),
    [discoveredPlugins, state.modes]
  )

  useEffect(() => {
    void refreshAgents()

    if (typeof window === 'undefined') {
      return undefined
    }

    refreshPlugins()
    const timer = window.setInterval(refreshPlugins, 1500)

    return () => window.clearInterval(timer)
  }, [])

  useEffect(() => {
    setConfirmDelete(false)
  }, [selected?.id])

  const addPluginId = () => {
    const pluginId = pluginDraft.trim().split(/[\s:]/)[0]

    if (!pluginId || !selected || pluginId === ID) {
      return
    }

    updateModeFromUi(selected.id, { plugins: toggleInList(selected.plugins, pluginId, true) })
    setPluginDraft('')
  }

  const toggleAgent = (mode, key, checked) => {
    updateModeFromUi(mode.id, { agents: toggleAgentSelection(mode.agents, key, checked === true) })
  }

  const togglePlugin = (mode, pluginId, checked) => {
    updateModeFromUi(mode.id, { plugins: toggleInList(mode.plugins, pluginId, checked === true) })
  }

  const machineChecked = (mode, machineId) =>
    mode.machines === null || mode.machines === undefined ? true : mode.machines.includes(machineId)

  const toggleMachine = (mode, machineId, checked) => {
    const machinesPatch = machinesPatchAfterToggle(
      mode,
      machineId,
      checked === true,
      machineRows.map(machine => machine.id)
    )
    updateModeFromUi(mode.id, { machines: machinesPatch })
  }

  const editor = selected
    ? jsxs('div', {
        className: 'fm-editor',
        children: [
          jsx('div', {
            className: 'fm-card',
            children: jsxs('div', {
              className: 'fm-editor-head',
              children: [
                jsx('div', {
                  className: 'fm-icon-badge',
                  children: jsx(Codicon, { name: selected.icon, size: '1.05rem' })
                }),
                jsxs('div', {
                  className: 'fm-editor-name',
                  children: [
                    jsx('label', { className: 'fm-field-label', children: t('modeName') }),
                    jsx(Input, {
                      'aria-label': t('modeName'),
                      onChange: event => updateModeFromUi(selected.id, { name: event.target.value }),
                      placeholder: t('namePlaceholder'),
                      value: selected.name
                    })
                  ]
                }),
                jsxs('div', {
                  className: 'fm-editor-actions',
                  children: [
                    active?.id === selected.id
                      ? jsx(Badge, { variant: 'default', children: t('activeBadge') })
                      : null,
                    jsx(Button, {
                      onClick: () => setActiveFromUi(active?.id === selected.id ? null : selected.id),
                      size: 'sm',
                      variant: active?.id === selected.id ? 'outline' : 'default',
                      children: active?.id === selected.id ? t('deactivate') : t('activate')
                    })
                  ].filter(Boolean)
                })
              ]
            })
          }),
          jsx('div', {
            className: 'fm-card',
            children: jsxs('div', {
              children: [
                jsx('span', { className: 'fm-field-label', children: t('icon') }),
                jsx('div', {
                  className: 'fm-icon-picker',
                  children: ICONS.map(icon =>
                    jsx(
                      'button',
                      {
                        'aria-label': `${t('icon')} ${icon}`,
                        'aria-pressed': selected.icon === icon,
                        className: cx('fm-icon-choice', selected.icon === icon && 'fm-icon-choice-selected'),
                        onClick: () => updateModeFromUi(selected.id, { icon }),
                        title: icon,
                        type: 'button',
                        children: jsx(Codicon, { name: icon, size: '0.95rem' })
                      },
                      icon
                    )
                  )
                })
              ]
            })
          }),
          jsxs('section', {
            className: 'fm-card',
            children: [
              jsxs('div', {
                className: 'fm-card-head',
                children: [
                  jsx('h2', { className: 'fm-card-title', children: t('machines') }),
                  selected.machines !== null && selected.machines !== undefined
                    ? jsx(Button, {
                        onClick: () => updateModeFromUi(selected.id, { machines: null }),
                        size: 'xs',
                        variant: 'ghost',
                        children: t('allMachines')
                      })
                    : null
                ].filter(Boolean)
              }),
              jsx('p', { className: 'fm-hint', children: t('machinesHint') }),
              machineRows.length === 0
                ? jsx('div', { className: 'fm-empty-inline', children: t('noMachines') })
                : jsx('div', {
                    className: 'fm-list fm-machine-list',
                    children: machineRows.map(machine => {
                      const checked = machineChecked(selected, machine.id)

                      return jsxs(
                        'label',
                        {
                          className: cx('fm-check-row', checked && 'fm-check-row-on'),
                          onClick: event =>
                            toggleFromRowClick(event, checked, next => toggleMachine(selected, machine.id, next)),
                          children: [
                            jsx(Checkbox, {
                              checked,
                              onCheckedChange: next => toggleMachine(selected, machine.id, next === true)
                            }),
                            jsxs('span', {
                              className: 'fm-check-copy',
                              children: [
                                jsx('span', { className: 'fm-check-title', children: machine.label || machine.id }),
                                (machine.label || machine.id) !== machine.id
                                  ? jsx('span', { className: 'fm-check-sub', children: machine.id })
                                  : null
                              ].filter(Boolean)
                            })
                          ]
                        },
                        machine.id
                      )
                    })
                  })
            ]
          }),
          jsx('div', {
            className: 'fm-columns',
            children: [
              jsxs('section', {
                className: 'fm-card',
                children: [
                  jsx('h2', { className: 'fm-card-title', children: t('agents') }),
                  jsx('p', { className: 'fm-hint', children: t('agentsHint') }),
                  agents.length === 0
                    ? jsx('div', { className: 'fm-empty-inline', children: t('noAgents') })
                    : jsx('div', {
                        className: 'fm-list',
                        children: agents.map(agent => {
                          const checked = agentSelected(agent.key, selected.agents)

                          return jsxs(
                            'label',
                            {
                              className: cx('fm-check-row', checked && 'fm-check-row-on'),
                              onClick: event =>
                                toggleFromRowClick(event, checked, next => toggleAgent(selected, agent.key, next)),
                              children: [
                                jsx(Checkbox, {
                                  checked,
                                  onCheckedChange: next => toggleAgent(selected, agent.key, next === true)
                                }),
                                jsxs('span', {
                                  className: 'fm-check-copy',
                                  children: [
                                    jsx('span', { className: 'fm-check-title', children: agent.label }),
                                    agent.detail || agent.key !== agent.profile
                                      ? jsx('span', {
                                          className: 'fm-check-sub',
                                          children: [agent.detail, agent.key].filter(Boolean).join(' · ')
                                        })
                                      : null
                                  ].filter(Boolean)
                                })
                              ]
                            },
                            agent.key
                          )
                        })
                      })
                ]
              }),
              jsxs('section', {
                className: 'fm-card',
                children: [
                  jsx('h2', { className: 'fm-card-title', children: t('plugins') }),
                  jsx('p', { className: 'fm-hint', children: t('pluginsHint') }),
                  pluginRows.length === 0
                    ? jsx('div', { className: 'fm-empty-inline', children: t('noPlugins') })
                    : jsx('div', {
                        className: 'fm-list',
                        children: pluginRows.map(plugin => {
                          const checked = selected.plugins.includes(plugin.id)

                          return jsxs(
                            'label',
                            {
                              className: cx('fm-check-row', checked && 'fm-check-row-on'),
                              onClick: event =>
                                toggleFromRowClick(event, checked, next => togglePlugin(selected, plugin.id, next)),
                              children: [
                                jsx(Checkbox, {
                                  checked,
                                  onCheckedChange: next => togglePlugin(selected, plugin.id, next === true)
                                }),
                                jsxs('span', {
                                  className: 'fm-check-copy',
                                  children: [
                                    jsx('span', { className: 'fm-check-title', children: plugin.label }),
                                    plugin.label !== plugin.id
                                      ? jsx('span', { className: 'fm-check-sub', children: plugin.id })
                                      : null
                                  ].filter(Boolean)
                                })
                              ]
                            },
                            plugin.id
                          )
                        })
                      }),
                  jsxs('div', {
                    className: 'fm-add-row',
                    children: [
                      jsx(Input, {
                        'aria-label': t('addPluginPlaceholder'),
                        onChange: event => setPluginDraft(event.target.value),
                        onKeyDown: event => {
                          if (event.key === 'Enter') {
                            event.preventDefault()
                            addPluginId()
                          }
                        },
                        placeholder: t('addPluginPlaceholder'),
                        value: pluginDraft
                      }),
                      jsx(Button, {
                        disabled: !pluginDraft.trim(),
                        onClick: addPluginId,
                        size: 'sm',
                        variant: 'outline',
                        children: t('add')
                      })
                    ]
                  })
                ]
              })
            ]
          }),
          jsxs('div', {
            className: 'fm-editor-foot',
            children: [
              jsx('p', { className: 'fm-foot-note', children: t('footerNote') }),
              jsx(Button, {
                onClick: () => {
                  if (confirmDelete) {
                    removeModeFromUi(selected.id)
                    setConfirmDelete(false)
                  } else {
                    setConfirmDelete(true)
                  }
                },
                size: 'sm',
                variant: 'ghost',
                children: confirmDelete ? t('confirmDelete', displayModeName(selected, t)) : t('deleteMode')
              })
            ]
          })
        ]
      })
    : jsxs('div', {
        className: 'fm-card fm-empty',
        children: [
          jsx(EmptyState, { title: t('emptyTitle'), description: t('emptyDescription') }),
          jsx(Button, {
            onClick: () => addModeFromUi({}),
            size: 'sm',
            children: t('createFirst')
          })
        ]
      })

  return jsx('div', {
    className: 'fm-page',
    'data-slot': 'focus-modes-page',
    children: jsxs('div', {
      className: 'fm-shell',
      children: [
        jsxs('header', {
          className: 'fm-head',
          children: [
            jsxs('div', {
              children: [
                jsx('h1', { className: 'fm-title', children: t('pageTitle') }),
                jsx('p', { className: 'fm-subtitle', children: t('pageSubtitle') })
              ]
            }),
            jsx(Button, {
              onClick: () => {
                addModeFromUi({})
                haptic('tap')
              },
              size: 'sm',
              variant: 'secondary',
              children: t('newMode')
            })
          ]
        }),
        jsxs('div', {
          className: 'fm-layout',
          children: [
            jsxs('aside', {
              className: 'fm-card',
              children: [
                jsx('div', { className: 'fm-section-label', children: t('modes') }),
                jsxs('div', {
                  className: 'fm-mode-list',
                  children: [
                    jsx(ModeListRow, {
                      active: !active,
                      mode: null,
                      onSelect: () => setActiveFromUi(null),
                      selected: !selected && !active,
                      t
                    }),
                    ...state.modes.map(mode =>
                      jsx(
                        ModeListRow,
                        {
                          active: active?.id === mode.id,
                          mode,
                          onSelect: () => $pageSelectedModeId.set(mode.id),
                          selected: selected?.id === mode.id,
                          t
                        },
                        mode.id
                      )
                    )
                  ]
                })
              ]
            }),
            editor
          ]
        })
      ]
    })
  })
}

// ── plugin registration ────────────────────────────────────────────────────

export default {
  id: ID,
  name: 'Focus modes',
  description:
    'iOS/Android-style focus modes: pick the agents and plugins that belong to a moment, hide the rest, and switch back to No mode for everything.',
  register(ctx) {
    api = ctx
    $state.set(loadState())
    $pageSelectedModeId.set($state.get().activeModeId || $state.get().modes[0]?.id || null)

    ctx.i18n.register({ en: EN })

    ctx.registerMany([
      {
        id: 'page',
        area: ROUTES_AREA,
        data: { path: ROUTE },
        render: () => jsx(FocusModesPage, {})
      },
      {
        id: 'switcher',
        area: 'statusBar.right',
        order: 65,
        render: () => jsx(ModeSwitcher, {})
      },
      {
        id: 'nav',
        area: SIDEBAR_NAV_AREA,
        order: 55,
        data: { codicon: 'target', label: ctx.i18n.t('nav'), path: ROUTE }
      },
      {
        id: 'open',
        area: PALETTE_AREA,
        data: {
          id: `${ID}.open`,
          label: ctx.i18n.t('openCommand'),
          keywords: ['focus', 'mode', 'modes', 'concentrate', 'work', 'personal'],
          run: () => host.navigate(ROUTE)
        }
      },
      {
        id: 'clear',
        area: PALETTE_AREA,
        data: {
          id: `${ID}.clear`,
          label: ctx.i18n.t('clearCommand'),
          keywords: ['focus', 'mode', 'off', 'all', 'show everything'],
          run: () => setActiveFromUi(null)
        }
      }
    ])

    const stopState = $state.listen(() => {
      scheduleApply()
      refreshPlugins()

      if ($state.get().activeModeId) {
        void refreshAgents()
      }
    })

    if (typeof window !== 'undefined') {
      ctx.addEventListener(window, 'storage', event => {
        if (event.key !== STORAGE_KEY) {
          return
        }

        $state.set(loadState())
        refreshPlugins()
        scheduleApply()
      })

      ctx.addEventListener(window, 'focus', () => {
        scheduleApply()

        if ($state.get().activeModeId) {
          void refreshAgents()
        }
      })
    }

    mountDom()
    void refreshAgents()
    scheduleDirectoryRefreshes()
    refreshPlugins()
    scheduleApply()

    ctx.onDispose(() => {
      stopState()

      if (typeof window !== 'undefined' && typeof window.clearTimeout === 'function') {
        for (const timer of retryTimers) {
          window.clearTimeout(timer)
        }
      }

      retryTimers = []
      unmountDom()
    })
  }
}
