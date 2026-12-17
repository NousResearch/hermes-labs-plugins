"""The Teach page's "Send to /learn" handoff (desktop/plugin.js ``sendLearnToChat``).

The Teach page is not a chat, yet a keep-alive chat composer can sit hidden behind it and still
answer the app's "active composer" address. Submitting there reported success while no chat the
user could see got the line. The handoff must open a fresh chat, submit only into that chat's
composer ('new'), pass the saved line verbatim, and report honestly when it cannot.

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
const { sendLearnToChat } = await import(process.argv[2])
const LINE = '/learn the browser workflow recorded in /home/u/.hermes/workflows/pet-shelter.json'
const noWait = async () => {}

// A host whose hidden keep-alive composer answers the active (null) address, and whose
// fresh-chat composer mounts only after newChat() and two polls.
function fakeHost({ newChat = true, newChatThrows = false, claimsAfter = 2 } = {}) {
  const log = []
  let opened = false
  let polls = 0
  const h = {
    composer: {
      submit: (address, text) => {
        log.push(['submit', address, text, opened])
        if (address === null) return true // the hidden chat behind the Teach page
        if (address === 'new' && opened && ++polls > claimsAfter) return true
        return false
      }
    }
  }
  if (newChat)
    h.newChat = async () => {
      log.push(['newChat'])
      if (newChatThrows) throw new Error('profile failed to open')
      opened = true
    }
  return { h, log }
}

const out = {}
for (const [name, opts, line] of [
  ['sent', {}, LINE],
  ['never_claimed', { claimsAfter: 1e9 }, LINE],
  ['no_api', { newChat: false }, LINE],
  ['newchat_throws', { newChatThrows: true }, LINE],
  ['empty', {}, '   ']
]) {
  const { h, log } = fakeHost(opts)
  out[name] = { result: await sendLearnToChat(h, line, noWait), log }
}
out.line = LINE
console.log(JSON.stringify(out))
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


def test_send_opens_a_fresh_chat_and_submits_the_saved_line_only_there(runs):
    sent = runs["sent"]
    assert sent["result"] == "sent"
    assert sent["log"][0] == ["newChat"]
    submits = [entry for entry in sent["log"] if entry[0] == "submit"]
    # Never the hidden "active" composer; only the fresh chat, after it opened; text verbatim.
    assert submits and all(address == "new" and opened for _, address, _text, opened in submits)
    assert {text for _, _a, text, _o in submits} == {runs["line"]}


def test_unavailable_or_failed_handoff_is_reported_and_submits_nothing_elsewhere(runs):
    never = runs["never_claimed"]
    assert never["result"] == "failed"
    assert all(e[1] == "new" for e in never["log"] if e[0] == "submit")

    assert runs["no_api"] == {"result": "unavailable", "log": []}
    assert runs["newchat_throws"] == {"result": "failed", "log": [["newChat"]]}
    assert runs["empty"] == {"result": "empty", "log": []}
