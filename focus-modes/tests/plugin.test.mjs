export default async function run(plugin, { check, mod, contributions, locales, store, sdk }) {
  const empty = mod.createDefaultState()

  check('plugin id matches package', plugin.id === 'focus-modes')
  check('default state has no modes and no active mode', empty.modes.length === 0 && empty.activeModeId === null)

  const normalized = mod.normalizeState({
    modes: [
      { id: 'a', name: '  Deep work  ', icon: 'not-real', agents: ['legacy::work', 'legacy::work', 3], plugins: ['kanban', 'kanban', 'focus-modes'] },
      { id: 'a', name: 'duplicate' },
      { id: 'b', name: '', agents: 'oops', plugins: null, machines: ['local', 'local', 'remote'] }
    ],
    activeModeId: 'missing'
  })

  check('normalizeState drops duplicate ids', normalized.modes.length === 2)
  check('normalizeState trims names', normalized.modes[0].name === 'Deep work')
  check('normalizeState falls back to a known icon', normalized.modes[0].icon === 'target')
  check('normalizeState de-duplicates and cleans lists', JSON.stringify(normalized.modes[0].agents) === JSON.stringify(['legacy::work']))
  check('normalizeState removes own plugin id from lists', !normalized.modes[0].plugins.includes('focus-modes'))
  check('normalizeState clears a missing active mode', normalized.activeModeId === null)
  check('normalizeState handles malformed lists', Array.isArray(normalized.modes[1].agents) && normalized.modes[1].agents.length === 0)
  check('normalizeState defaults legacy modes to no machine restriction', normalized.modes[0].machines === null)
  check('normalizeState de-duplicates a machine whitelist', JSON.stringify(normalized.modes[1].machines) === JSON.stringify(['local', 'remote']))

  const created = mod.createMode(empty, { name: 'Build' })
  check('createMode appends a mode', created.state.modes.length === 1 && created.mode.name === 'Build')
  check('createMode does not activate it', created.state.activeModeId === null)
  check('createMode returns stable id', created.mode.id === 'mode-1')

  const second = mod.createMode(created.state)
  check('createMode picks the next id', second.mode.id === 'mode-2')
  check('nextModeId skips taken ids', mod.nextModeId([{ id: 'mode-1' }, { id: 'mode-2' }, { id: 'mode-4' }]) === 'mode-3')

  const edited = mod.updateMode(created.state, created.mode.id, { name: 'Deep ', agents: ['local::work', 'remote::personal'], plugins: ['kanban'] })
  check('updateMode preserves a trailing space while typing', edited.modes[0].name === 'Deep ')
  check('updateMode stores selected agents', edited.modes[0].agents.length === 2)
  check('updateMode stores selected plugins', edited.modes[0].plugins[0] === 'kanban')
  check('updateMode defaults machines to unrestricted', edited.modes[0].machines === null)
  check('updateMode stores a machine whitelist', JSON.stringify(mod.updateMode(edited, created.mode.id, { machines: ['local'] }).modes[0].machines) === JSON.stringify(['local']))
  check('updateMode resets machines to unrestricted', mod.updateMode(edited, created.mode.id, { machines: null }).modes[0].machines === null)
  check('updateMode keeps machines when the patch omits them', JSON.stringify(mod.updateMode(mod.updateMode(edited, created.mode.id, { machines: ['local'] }), created.mode.id, { name: 'X' }).modes[0].machines) === JSON.stringify(['local']))
  check('updateMode rejects unknown icons', mod.updateMode(created.state, created.mode.id, { icon: 'bogus' }).modes[0].icon === 'target' || mod.updateMode(created.state, created.mode.id, { icon: 'bogus' }).modes[0].icon === 'target')

  const activated = mod.setActiveModeInState(edited, 'mode-1')
  check('setActiveModeInState activates an existing mode', activated.activeModeId === 'mode-1')
  check('activeModeOf resolves the active mode', mod.activeModeOf(activated)?.id === 'mode-1')
  check('setActiveModeInState ignores an unknown id', mod.setActiveModeInState(edited, 'nope').activeModeId === null)

  const removed = mod.deleteMode(activated, 'mode-1')
  check('deleteMode removes the mode', removed.modes.length === 0)
  check('deleteMode clears a deleted active mode', removed.activeModeId === null)
  const removedInactive = mod.deleteMode(mod.setActiveModeInState(second.state, 'mode-1'), 'mode-2')
  check('deleteMode keeps another active mode', removedInactive.activeModeId === 'mode-1')

  check('toggleInList adds', JSON.stringify(mod.toggleInList(['a'], 'b')) === JSON.stringify(['a', 'b']))
  check('toggleInList removes', JSON.stringify(mod.toggleInList(['a', 'b'], 'a')) === JSON.stringify(['b']))
  check('toggleInList respects an explicit false', JSON.stringify(mod.toggleInList(['a', 'b'], 'a', false)) === JSON.stringify(['b']))

  check('parseAgentKey splits connection and profile', JSON.stringify(mod.parseAgentKey('remote::work')) === JSON.stringify({ connectionId: 'remote', profile: 'work' }))
  check('parseAgentKey defaults a bare profile to legacy', mod.parseAgentKey('work').connectionId === 'legacy')
  check('sameAgent matches exact keys', mod.sameAgent('remote::work', 'remote::work'))
  check('sameAgent bridges legacy and local profile keys', mod.sameAgent('legacy::work', 'local::work'))
  check('sameAgent distinguishes different non-local connections', !mod.sameAgent('remote-a::work', 'remote-b::work'))
  check('sameAgent does not bridge local to a remote gateway', !mod.sameAgent('local::work', 'remote::work'))
  check('sameAgent rejects different profiles', !mod.sameAgent('legacy::work', 'legacy::personal'))
  check('agentSelected finds an exact member', mod.agentSelected('remote::work', ['remote::work']))
  check('agentSelected tolerates a legacy profile key', mod.agentSelected('local::work', ['legacy::work']))
  check('agentSelected is false for an empty whitelist', !mod.agentSelected('legacy::work', []))
  check('toggleAgentSelection unchecks a legacy selection from its local row', JSON.stringify(mod.toggleAgentSelection(['legacy::work', 'remote::research'], 'local::work', false)) === JSON.stringify(['remote::research']))
  check('toggleAgentSelection checks a local row canonically', JSON.stringify(mod.toggleAgentSelection(['legacy::work'], 'local::work', true)) === JSON.stringify(['local::work']))
  check('button matcher handles the inactive-gateway separator', mod.directoryLabelForButton('work · North', [{ key: 'local::work', label: 'work', labels: ['work'], detail: '' }])?.key === 'local::work')

  const studioAgents = [
    { key: 'studio-a::work', label: 'Work', labels: ['Work'], detail: 'Studio' },
    { key: 'studio-b::work', label: 'Work', labels: ['Work'], detail: 'Studio' }
  ]
  const studioMachines = [
    { id: 'studio-a', label: 'Studio', labels: ['Studio'] },
    { id: 'studio-b', label: 'Studio', labels: ['Studio'] }
  ]
  check('portal matcher rejects a same-detail agent from another connection', mod.directoryLabelForAgentGroup('Work · Studio', studioAgents, studioMachines, studioMachines[1])?.key === 'studio-b::work')
  const outsideStudio = [...studioAgents, { key: 'outside::work', label: 'Work', labels: ['Work'], detail: 'Outside' }]
  check('ambiguous gateway check excludes profiles on unrelated gateways', mod.agentsForAmbiguousHeading('Work · Studio', outsideStudio, studioMachines).length === 2)
  check('duplicate gateway labels stay hidden unless every matching gateway is selected', !mod.machineAllowedForHeading({ machines: ['a'] }, [{ id: 'a' }, { id: 'b' }]) && mod.machineAllowedForHeading({ machines: ['a', 'b'] }, [{ id: 'a' }, { id: 'b' }]))
  check('duplicate gateway labels are allowed without a whitelist', mod.machineAllowedForHeading({ machines: null }, [{ id: 'a' }, { id: 'b' }]))
  check('untitled default profile gets the machine alias', mod.agentDefaultAlias('default', { handle: 'default' }, null, 'North') === 'North')
  check('default profile titled through profiles list keeps its title', mod.agentDefaultAlias('default', { handle: 'default' }, { display_name: 'Custom' }, 'North') === '')
  check('named profile never gets the default alias', mod.agentDefaultAlias('studio', { handle: 'studio' }, { display_name: 'Studio' }, 'Studio') === '')

  const mode = { id: 'm', name: 'Work', icon: 'target', agents: [], plugins: ['kanban'] }
  check('core nav rows are never filtered', mod.isNavRowVisible('capabilities', mode))
  check('the focus plugin keeps its own nav row', mod.isNavRowVisible('focus-modes:nav', mode))
  check('a selected plugin nav row stays visible', mod.isNavRowVisible('kanban:board', mode))
  check('an unselected plugin nav row is hidden', !mod.isNavRowVisible('radio:nav', mode))
  check('an empty plugin whitelist hides all plugin rows', !mod.isNavRowVisible('radio:nav', { ...mode, plugins: [] }))
  check('no active mode shows every plugin row', mod.isNavRowVisible('radio:nav', null))
  check('navPluginId reads the plugin namespace', mod.navPluginId('kanban:board') === 'kanban')
  check('navPluginId ignores core ids', mod.navPluginId('capabilities') === null)

  const rows = mod.mergePluginRows([{ id: 'kanban', label: 'Kanban' }, { id: 'focus-modes', label: 'Focus' }], [
    { plugins: ['kanban', 'hidden-plugin'] }
  ])
  check('mergePluginRows keeps the discovered label', rows.find(row => row.id === 'kanban')?.label === 'Kanban')
  check('mergePluginRows adds stored unknown plugins', rows.some(row => row.id === 'hidden-plugin' && row.label === 'hidden-plugin'))
  check('mergePluginRows excludes focus-modes itself', !rows.some(row => row.id === 'focus-modes'))
  check('machineHiddenByFocus hides only an all-hidden non-empty machine', mod.machineHiddenByFocus([true, true]) && !mod.machineHiddenByFocus([true, false]) && !mod.machineHiddenByFocus([]))
  check('machineVisibleForMode allows all when unrestricted', mod.machineVisibleForMode('remote', { machines: null }))
  check('machineVisibleForMode enforces a whitelist', mod.machineVisibleForMode('local', { machines: ['local'] }) && !mod.machineVisibleForMode('remote', { machines: ['local'] }))
  check('machineVisibleForMode hides all for an empty whitelist', !mod.machineVisibleForMode('local', { machines: [] }))

  const duplicateAgents = [
    { key: 'local::work', label: 'Work', labels: ['Work', 'work'], detail: 'North' },
    { key: 'remote::work', label: 'Work', labels: ['Work', 'work'], detail: 'South' }
  ]
  const duplicateMachines = [
    { id: 'local', label: 'North', labels: ['North', 'local'] },
    { id: 'remote', label: 'South', labels: ['South', 'remote'] }
  ]
  check('portal matcher uses the gateway suffix to pick the local duplicate', mod.directoryLabelForAgentGroup('Work · North', duplicateAgents, duplicateMachines)?.key === 'local::work')
  check('portal matcher uses the gateway suffix to pick the remote duplicate', mod.directoryLabelForAgentGroup('Work · South', duplicateAgents, duplicateMachines)?.key === 'remote::work')
  check('portal matcher ignores an unknown gateway suffix', mod.directoryLabelForAgentGroup('Work · Unknown', duplicateAgents, duplicateMachines) === null)

  const overlapAgents = [
    { key: 'north::work', label: 'Work', labels: ['Work'], detail: 'North' },
    { key: 'lab::work', label: 'Work', labels: ['Work'], detail: 'North · Lab' }
  ]
  const overlapMachines = [
    { id: 'north', label: 'North', labels: ['North'] },
    { id: 'lab', label: 'North · Lab', labels: ['North · Lab'] }
  ]
  check('portal matcher prefers the longest gateway label', mod.directoryLabelForAgentGroup('Work · North · Lab', overlapAgents, overlapMachines)?.key === 'lab::work')
  check('portal matcher uses owning gateway over visible suffix', mod.directoryLabelForAgentGroup('Work · North', overlapAgents, overlapMachines, overlapMachines[1])?.key === 'lab::work')
  check('portal matcher uses owning gateway when card has no suffix', mod.directoryLabelForAgentGroup('Work', overlapAgents, overlapMachines, overlapMachines[1])?.key === 'lab::work')
  check('portal matcher handles an agent title containing a separator', mod.directoryLabelForAgentGroup('Work · Special · This device', [
    { key: 'local::special', label: 'Work · Special', labels: ['Work · Special'], detail: 'This device' }
  ], [{ id: 'local', label: 'This device', labels: ['This device'] }])?.key === 'local::special')
  check('unchecking one machine from unrestricted leaves the others selected', JSON.stringify(mod.machinesPatchAfterToggle({ machines: null }, 'local', false, ['local', 'remote'])) === JSON.stringify(['remote']))
  check('re-checking the last machine collapses to unrestricted', mod.machinesPatchAfterToggle({ machines: ['remote'] }, 'local', true, ['local', 'remote']) === null)
  check('unchecking the final machine stores an empty whitelist', JSON.stringify(mod.machinesPatchAfterToggle({ machines: ['local'] }, 'local', false, ['local', 'remote'])) === JSON.stringify([]))
  check('checking a machine from an empty whitelist adds it', JSON.stringify(mod.machinesPatchAfterToggle({ machines: [] }, 'remote', true, ['local', 'remote'])) === JSON.stringify(['remote']))

  check('registered page route', contributions.some(c => c.area === 'routes' && c.data?.path === '/focus-modes'))
  check('registered statusbar switcher', contributions.some(c => c.area === 'statusBar.right' && typeof c.render === 'function'))
  check('registered sidebar nav row', contributions.some(c => c.area === 'sidebar.nav' && c.data?.path === '/focus-modes' && c.data?.codicon === 'target'))
  check('registered palette commands', contributions.filter(c => c.area === 'palette').length === 2)
  check('registered an English locale bundle', locales.some(bundle => bundle.en?.pageTitle === 'Focus modes'))

  const page = contributions.find(c => c.area === 'routes')
  const switcher = contributions.find(c => c.area === 'statusBar.right')
  check('page render returns a tree', !!page?.render?.())
  check('switcher render returns a tree', !!switcher?.render?.())

  // Storage is available through the plugin's scoped door; the plugin reads it
  // on register. Empty storage must normalize to the default shape.
  check('ctx.storage is reachable', typeof store?.get === 'function')
  check('plugin id matches the folder contract', plugin.id === 'focus-modes')

  // ── DOM application (a minimal fake document, no Electron needed) ────────
  await domApplicationTests(plugin, { check, mod, store, sdk, contributions })
}

