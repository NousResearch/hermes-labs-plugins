"""The Teach page's "Send to /learn" handoff (desktop/plugin.js ``sendLearnToChat``).

The saved /learn line names a file in one agent's home, and the consent text names the model
that will read it. The handoff must open a fresh chat for THAT agent (never the hidden "active"
composer behind the Teach page), check the chat on screen really is that agent's and runs the
model the user was shown before submitting, and say "sent" only with its own admission
receipt. A composer submit that returns true is not acceptance, and is never retried.

Runs plugin.js under Node with the Desktop SDK and React stubbed. Skipped without Node.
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
    const atom = v => { let x = v; const subs = new Set(); return { get: () => x, set: n => { x = n; subs.forEach(f => f(n)) }, subscribe: f => { subs.add(f); f(x); return () => subs.delete(f) } } }
    export { atom }
    export const host = {}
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
const { sendLearnToChat, recordingOwner } = await import(process.argv[2])
const LINE = '/learn the browser workflow recorded in /home/u/.hermes/profiles/work/recordings/pet-shelter.json'
const OWNER = { profile: 'work', connectionId: 'local' }
const MODEL = 'model-a'

// nanostores-like atom: listen() fires on change only.
const cell = v => { let x = v; const subs = new Set(); return { get: () => x, set: n => { x = n; subs.forEach(f => f(n)) }, listen: f => (subs.add(f), () => subs.delete(f)) } }

// A window whose focused chat starts on another agent, with a hidden keep-alive composer that
// answers the active (null) address. newChat(profile) focuses a fresh draft for `opensAs`
// (default: the profile asked for) on `modelAfter`; its composer mounts after two polls. A
// claimed submit makes the chat start a turn when `accepts`.
function fakeHost({ newChat = true, newChatThrows = false, claimsAfter = 2, opensAs, modelAfter = MODEL,
                    accepts = true, preBusy = false, legacy = false } = {}) {
  const log = []
  let opened = false
  let polls = 0
  const state = {
    focusedSessionOwner: cell({ profile: 'other', connectionId: 'local' }),
    model: cell('model-other'),
    awaitingResponse: cell(false),
    busy: cell(preBusy),
    activeSessionId: cell('hidden-chat')
  }
  const h = {
    state: legacy ? { model: state.model } : state,
    profileRoutes: async id => [{ ...OWNER, connectionId: id, mode: 'remote', targetProfile: 'backend' }],
    composer: {
      submitConfirmed: async (address, text, expected) => {
        if (JSON.stringify(expected) !== JSON.stringify({ profile: 'work', connectionId: 'local', model: MODEL })) throw Error('route')
        const taken = h.composer.submit(address, text)
        if (!taken) return { status: 'unavailable', reason: 'no-composer' }
        if (!accepts) {
          state.activeSessionId.set('unrelated')
          state.busy.set(true)
          return { status: 'unconfirmed', reason: 'not-admitted' }
        }
        return { status: 'accepted', runtimeSessionId: 'rt', storedSessionId: 'st' }
      },
      submit: (address, text) => {
        log.push(['submit', address, text, opened, state.focusedSessionOwner.get()?.profile])
        if (address === null) return true // the hidden chat behind the Teach page
        if (address === 'new' && opened && ++polls > claimsAfter) {
          if (accepts) {
            state.activeSessionId.set('fresh-1')
            state.awaitingResponse.set(true)
            state.awaitingResponse.set(false) // a fast reply: the flag is up only briefly
          }
          return true
        }
        return false
      }
    }
  }
  if (newChat)
    h.newChat = async profile => {
      log.push(['newChat', profile ?? null])
      profile = profile?.profile ?? profile
      if (newChatThrows) throw new Error('profile failed to open')
      state.activeSessionId.set(null)
      state.focusedSessionOwner.set({ profile: opensAs ?? profile ?? 'default', connectionId: 'local' })
      state.model.set(modelAfter)
      opened = true
    }
  return { h, log }
}

const noWait = async () => {}
const timers = []
const timer = (fn, ms) => { timers.push(fn); return () => {} }
const run = async (opts, line = LINE, owner = OWNER, shown = MODEL) => {
  const { h, log } = fakeHost(opts)
  if (opts.oldSubmit) delete h.composer.submitConfirmed
  if (opts.noRoute) h.profileRoutes = async () => [{ ...OWNER, connectionId: 'wrong' }]
  if (opts.savedPick) h.composer.submitConfirmed = async () => ({ status: 'mismatch', reason: 'model', actual: { model: 'saved-pick' } })
  const wait = opts.drift ? async () => {
    if (opts.drift === 'model') h.state.model.set('model-b')
    if (opts.drift === 'chat') {
      h.state.activeSessionId.set('another-chat')
      h.state.busy.set(true)
    }
  } : noWait
  const p = sendLearnToChat(h, line, owner, shown, { wait, timer, acceptMs: 1 })
  await Promise.resolve()
  setTimeout(() => timers.splice(0).forEach(f => f()), 0) // let the acceptance window lapse
  return { ...(await p), log }
}

const out = {
  sent: await run({}),
  no_route: await run({ noRoute: true }),
  different_pick: await run({ savedPick: true }),
  old_submit: await run({ oldSubmit: true }),
  rejected: await run({ accepts: false }),
  changed_during_mount: await run({ drift: 'model' }),
  other_chat_busy: await run({ drift: 'chat', accepts: false }),
  pre_busy_not_taken: await run({ accepts: false, preBusy: true }),
  wrong_agent: await run({ opensAs: 'default' }),
  model_changed: await run({ modelAfter: 'model-b' }),
  never_claimed: await run({ claimsAfter: 1e9 }),
  no_api: await run({ newChat: false }),
  legacy_state: await run({ legacy: true }),
  newchat_throws: await run({ newChatThrows: true }),
  no_owner: await run({}, LINE, null),
  empty: await run({}, '   '),
  owner_read: recordingOwner({ state: { focusedSessionOwner: cell({ profile: ' work ', connectionId: 'c1' }) } }),
  owner_unknown: recordingOwner({ state: { focusedSessionOwner: cell(null) } }),
  line: LINE
}
console.log(JSON.stringify(out))
process.exit(0)
"""


