#!/usr/bin/env node
/**
 * Headless test harness for a Hermes desktop plugin.
 *
 * A plugin normally only runs inside the Electron renderer, which makes the
 * usual verification "load it and look at it" — slow, manual, and impossible
 * against a PACKAGED app (no CDP port). But the interesting half of most
 * plugins (folding gateway events into view state, formatting, classification)
 * is pure logic that needs no DOM.
 *
 * This stubs `@hermes/plugin-sdk`, `react`, and `react/jsx-runtime`, rewrites
 * the import specifiers, and imports the REAL plugin file — so you test the
 * shipped artifact, not a copy that can drift from it.
 *
 * Usage:
 *   node harness.mjs <path/to/plugin.js> [testfile.mjs]
 *
 * With no test file it runs smoke checks (parses, default export shape, every
 * SDK import is stubbed). With one, that module is imported after the plugin
 * and receives the plugin's exports:
 *
 *   export default function test(plugin, { check, sdk }) {
 *     check('has id', plugin.id === 'my-plugin')
 *   }
 *
 * To reach internals the plugin does not export (event handlers, state maps),
 * set EXPORT_EXTRA to a comma-separated list of identifiers — the harness
 * appends an export statement for them before importing:
 *
 *   EXPORT_EXTRA=handleGatewayEvent,agents node harness.mjs ./plugin.js t.mjs
 */

import { readFileSync, writeFileSync, mkdirSync, rmSync } from 'node:fs'
import { join, isAbsolute, resolve } from 'node:path'
import { tmpdir } from 'node:os'
import { pathToFileURL } from 'node:url'

const [, , pluginPath, testPath] = process.argv
if (!pluginPath) {
  console.error('usage: node harness.mjs <path/to/plugin.js> [testfile.mjs]')
  process.exit(2)
}

const src = readFileSync(pluginPath, 'utf8')
const work = join(tmpdir(), `hermes-plugin-harness-${process.pid}`)
mkdirSync(work, { recursive: true })
writeFileSync(join(work, 'package.json'), '{"type":"module"}')

// ---------------------------------------------------------------------------
// Stub SDK. Deliberately minimal and honest: these fakes implement the
// CONTRACT (atom get/set/listen, host.state atoms, onEvent capture) and no
// more. If a plugin needs a symbol that is not here, add it — a missing
// export surfaces as a clear import error rather than a silent undefined.
// ---------------------------------------------------------------------------

writeFileSync(
  join(work, 'sdk.js'),
  `
export const atom = v => {
  let s = v
  const ls = new Set()
  return {
    get: () => s,
    set: n => { s = n; ls.forEach(f => f(n)) },
    listen: f => { ls.add(f); return () => ls.delete(f) },
    subscribe: f => { ls.add(f); f(s); return () => ls.delete(f) }
  }
}
export const computed = (a, fn) => atom(fn(a.get()))
export const cn = (...a) => a.filter(Boolean).join(' ')
export const useValue = a => (a && typeof a.get === 'function' ? a.get() : undefined)
// Tests can feed a query result via globalThis.__queryData.
export const useQuery = () => ({ data: globalThis.__queryData, isLoading: false, error: null, refetch: () => {} })
export const useMutation = () => ({ mutate: () => {} })
export const useQueryClient = () => queryClient
export const queryClient = { invalidateQueries: () => {} }
export const usePluginI18n = () => (k, ...a) => k
export const useI18n = usePluginI18n
export const relativeTime = () => 'just now'
export const haptic = () => {}

// UI kit: string placeholders so jsx() trees stay inspectable.
export const Badge = 'Badge'
export const Button = 'Button'
export const Checkbox = 'Checkbox'
export const Codicon = 'Codicon'
export const DropdownMenu = 'DropdownMenu'
export const DropdownMenuContent = 'DropdownMenuContent'
export const DropdownMenuItem = 'DropdownMenuItem'
export const DropdownMenuSeparator = 'DropdownMenuSeparator'
export const DropdownMenuTrigger = 'DropdownMenuTrigger'
export const EmptyState = 'EmptyState'
export const ErrorState = 'ErrorState'
export const GlyphSpinner = 'GlyphSpinner'
export const Input = 'Input'
export const ScrollArea = 'ScrollArea'
export const Separator = 'Separator'
export const Skeleton = 'Skeleton'
export const StatusDot = 'StatusDot'
export const Switch = 'Switch'
export const SegmentedControl = 'SegmentedControl'
export const Tip = 'Tip'
export const Tooltip = 'Tooltip'
export const Contribute = 'Contribute'
export const ColorSwatches = 'ColorSwatches'
export const ConfirmDialog = 'ConfirmDialog'
export const CopyButton = 'CopyButton'
export const SearchField = 'SearchField'
export const Textarea = 'Textarea'
export const LogView = 'LogView'          // real: components/ui/log-view (a styled div; children = text)
export const Kbd = 'Kbd'
export const KbdGroup = 'KbdGroup'
export const PROFILE_SWATCHES = ['hsl(0 60% 60%)', 'hsl(120 60% 60%)', 'hsl(240 60% 60%)']
export const PALETTE_AREA = 'palette'
export const KEYBINDS_AREA = 'keybinds'
export const ROUTES_AREA = 'routes'
export const SIDEBAR_NAV_AREA = 'sidebar.nav' // real value (app/routes.ts)

export const __events = []
export const __requests = []
export const host = {
  state: {
    activeSessionId: atom(null),
    cwd: atom(''),
    gateway: atom('open'),
    model: atom('test-model'),
    profile: atom('default'),
    viewport: atom({ width: 1200, height: 800, narrow: false })
  },
  notify: m => __events.push(['notify', m]),
  notifyError: m => __events.push(['notifyError', m]),
  navigate: p => __events.push(['navigate', p]),
  logs: async () => '',
  status: async () => ({}),
  restartGateway: async () => {},
  request: async (method, params) => { __requests.push([method, params]); return {} },
  onEvent: (type, fn) => { globalThis.__pluginHandlers ??= []; globalThis.__pluginHandlers.push([type, fn]); return () => {} }
}
export const ctx = undefined // NOT a real SDK export: ctx only arrives via register(ctx) — importing it fails to load
`
)