async function domApplicationTests(plugin, { check, mod, store, sdk, contributions }) {
  const attr = 'data-focus-hidden'

  function node(attrs = {}, extra = {}) {
    const values = new Map(Object.entries(attrs))

    return {
      ...extra,
      attrs: values,
      textContent: '',
      getAttribute: key => (values.has(key) ? values.get(key) : null),
      setAttribute: (key, value) => values.set(key, String(value)),
      removeAttribute: key => values.delete(key),
      closest(selector) {
        if (selector === 'li') {
          return this.li || null
        }

        if (selector === 'button') {
          return this
        }

        return null
      }
    }
  }

  const rosterWork = node({ 'data-roster-key': 'local::work' })
  const rosterPersonal = node({ 'data-roster-key': 'local::personal' })
  const navSelectedLabel = node({ 'data-tour': 'sidebar-nav-kanban:board' })
  const navSelectedRow = node()
  navSelectedLabel.li = navSelectedRow
  const navHiddenLabel = node({ 'data-tour': 'sidebar-nav-radio:nav' })
  const navHiddenRow = node()
  navHiddenLabel.li = navHiddenRow
  const navCoreLabel = node({ 'data-tour': 'sidebar-nav-capabilities' })
  const navCoreRow = node()
  navCoreLabel.li = navCoreRow
  const navOwnLabel = node({ 'data-tour': 'sidebar-nav-focus-modes:nav' })
  const navOwnRow = node()
  navOwnLabel.li = navOwnRow
  const railWork = node({ 'aria-label': 'Work, 2 unread sessions' })
  const railPersonal = node({ 'aria-label': 'Personal' })
  const railManage = node({ 'aria-label': 'Manage profiles' })
  const railRemoteResearch = node({
    'aria-label': 'unlabeled · Elsewhere',
    'data-profile': 'research',
    'data-connection-id': 'remote'
  })
  const rail = { querySelectorAll: () => [railWork, railPersonal, railManage, railRemoteResearch] }
  const portalWork = node({ 'aria-label': 'Work · This device' })
  const portalPersonal = node({ 'aria-label': 'Personal · This device' })
  const portalOther = node({ 'aria-label': 'Something else · This device' })
  const portalResearch = node({ 'aria-label': 'research · Server' })
  const gatewayLocalHeading = node({ 'aria-label': 'This device' })
  const gatewayRemoteHeading = node({ 'aria-label': 'Server' })
  const gatewayLocal = node({ 'data-slot': 'gateway-group' }, {
    querySelector: selector => (selector === '[data-slot="gateway-heading"]' ? gatewayLocalHeading : null),
    querySelectorAll: () => [portalWork, portalPersonal]
  })
  const gatewayRemote = node({ 'data-slot': 'gateway-group' }, {
    querySelector: selector => (selector === '[data-slot="gateway-heading"]' ? gatewayRemoteHeading : null),
    querySelectorAll: () => [portalResearch]
  })
  const allNodes = [
    rosterWork,
    rosterPersonal,
    navSelectedLabel,
    navSelectedRow,
    navHiddenLabel,
    navHiddenRow,
    navCoreLabel,
    navCoreRow,
    navOwnLabel,
    navOwnRow,
    railWork,
    railPersonal,
    railManage,
    railRemoteResearch,
    portalWork,
    portalPersonal,
    portalOther,
    portalResearch,
    gatewayLocal,
    gatewayRemote
  ]

  let styleNode = null
  const head = {
    appendChild(nodeToAdd) {
      styleNode = nodeToAdd
    }
  }
  const documentElement = node()

  globalThis.document = {
    body: {},
    documentElement,
    head,
    createElement: () => ({
      id: '',
      textContent: '',
      remove() {
        styleNode = null
      }
    }),
    getElementById: id => (styleNode && styleNode.id === id ? styleNode : null),
    querySelector(selector) {
      if (selector === '[data-slot="profile-rail"]') {
        return rail
      }

      return null
    },
    querySelectorAll(selector) {
      if (selector === '[data-roster-key]') {
        return [rosterWork, rosterPersonal]
      }

      if (selector === '[data-tour^="sidebar-nav-"]') {
        return [navSelectedLabel, navHiddenLabel, navCoreLabel, navOwnLabel]
      }

      if (selector === '[data-slot="agent-group"]') {
        return [portalWork, portalPersonal, portalOther, portalResearch]
      }

      if (selector === '[data-slot="gateway-group"]') {
        return [gatewayLocal, gatewayRemote]
      }

      if (selector === `[${attr}]`) {
        return allNodes.filter(entry => entry.getAttribute(attr) !== null)
      }

      return []
    }
  }

  let mutationCallback = null
  let mutationOptions = null

  globalThis.MutationObserver = class {
    constructor(callback) {
      mutationCallback = callback
    }

    observe(_target, options) {
      mutationOptions = options
    }

    disconnect() {}
  }

  globalThis.window = {
    requestAnimationFrame(callback) {
      callback()
      return 1
    }
  }

  const profileListCalls = []

  Object.assign(sdk.host, {
    agents: async () => ({
      agents: [
        { connectionId: 'local', profile: 'work', handle: 'work', connectionLabel: 'This device', profileMetadata: { display_name: 'Work' } },
        { connectionId: 'local', profile: 'personal', handle: 'personal', connectionLabel: 'This device', profileMetadata: { display_name: 'Personal' } },
        { connectionId: 'remote', profile: 'research', handle: 'research', connectionLabel: 'Server', profileMetadata: { display_name: 'Research' } }
      ],
      sources: [
        { connectionId: 'local', label: 'This device', kind: 'local', reachable: true },
        { connectionId: 'remote', label: 'Server', kind: 'ssh', reachable: true }
      ]
    }),
    profiles: {
      list: async (...args) => {
        profileListCalls.push(args)
        return {
          profiles: [
            { name: 'work', display_name: 'Work', has_env: false, is_default: false, model: null, path: '', provider: null, skill_count: 0 },
            { name: 'personal', display_name: 'Personal', has_env: false, is_default: true, model: null, path: '', provider: null, skill_count: 0 }
          ]
        }
      }
    }
  })

  const cleanups = []
  const ctx = {
    register: () => () => {},
    registerMany: () => () => {},
    i18n: { register: () => {}, t: key => key },
    storage: {
      get: (key, fallback) => (store.has(key) ? store.get(key) : fallback),
      set: (key, value) => store.set(key, value),
      remove: key => store.delete(key)
    },
    rest: async () => ({}),
    socket: () => () => {},
    onEvent: () => () => {},
    onDispose: fn => cleanups.push(fn),
    setTimeout: (fn, ms) => setTimeout(fn, ms),
    setInterval: (fn, ms) => setInterval(fn, ms),
    addEventListener: () => () => {},
    os: { notify() {}, openExternal: async () => true, writeClipboard: async () => true, revealPath: async () => false },
    pet: { say: () => () => {}, clear() {}, visible: () => false }
  }

  try {
    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          agents: ['legacy::work'],
          plugins: ['kanban']
        }
      ],
      activeModeId: 'mode-1'
    })

    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))

    check('active mode tags the document root', documentElement.getAttribute('data-focus-mode') === 'mode-1')
    check('selected agent roster row stays visible', rosterWork.getAttribute(attr) === null)
    check('unselected agent roster row is marked hidden', rosterPersonal.getAttribute(attr) === 'true')
    check('selected plugin nav row stays visible', navSelectedRow.getAttribute(attr) === null)
    check('unselected plugin nav row is marked hidden', navHiddenRow.getAttribute(attr) === 'true')
    check('core nav row is never marked hidden', navCoreRow.getAttribute(attr) === null)
    check('focus plugin own nav row stays visible', navOwnRow.getAttribute(attr) === null)
    check('selected agent profile rail square stays visible', railWork.getAttribute(attr) === null)
    check('unselected agent profile rail square is marked hidden', railPersonal.getAttribute(attr) === 'true')
    check('unrelated profile rail button is untouched', railManage.getAttribute(attr) === null)
    check('inactive gateway rail square is hidden via its profile attributes', railRemoteResearch.getAttribute(attr) === 'true')
    check('selected portal agent group stays visible', portalWork.getAttribute(attr) === null)
    check('unselected portal agent group is marked hidden', portalPersonal.getAttribute(attr) === 'true')
    check('unrelated portal agent group is untouched', portalOther.getAttribute(attr) === null)
    check('machine with a selected profile stays visible', gatewayLocal.getAttribute(attr) === null)
    check('machine with only unselected profiles is hidden', gatewayRemote.getAttribute(attr) === 'true')
    check('style element is mounted', !!styleNode && styleNode.id === 'focus-modes-style')
    check('ambiguous roster does not request unscoped profiles', profileListCalls.length === 0)

    // Explicit machine whitelist: remote's research profile is selected, but
    // the machine itself is not, so its group is filtered out.
    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          machines: ['local'],
          agents: ['legacy::work', 'remote::research'],
          plugins: ['kanban']
        }
      ],
      activeModeId: 'mode-1'
    })

    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))

    check('selected remote profile would stay visible', portalResearch.getAttribute(attr) === null)
    check('explicit machine whitelist hides the remote machine', gatewayRemote.getAttribute(attr) === 'true')
    check('explicit machine whitelist keeps the local machine', gatewayLocal.getAttribute(attr) === null)
    check('observer watches aria-label changes', mutationOptions?.attributes === true && mutationOptions?.attributeFilter?.includes('aria-label'))

    // An aria-label-only change reaches the observer and re-applies visibility.
    gatewayRemoteHeading.setAttribute('aria-label', 'This device')
    mutationCallback()
    check('observer reveals a machine whose heading now matches the whitelist', gatewayRemote.getAttribute(attr) === null)
    gatewayRemoteHeading.setAttribute('aria-label', 'Server')
    mutationCallback()
    check('observer hides the machine again after its heading changes back', gatewayRemote.getAttribute(attr) === 'true')
    gatewayRemoteHeading.setAttribute('aria-label', 'This device — Backup')
    mutationCallback()
    check('whitelist does not match an ambiguous heading prefix', gatewayRemote.getAttribute(attr) === 'true')

    // An unmatched machine heading must not slip past an explicit whitelist.
    gatewayRemoteHeading.setAttribute('aria-label', 'Renamed tower')
    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          machines: [],
          agents: [],
          plugins: []
        }
      ],
      activeModeId: 'mode-1'
    })
    mutationCallback()
    await new Promise(resolve => setTimeout(resolve, 0))

    check('empty machine whitelist hides an unmatched machine heading', gatewayRemote.getAttribute(attr) === 'true')

    // Profile-list fallback belongs to the active connection, not localhost.
    const originalAgents = sdk.host.agents
    const originalProfiles = sdk.host.profiles.list
    sdk.host.state.connectionId = { get: () => 'south' }
    sdk.host.agents = async () => ({ agents: [], sources: [] })
    sdk.host.profiles.list = async (...args) => {
      profileListCalls.push(args)
      return { profiles: [{ name: 'work', display_name: 'Work', is_default: false }] }
    }
    gatewayRemoteHeading.setAttribute('aria-label', 'South gateway')
    portalResearch.setAttribute('aria-label', 'Work · South gateway')
    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          machines: null,
          agents: ['other::x'],
          plugins: []
        }
      ],
      activeModeId: 'mode-1'
    })

    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))

    check('fallback profile rows use the active connection', portalResearch.getAttribute(attr) === 'true')
    check('fallback profile request is scoped to the active connection', JSON.stringify(profileListCalls.at(-1)) === JSON.stringify([{ connectionId: 'south' }]))

    delete sdk.host.state.connectionId
    sdk.host.agents = originalAgents
    sdk.host.profiles.list = originalProfiles
    gatewayRemoteHeading.setAttribute('aria-label', 'Server')
    portalResearch.setAttribute('aria-label', 'research · Server')

    // Duplicate gateway labels: whitelist and card filtering fail closed.
    const originalAgentsForStudio = sdk.host.agents
    const originalProfilesForStudio = sdk.host.profiles.list
    sdk.host.agents = async () => ({
      agents: [
        { connectionId: 'local', profile: 'work', handle: 'work', connectionLabel: 'Studio', profileMetadata: { display_name: 'Work' } },
        { connectionId: 'remote', profile: 'work', handle: 'work', connectionLabel: 'Studio', profileMetadata: { display_name: 'Work · Studio' } }
      ],
      sources: [
        { connectionId: 'local', label: 'Studio', kind: 'local', reachable: true },
        { connectionId: 'remote', label: 'Studio', kind: 'ssh', reachable: true }
      ]
    })
    sdk.host.profiles.list = async () => ({ profiles: [] })
    gatewayLocalHeading.setAttribute('aria-label', 'Studio')
    gatewayRemoteHeading.setAttribute('aria-label', 'Studio')
    portalWork.setAttribute('aria-label', 'Work · Studio')
    portalResearch.setAttribute('aria-label', 'Work · Studio · Studio')
    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          machines: ['local'],
          agents: ['local::work', 'remote::work'],
          plugins: []
        }
      ],
      activeModeId: 'mode-1'
    })
    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))
    check('duplicate gateway whitelist hides both matching groups', gatewayLocal.getAttribute(attr) === 'true' && gatewayRemote.getAttribute(attr) === 'true')

    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          machines: ['local', 'remote'],
          agents: ['local::work', 'remote::work'],
          plugins: []
        }
      ],
      activeModeId: 'mode-1'
    })
    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))
    check('duplicate gateway whitelist allows both groups when both are selected', gatewayLocal.getAttribute(attr) === null && gatewayRemote.getAttribute(attr) === null)

    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          machines: ['local', 'remote'],
          agents: ['remote::work'],
          plugins: []
        }
      ],
      activeModeId: 'mode-1'
    })
    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))
    check('ambiguous duplicate gateway card hides when any matching profile is unselected', portalWork.getAttribute(attr) === 'true')

    sdk.host.agents = originalAgentsForStudio
    sdk.host.profiles.list = originalProfilesForStudio
    gatewayLocalHeading.setAttribute('aria-label', 'This device')
    gatewayRemoteHeading.setAttribute('aria-label', 'Server')
    portalWork.setAttribute('aria-label', 'Work · This device')
    portalResearch.setAttribute('aria-label', 'research · Server')

    store.set('state', {
      modes: [
        {
          id: 'mode-1',
          name: 'Work',
          icon: 'target',
          agents: ['legacy::work'],
          plugins: ['kanban']
        }
      ],
      activeModeId: null
    })

    plugin.register(ctx)
    await new Promise(resolve => setTimeout(resolve, 0))

    check('no mode clears the document marker', documentElement.getAttribute('data-focus-mode') === null)
    check('no mode clears roster marks', rosterPersonal.getAttribute(attr) === null)
    check('no mode clears nav marks', navHiddenRow.getAttribute(attr) === null)
    check('no mode clears rail marks', railPersonal.getAttribute(attr) === null)
    check('no mode clears portal agent marks', portalPersonal.getAttribute(attr) === null)
    check('no mode clears machine marks', gatewayRemote.getAttribute(attr) === null)

    const page = contributions.find(c => c.area === 'routes')
    const switcher = contributions.find(c => c.area === 'statusBar.right')
    check('populated page renders without throwing', !!page?.render?.())
    check('populated switcher renders without throwing', !!switcher?.render?.())
  } finally {
    for (const cleanup of cleanups) {
      try {
        cleanup()
      } catch {
        // best-effort cleanup
      }
    }

    delete globalThis.window
    delete globalThis.document
    delete globalThis.MutationObserver
  }
}
