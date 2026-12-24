// Slop Sans for Hermes Desktop. Edit src/plugin.js, then run build.py: it writes
// desktop/plugin.js with the four font files embedded, because Desktop loads a single file.
import { atom, host, KEYBINDS_AREA, PALETTE_AREA, ToggleRow, useValue } from '@hermes/plugin-sdk'
import { jsx } from 'react/jsx-runtime'

const FONTS = __FONTS__ // [{ weight, style, data (base64 woff2) }]
const FAMILY = 'Slop Sans'
const STACK = `"${FAMILY}", system-ui, sans-serif`

// Only faces are replaced here: code keeps the theme's mono because nothing below names it.
// Letter spacing has to be normal, or the squiggle breaks up between letters.
const CSS = `
:is([data-chat-surface], [data-room-surface], [data-slot="composer-rich-input"]) {
  --dt-font-sans: ${STACK};
  --portal-font-body: ${STACK};
  --portal-font-display: ${STACK};
  --portal-font-signal: ${STACK};
  font-family: ${STACK};
}
:is([data-slot="aui_assistant-message-content"], [data-slot="aui_user-message-root"], [data-slot="composer-rich-input"]),
:is([data-slot="aui_assistant-message-content"], [data-slot="aui_user-message-root"], [data-slot="composer-rich-input"]) :not(pre, pre *, code, code *) {
  font-feature-settings: "calt" 1;
  font-variant-ligatures: normal;
  letter-spacing: normal;
}`

const $on = atom(true)

function loadFonts() {
  const faces = FONTS.map(({ weight, style, data }) => {
    const bytes = Uint8Array.from(atob(data), c => c.charCodeAt(0))
    return new FontFace(FAMILY, bytes, { weight, style, display: 'swap' })
  })
  faces.forEach(face => document.fonts.add(face))
  return () => faces.forEach(face => document.fonts.delete(face))
}

function addStyles() {
  const style = document.createElement('style')
  style.textContent = CSS
  document.head.append(style)
  return () => style.remove()
}

function Settings({ setOn }) {
  return jsx(ToggleRow, {
    checked: useValue($on),
    description: 'Shows chats in Slop Sans, which puts a red squiggle under AI clichés. Code keeps its own font.',
    label: 'Use Slop Sans in chats',
    onChange: setOn
  })
}

export default {
  id: 'slop-sans',
  name: 'Slop Sans',
  register(ctx) {
    let remove = null
    const apply = on => {
      if (on && !remove) {
        const undo = [loadFonts(), addStyles()]
        remove = () => undo.forEach(fn => fn())
      } else if (!on && remove) {
        remove()
        remove = null
      }
    }
    const setOn = on => {
      ctx.storage.set('on', on)
      $on.set(on)
    }
    const toggle = () => {
      setOn(!$on.get())
      host.notify({ kind: 'info', message: $on.get() ? 'Slop Sans is on' : 'Slop Sans is off' })
    }

    $on.set(ctx.storage.get('on', true) !== false)
    ctx.onDispose($on.subscribe(apply))
    ctx.onDispose(() => apply(false))

    ctx.register({
      id: 'toggle',
      area: PALETTE_AREA,
      data: { id: 'slop-sans.toggle', label: 'Slop Sans: turn on or off', keywords: ['font', 'slop', 'cliché'], run: toggle }
    })
    ctx.register({
      id: 'toggle-key',
      area: KEYBINDS_AREA,
      data: { id: 'slop-sans.toggle', label: 'Turn Slop Sans on or off', category: 'Slop Sans', defaults: [], run: toggle }
    })
    ctx.registerSettingsPage?.({
      id: 'settings',
      title: 'Slop Sans',
      icon: 'text-size',
      render: () => jsx(Settings, { setOn })
    })
  }
}
