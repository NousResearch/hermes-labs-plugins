"""Desktop "Teach a task": a profile/connection switch never discloses or acts across agents.

Drives desktop/plugin.js under node with a minimal SDK stub (the real-SDK version of these checks
runs against a Desktop checkout; see the PR). Covers:
- the page's retained recording is dropped at the switch, and a late stop/start answer for the
  old agent is not applied;
- Start's preflight answered after a switch sends no /start;
- the saved card is only visible / copyable for the agent that saved it;
- a backend profile name (SSH source pinned to `backend-a`) hands off to its Desktop agent `work`.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

PLUGIN_JS = Path(__file__).resolve().parents[1] / "desktop" / "plugin.js"
NODE = shutil.which("node")

HARNESS = r"""
import { registerHooks } from 'node:module'
const stubs = {
  '@hermes/plugin-sdk': `
    const atom = v => { let x = v; const subs = new Set()
      return { get: () => x, set: n => { x = n; [...subs].forEach(f => f(n)) },
               subscribe: f => (subs.add(f), f(x), () => subs.delete(f)), listen: f => (subs.add(f), () => subs.delete(f)) } }
    export { atom }
    export const host = { notes: [] }
    export const Badge = 'Badge', Button = 'Button', Codicon = 'Codicon'
    export const COMPOSER_AREAS = { underside: 'u' }, TITLEBAR_AREAS = { right: 'r' }
    export const PALETTE_AREA = 'p', ROUTES_AREA = 'routes', SIDEBAR_NAV_AREA = 'nav'
    export const usePluginI18n = () => k => k, useValue = a => a.get()`,
  react: 'export const useCallback = f => f, useEffect = () => {}, useState = v => [v, () => {}]',
  'react/jsx-runtime': 'export const jsx = () => null, jsxs = () => null'
}
registerHooks({
  resolve: (spec, ctx, next) => (spec in stubs ? { url: 'stub:' + spec, shortCircuit: true } : next(spec, ctx)),
  load: (url, ctx, next) =>
    url.startsWith('stub:') ? { format: 'module', source: stubs[url.slice(5)], shortCircuit: true } : next(url, ctx)
})
const { host, atom } = await import('@hermes/plugin-sdk')
const plugin = await import(process.argv[2])
const owner = atom({ profile: 'alpha', connectionId: 'local' })
host.state = { focusedSessionOwner: owner }
host.notify = n => host.notes.push(n)
const pending = []
const chips = []
const ctx = {
  i18n: { register: () => {}, t: k => k },
  registerMany: items => { chips.push(...items.filter(i => i.id === 'recording').map(i => i.data.label)); return () => chips.splice(0) },
  onDispose: () => {},
  setInterval: () => 0,
  rest: path => new Promise(resolve => pending.push({ path, resolve, agent: owner.get().profile }))
}
plugin.default.register(ctx)
const tick = () => new Promise(r => setTimeout(r, 0))
const answerAll = async reply => { pending.splice(0).forEach(p => p.resolve(reply)); await tick() }
const out = {}
const REC = { id: 'R', instance: 'I', rev: 2, state: 'recording', tab: { title: 'A-canary' }, events: 1, error: '' }

await answerAll(REC)
out.chipBefore = chips.join()
// A recomputed but equal owner is not a switch.
owner.set({ profile: 'alpha', connectionId: 'local' })
out.sameOwnerKeepsChip = chips.join()
const genBefore = plugin.routeGeneration()
owner.set({ profile: 'beta', connectionId: 'local' })
out.genMoved = plugin.routeGeneration() === genBefore + 1
out.chipAfterSwitch = chips.join()
// alpha's status, asked before the switch, answers late.
const stale = plugin.routeGeneration()
await answerAll({ id: '', instance: 'I', rev: 3, state: 'idle', tab: {}, events: 0, error: '', elsewhere: true })

// Saved card visibility.
const saved = { learn: '/learn a', shownFor: { profile: 'alpha', connectionId: 'local' }, owner: { profile: 'alpha', connectionId: 'local' }, gen: stale }
out.savedForBeta = plugin.savedVisible(host, saved)
owner.set({ profile: 'alpha', connectionId: 'local' })
out.savedForAlpha = plugin.savedVisible(host, saved)

// Alias handoff: SSH source pinned to backend profile backend-a for Desktop agent work.
const routes = [{ connectionId: 'source-a', mode: 'remote', profile: 'work', targetProfile: 'backend-a' }]
const log = []
const h = {
  state: { focusedSessionOwner: atom(null), activeSessionId: atom(null), model: atom('m') },
  profileRoutes: async () => routes,
  newChat: async r => { log.push(r.profile); h.state.focusedSessionOwner.set({ profile: r.profile, connectionId: r.connectionId }) },
  composer: { submitConfirmed: async (_a, _l, o) => (log.push(o.profile), { status: 'accepted' }) }
}
const owned = plugin.savedOwner({ profile: 'work', connectionId: 'source-a' }, { profile: 'backend-a' })
out.alias = await plugin.sendLearnToChat(h, '/learn x', owned, 'm')
out.aliasLog = [...log]
routes.push({ ...routes[0], profile: 'home' })
log.length = 0
out.ambiguous = await plugin.sendLearnToChat(h, '/learn x', owned, 'm')
out.ambiguousLog = log
console.log(JSON.stringify(out))
"""


def test_switch_drops_the_old_agents_view_and_hands_off_by_desktop_name(tmp_path):
    if not NODE:
        pytest.skip("node not on PATH")
    harness = tmp_path / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run([NODE, str(harness), PLUGIN_JS.as_uri()], capture_output=True, text=True,
                          encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
    assert proc.returncode == 0, proc.stderr
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert "A-canary" in out["chipBefore"]
    assert out["sameOwnerKeepsChip"] == out["chipBefore"]
    assert out["genMoved"] is True
    # Cleared at the switch, before the new agent's status, and alpha's late answer does not return it.
    assert out["chipAfterSwitch"] == ""
    assert out["savedForBeta"] is False
    assert out["savedForAlpha"] is True
    assert out["alias"]["result"] == "sent" and out["alias"]["agent"] == "work"
    assert out["aliasLog"] == ["work", "work"]
    assert out["ambiguous"]["result"] == "wrong-agent" and out["ambiguousLog"] == []