writeFileSync(
  join(work, 'jsx.js'),
  `export const jsx = (t, p) => ({ type: t, props: p })
export const jsxs = jsx
export const Fragment = 'Fragment'
`
)

writeFileSync(
  join(work, 'react.js'),
  `export const useEffect = () => {}
export const useRef = v => ({ current: v ?? null })
export const useState = v => [typeof v === "function" ? v() : v, () => {}]
export const useMemo = fn => fn()
export const useCallback = fn => fn
export default { useEffect, useRef, useState, useMemo, useCallback }
`
)

const extra = process.env.EXPORT_EXTRA?.trim()
const rewritten =
  src
    .replaceAll("'@hermes/plugin-sdk'", "'./sdk.js'")
    .replaceAll('"@hermes/plugin-sdk"', "'./sdk.js'")
    .replaceAll("'react/jsx-runtime'", "'./jsx.js'")
    .replaceAll('"react/jsx-runtime"', "'./jsx.js'")
    // \s* so minified bundles (`from"react"`, esbuild output) are rewritten too.
    .replace(/from\s*(['"])react\1/g, "from './react.js'") +
  (extra ? `\nexport { ${extra} }\n` : '')

writeFileSync(join(work, 'plugin.mjs'), rewritten)

let pass = 0
let fail = 0
const check = (name, cond, extraMsg = '') => {
  if (cond) {
    pass++
    console.log(`  ok   ${name}`)
  } else {
    fail++
    console.log(`  FAIL ${name} ${extraMsg}`)
  }
}

try {
  const mod = await import(pathToFileURL(join(work, 'plugin.mjs')).href)
  const plugin = mod.default
  const sdk = await import(pathToFileURL(join(work, 'sdk.js')).href)

  console.log('\nsmoke')
  check('module imports cleanly', true)
  check('has a default export', !!plugin, String(plugin))
  check('default export has id', typeof plugin?.id === 'string', plugin?.id)
  check('default export has register()', typeof plugin?.register === 'function')

  // Drive register() with a recording ctx so contributions are inspectable.
  const contributions = []
  const locales = []
  const store = new Map()
  if (typeof plugin?.register === 'function') {
    plugin.register({
      register: c => contributions.push(c),
      registerMany: cs => cs.forEach(c => contributions.push(c)),
      i18n: { register: b => locales.push(b), t: k => k },
      storage: {
        get: (k, fallback) => (store.has(k) ? store.get(k) : fallback),
        set: (k, v) => store.set(k, v),
        remove: k => store.delete(k)
      },
      rest: async () => ({}),
      socket: () => () => {},
      // ctx.onEvent is the tracked twin of host.onEvent; route both to emit().
      onEvent: (type, fn) => { globalThis.__pluginHandlers ??= []; globalThis.__pluginHandlers.push([type, fn]); return () => {} },
      onDispose: () => {},
      setTimeout: (fn, ms) => { const t = setTimeout(fn, ms); return () => clearTimeout(t) },
      setInterval: (fn, ms) => { const t = setInterval(fn, ms); return () => clearInterval(t) },
      addEventListener: () => () => {},
      os: {
        notify: m => sdk.__events.push(['os.notify', m]),
        openExternal: async u => { sdk.__events.push(['openExternal', u]); return true },
        writeClipboard: async t => { sdk.__events.push(['clipboard', t]); return true },
        revealPath: async () => false,
        pickSavePath: async () => null,
        pickOpenPath: async () => null
      },
      pet: { say: () => () => {}, clear: () => {}, visible: () => false },
      store
    })
    check('register() runs without throwing', true)
    check('registers at least one contribution', contributions.length > 0)
    for (const c of contributions) {
      check(`contribution "${c.id}" has an area`, !!c.area, JSON.stringify(c))
    }
  }

  if (testPath) {
    console.log('\ntests')
    const t = await import(pathToFileURL(pathToAbs(testPath)).href)
    const run = t.default ?? t.test
    if (typeof run !== 'function') {
      console.log('  FAIL test file has no default export function')
      fail++
    } else {
      await run(plugin, {
        check,
        sdk,
        mod,
        contributions,
        locales,
        store, // the recording ctx.storage backing Map
        // Fire a gateway event at every handler the plugin subscribed.
        emit: (type, session_id, payload) => {
          for (const [t2, fn] of globalThis.__pluginHandlers ?? []) {
            if (t2 === '*' || t2 === type) fn({ type, session_id, payload })
          }
        }
      })
    }
  }
} catch (e) {
  fail++
  console.log(`\n  FAIL harness threw: ${e.message}`)
  if (process.env.DEBUG) console.error(e)
} finally {
  rmSync(work, { recursive: true, force: true })
}

function pathToAbs(p) {
  return isAbsolute(p) ? p : resolve(process.cwd(), p)
}

console.log(`\n${pass} passed, ${fail} failed`)
process.exit(fail ? 1 : 0)
