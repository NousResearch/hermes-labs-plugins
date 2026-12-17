"""The Teach review screen shows exactly what the saved file holds once the user ticks Hide.

A member number typed into a GET form comes back in the next page's address
(``/card?member=MEM-9077``). Ticking Hide on the typed value must mask it there too, on screen,
the same way the saver scrubs it from the file (``member={SECRET:hidden-1:value}``).

Two layers:
- offline, through ``TeachSession``: ``review`` returns the very document ``save`` writes;
- the real desktop/plugin.js under node, with a small hook runtime that renders the page to a
  tree, and every ``/status``, ``/review`` and ``/save`` answered by the real Python session.
  The test ticks Hide, reads every URL / selector / label / file name on the review screen, then
  presses Save and compares them with the file that was written.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from workflow_record_plugin.recording import build_recording
from workflow_record_plugin.session import TeachSession

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
PLUGIN_JS = PLUGIN_ROOT / "desktop" / "plugin.js"
NODE = shutil.which("node")

MEMBER = "MEM-9077"
EVENTS = [
    {"t": 1000.0, "type": "input", "selector": "form > input[name=\"member\"]", "value": MEMBER},
    {"t": 2000.0, "type": "click", "selector": "button#lookup", "text": "Look up"},
    {"t": 3000.0, "type": "navigate", "url": f"https://club.example.test/card?member={MEMBER}"},
    {"t": 4000.0, "type": "click", "selector": f"a[data-member=\"{MEMBER}\"]", "text": f"Card {MEMBER}"},
]
START_URL = "https://club.example.test/lookup"
TITLE = f"Club card {MEMBER}"


def _session(home: Path) -> TeachSession:
    s = TeachSession(profile=lambda: ("k", "default"))
    s.id, s.state, s.rev, s.instance = "R1", "preview", 5, "I1"
    s.tab = {"id": "T1", "title": TITLE, "url": START_URL}
    s.started_at = "2026-12-17T00:00:00+00:00"
    s.preview = build_recording(START_URL, s.started_at, [dict(e) for e in EVENTS])
    s._target_dir = home / "recordings"
    return s


def test_review_returns_exactly_what_save_writes(hermes_home):
    s = _session(hermes_home)
    index = next(st["index"] for st in s.status()["preview"]["steps"] if st["type"] == "input")
    name = s.status()["preview"]["name"]
    reviewed = s.review("R1", name, redact=[index])["preview"]
    assert s.state == "preview" and not (hermes_home / "recordings").exists()  # review writes nothing
    saved = s.save("R1", name, redact=[index])
    doc = json.loads(Path(saved["path"]).read_text(encoding="utf-8"))
    assert MEMBER not in json.dumps(reviewed) and MEMBER.lower() not in json.dumps(reviewed).lower()
    assert reviewed["url"] == doc["url"]
    for shown, written in zip(reviewed["steps"], doc["steps"], strict=True):
        for field in ("url", "selector", "text", "value"):
            assert shown.get(field) == written.get(field), field
    # The file name the review shows is the one the save used (a hidden text never names it).
    assert Path(saved["path"]).name.startswith(reviewed["name"] + "-")
    assert reviewed["name"] == "recording"


def test_review_refuses_another_recording(hermes_home):
    from workflow_record_plugin.session import SessionError
    s = _session(hermes_home)
    with pytest.raises(SessionError) as err:
        s.review("OLD", "x", redact=[0])
    assert err.value.code == "stale"


# One request to the real session, rebuilt from the same synthetic preview each time (node
# calls this per /status, /review and /save).
DRIVER = r"""
import importlib.util, json, sys
from pathlib import Path
root, test_file, home, path = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3]), sys.argv[4]
body = json.loads(sys.argv[5] or "{}")
spec = importlib.util.spec_from_file_location("workflow_record_plugin", root / "__init__.py",
                                              submodule_search_locations=[str(root)])
pkg = importlib.util.module_from_spec(spec); sys.modules["workflow_record_plugin"] = pkg; spec.loader.exec_module(pkg)
spec = importlib.util.spec_from_file_location("wr_review_test", test_file)
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
s = mod._session(home)
if path == "/status":
    out = s.status()
else:
    fn = {"/review": s.review, "/save": s.save}[path]
    out = fn(body.get("recording", ""), body.get("slug", ""), body.get("redact", []), body.get("hide", []))