@pytest.fixture(scope="module")
def runs(tmp_path_factory):
    if not NODE:
        pytest.skip("node not on PATH")
    harness = tmp_path_factory.mktemp("teach-send") / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    proc = subprocess.run(
        [NODE, str(harness), PLUGIN_JS.as_uri()],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
        stdin=subprocess.DEVNULL,
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip().splitlines()[-1])


def _submits(run):
    return [entry for entry in run["log"] if entry[0] == "submit"]


def test_sent_only_to_the_owning_agent_on_the_shown_model_and_only_once_accepted(runs):
    sent = runs["sent"]
    assert sent["result"] == "sent" and sent["model"] == "model-a"
    assert sent["log"][0] == ["newChat", {"profile": "work", "connectionId": "local", "mode": "remote", "targetProfile": "backend"}]
    submits = _submits(sent)
    # Exactly one claimed submit, into the fresh chat of the owning agent, text verbatim.
    assert submits and all(addr == "new" and opened and agent == "work" for _, addr, _t, opened, agent in submits)
    assert {text for _, _a, text, _o, _g in submits} == {runs["line"]}
    assert runs["owner_read"] == {"profile": "work", "connectionId": "c1"}
    assert runs["owner_unknown"] is None

    # Claimed by a composer but never seen taking the turn: not "sent", and not retried.
    for name in ("rejected", "pre_busy_not_taken"):
        assert runs[name]["result"] == "unconfirmed", name
        assert len(_submits(runs[name])) == 3  # two unclaimed polls, then one claimed submit


def test_wrong_agent_model_change_or_missing_api_submits_nothing(runs):
    assert runs["wrong_agent"]["result"] == "wrong-agent" and runs["wrong_agent"]["agent"] == "default"
    assert runs["model_changed"]["result"] == "model-changed" and runs["model_changed"]["model"] == "model-b"
    for name in ("wrong_agent", "model_changed"):
        assert _submits(runs[name]) == [], name

    # A draft may take time to mount. Neither a new model nor another busy chat
    # on the same connection authorizes a second attempt at that address.
    assert runs["changed_during_mount"]["result"] == "model-changed"
    assert runs["other_chat_busy"]["result"] == "failed"
    for name in ("changed_during_mount", "other_chat_busy"):
        assert len(_submits(runs[name])) == 1

    never = runs["never_claimed"]
    assert never["result"] == "failed" and all(e[1] == "new" for e in _submits(never))

    assert runs["no_api"] == {"result": "unavailable", "log": []}
    assert runs["no_route"] == {"result": "wrong-agent", "log": []}
    assert runs["different_pick"]["result"] == "model-changed" and runs["different_pick"]["model"] == "saved-pick"
    assert runs["old_submit"] == {"result": "unavailable", "log": []}
    assert runs["legacy_state"] == {"result": "unavailable", "log": []}
    assert runs["newchat_throws"] == {"result": "failed", "log": [["newChat", {"profile": "work", "connectionId": "local", "mode": "remote", "targetProfile": "backend"}]]}
    assert runs["no_owner"] == {"result": "no-owner", "log": []}
    assert runs["empty"] == {"result": "empty", "log": []}