print(json.dumps(out))
"""

HARNESS = r"""
import { registerHooks } from 'node:module'
import { execFileSync } from 'node:child_process'
const [pluginUrl, python, driver, root, testFile, home] = process.argv.slice(2)

// A minimal hook runtime: components render eagerly into a plain tree; state and effects live in
// slots taken in call order (the page renders the same components in the same order every time).
globalThis.__rt = { slots: [], i: 0, effects: [], dirty: false }
const stubs = {
  '@hermes/plugin-sdk': `
    const atom = v => { let x = v; const subs = new Set()
      return { get: () => x, set: n => { x = n; globalThis.__rt.dirty = true; [...subs].forEach(f => f(n)) },
               subscribe: f => (subs.add(f), f(x), () => subs.delete(f)), listen: f => (subs.add(f), () => subs.delete(f)) } }
    export { atom }
    export const host = { notes: [], notify: n => host.notes.push(n), notifyError: (e, m) => host.notes.push({ m }), navigate: () => {} }
    export const Badge = 'Badge', Button = 'Button', Codicon = 'Codicon'
    export const COMPOSER_AREAS = { underside: 'u' }, TITLEBAR_AREAS = { right: 'r' }
    export const PALETTE_AREA = 'p', ROUTES_AREA = 'routes', SIDEBAR_NAV_AREA = 'nav'
    export const usePluginI18n = () => k => k, useValue = a => a.get()`,
  react: `
    const rt = globalThis.__rt
    export const useState = init => {
      const i = rt.i++
      if (!(i in rt.slots)) rt.slots[i] = { v: typeof init === 'function' ? init() : init }
      const slot = rt.slots[i]
      return [slot.v, n => { slot.v = typeof n === 'function' ? n(slot.v) : n; rt.dirty = true }]
    }
    export const useCallback = (f, deps) => {
      const i = rt.i++
      const prev = rt.slots[i]
      if (prev && deps.length === prev.deps.length && deps.every((d, k) => d === prev.deps[k])) return prev.f
      rt.slots[i] = { f, deps }
      return f
    }
    export const useEffect = (fn, deps) => {
      const i = rt.i++
      const prev = rt.slots[i]
      if (!prev || !deps || deps.length !== prev.deps.length || deps.some((d, k) => d !== prev.deps[k])) {
        rt.slots[i] = { deps: deps || [] }
        rt.effects.push(() => {
          if (typeof prev?.cleanup === 'function') prev.cleanup()
          rt.slots[i].cleanup = fn()
        })
      }
    }`,
  'react/jsx-runtime': `
    const node = (type, props) => typeof type === 'function' ? type(props || {}) : { type, props: props || {} }
    export const jsx = node, jsxs = node`
}
registerHooks({
  resolve: (spec, ctx, next) => (spec in stubs ? { url: 'stub:' + spec, shortCircuit: true } : next(spec, ctx)),
  load: (url, ctx, next) =>
    url.startsWith('stub:') ? { format: 'module', source: stubs[url.slice(5)], shortCircuit: true } : next(url, ctx)
})
const { host, atom } = await import('@hermes/plugin-sdk')
host.state = { focusedSessionOwner: atom({ profile: 'default', connectionId: 'local' }), model: atom('m') }
const plugin = (await import(pluginUrl)).default
const requests = []
const ctx = {
  i18n: { register: () => {}, t: k => k },
  registerMany: items => { ctx.items = (ctx.items || []).concat(items); return () => {} },
  onDispose: () => {}, setInterval: () => 0,
  rest: async (path, opts) => {
    const body = opts?.body || {}
    requests.push({ path, body })
    if (!['/status', '/review', '/save'].includes(path)) throw { detail: { code: 'missing', message: path } }
    try {
      return JSON.parse(execFileSync(python, ['-I', driver, root, testFile, home, path, JSON.stringify(body)], { encoding: 'utf8' }))
    } catch (e) {
      throw { detail: { code: 'failed', message: String(e.stderr || e) } }
    }
  },
  os: { writeClipboard: async () => true }
}
plugin.register(ctx)
const page = ctx.items.find(i => i.id === 'page')
const rt = globalThis.__rt
const tick = () => new Promise(r => setTimeout(r, 0))
let tree
async function settle() {
  for (let n = 0; n < 50; n++) {
    rt.i = 0; rt.dirty = false
    tree = page.render()
    const effects = rt.effects.splice(0)
    effects.forEach(f => f())
    for (let k = 0; k < 20; k++) await tick()
    if (!rt.dirty && !effects.length) return
  }
}
const kids = n => [].concat(n?.props?.children ?? []).filter(Boolean)
const walk = (n, f) => { if (n && typeof n === 'object') { f(n); kids(n).forEach(c => walk(c, f)) } }
const find = pred => { const out = []; walk(tree, n => pred(n) && out.push(n)); return out }
const text = n => typeof n === 'string' || typeof n === 'number' ? String(n) : kids(n).map(text).join('')
const fields = () => {
  const out = {}
  find(n => n.type === 'code').forEach(n => {
    const attr = Object.keys(n.props).find(k => k.startsWith('data-teach-'))
    ;(out[attr] = out[attr] || []).push(text(n))
  })
  return out
}
const html = n => typeof n === 'string' || typeof n === 'number'
  ? String(n).replace(/&/g, '&amp;').replace(/</g, '&lt;')
  : n && typeof n === 'object'
    ? (n.type === 'input' ? `<input type="${n.props.type}" ${n.props.checked ? 'checked' : ''}>`
      : `<${typeof n.type === 'string' && /^[a-z]/.test(n.type) ? n.type : 'span'} class="${n.type}">${kids(n).map(html).join('')}</${typeof n.type === 'string' && /^[a-z]/.test(n.type) ? n.type : 'span'}>`)
    : ''

await settle()
const out = { before: fields(), beforeHtml: html(tree) }
// Tick Hide on the typed member number.
const row = find(n => n.type === 'div' && kids(n).some(c => c.type === 'code' && 'data-teach-value' in c.props))[0]
const box = []; walk(row, n => n.type === 'input' && n.props.type === 'checkbox' && box.push(n))
box[0].props.onChange()
await settle()
out.after = fields()
out.afterHtml = html(tree)
out.reviewed = find(n => n.props?.['data-teach-reviewed'])[0]?.props['data-teach-reviewed'] ?? null
out.requests = requests.map(r => r.path)
// Save from the screen as a user would.
const saveBtn = find(n => n.type === 'Button' && text(n) === 'save')[0]
saveBtn.props.onClick()
await settle()
out.savedShown = find(n => n.props?.['data-teach-state'] === 'saved').length === 1
out.all = requests.map(r => r.path)
out.saveBody = requests.filter(r => r.path === '/save').map(r => r.body)
console.log(JSON.stringify(out))
"""


def run_review_screen(tmp_path: Path, plugin_js: Path = PLUGIN_JS) -> dict:
    """Render the Teach review screen, tick Hide on the member number, press Save; returns what
    the screen showed before/after (by ``data-teach-*`` field) and the /save body."""
    harness = tmp_path / "harness.mjs"
    harness.write_text(HARNESS, encoding="utf-8")
    driver = tmp_path / "driver.py"
    driver.write_text(DRIVER, encoding="utf-8")
    home = tmp_path / "home"
    home.mkdir(exist_ok=True)
    out = subprocess.run(
        [NODE, str(harness), plugin_js.as_uri(), sys.executable, str(driver), str(PLUGIN_ROOT), __file__, str(home)],
        check=False, capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert out.returncode == 0, out.stderr[-4000:]
    result = json.loads(out.stdout)
    result["home"] = str(home)
    return result


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_review_screen_masks_a_hidden_value_everywhere_the_file_does(tmp_path):
    out = run_review_screen(tmp_path)
    # The unticked review shows the recording as recorded (the harness really renders it).
    assert any(MEMBER in url for url in out["before"]["data-teach-url"])
    after = out["after"]
    shown = json.dumps(after)
    assert MEMBER not in shown and MEMBER.lower() not in shown.lower(), after
    assert out["reviewed"] == "true" and "/review" in out["requests"]
    assert out["savedShown"]

    # Save from the same screen, then hold every field on screen against the written file.
    [body] = out["saveBody"]
    assert body["redact"] == [0] and body["hide"] == []
    [saved] = list((Path(out["home"]) / "recordings").glob("*.json"))  # written by the real /save
    doc = json.loads(saved.read_text(encoding="utf-8"))
    assert after["data-teach-start-url"] == [doc["url"]]
    for attr, field in (("data-teach-url", "url"), ("data-teach-selector", "selector"), ("data-teach-text", "text")):
        assert after[attr] == [st[field] for st in doc["steps"] if st.get(field)], attr
    assert after["data-teach-value"] == ["••••"]  # the ticked field itself
    assert saved.name.startswith(after["data-teach-file-name"][0].removesuffix("-…json") + "-")
