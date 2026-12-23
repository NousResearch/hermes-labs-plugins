/**
 * Market Desk for Hermes Desktop: a page docked beside the chat. The chat is the analyst; this shows what it read.
 *
 * - One canvas chart sits behind Markets and Company, so lines glide between the two.
 * - Evidence draws the agent's own tool calls while they happen, then keeps only the sources the answer cites.
 * - Numbers in an answer are links the plugin's own tool wrote; a click opens that source here.
 * - Data comes from this plugin's backend through `ctx.rest`, so it works the same with a remote Hermes.
 * - Plain JavaScript on purpose: Desktop loads this file as it is, with no build step.
 */
import { COMPOSER_AREAS, host, PALETTE_AREA, TRANSCRIPT_DIRECTIVE_AREA } from '@hermes/plugin-sdk'
import { createElement as h, Fragment, useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from 'react'

const ID = 'market-desk'
const VIEWS = [['board', 'Board'], ['markets', 'Markets'], ['company', 'Company'], ['filings', 'Filings'], ['evidence', 'Evidence'], ['data', 'Data']]
const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')
const REPORTS = ['10-K', '10-Q', '20-F', '40-F']
const SAMPLE = 'How exposed is NVIDIA to China after the new export rules?'
const EXAMPLES = [
  ['Move since a date', "select symbol, round(100 * (max_by(close, date) / min_by(close, date) - 1), 1) as pct\nfrom prices\nwhere date >= current_date - 30 and symbol not like '^%'\ngroup by symbol order by pct"],
  ['Worst days', "select symbol, date, round(close, 2) as close,\n  round(100 * (close / lag(close) over (partition by symbol order by date) - 1), 1) as pct\nfrom prices where symbol not like '^%'\nqualify pct is not null\norder by pct limit 12"],
  ['Gross margin by quarter', "select symbol, period,\n  round(max(value) filter (line = 'Total Revenue') / 1e9, 1) as revenue_bn,\n  round(100 * max(value) filter (line = 'Gross Profit') / max(value) filter (line = 'Total Revenue'), 1) as gross_margin\nfrom financials where period like 'Q%'\ngroup by all having revenue_bn is not null\norder by symbol, right(period, 4) desc, period desc"],
  ['Insider sales', "select symbol, name, sum(shares)::bigint as shares, round(sum(shares * price))::bigint as proceeds\nfrom insiders where type = 'Sale'\ngroup by all order by proceeds desc"]
]

/* ---------- state shared by the page, the chat and the palette ---------- */
let state = { view: 'board', trace: null, sym: '', range: 1e9, since: null, find: '', doc: null, board: null, run: null, sql: EXAMPLES[0][1], tick: 0, floor: 544, wide: true }
let known = { dates: [], names: {} } // what the chart last loaded, for the command line
let lastAsk = '', askedAt = 0
const listeners = new Set()
const set = patch => {
  state = { ...state, ...patch }
  listeners.forEach(fn => fn())
}
const subscribe = fn => {
  listeners.add(fn)
  return () => listeners.delete(fn)
}
const useDesk = () => useSyncExternalStore(subscribe, () => state)
let ctx = null
let closeDesk = null
let folded = null // null: not looked yet. true: this page folded the Chats list and will bring it back. false: leave it alone

function dock() {
  closeDesk = host.openWorkspace(ID, {
    title: 'Market Desk',
    minWidth: `${state.floor}px`,
    dock: { pane: 'workspace', pos: 'left' },
    onClose: () => {
      closeDesk = null
      if (folded === true) ctx.runAction?.('view.toggleSidebar')
      folded = null
    },
    render: () => h(Desk)
  })
}
function open(patch = {}) {
  set(patch)
  if (typeof host.openWorkspace !== 'function') host.notify({ kind: 'warning', message: 'Update Hermes Desktop to open Market Desk.' })
  else dock()
}
/** The desk is the main thing and the chat a column beside it, unless the user asked for a wider chat or moved the desk. */
function fit(root) {
  const r = root.getBoundingClientRect(), room = innerWidth - r.left, beside = innerWidth - r.right > 200
  const chat = Math.max(380, Math.min(520, room * 0.28))
  const floor = beside && state.wide ? Math.round(Math.max(544, room - chat)) : 544
  if (closeDesk && Math.abs(floor - state.floor) > 8) { set({ floor }); dock() }
}

const errorText = e => {
  const raw = String(e?.message ?? e)
  if (/unknown request|"Not Found"/.test(raw)) return 'Hermes is still running the older Market Desk. Restart Hermes to finish the update.'
  const found = raw.match(/"detail"\s*:\s*"((?:[^"\\]|\\.)*)"/)
  if (found) try { return JSON.parse(`"${found[1]}"`) } catch { /* fall through to the raw text */ }
  return raw.replace(/^Error:\s*/, '')
}
const ask = (op, body = {}) => ctx.rest(`/ask/${op}`, { method: 'POST', body, timeoutMs: 170000 }).then(r => r.result)
const send = async text => {
  if (!host.composer?.submit?.(null, text)) host.notify({ kind: 'warning', message: 'Open a chat to ask Hermes.' })
}
const draft = async text => {
  if (!(await host.composer?.insertText?.(null, text, { mode: 'block' }))) host.notify({ kind: 'warning', message: 'Open a chat to ask Hermes.' })
}
const link = url => () => ctx.os.openExternal(url)

/** Load once per key; `tick` changes when the agent adds data, and the old rows stay up while the new ones load. */
function useAsk(op, body, on = true) {
  const { tick } = useDesk()
  const key = op + JSON.stringify(body)
  const [got, setGot] = useState({ key: '', data: null, error: '' })
  useEffect(() => {
    if (!on) return
    let live = true
    ask(op, body).then(data => live && setGot({ key, data, error: '' }), e => live && setGot({ key, data: null, error: errorText(e) }))
    return () => { live = false }
  }, [key, on, tick])
  return got.key === key ? got : { data: null, error: '', loading: on }
}

/* ---------- small helpers ---------- */
const day = s => (s ? `${MONTHS[+s.slice(5, 7) - 1]} ${+s.slice(8, 10)}` : '')
const dayYear = s => (s ? `${day(s)}, ${s.slice(0, 4)}` : '')
const pct = (v, d = 1) => (v == null ? '' : `${+v.toFixed(d) > 0 ? '+' : +v.toFixed(d) < 0 ? '\u2212' : ''}${Math.abs(v).toFixed(d)}%`)
/** Prices keep the currency they trade in: yen and pence are not dollars. */
const money = (v, cur, d = 2) => (cur === 'USD' ? `$${v.toFixed(d)}` : `${v.toFixed(d)}${cur ? ` ${cur}` : ''}`)
const tone = v => (v >= 0.05 ? 'up' : v <= -0.05 ? 'down' : 'dim')
const still = () => matchMedia('(prefers-reduced-motion: reduce)').matches
const Note = ({ children, bad }) => h('p', { className: `note${bad ? ' bad' : ''}` }, children)
const Pane = ({ got, wait, children }) => (got.error ? h(Note, { bad: true }, got.error) : got.data ? children(got.data) : h(Note, null, wait))
const Section = ({ title, side, children }) => h('section', null, h('div', { className: 'sh' }, h('h2', null, title), side && h('span', { className: 'dim' }, side)), h('div', { className: 'sb' }, children))
const openDoc = (doc, symbol, extra = {}) => open({ view: 'filings', doc: { doc, symbol, ...extra }, ...(symbol ? { sym: symbol } : {}) })
const openCompany = sym => set({ view: 'company', sym })

function EditList({ setup, reload }) {
  const [edit, setEdit] = useState(null)
  const save = async e => {
    e.preventDefault()
    try {
      await ctx.rest('/settings', { method: 'POST', body: { watchlist: edit.split(/[\s,]+/).filter(Boolean) } })
      setEdit(null)
      reload()
    } catch (err) { host.notify({ kind: 'error', message: errorText(err) }) }
  }
  return edit == null ? h('button', { className: 'lnk', onClick: () => setEdit(setup.watchlist.join(', ')) }, 'Edit list')
    : h('form', { onSubmit: save, className: 'inline' }, h('input', { value: edit, autoFocus: true, 'aria-label': 'Symbols', onChange: e => setEdit(e.target.value) }), h('button', { className: 'btn' }, 'Save'))
}

/* ---------- the one chart ---------- */
const L = 22, T = 14
const node = (tag, cls, text) => {
  const e = document.createElement(tag)
  if (cls) e.className = cls
  if (text != null) e.textContent = text
  return e
}
function nice(a, b, n) {
  const s = (b - a) / n || 1, p = 10 ** Math.floor(Math.log10(s)), m = [1, 2, 2.5, 5, 10].find(x => x * p >= s) * p, out = []
  for (let v = Math.ceil(a / m) * m; v <= b; v += m) out.push(v)
  return out
}
/** Draws every line itself: lines, scale and dates all ease toward their target, frame by frame. */
class Plot {
  constructor(box) {
    this.box = box
    ;[this.cv, this.labs, this.evs, this.tipBox] = box.children
    this.g = this.cv.getContext('2d')
    Object.assign(this, { cur: {}, tgt: {}, al: {}, hover: -1, hot: null, W: 0, H: 0, dom: null, span: null, live: false, frame: 0 })
    this.seen = new ResizeObserver(() => this.size())
    this.seen.observe(box)
    this.theme = new MutationObserver(() => this.draw()) // the theme can change under an open page
    this.theme.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
    box.onpointermove = e => this.move(e)
    box.onpointerleave = () => this.leave()
    box.onclick = e => {
      if (!this.p || e.target.closest('button') || this.hover < 0 || this.p.one) return
      this.hot ? this.open(this.hot) : set({ since: this.p.dates[this.hover] })
    }
  }
  destroy() { this.seen.disconnect(); this.theme.disconnect(); cancelAnimationFrame(this.frame) }
  open(s) { this.leave(); openCompany(s) }
  get last() { return this.p.dates.length - 1 }
  get R() { return this.p.one ? 76 : 136 }
  get foot() { return this.p.one ? 64 : 26 }
  X(i) { return L + ((i - this.span[0]) / Math.max(1, this.span[1] - this.span[0])) * (this.W - L - this.R) }
  Y(v) { return T + ((this.dom[1] - v) / (this.dom[1] - this.dom[0])) * (this.H - T - this.foot) }
  shown(s) { return this.p.one ? s === this.p.sym : this.p.list.includes(s) }
  set(p) {
    const fresh = this.p?.dates !== p.dates
    this.p = p
    this.names = Object.keys(p.series)
    if (fresh) { this.cur = {}; this.al = {}; this.dom = null }
    let lo = Infinity, hi = -Infinity
    for (const s of this.names) {
      const from = p.series[s][p.base] ?? p.series[s].find(v => v != null)
      this.tgt[s] = p.series[s].map(v => (v == null ? null : 100 * (v / from - 1)))
      this.cur[s] ??= this.tgt[s]
      this.al[s] ??= this.shown(s) ? 1 : 0
      if (this.shown(s)) for (let i = p.i0; i <= this.last; i++) if (this.tgt[s][i] != null) { lo = Math.min(lo, this.tgt[s][i]); hi = Math.max(hi, this.tgt[s][i]) }
    }
    const pad = (hi - lo) * 0.07 || 1
    this.domT = [lo - pad, hi + pad]
    this.spanT = [p.i0, this.last]
    this.dom ??= this.domT
    this.span = fresh || !this.span ? this.spanT : this.span
    this.build()
    this.size()
    if (!this.live) { this.live = true; this.at = performance.now(); this.frame = requestAnimationFrame(t => this.tick(t)) }
  }
  tick(now) {
    const k = still() ? 1 : 1 - Math.exp(-Math.max(8, now - this.at) / 95)
    let far = 0
    this.at = now
    const ease = (a, b) => {
      if (a == null || b == null) return b
      const gap = Math.abs(b - a)
      if (gap < 0.002) return b
      far = Math.max(far, gap)
      return a + (b - a) * k
    }
    for (const s of this.names) {
      if (this.cur[s] !== this.tgt[s]) {
        const before = far
        far = 0
        const line = this.cur[s].map((v, i) => ease(v, this.tgt[s][i]))
        this.cur[s] = far ? line : this.tgt[s]
        far = Math.max(far, before)
      }
      this.al[s] = ease(this.al[s], this.shown(s) ? 1 : 0)
    }
    this.dom = this.dom.map((v, i) => ease(v, this.domT[i]))
    this.span = this.span.map((v, i) => ease(v, this.spanT[i]))
    this.draw()
    this.live = far > 0
    if (this.live) this.frame = requestAnimationFrame(t => this.tick(t))
  }
  size() {
    const r = this.box.getBoundingClientRect(), q = Math.min(2, devicePixelRatio || 1)
    if (r.width !== this.W || r.height !== this.H || !this.cv.width) {
      this.W = r.width
      this.H = r.height
      this.cv.width = Math.round(r.width * q)
      this.cv.height = Math.round(r.height * q)
      this.g.setTransform(q, 0, 0, q, 0, 0)
    }
    this.draw()
  }
  draw() {
    const { g, W, H, p, dom, span, last, R, foot } = this
    if (!W || !p || !dom) return
    const css = getComputedStyle(this.box), c = n => css.getPropertyValue(n).trim(), { one, sym, dates, base, currency } = p, floor = H - foot
    const rule = (x0, y0, x1, y1, color) => { g.strokeStyle = color; g.beginPath(); g.moveTo(x0, y0); g.lineTo(x1, y1); g.stroke() }
    g.clearRect(0, 0, W, H)
    g.font = `11px ${css.fontFamily}`
    g.textBaseline = 'middle'
    g.textAlign = 'left'
    g.lineWidth = 1
    if (one) {
      const start = p.series[sym][base] ?? p.series[sym].find(v => v != null)
      for (const price of nice(start * (1 + dom[0] / 100), start * (1 + dom[1] / 100), 5)) {
        const y = this.Y(100 * (price / start - 1))
        rule(L, y, W - R, y, c('--line'))
        g.fillStyle = c('--ink3')
        g.fillText(money(price, currency[sym] === 'USD' ? 'USD' : '', price < 10 ? 2 : 0), W - R + 8, y)
      }
    } else for (const v of nice(dom[0], dom[1], 5)) {
      const y = this.Y(v)
      rule(L, y, W - R, y, Math.abs(v) < 1e-6 ? c('--ink3') : c('--line'))
      g.fillStyle = c('--ink3')
      g.fillText(pct(v, 0), L, y - 8)
    }
    g.textAlign = 'center'
    g.fillStyle = c('--ink3')
    let used = -99
    for (let i = Math.ceil(span[0]); i <= last; i++) {
      const x = this.X(i)
      if (i > 0 && dates[i].slice(5, 7) !== dates[i - 1].slice(5, 7) && x - used > 52 && x < W - R - 10) { g.fillText(MONTHS[+dates[i].slice(5, 7) - 1], x, floor + 13); used = x }
    }
    g.save()
    g.beginPath()
    g.rect(L, 0, W - L - R + 2, floor + 4)
    g.clip()
    g.lineJoin = 'round'
    for (const s of [...this.names].sort((a, b) => (a === this.hot) - (b === this.hot) || (a === sym) - (b === sym))) {
      if (this.al[s] < 0.01) continue
      const lit = one ? s === sym : this.hot ? s === this.hot : s === sym
      g.globalAlpha = this.al[s] * (this.hot && !lit && !one ? 0.45 : 1)
      g.strokeStyle = lit ? c('--accent') : c('--quiet')
      g.lineWidth = lit ? 2.1 : 1.3
      g.beginPath()
      let pen = false
      for (let i = Math.floor(span[0]); i <= last; i++) {
        const v = this.cur[s][i]
        if (v != null) g[pen ? 'lineTo' : 'moveTo'](this.X(i), this.Y(v))
        pen = v != null
      }
      g.stroke()
    }
    g.globalAlpha = 1
    g.lineWidth = 1
    if (!one && base > p.i0) { g.setLineDash([3, 4]); g.lineWidth = 1.6; rule(this.X(base), T, this.X(base), H, c('--accent')); g.setLineDash([]); g.lineWidth = 1 }
    if (this.hover >= 0) {
      const x = this.X(this.hover)
      rule(x, T, x, H, c('--ink3'))
      for (const s of this.names) if (this.shown(s) && this.cur[s][this.hover] != null) {
        g.fillStyle = s === sym || s === this.hot ? c('--accent') : c('--ink3')
        g.beginPath()
        g.arc(x, this.Y(this.cur[s][this.hover]), 2.6, 0, 7)
        g.fill()
      }
    }
    g.restore()
    this.place()
  }
  /** Buttons over the canvas: a label per line, and a marker per filing or insider sale. */
  build() {
    this.lab = {}
    this.labs.replaceChildren(...this.names.filter(s => !this.p.one && this.shown(s)).map(s => {
      const b = node('button', 'lab')
      b.append(node('b', '', s), node('span'))
      b.onclick = () => this.open(s)
      b.onpointerenter = () => { this.hot = s; this.draw() }
      b.onpointerleave = () => { this.hot = null; this.draw() }
      return (this.lab[s] = b)
    }))
    this.mark = this.p.one ? this.p.events.map(e => {
      const b = node('button', `ev ${e.kind}`)
      b.append(node('i'))
      b.setAttribute('aria-label', `${e.title} ${e.text}`)
      b.onpointerenter = () => this.tip(this.X(e.i), this.H - 82, e.title, e.text, e.hint)
      b.onpointerleave = () => this.untip()
      b.onclick = () => { this.untip(); e.go() }
      return [b, e]
    }) : []
    this.evs.replaceChildren(...this.mark.map(m => m[0]))
  }
  place() {
    const at = this.hover >= 0 ? this.hover : this.last, floor = this.H - this.foot, gap = 19
    const all = Object.keys(this.lab).filter(s => this.cur[s][at] != null).map(s => [s, this.Y(this.cur[s][at])]).sort((a, b) => a[1] - b[1])
    for (let i = 1; i < all.length; i++) all[i][1] = Math.max(all[i][1], all[i - 1][1] + gap)
    for (let i = all.length - 1, low = floor; i >= 0; i--) { all[i][1] = Math.min(all[i][1], low); low = all[i][1] - gap }
    for (const [s, y] of all) {
      const b = this.lab[s], v = this.cur[s][at]
      b.style.transform = `translateY(${y - 10}px)`
      b.classList.toggle('hot', s === this.hot)
      b.lastChild.className = tone(v)
      b.lastChild.textContent = pct(v) || '0.0%'
      b.setAttribute('aria-label', `${s} ${pct(v)}, open company`)
    }
    for (const [b, e] of this.mark) {
      b.style.display = e.i >= this.span[0] - 0.5 ? '' : 'none'
      b.style.transform = `translate(${this.X(e.i)}px, ${this.H - (e.kind === 'sale' ? 28 : 46)}px)`
    }
  }
  tip(x, y, title, text, hint, mood = '') {
    const t = this.tipBox
    t.replaceChildren(node('b', '', title), ' ', node('span', mood, text), node('small', 'dim', hint))
    t.classList.add('on')
    t.style.transform = `translate(${Math.max(8, Math.min(this.W - t.offsetWidth - 8, x - t.offsetWidth / 2))}px, ${Math.max(4, y - t.offsetHeight / 2)}px)`
  }
  untip() { this.tipBox.classList.remove('on') }
  leave() { this.hover = -1; this.hot = null; this.untip(); this.draw() }
  move(e) {
    if (!this.p || e.target.closest('button')) return
    const r = this.box.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, { p, span, last } = this
    if (x > this.W - this.R) return this.leave()
    const i = this.hover = Math.max(p.i0, Math.min(last, Math.round(span[0] + ((x - L) / (this.W - L - this.R)) * (span[1] - span[0]))))
    if (p.one) {
      const line = p.series[p.sym], v = line[i], move = i && line[i - 1] ? 100 * (v / line[i - 1] - 1) : 0
      if (v != null) this.tip(this.X(i), this.Y(this.cur[p.sym][i]) - 34, money(v, p.currency[p.sym]), pct(move), dayYear(p.dates[i]), tone(move))
    } else {
      let near = 18
      this.hot = null
      for (const s of p.list) if (this.cur[s]?.[i] != null) { const gap = Math.abs(this.Y(this.cur[s][i]) - y); if (gap < near) { near = gap; this.hot = s } }
      this.tip(this.X(i), 18, day(p.dates[i]), '', this.hot ? `Click the line to open ${this.hot}` : 'Click to compare from here')
    }
    this.draw()
  }
}
function Chart(props) {
  const box = useRef(null), plot = useRef(null)
  useLayoutEffect(() => {
    plot.current = new Plot(box.current)
    return () => plot.current.destroy()
  }, [])
  useLayoutEffect(() => { plot.current.set(props) }, [props.dates, props.series, props.list.join(), props.sym, props.one, props.base, props.i0, props.events])
  return h('div', { className: 'chart', ref: box, role: 'img', 'aria-label': props.one ? `${props.sym} price over time` : `Change of ${props.list.join(', ')} since ${dayYear(props.dates[props.base])}` },
    h('canvas'), h('div'), h('div'), h('div', { className: 'tip' }))
}

/* ---------- Markets and Company: two readings of the same chart ---------- */
const RANGES = [['1M', 21], ['3M', 63], ['1Y', 1e9]]
const NONE = []
function eventsOf(dates, facts, sym) {
  const out = [], taken = new Set(), sales = new Map()
  // A company often files its report and an 8-K on one day: the report takes the marker.
  for (const f of [...(facts?.filings ?? [])].sort((a, b) => REPORTS.includes(b.form) - REPORTS.includes(a.form))) {
    const i = dates.indexOf(f.filed)
    if (i < 0 || taken.has(i)) continue
    taken.add(i)
    out.push({ i, kind: REPORTS.includes(f.form) ? 'report' : 'event', title: f.form, text: `filed ${day(f.filed)}`, hint: 'Click to read it here', go: () => openDoc(f.accession, sym) })
  }
  for (const r of facts?.insiders ?? []) if (r.type === 'Sale') sales.set(r.date, [...(sales.get(r.date) ?? []), r])
  for (const [d, rows] of sales) {
    const i = dates.indexOf(d), total = rows.reduce((a, r) => a + (r.shares ?? 0) * (r.price ?? 0), 0), who = new Set(rows.map(r => r.name))
    if (i >= 0) out.push({ i, kind: 'sale', title: who.size > 1 ? `${who.size} insiders` : rows[0].name, text: `sold $${(total / 1e6).toFixed(2)}M`, hint: `${day(d)}, Form 4`, go: () => set({ view: 'data', sql: `select date, name, type, shares, round(price, 2) as price\nfrom insiders where symbol = '${sym}'\norder by date desc` }) })
  }
  return out
}
function DeskView({ setup, reload }) {
  const now = useDesk(), one = now.view === 'company', listed = setup.watchlist, first = listed.find(s => !s.startsWith('^')) ?? listed[0], sym = now.sym || first
  const got = useAsk('markets', { symbols: listed.includes(sym) ? listed : [...listed, sym] }), kept = useRef(null), marks = useRef([])
  const facts = useAsk('company', { symbol: sym }, one), news = useAsk('news', { symbol: sym }, !one)
  if (got.data) { kept.current = got.data; known = got.data }
  const data = got.data ?? kept.current
  if (got.error) return h('div', { className: 'blank' }, h('h1', null, 'Prices did not load'), h(Note, { bad: true }, got.error), h('div', { className: 'acts' }, h('button', { className: 'btn', onClick: () => set({ tick: state.tick + 1 }) }, 'Try again'), h(EditList, { setup, reload })))
  if (!data) return h('div', { className: 'blank' }, h('h1', null, 'Loading a year of prices'), h('p', null, 'The first time takes a little longer.'))
  const { dates, series } = data, last = dates.length - 1, i0 = Math.max(0, last - now.range), name = data.names[sym] ?? sym, line = series[sym]
  if (one && !line) return h('div', { className: 'blank' }, h('h1', null, name), got.data ? h(Fragment, null, h(Note, { bad: true }, `No prices for ${sym}. Check the ticker.`), h('button', { className: 'btn', onClick: () => set({ view: 'markets', sym: first }) }, 'Back to Markets')) : h('p', null, 'Loading.'))
  let base = i0
  if (!one && now.since) { base = dates.findLastIndex(d => d <= now.since); if (base < i0) base = i0 }
  if (marks.current[0] !== dates || marks.current[1] !== facts.data) marks.current = [dates, facts.data, eventsOf(dates, facts.data, sym)]
  const events = one && facts.data ? marks.current[2] : NONE, move = one ? 100 * (line[last] / line[last - 1] - 1) : 0
  const list = listed.filter(s => series[s])
  return h('div', { className: 'desk' },
    h('div', { className: 'dh' },
      h('div', null, h('h1', null, one ? name : base > i0 ? `Since ${day(dates[base])}` : { 21: 'The last month', 63: 'The last three months' }[now.range] ?? 'The last year'),
        h('p', null, one ? `${sym}, close of ${day(dates[last])}` : base > i0 ? 'Click another day to compare from there.' : 'Click any day to compare everything from that day.')),
      one && h('div', { className: 'px' }, h('b', null, money(line[last], data.currency[sym])), h('span', { className: tone(move) }, `${pct(move) || '0.0%'} on the day`)),
      h('div', { className: 'rng' }, base > i0 && h('button', { onClick: () => set({ since: null }) }, 'Reset'), RANGES.map(([n, k]) => h('button', { key: n, 'aria-pressed': now.range === k, onClick: () => set({ range: k, since: null }) }, n)))),
    h(Chart, { dates, series, currency: data.currency, list, sym, one, base, i0, events }),
    h('div', null,
      one && h('div', { className: 'legend' }, h('span', null, h('i', { className: 'f' }), 'Annual or quarterly report'), h('span', null, h('i'), 'Other filing'), events.some(e => e.kind === 'sale') && h('span', null, h('i', { className: 't' }), 'Insider sale')),
      h('div', { className: 'low' }, one ? h(CompanyFacts, { got: facts, sym }) : h(MarketFacts, { data, list, news, name: name, setup, reload }))))
}
function MarketFacts({ data, list, news, name, setup, reload }) {
  const last = data.dates.length - 1, moves = list.map(s => [s, 100 * (data.series[s][last] / data.series[s][last - 1] - 1)]).sort((a, b) => a[1] - b[1]), top = Math.max(0.01, ...moves.map(m => Math.abs(m[1])))
  return h(Fragment, null,
    h(Section, { title: 'Last session', side: day(data.dates[last]) },
      moves.map(([s, v]) => h('button', { key: s, className: 'mv', onClick: () => openCompany(s) }, h('b', null, s),
        h('span', { className: 't' }, h('i', { style: { background: `var(--${v < 0 ? 'down' : 'up'})`, width: `${(Math.abs(v) / top) * 50}%`, left: v < 0 ? `${50 - (Math.abs(v) / top) * 50}%` : '50%' } })), h('span', { className: tone(v) }, pct(v) || '0.0%'))),
      data.missing.filter(s => setup.watchlist.includes(s)).length > 0 && h(Note, null, `No prices for ${data.missing.join(', ')}.`),
      h(EditList, { setup, reload })),
    h(Section, { title: 'Treasury yields', side: day(data.yields[0]?.date) }, h(Curve, { points: data.yields })),
    h(Section, { title: `${name} headlines`, side: 'Yahoo Finance' }, h(Pane, { got: news, wait: 'Loading headlines.' }, rows => rows.length ? h('div', { className: 'news' }, rows.slice(0, 8).map((r, i) => h('button', { key: i, onClick: link(r.url) }, r.title, h('small', null, `${day(r.published)}, ${r.source}`)))) : h(Note, null, 'No headlines right now.'))))
}
function Curve({ points }) {
  if (points.length < 2) return h(Note, null, 'No yields right now.')
  const w = 250, tall = 170, rates = points.map(p => p.rate), lo = Math.min(...rates) - 0.11, hi = Math.max(...rates) + 0.16, every = points.length > 6 ? 2 : 1
  const x = i => 16 + (i * (w - 38)) / (points.length - 1), y = v => tall - 28 - ((v - lo) / (hi - lo)) * (tall - 52)
  return h('svg', { viewBox: `0 0 ${w} ${tall}`, className: 'curve', role: 'img', 'aria-label': `Treasury yields: ${points.map(p => `${p.term} ${p.rate.toFixed(2)}%`).join(', ')}` },
    h('path', { d: `M${points.map((p, i) => `${x(i)} ${y(p.rate)}`).join('L')}` }),
    points.map((p, i) => h('g', { key: p.term }, h('circle', { cx: x(i), cy: y(p.rate), r: 2.6 }), i % every === 0 && h(Fragment, null, h('text', { x: x(i), y: tall - 8, className: 'dim' }, p.term), h('text', { x: x(i), y: y(p.rate) - 9 }, p.rate.toFixed(2))))))
}
function CompanyFacts({ got, sym }) {
  const facts = got.data ?? { errors: {} }, wait = 'Reading SEC filings.'
  const part = (key, draw) => (facts.errors[key] ? h(Note, { bad: true }, facts.errors[key]) : h(Pane, { got, wait }, d => draw(d[key] ?? [])))
  return h(Fragment, null,
    !got.data || facts.errors.financials ? h(Section, { title: 'Quarterly revenue' }, part('financials', () => null)) : h(Revenue, { rows: facts.financials ?? [] }),
    h(Section, { title: 'Reports and events' }, part('filings', rows => rows.length ? rows.map(f => h('button', { key: f.accession, className: 'row file', onClick: () => openDoc(f.accession, sym) }, h('b', null, f.form), h('span', { className: 'dim' }, dayYear(f.filed)), h('span', { className: 'go' }, 'Read'))) : h(Note, null, 'No recent company reports. Funds file under different forms.'))),
    h(Section, { title: 'Insider transactions', side: 'From Form 4' }, part('insiders', rows => rows.length ? rows.map((r, i) => h('div', { key: i, className: 'row trade' }, h('span', { className: 'dim' }, day(r.date)), h('span', null, r.name), h('span', { className: r.type === 'Sale' ? 'down' : r.type === 'Purchase' ? 'up' : 'dim' }, r.type), h('span', { className: 'num' }, r.shares?.toLocaleString()))) : h(Note, null, 'No insider trades in the last dozen forms.'))))
}
function Revenue({ rows }) {
  const all = rows.filter(r => r.line === 'Total Revenue'), quarters = all.filter(r => r.period[0] === 'Q'), byQuarter = quarters.length > 1
  const shown = (byQuarter ? quarters : all.filter(r => r.period[0] === 'F')).slice(0, 7).reverse(), units = new Set(shown.map(r => r.currency)), unit = [...units][0]
  const title = byQuarter ? 'Quarterly revenue' : 'Yearly revenue'
  if (!shown.length) return h(Section, { title: 'Revenue' }, h(Note, null, 'This company reports no single revenue line the SEC data can compare.'))
  if (units.size > 1) return h(Section, { title }, h(Note, null, 'These years are reported in different currencies, so they are not drawn on one chart. See Data.'))
  const top = Math.max(...shown.map(r => r.value)), newest = shown.at(-1), gross = rows.find(r => r.line === 'Gross Profit' && r.period === newest.period && r.currency === newest.currency)
  return h(Section, { title, side: `${unit === 'USD' ? '$ ' : unit ? `${unit} ` : ''}billions` },
    h('div', { className: 'bars' }, shown.map(r => h('div', { key: r.period }, (r.value / 1e9).toFixed(top < 2e10 ? 1 : 0), h('i', { style: { height: `${(r.value / top) * 76}%` } }), byQuarter ? `${r.period.slice(0, 2)} ${r.period.slice(-2)}` : r.period.slice(-4)))),
    gross && h('p', { className: 'dim' }, `Gross margin ${((100 * gross.value) / newest.value).toFixed(1)}% in ${newest.period}`))
}

/* ---------- Filings and the user's own documents ---------- */
function Filings({ sym, doc, find }) {
  const lib = useAsk('library', {}), [text, setText] = useState(find), [query, setQuery] = useState(find), [over, setOver] = useState(false), [busy, setBusy] = useState(false)
  const own = doc && !doc.symbol, found = useAsk('search', own ? { query, doc: doc.doc, limit: 12 } : { query, symbol: sym, limit: 12 }, !!query)
  useEffect(() => { if (find) { setText(find); setQuery(find); set({ find: '' }) } }, [find])
  const add = async file => {
    if (!file) return
    setBusy(true)
    try {
      const got = await ctx.rest('/file', { method: 'POST', upload: { filename: file.name, contentType: file.type || undefined, bytes: await file.arrayBuffer() }, timeoutMs: 170000 })
      if (got.table) set({ view: 'data', sql: `select * from ${got.table.name} limit 100`, tick: state.tick + 1 })
      else set({ doc: { doc: got.document.doc, symbol: '' }, tick: state.tick + 1 })
    } catch (e) { host.notify({ kind: 'error', message: errorText(e) }) }
    setBusy(false)
  }
  return h('div', { className: 'split' },
    h('div', { className: 'side' },
      h('form', { onSubmit: e => { e.preventDefault(); setQuery(text.trim()) } }, h('input', { type: 'search', value: text, placeholder: own ? 'Search this document' : `Search ${sym}'s reports`, 'aria-label': 'Search filings', onChange: e => { setText(e.target.value); if (!e.target.value) setQuery('') } })),
      query ? h(Pane, { got: found, wait: 'Reading the newest reports.' }, d => d.passages.length ? d.passages.map(p => h('button', { key: p.ref, className: 'item', onClick: () => set({ doc: { doc: p.ref.split('#')[0], symbol: own ? '' : sym, n: +p.ref.split('#')[1] } }) }, h('small', null, `${p.title}${p.section ? `, ${p.section}` : ''}`), `${p.text.slice(0, 150)}…`)) : h(Note, null, 'Nothing matches. Try words the filing would use.'))
        : h(Pane, { got: lib, wait: 'Loading your library.' }, d => h(Fragment, null, h('h2', null, 'On the desk'), d.docs.length ? d.docs.map(x => h('button', { key: x.doc, className: 'item', 'aria-pressed': x.doc === doc?.doc, onClick: () => set({ doc: { doc: x.doc, symbol: x.symbol }, ...(x.symbol ? { sym: x.symbol } : {}) }) }, h('b', null, x.title), h('small', null, `${x.kind === 'file' ? 'Added' : 'Filed'} ${dayYear(x.filed)}`))) : h(Note, null, 'Open a filing from a company, or add a file.'))),
      h('label', { className: `drop${over ? ' over' : ''}`, onDragOver: e => { e.preventDefault(); setOver(true) }, onDragLeave: () => setOver(false), onDrop: e => { e.preventDefault(); e.stopPropagation(); setOver(false); add(e.dataTransfer.files[0]) } },
        busy ? 'Reading the file.' : 'Drop a PDF, Word, Excel or CSV file here, or click to choose one.', h('input', { type: 'file', disabled: busy, onChange: e => { add(e.target.files[0]); e.target.value = '' } }))),
    doc ? h(Reader, { key: doc.doc, target: doc }) : h('div', { className: 'read' }, h(Note, null, 'Pick a report to read it here.')))
}
/** Mark the quoted sentence even where the filing uses other spaces, quotes or dashes. */
function marked(body, quote) {
  if (!quote) return body
  const pattern = quote.trim().split(/\s+/).map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&').replace(/['\u2018\u2019]/g, "['\u2018\u2019]").replace(/["\u201c\u201d]/g, '["\u201c\u201d]').replace(/[-\u2011\u2013\u2014]/g, '[-\u2011\u2013\u2014]')).join('\\s+')
  const hit = body.match(new RegExp(pattern, 'i'))
  return hit ? [body.slice(0, hit.index), h('mark', { key: 'm' }, hit[0]), body.slice(hit.index + hit[0].length)] : body
}
function Reader({ target }) {
  const got = useAsk('document', { doc: target.doc, symbol: target.symbol }), box = useRef(null), [pick, setPick] = useState(null)
  useEffect(() => {
    if (got.data && target.n) (box.current?.querySelector('mark') ?? box.current?.querySelector(`[data-n="${target.n}"]`))?.scrollIntoView({ block: 'center' })
  }, [got.data, target])
  const select = () => {
    const s = getSelection(), text = s?.toString().trim()
    if (!text || !box.current?.contains(s.anchorNode)) return setPick(null)
    const r = s.getRangeAt(0).getBoundingClientRect(), b = box.current.getBoundingClientRect()
    setPick({ text: text.slice(0, 600), x: Math.max(12, r.left - b.left), y: r.top - b.top + box.current.scrollTop - 34 })
  }
  return h('div', { className: 'read', ref: box, onMouseUp: () => setTimeout(select), onKeyUp: select }, h(Pane, { got, wait: 'Opening the document. A long report takes a few seconds.' }, d => h(Fragment, null,
    pick && h('button', { className: 'btn quote', style: { left: pick.x, top: pick.y }, onMouseDown: e => { e.preventDefault(); draft(`From ${d.title}, filed ${day(d.filed)}:\n> ${pick.text.replace(/\n+/g, '\n> ')}\n`); setPick(null) } }, 'Ask about this'),
    h('h1', null, d.title), h('p', { className: 'dim' }, `${d.kind === 'file' ? 'Added' : 'Filed'} ${dayYear(d.filed)}. `, d.url && h('button', { className: 'lnk', onClick: link(d.url) }, 'Open on SEC.gov')),
    d.passages.map((p, i) => h(Fragment, { key: p.n }, p.section && p.section !== d.passages[i - 1]?.section && h('h2', null, p.section),
      h('div', { className: `para${p.n === target.n ? ' lit' : ''}`, 'data-n': p.n }, h('span', null, p.n), h('p', null, p.n === target.n ? marked(p.body, target.quote) : p.body)))))))
}

/* ---------- Evidence ---------- */
const WORKERS = ['Filings', 'Financials', 'Prices', 'Your files']
const workerOf = sql => (/\bfinancials\b/i.test(sql) ? 'Financials' : /\b(prices|currencies)\b/i.test(sql) ? 'Prices' : /\bfile_/i.test(sql) ? 'Your files' : 'Filings')
const openSource = s => (s.kind === 'query' ? open({ view: 'data', sql: s.sql }) : openDoc(s.doc, /^[A-Z0-9.\-]+ (10|20|40|8|6)-/.test(s.title) ? s.title.split(' ')[0] : '', { n: s.n, quote: s.quote }))
const short = (s, n) => (s.length > n ? `${s.slice(0, n).trimEnd()}…` : s)
const plural = (n, one) => `${n} ${one}${n === 1 ? '' : 's'}`

/** Fold one of the agent's own tool calls into the picture. Everything on this page happened. */
function watchTool(event, done) {
  const { name, args = {}, result } = event.payload, sid = event.session_id ?? '', fresh = !state.run || state.run.done || state.run.sid !== sid
  if (fresh && done && name !== 'market_cite') return set({ tick: state.tick + 1 }) // began before this page was watching
  const run = fresh ? { sid, q: lastAsk, done: false, finds: [], notes: {}, seen: 0, board: null } : { ...state.run, notes: { ...state.run.notes }, finds: [...state.run.finds] }
  const land = find => { if (run.finds.length < 8 && !run.finds.some(f => f.ref === find.ref)) run.finds.push(find) }
  let got = result
  if (typeof got === 'string') try { got = JSON.parse(got) } catch { got = null }
  if (done && (!got || got.error)) return set({ tick: state.tick + 1 })
  const symbols = (args.symbols ?? []).join(', ')
  if (name === 'market_search') {
    const w = args.doc?.startsWith('file-') || (!args.symbol && !args.doc) ? 'Your files' : 'Filings'
    if (!done) run.notes[w] = `Searching for “${short(args.query ?? '', 42)}”`
    else {
      run.seen += got.passages.length
      run.notes[w] = `${plural(run.seen, 'passage')} read`
      got.passages.slice(0, 2).forEach(p => land({ w, ref: p.ref, title: `${p.title}, paragraph ${p.ref.split('#')[1]}`, quote: short(p.text, 260), source: { kind: 'passage', doc: p.ref.split('#')[0], n: +p.ref.split('#')[1], title: p.title } }))
    }
  } else if (name === 'market_sql') {
    const w = workerOf(args.sql ?? '')
    run.notes[w] = done ? `${plural(got.rows.length, 'row')} compared` : 'Running a query'
    if (done && got.rows.length) land({ w, ref: got.ref, title: 'Query', columns: got.columns, rows: got.rows, source: { kind: 'query', sql: args.sql } })
  } else if (name === 'market_data') {
    for (const part of args.include ?? ['prices']) {
      const w = part === 'financials' ? 'Financials' : part === 'prices' || part === 'news' ? 'Prices' : 'Filings'
      run.notes[w] = done ? `${symbols} loaded` : `Loading ${part === 'insiders' ? 'insider trades' : part} for ${symbols}`
    }
    if (done && got.prices?.length) land({ w: 'Prices', ref: `prices:${symbols}`, title: 'Last session', columns: ['symbol', 'day_pct'], rows: got.prices.map(p => [p.symbol, p.day_pct]), source: null })
    for (const s of done ? args.symbols ?? [] : []) {
      const row = got[s.toUpperCase()]?.financials?.['Total Revenue']
      if (row) land({ w: 'Financials', ref: `financials:${s}`, title: `${s.toUpperCase()} revenue${row.currency === 'USD' ? ', $bn' : ', bn'}`, columns: ['period', 'revenue'], rows: Object.entries(row).filter(([k]) => /^Q/.test(k)).map(([k, v]) => [k, +(v / 1e9).toFixed(1)]), source: null })
    }
  } else if (name === 'market_add_file') run.notes['Your files'] = done ? 'File read' : 'Reading your file'
  else if (name === 'market_cite' && done) { run.board = got.board; run.done = true }
  set({ run, tick: done ? state.tick + 1 : state.tick, board: run.board, ...(fresh && closeDesk && state.view !== 'board' ? { view: 'evidence' } : {}) })
}

/** Time every tool of an answer, from the moment it was asked, one record per chat. Only an answer that used this desk is kept. */
const timings = new Map(), seconds = t => (performance.now() - t.t0) / 1000
function begin(event) {
  const now = performance.now(), asked = askedAt && now - askedAt < 600000 ? askedAt : now, t = { t0: asked, q: asked === askedAt ? lastAsk : '', calls: [], ours: false }
  askedAt = 0
  timings.set(event.session_id ?? '', t)
  return t
}
function clock(event, done) {
  const { name, tool_id, args, result, error } = event.payload, sid = event.session_id ?? ''
  if (!done) {
    const t = timings.get(sid) ?? begin(event)
    t.ours ||= TOOLS.has(name)
    t.calls.push({ id: tool_id, name, args: args ?? {}, start: seconds(t), end: null })
    return
  }
  const t = timings.get(sid), call = t?.calls.findLast(c => c.id === tool_id && c.end == null)
  if (!call) return
  call.end = seconds(t)
  let got = result
  if (typeof got === 'string') try { got = JSON.parse(got) } catch { /* plain text */ }
  call.failed = !!(error || got?.error)
  if (Array.isArray(got?.columns) && Array.isArray(got.rows)) call.table = { columns: got.columns, rows: got.rows.slice(0, 8) }
  else if (args?.code) call.text = String(got?.output ?? got?.error ?? (typeof got === 'string' ? got : '')).slice(0, 1500)
  if (name === 'market_cite' && got?.board) t.board = got.board
}
/** The turn is over: show its timing, and keep the words of a sourced answer beside its sources. */
function finish(event) {
  const sid = event.session_id ?? '', t = timings.get(sid)
  timings.delete(sid)
  if (!t?.ours) return
  const text = event.payload?.text, trace = { q: t.q, calls: t.calls, end: seconds(t) }
  set({ trace })
  try { ctx.storage?.set?.('trace', trace) } catch { /* too large to keep: it stays until the window closes */ }
  if (t.board && typeof text === 'string' && text.trim()) ask('answer', { id: t.board, text }).then(() => set({ tick: state.tick + 1 }), () => {})
}

/** A source as the graph draws it: a quote, or the first column of a query beside its most telling figures. */
const cardOf = s => (s.kind === 'query' ? { w: workerOf(s.sql), ref: s.ref, title: s.title, columns: s.columns, rows: s.rows, source: s } : { w: s.doc.startsWith('file-') ? 'Your files' : 'Filings', ref: s.ref, title: `${s.title}, paragraph ${s.n}`, quote: s.quote, source: s })
function MiniTable({ columns, rows, lines }) {
  const nums = columns.map((_, i) => i).filter(i => i > 0 && rows.some(r => typeof r[i] === 'number')), telling = nums.filter(i => /pct|percent|change|margin|return/i.test(columns[i]))
  const pick = telling.length ? telling.slice(0, 2) : nums.slice(-2), heads = pick.length > 1
  const show = (v, i) => (v == null ? '' : typeof v !== 'number' ? (/^\d{4}-\d\d-\d\d/.test(v) ? day(v) : String(v)) : telling.includes(i) ? pct(v).replace(/^\+/, /margin/i.test(columns[i]) ? '' : '+') || '0.0%' : v.toLocaleString(undefined, Math.abs(v) >= 1e6 ? { notation: 'compact', maximumFractionDigits: 1 } : { maximumFractionDigits: 2 }))
  if (!pick.length) return h('p', null, rows.slice(0, 3).map(r => r.join(', ')).join('. '))
  return h('table', null, h('tbody', null, heads && h('tr', { className: 'dim' }, h('td'), pick.map(i => h('td', { key: i }, columns[i].replaceAll('_', ' ')))),
    rows.slice(0, lines - (heads ? 1 : 0)).map((r, j) => h('tr', { key: j }, h('td', null, show(r[0], 0)), pick.map(i => h('td', { key: i, className: telling.includes(i) && !/margin/i.test(columns[i]) ? tone(r[i]) : '' }, show(r[i], i)))))))
}
const bend = (a, b, c, d, at = 0.5) => { const m = a + (c - a) * at; return `M${a} ${b}C${m} ${b} ${m} ${d} ${c} ${d}` }
function layout(w, tall, workers, cards) {
  const narrow = w < 680, tight = w < 960, qw = narrow ? w - 48 : tight ? 160 : 200, top = narrow ? 96 : 0
  const wx = narrow ? 74 : qw + (tight ? 106 : 150), cx = wx + (narrow ? 66 : tight ? 84 : 120), cw = w - cx - 24, two = cw > 430, colw = two ? (cw - 14) / 2 : cw
  const rows = Math.max(1, Math.ceil(cards.length / (two ? 2 : 1))), ch = Math.max(84, Math.min(138, (tall - top - 40 - (rows - 1) * 12) / rows)), used = rows * ch + (rows - 1) * 12
  const high = Math.max(tall, top + used + 40), y0 = top + (high - top - used) / 2
  const slots = { 1: [0.5], 2: [0.3, 0.7], 3: [0.24, 0.55, 0.82], 4: [0.15, 0.38, 0.61, 0.84] }[workers.length] ?? []
  const wy = Object.fromEntries(workers.map((n, i) => [n, top + slots[i] * (high - top) - (narrow ? 16 : 0)])), qy = narrow ? 84 : high / 2
  const place = cards.map((c, j) => {
    const col = two ? j % 2 : 0, x = cx + col * (colw + 14), y = y0 + (two ? j >> 1 : j) * (ch + 12), from = wy[c.w]
    // The right-hand column is reached through the gap above its row, so no line crosses a card.
    const d = col ? `M${wx + 19} ${from}C${wx + 70} ${from} ${wx + 70} ${y - 6} ${cx} ${y - 6}L${x + 22} ${y - 6}Q${x + 30} ${y - 6} ${x + 30} ${y}` : bend(wx + 19, from, x, y + ch / 2)
    return { x, y, d }
  })
  return { narrow, tight, qw, wx, wy, qy, colw, ch, high, place, stem: n => (narrow ? `M16 ${qy}V${wy[n] - 14}Q16 ${wy[n]} 30 ${wy[n]}L${wx - 19} ${wy[n]}` : bend(qw + 34, qy, wx - 19, wy[n], tight ? 0.05 : 0.5)) }
}
/** A dot that runs once along a line: out when work starts or a source lands, back when the answer is ready. */
const Spark = ({ d, back }) => h('circle', { r: 3.6, className: `spark${back ? ' back' : ''}`, style: { offsetPath: `path("${d}")` } })
function Graph({ question, workers, notes, cards, done }) {
  const box = useRef(null), [size, setSize] = useState(null), [lit, setLit] = useState(null)
  useLayoutEffect(() => {
    const seen = new ResizeObserver(([e]) => setSize([e.contentRect.width, e.contentRect.height]))
    seen.observe(box.current)
    return () => seen.disconnect()
  }, [])
  const sorted = [...cards].sort((a, b) => WORKERS.indexOf(a.w) - WORKERS.indexOf(b.w)), at = size && layout(size[0], size[1], workers, sorted)
  return h('div', { className: 'graph', ref: box }, at && h('div', { className: `plane${at.narrow ? ' narrow' : ''}${at.ch < 112 ? ' sm' : ''}`, style: { height: at.high } },
    h('svg', { width: size[0], height: at.high, 'aria-hidden': true },
      workers.map(n => h('g', { key: n }, h('path', { d: at.stem(n), className: 'stem' }), h('circle', { cx: at.wx, cy: at.wy[n], r: 18, className: 'ring' }), h('circle', { cx: at.wx, cy: at.wy[n], r: 5, className: `core${done ? '' : ' busy'}` }), h(Spark, { key: done, d: at.stem(n), back: done }))),
      sorted.map((c, i) => h('g', { key: c.ref }, h('path', { d: at.place[i].d, className: `branch${lit === c.ref ? ' lit' : ''}` }), h(Spark, { d: at.place[i].d })))),
    h('div', { className: 'q', style: at.narrow ? { left: 24, top: 22, width: at.qw } : { left: 24, top: at.qy, width: at.qw, transform: 'translateY(-50%)', fontSize: at.tight ? 17 : 20 } }, question),
    workers.map(n => h('div', { key: n, className: 'wk', style: { left: at.wx, top: at.wy[n] + 30 } }, h('b', null, n), h('small', null, notes[n]))),
    sorted.map((c, i) => h('button', { key: c.ref, className: 'card', disabled: !c.source, style: { left: at.place[i].x, top: at.place[i].y, width: at.colw, height: at.ch }, onClick: () => openSource(c.source), onPointerEnter: () => setLit(c.ref), onPointerLeave: () => setLit(null) },
      h('span', { className: 'c' }, h('span', null, c.title), h('b', null, c.no)), c.quote ? h('p', null, c.quote) : h(MiniTable, { columns: c.columns, rows: c.rows, lines: at.ch < 112 ? 2 : 4 })))))
}
function Evidence() {
  const { run, board } = useDesk(), lib = useAsk('library', {}), past = lib.data?.boards ?? []
  const live = run && !board && !run.board, id = board ?? run?.board ?? past[0]?.id, got = useAsk('board', { id }, !live && !!id)
  const names = cards => WORKERS.filter(n => cards.some(c => c.w === n))
  if (live) {
    const active = WORKERS.filter(n => run.notes[n])
    return h(Graph, { question: run.q || 'Hermes is looking into it', workers: active, notes: run.notes, cards: run.finds, done: run.done })
  }
  if (!id) return h(Pane, { got: lib, wait: 'Loading.' }, () => h('div', { className: 'blank' }, h('h1', null, 'Nothing gathered yet'), h('p', null, 'Ask Hermes a question and each source it relies on lands here, linked to the exact paragraph or query.'), h('button', { className: 'btn', onClick: () => send(SAMPLE) }, 'Ask the sample question')))
  const mine = run?.board === id ? run : null
  if (!got.data) return got.error ? h(Note, { bad: true }, got.error) : mine ? h(Graph, { question: mine.q, workers: WORKERS.filter(n => mine.notes[n]), notes: mine.notes, cards: mine.finds, done: false }) : h(Note, null, 'Loading the sources.')
  const cards = got.data.sources.map((s, i) => ({ ...cardOf(s), no: i + 1 })).map((c, i, all) => (all.findIndex(x => x.ref === c.ref) === i ? c : { ...c, ref: `${c.ref}/${i}` })), workers = names(cards)
  const notes = Object.fromEntries(workers.map(n => { const k = cards.filter(c => c.w === n), quotes = k.filter(c => c.quote).length; return [n, `${plural(k.length, quotes === k.length ? 'passage' : quotes ? 'source' : 'comparison')} kept`] }))
  return h(Fragment, null, h(Graph, { question: short(mine?.q || got.data.question, 180), workers, notes, cards, done: true }),
    past.length > 1 && h('select', { className: 'past', value: id, 'aria-label': 'Earlier questions', onChange: e => set({ board: e.target.value }) }, past.map(b => h('option', { key: b.id, value: b.id }, short(b.question, 60)))))
}
function Table({ columns, rows }) {
  return h('table', null, h('thead', null, h('tr', null, columns.map((c, i) => h('th', { key: i, className: typeof rows[0]?.[i] === 'number' ? 'num' : '' }, c)))),
    h('tbody', null, rows.map((r, j) => h('tr', { key: j, style: { animationDelay: `${Math.min(j, 20) * 28}ms` } }, r.map((v, i) => h('td', { key: i, className: typeof v === 'number' ? 'num' : '' }, v == null ? '' : typeof v === 'number' ? (/pct|margin/.test(columns[i]) ? pct(v).replace(/^\+(?=.*)/, /margin/.test(columns[i]) ? '' : '+') : v.toLocaleString(undefined, { maximumFractionDigits: 4 })) : String(v)))))))
}

/* ---------- Board: panels the user arranges, and Hermes can add to ---------- */
const ROW = 30, GAP = 10
const INDEX_NAMES = { '^GSPC': 'S&P 500', '^IXIC': 'Nasdaq', '^DJI': 'Dow Jones', '^RUT': 'Russell 2000', '^FTSE': 'FTSE 100', '^GDAXI': 'DAX', '^N225': 'Nikkei 225', '^HSI': 'Hang Seng' }
const ICONS = { max: 'M7 1h4v4M5 11H1V7M11 1 7 5M1 11l4-4', x: 'm2 2 8 8M10 2l-8 8', pin: 'M3 5V3.5a3 3 0 0 1 6 0V5M2 5h8v6H2z', play: 'M3 1.5v9L10 6z' }
const FIGURES = [['gross_margin', 'Gross margin'], ['operating_margin', 'Operating margin'], ['revenue_growth', 'Revenue growth, year on year']]
const STEPS = { market_data: 'Load data', market_search: 'Search filings', market_sql: 'Run a query', market_cite: 'Check sources', market_add_file: 'Read a file', market_board: 'Change the board', execute_code: 'Run code', terminal: 'Run a command', web_search: 'Search the web', web_extract: 'Read a page' }
const stepName = n => STEPS[n] ?? n.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase())
const price = v => v.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })
const signed = v => pct(v) || '0.0%'
/** An element with children. Text always goes in as text: headlines and filings are not ours to trust as markup. */
const el = (tag, cls, ...kids) => { const e = node(tag, cls); e.append(...kids.flat().filter(k => k != null && k !== false)); return e }
const button = (cls, label, go, ...kids) => { const b = el('button', cls, ...kids); b.type = 'button'; if (label) { b.title = label; b.setAttribute('aria-label', label) } b.onclick = go; return b }
const icon = (name, label, go, cls = '') => {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg'), path = document.createElementNS(svg.namespaceURI, 'path')
  svg.setAttribute('viewBox', '0 0 12 12')
  path.setAttribute('d', ICONS[name])
  svg.append(path)
  return button(`ic ${cls}`, label, go, svg)
}
const choice = (label, options, on, pick, cls = '') => {
  const s = el('select', cls, options.map(([k, n]) => { const o = el('option', '', n); o.value = k; o.selected = k === on; return o }))
  s.setAttribute('aria-label', label)
  s.onchange = () => pick(s.value)
  return s
}
const segments = (options, on, pick) => el('div', 'seg', options.map(([k, n]) => { const b = button('', '', () => pick(k), n); b.setAttribute('aria-pressed', k === on); return b }))
/** Size a canvas to its box. Uses the laid-out size, not the one on screen, so an entrance animation cannot blur it. */
function canvas(c) {
  const w = c.clientWidth, tall = c.clientHeight, q = Math.min(2, devicePixelRatio || 1)
  if (!w || !tall) return null
  if (c.width !== Math.round(w * q) || c.height !== Math.round(tall * q)) { c.width = Math.round(w * q); c.height = Math.round(tall * q) }
  const x = c.getContext('2d'), css = getComputedStyle(c)
  x.setTransform(q, 0, 0, q, 0, 0)
  x.clearRect(0, 0, w, tall)
  x.textBaseline = 'middle'
  x.lineWidth = 1
  return { x, w, tall, color: n => css.getPropertyValue(n).trim(), font: (size, weight = 400) => { x.font = `${weight} ${size}px ${css.fontFamily}` } }
}
const idle = { draw() {} }

function drawCandles(body, p, d, api) {
  const all = d.rows, daily = (p.cfg.interval ?? '1m') === '1d', cv = el('canvas'), quote = el('div', 'quoteline'), tip = el('div', 'tip')
  body.append(cv, quote, tip)
  let end = all.length, hover = -1, count = p.cfg.count || 0, geo = null, timer = 0
  const ema = []
  all.forEach((r, i) => ema.push(i ? ema[i - 1] + ((r[4] - ema[i - 1]) * 2) / 21 : r[4]))
  // Yahoo sometimes reports one minute with a hundred times the usual volume. Such a minute would drag the average price.
  const usual = all.map(r => r[5]).sort((a, b) => a - b)[all.length >> 1], odd = r => !daily && usual > 0 && r[5] > usual * 8 && !/T(09:3[0-4]|15:5[5-9]|16)/.test(r[0]), vwap = []
  if (!daily) {
    let on = '', worth = 0, volume = 0
    for (const r of all) {
      if (r[0].slice(0, 10) !== on) { on = r[0].slice(0, 10); worth = volume = 0 }
      if (!odd(r)) { worth += ((r[2] + r[3] + r[4]) / 3) * r[5]; volume += r[5] }
      vwap.push(volume ? worth / volume : null)
    }
  }
  const draw = () => {
    const f = canvas(cv)
    if (!f) return
    const { x, w, tall, color, font } = f, R = 62, left = 12, top = 44, vh = Math.max(26, tall * 0.15), foot = tall - 22, floor = foot - vh - 10
    const n = Math.min(end, count || Math.max(24, Math.floor((w - R - left) / 9))), o = end - n, rows = all.slice(o, end)
    let lo = Infinity, hi = -Infinity
    rows.forEach((r, i) => { lo = Math.min(lo, r[3], ema[o + i]); hi = Math.max(hi, r[2], ema[o + i]) })
    const pad = (hi - lo) * 0.05 || 1, most = (rows.map(r => r[5]).sort((a, b) => a - b)[Math.floor(n * 0.92)] || 1) * 1.15
    lo -= pad
    hi += pad
    const step = (w - R - left) / n, X = i => left + step * (i + 0.5), Y = v => top + ((hi - v) / (hi - lo)) * (floor - top), up = color('--up'), down = color('--down'), dim = color('--ink3'), ground = color('--ground'), digits = v => (v < 1000 ? v.toFixed(2) : v.toFixed(0))
    geo = { X, step, o, n, left }
    font(11)
    for (const v of nice(lo, hi, 5)) {
      const y = Y(v)
      if (y < top || y > floor) continue
      x.strokeStyle = color('--line'); x.beginPath(); x.moveTo(left, y); x.lineTo(w - R, y); x.stroke()
      x.fillStyle = dim; x.textAlign = 'left'; x.fillText(digits(v), w - R + 8, y)
    }
    x.textAlign = 'center'
    let used = -99
    const part = r => (daily ? r[0].slice(5, 7) : r[0].slice(0, d.minute ? 15 : 13))
    rows.forEach((r, i) => {
      if (!i || part(r) === part(rows[i - 1]) || X(i) - used < 58 || X(i) > w - R - 20) return
      x.fillStyle = dim
      x.fillText(daily ? MONTHS[+r[0].slice(5, 7) - 1] : r[0].slice(0, 10) !== rows[i - 1][0].slice(0, 10) ? day(r[0]) : r[0].slice(11, 16), X(i), tall - 10)
      used = X(i)
    })
    const bw = Math.max(1, Math.min(11, step * 0.66))
    rows.forEach((r, i) => {
      const at = X(i), high = Math.min(1, r[5] / most) * vh, a = Y(Math.max(r[1], r[4])), b = Y(Math.min(r[1], r[4]))
      x.fillStyle = x.strokeStyle = r[4] >= r[1] ? up : down
      x.globalAlpha = 0.38
      x.fillRect(at - bw / 2, foot - high, bw, high)
      x.globalAlpha = 1
      if (r[5] > most) x.clearRect(at - bw / 2 - 1, foot - vh * 0.86, bw + 2, 2) // a break: this bar is taller than the panel
      x.beginPath(); x.moveTo(at, Y(r[2])); x.lineTo(at, Y(r[3])); x.stroke()
      x.fillRect(at - bw / 2, a, bw, Math.max(1, b - a))
    })
    const line = (values, stroke, dash) => {
      x.save()
      x.beginPath(); x.rect(left, top - 6, w - R - left, floor - top + 10); x.clip()
      x.strokeStyle = stroke; x.lineWidth = 1.7; x.setLineDash(dash); x.beginPath()
      let pen = false
      for (let i = 0; i < n; i++) { const v = values[o + i]; if (v != null) x[pen ? 'lineTo' : 'moveTo'](X(i), Y(v)); pen = v != null }
      x.stroke()
      x.restore()
    }
    line(ema, color('--accent'), [])
    if (vwap.length) line(vwap, color('--ink2'), [3, 4])
    const last = rows.at(-1)[4], y = Y(last), change = d.before ? 100 * (last / d.before - 1) : 0, tint = change < 0 ? down : up
    x.strokeStyle = tint; x.setLineDash([4, 4]); x.beginPath(); x.moveTo(left, y); x.lineTo(w - R, y); x.stroke(); x.setLineDash([])
    x.fillStyle = tint; x.beginPath(); x.roundRect(w - R + 3, y - 9, R - 7, 18, 3); x.fill()
    x.fillStyle = ground; font(11, 600); x.fillText(digits(last), w - R + 3 + (R - 7) / 2, y + 0.5)
    if (hover >= 0 && hover < n) { x.strokeStyle = dim; x.beginPath(); x.moveTo(X(hover), top); x.lineTo(X(hover), foot); x.stroke() }
    quote.replaceChildren(node('b', '', d.symbol.startsWith('^') ? price(last) : money(last, d.currency)), node('span', tone(change), signed(change)), el('small', '', d.before ? `from the last close, ${price(d.before)}` : '', node('i', '', 'EMA 20'), vwap.length ? 'VWAP dashed' : ''))
  }
  cv.onpointermove = e => {
    if (!geo) return
    const r = cv.getBoundingClientRect(), i = Math.floor((e.clientX - r.left - geo.left) / geo.step)
    hover = i >= 0 && i < geo.n ? i : -1
    tip.classList.toggle('on', hover >= 0)
    if (hover >= 0) {
      const a = all[geo.o + i], pair = (n, v) => [node('span', 'dim', n), ` ${price(v)} `]
      tip.replaceChildren(node('b', '', daily ? dayYear(a[0]) : `${day(a[0])} ${a[0].slice(11, 16)}`), el('div', '', pair('Open', a[1]), pair('High', a[2])), el('div', '', pair('Low', a[3]), pair('Close', a[4])), ...(a[5] ? [el('div', '', node('span', 'dim', 'Volume'), ` ${a[5].toLocaleString()}`)] : []), ...(odd(a) ? [node('div', 'dim', 'Far above normal, so VWAP skips it')] : []))
      const at = geo.X(i)
      tip.style.transform = `translate(${at > r.width / 2 ? at - tip.offsetWidth - 14 : at + 14}px, 48px)`
    }
    draw()
  }
  cv.onpointerleave = () => { hover = -1; tip.classList.remove('on'); draw() }
  cv.addEventListener('wheel', e => {
    if (!e.ctrlKey && !e.altKey && !e.metaKey && !cv.matches(':focus')) { if (!api.filled(p)) return } // plain scrolling moves the board
    e.preventDefault()
    count = p.cfg.count = Math.max(20, Math.min(all.length, Math.round((geo?.n || 60) * (e.deltaY > 0 ? 1.15 : 0.87))))
    api.save()
    draw()
  }, { passive: false })
  return {
    draw,
    play() {
      clearInterval(timer)
      end = Math.max(Math.min(30, all.length), all.length - 60)
      timer = setInterval(() => { end = Math.min(all.length, end + 1); draw(); if (end >= all.length) clearInterval(timer) }, still() ? 0 : 90)
    },
    off() { clearInterval(timer) }
  }
}

function drawWatchlist(body, p, d, api) {
  const rows = Object.entries(d.symbols).map(([s, q]) => {
    const v = q.before ? 100 * (q.last / q.before - 1) : 0, cv = el('canvas'), r = button('wr', '', () => api.follow(s), node('b', '', api.name(s)), cv, node('span', '', price(q.last)), node('span', tone(v), signed(v)))
    if (s === api.looking()) r.setAttribute('aria-current', 'true')
    body.append(r)
    return [cv, q.rows]
  })
  return {
    draw() {
      for (const [cv, all] of rows) {
        const f = canvas(cv)
        if (!f) continue
        const { x, w, tall, color } = f, k = Math.max(1, Math.ceil(all.length / Math.floor(w / 4))), bars = []
        for (let i = 0; i < all.length; i += k) { const z = all.slice(i, i + k); bars.push([z[0][1], Math.max(...z.map(r => r[2])), Math.min(...z.map(r => r[3])), z.at(-1)[4]]) }
        const hi = Math.max(...bars.map(r => r[1])), lo = Math.min(...bars.map(r => r[2])), Y = v => 2 + ((hi - v) / (hi - lo || 1)) * (tall - 4), step = w / bars.length
        bars.forEach((r, i) => {
          const at = step * (i + 0.5)
          x.fillStyle = color(r[3] >= r[0] ? '--up' : '--down')
          x.fillRect(at - 0.5, Y(r[1]), 1, Math.max(1, Y(r[2]) - Y(r[1])))
          x.fillRect(at - 1.3, Y(Math.max(r[0], r[3])), 2.6, Math.max(1, Math.abs(Y(r[0]) - Y(r[3]))))
        })
      }
    }
  }
}

const billions = v => `$${v < 9.5e8 ? `${(v / 1e6).toFixed(0)}M` : `${(v / 1e9).toFixed(1)}B`}`
function flowLayout(F, w, tall) {
  const narrow = w < 560, mid = w < 700, pad = 16, high = tall - pad * 2, k = (high - 38) / F.revenue, gap = F.parts.length > 1 ? Math.min(12, 40 / F.parts.length) : 0
  const xs = [14, w * (mid ? 0.255 : 0.25), w * (mid ? 0.435 : 0.46), w * (mid ? 0.615 : 0.66), w - (narrow ? 100 : 136)], N = {}, links = [], extra = F.net - F.operating
  const put = (key, col, y, v, name, kind) => { N[key] = { x: xs[col], y, h: Math.max(2, v * k), name, v, kind } }
  let y = pad
  F.parts.forEach(([name, v], i) => { put(`p${i}`, 0, y, v, name, 'in'); y += v * k + gap })
  put('revenue', 1, pad + (gap * (F.parts.length - 1)) / 2, F.revenue, 'Revenue', 'keep')
  put('gross', 2, pad, F.gross, 'Gross profit', 'keep')
  put('cost', 2, pad + F.gross * k + 26, F.cost, 'Cost of sales', 'cost')
  put('operating', 3, pad, F.operating, 'Operating', 'keep')
  y = pad + F.operating * k + 24
  F.spent.forEach(([name, v], i) => { put(`s${i}`, 3, y, v, name, 'cost'); y += Math.max(v * k + 8, narrow ? 29 : 20) })
  put('net', 4, pad, F.net, 'Net income', 'keep')
  if (extra < 0) put('tax', 4, pad + F.net * k + 26, -extra, 'Tax, other', 'cost')
  const out = {}, into = {}
  const join = (a, b, v) => {
    const A = N[a], B = N[b]
    links.push({ x0: A.x + 9, x1: B.x, y0: A.y + (out[a] ?? 0), y1: B.y + (into[b] ?? 0), h: Math.max(1.5, v * k), kind: B.kind })
    out[a] = (out[a] ?? 0) + v * k
    into[b] = (into[b] ?? 0) + v * k
  }
  F.parts.forEach(([, v], i) => join(`p${i}`, 'revenue', v))
  join('revenue', 'gross', F.gross)
  join('revenue', 'cost', F.cost)
  join('gross', 'operating', F.operating)
  F.spent.forEach(([, v], i) => join('gross', `s${i}`, v))
  join('operating', 'net', Math.min(F.net, F.operating))
  if (extra < 0) join('operating', 'tax', -extra)
  links.forEach((l, j) => {
    const many = Math.min(46, Math.max(3, Math.round(l.h / 4))), rand = q => { const s = Math.sin(q + j * 7.7) * 43758.5453; return s - Math.floor(s) }
    l.dots = Array.from({ length: many }, (_, i) => ({ o: rand((i + 1) * 12.9898), r: ((i + rand((i + 1) * 78.233)) / many) * 0.9 + 0.05, v: 0.045 + 0.04 * rand((i + 1) * 39.425) }))
  })
  return { N, links, narrow, w, tall }
}
function drawFlow(body, p, F) {
  const cv = el('canvas')
  body.append(cv)
  if (F.net > F.operating) body.append(node('div', 'aside', `${billions(F.net - F.operating)} of net income came from outside the business`))
  let G = null, frame = 0
  const paint = t => {
    const f = canvas(cv)
    if (!f) return
    const { x, w, tall, color, font } = f, ground = color('--ground'), kinds = { keep: color('--accent'), cost: color('--quiet'), in: color('--ink2') }
    if (G?.w !== w || G?.tall !== tall) G = flowLayout(F, w, tall)
    const along = (l, u, k) => { const m = (l.x0 + l.x1) / 2, q = 1 - u, a = l.y0 + k * l.h, b = l.y1 + k * l.h; return [q * q * q * l.x0 + 3 * q * q * u * m + 3 * q * u * u * m + u * u * u * l.x1, q * q * q * a + 3 * q * q * u * a + 3 * q * u * u * b + u * u * u * b] }
    for (const l of G.links) {
      const m = (l.x0 + l.x1) / 2
      x.fillStyle = x.strokeStyle = kinds[l.kind]
      x.globalAlpha = l.kind === 'keep' ? 0.2 : 0.24
      x.beginPath(); x.moveTo(l.x0, l.y0); x.bezierCurveTo(m, l.y0, m, l.y1, l.x1, l.y1); x.lineTo(l.x1, l.y1 + l.h); x.bezierCurveTo(m, l.y1 + l.h, m, l.y0 + l.h, l.x0, l.y0 + l.h); x.fill()
      x.lineWidth = 1.2
      x.globalAlpha = 0.9
      x.beginPath()
      for (const dot of l.dots) { const u = (dot.o + (t * dot.v) / Math.max(0.5, (l.x1 - l.x0) / 190)) % 1; x.moveTo(...along(l, u, dot.r)); x.lineTo(...along(l, Math.min(1, u + 12 / (l.x1 - l.x0)), dot.r)) }
      x.stroke()
    }
    x.globalAlpha = 1
    x.textAlign = 'left'
    const next = { revenue: 'gross', gross: 'operating', cost: 'operating', operating: 'net' }
    for (const [key, n] of Object.entries(G.N)) {
      x.fillStyle = n.kind === 'cost' ? color('--ink3') : kinds[n.kind]
      x.beginPath(); x.roundRect(n.x, n.y, 9, n.h, 2); x.fill()
      const at = n.x + 17, value = billions(n.v), slim = n.h < 34 && !G.narrow, y = n.y + (slim ? n.h / 2 : Math.max(16, n.h / 2)), label = (text, size, weight, dx, dy, tint) => { font(size, weight); x.fillStyle = tint; x.fillText(text, at + dx, y + dy) }
      const room = (n.kind === 'in' ? G.N.revenue.x : next[key] ? G.N[next[key]].x : key === 'net' || key === 'tax' ? w : G.N.net.x) - at - 5
      let name = n.name
      font(12, 600)
      const taken = slim ? x.measureText(`${value} `).width + 2 : 0
      font(12, 500)
      while (name.length > 4 && x.measureText(name).width > room - taken) name = `${name.replace(/…$/, '').slice(0, -1).trimEnd()}…`
      const nw = x.measureText(slim ? `${name}  ` : name).width
      font(slim ? 12 : 15, 600)
      const vw = x.measureText(value).width
      x.fillStyle = ground
      x.globalAlpha = 0.8
      x.beginPath(); x.roundRect(at - 4, slim ? y - 9 : y - 19, slim ? nw + vw + 8 : Math.max(nw, vw) + 10, slim ? 18 : 38, 5); x.fill()
      x.globalAlpha = 1
      label(name, 12, 500, 0, slim ? 0 : -9, color('--ink2'))
      label(value, slim ? 12 : 15, 600, slim ? nw : 0, slim ? 0 : 8, color('--ink'))
    }
  }
  const loop = t => { if (!document.hidden) paint(t / 1000); frame = requestAnimationFrame(loop) }
  if (!still()) frame = requestAnimationFrame(loop)
  return { draw: () => paint(performance.now() / 1000), off: () => cancelAnimationFrame(frame) }
}

/* The market map. White text sits on every block, so the colours are fixed instead of following the theme. */
const HEAT = [[246, 53, 56], [191, 64, 69], [139, 68, 78], [65, 69, 84], [53, 118, 78], [47, 158, 79], [48, 204, 90]]
const heat = (v, full) => {
  const at = Math.max(0, Math.min(6, 3 + (3 * v) / full)), i = Math.min(5, Math.floor(at)), k = at - i
  return `rgb(${HEAT[i].map((a, c) => Math.round(a + (HEAT[i + 1][c] - a) * k)).join()})`
}
const MAPS = [['^GSPC', 'S&P 500'], ['^NDX', 'Nasdaq 100'], ['^FTSE', 'FTSE 100'], ['^GDAXI', 'DAX'], ['^FCHI', 'CAC 40'], ['^HSI', 'Hang Seng'], ['watchlist', 'Your watchlist']]
/** Squarified treemap: fill the shorter side with a row for as long as its blocks keep getting squarer. */
function treemap(items, x, y, w, tall) {
  const out = [], left = [...items].sort((a, b) => b.v - a.v)
  let rest = left.reduce((n, i) => n + i.v, 0)
  while (left.length && w > 0 && tall > 0 && rest > 0) {
    const side = Math.min(w, tall), k = (w * tall) / rest, row = []
    let sum = 0, worst = Infinity
    while (left.length) {
      const total = sum + left[0].v, most = (row[0] ?? left[0]).v, r = Math.max((side * side * most) / (k * total * total), (k * total * total) / (side * side * left[0].v))
      if (r > worst) break
      worst = r
      sum = total
      row.push(left.shift())
    }
    const deep = (sum * k) / side
    let at = 0
    for (const i of row) {
      const len = (i.v / sum) * side
      out.push(w >= tall ? { ...i, x, y: y + at, w: deep, h: len } : { ...i, x: x + at, y, w: len, h: deep })
      at += len
    }
    if (w >= tall) { x += deep; w -= deep } else { y += deep; tall -= deep }
    rest -= sum
  }
  return out
}
const grouped = (rows, by) => [...Map.groupBy(rows, by)].map(([name, list]) => ({ name, list, v: list.reduce((n, r) => n + r[4], 0) }))
function drawMap(body, p, d, api) {
  const cv = el('canvas', 'map'), tip = el('div', 'tip'), foot = el('div', 'mf'), col = p.cfg.span === 'year' ? 7 : 6, full = col === 7 ? 60 : 3
  let tiles = [], heads = [], on = null, key = ''
  body.append(cv, foot, tip)
  const picked = () => d.rows.some(r => r[2] === p.cfg.sector) ? p.cfg.sector : ''
  const footer = () => {
    const rows = d.rows.filter(r => r[col] != null && (!picked() || r[2] === picked())), ups = rows.filter(r => r[col] > 0).length
    foot.replaceChildren(picked() ? button('lnk', '', () => zoom(''), 'All sectors') : node('span', '', p.cfg.symbol === 'watchlist' ? '' : 'Click a sector name to zoom in'), node('span', 'sp'), node('span', '', `${ups} of ${rows.length} up`), el('span', 'key', [-3, -2, -1, 0, 1, 2, 3].map(v => { const i = node('i', '', pct((v * full) / 3, 0) || '0%'); i.style.background = heat((v * full) / 3, full); return i })))
  }
  const zoom = name => { p.cfg.sector = name; key = ''; on = null; tip.classList.remove('on'); api.save(); footer(); draw() }
  const plan = (w, tall) => {
    const only = picked(), rows = d.rows.filter(r => !only || r[2] === only)
    tiles = []
    heads = []
    for (const s of treemap(grouped(rows, r => r[2]), 0, 0, w, tall)) {
      const top = s.w > 46 && s.h > 40 ? 17 : 0
      if (top) heads.push({ x: s.x, y: s.y, w: s.w - 3, h: top, name: s.name, sector: s.name })
      for (const g of treemap(grouped(s.list, r => r[3]), s.x, s.y + top, s.w - 3, s.h - top - 3)) {
        const sub = g.name && g.w > 64 && g.h > 46 ? 13 : 0
        if (sub) heads.push({ x: g.x, y: g.y, w: g.w - 1, h: sub, name: g.name, small: true })
        tiles.push(...treemap(g.list.map(r => ({ r, v: r[4] })), g.x, g.y + sub, g.w - 1, g.h - sub - 1))
      }
    }
  }
  const draw = () => {
    const f = canvas(cv)
    if (!f) return
    const { x, w, tall, color, font } = f, now = `${w} ${tall} ${picked()}`
    if (now !== key) { key = now; plan(w, tall) }
    const cut = (text, room) => { let t = text; while (t.length > 2 && x.measureText(t).width > room) t = `${t.replace(/…$/, '').slice(0, -1).trimEnd()}…`; return t.length > 2 ? t : '' }
    x.textAlign = 'left'
    for (const g of heads) {
      font(g.small ? 9.5 : 12, g.small ? 500 : 650)
      x.fillStyle = color(g.small ? '--ink2' : '--ink')
      x.fillText(cut(g.name, g.w - 6), g.x + 3, g.y + g.h / 2 + 1)
    }
    x.textAlign = 'center'
    for (const t of tiles) {
      const s = t.r[0], v = t.r[col], bw = t.w - 1, bh = t.h - 1
      x.fillStyle = v == null ? 'rgb(65,69,84)' : heat(v, full)
      x.fillRect(t.x, t.y, bw, bh)
      const code = s.replace(/\.(L|DE|PA|AS|HK)$/, ''), size = Math.min(34, bh * 0.36, (bw - 6) / (code.length * 0.66))
      if (size < 7.5) continue
      const move = v == null ? '' : signed2(v), small = Math.max(8.5, size * 0.52)
      font(small, 500)
      const both = move && bh > size + small + 5 && x.measureText(move).width < bw - 4
      x.fillStyle = '#fff'
      if (both) x.fillText(move, t.x + bw / 2, t.y + bh / 2 + size * 0.5)
      font(size, 600)
      x.fillText(code, t.x + bw / 2, t.y + bh / 2 - (both ? small * 0.55 : 0))
    }
    if (on) { x.strokeStyle = '#fff'; x.lineWidth = 2; x.strokeRect(on.x + 1, on.y + 1, on.w - 3, on.h - 3) }
  }
  const under = e => { const r = cv.getBoundingClientRect(), X = e.clientX - r.left, Y = e.clientY - r.top, inside = t => X >= t.x && X < t.x + t.w && Y >= t.y && Y < t.y + t.h; return [tiles.find(inside), heads.find(g => g.sector && inside(g)), X, Y, r] }
  cv.onpointermove = e => {
    const [t, g, X, Y, r] = under(e)
    cv.style.cursor = t || g ? 'pointer' : ''
    tip.classList.toggle('on', !!t)
    if (t) {
      const [s, name, sector, industry, size, last, today, year, cur] = t.r
      tip.replaceChildren(node('b', '', name), node('div', 'dim', [s, industry || sector].filter(Boolean).join(', ')), el('div', '', `${money(last, cur)} `, node('span', tone(today), `${signed2(today)} today`)), ...(year == null ? [] : [el('div', '', node('span', tone(year), signed(year)), ' in a year')]), node('div', 'dim', `Worth ${bigMoney(size, d.currency)}`))
      tip.style.transform = `translate(${X > r.width / 2 ? X - tip.offsetWidth - 14 : X + 14}px, ${Math.max(4, Math.min(r.height - tip.offsetHeight - 4, Y + 12))}px)`
    }
    if (t !== on) { on = t; draw() }
  }
  cv.onpointerleave = () => { on = null; tip.classList.remove('on'); draw() }
  cv.onclick = e => { const [t, g] = under(e); if (g) zoom(picked() ? '' : g.sector); else if (t) api.follow(t.r[0]) }
  footer()
  return { draw }
}
const signed2 = v => pct(v, 2) || '0.00%'
const bigMoney = (v, cur) => { const n = v >= 1e12 ? `${(v / 1e12).toFixed(2)}T` : `${(v / 1e9).toFixed(1)}B`, c = cur === 'GBp' ? 'GBP' : cur; return c === 'USD' ? `$${n}` : `${n} ${c ?? ''}` }

function drawMonths(body, p, d) {
  const grid = el('div', 'heat'), foot = el('div', 'hf'), by = {}
  d.months.forEach(([y, m, v]) => { (by[y] ??= {})[m] = v })
  const years = Object.keys(by), newest = d.months.at(-1), ups = d.months.filter(m => m[2] > 0).length
  const rest = () => foot.replaceChildren(node('span', '', `${ups} of ${d.months.length} months were up`), node('span', '', `${years[0]} to ${years.at(-1)}`))
  grid.style.gridTemplateRows = `14px repeat(${years.length},minmax(0,1fr))`
  grid.append(node('span'), ...'JFMAMJJASOND'.split('').map(c => node('span', '', c)))
  years.forEach((y, j) => {
    grid.append(node('span', '', j % 2 && years.length > 20 ? '' : y))
    for (let m = 1; m <= 12; m++) {
      const v = by[y][m], i = node('i')
      if (v != null) {
        i.style.background = `color-mix(in srgb,var(--${v >= 0 ? 'up' : 'down'}) ${Math.min(100, 14 + Math.abs(v) * 11)}%,var(--ground))`
        i.onpointerenter = () => foot.replaceChildren(node('b', '', `${MONTHS[m - 1]} ${y}`), node('span', tone(v), `${signed(v)}${+y === newest[0] && m === newest[1] ? ' so far' : ''}`))
      }
      grid.append(i)
    }
  })
  grid.onpointerleave = rest
  rest()
  body.append(grid, foot)
  return idle
}

function drawSearch(body, p, _d, api, sym) {
  const input = el('input'), list = el('div')
  let asked = 0, timer = 0
  Object.assign(input, { type: 'search', placeholder: 'Words to find', value: p.cfg.query ?? 'customer concentration' })
  input.setAttribute('aria-label', `Search ${sym}'s reports`)
  const run = async () => {
    const mine = ++asked, query = input.value.trim(), words = [...new Set(query.toLowerCase().match(/[a-z0-9.%$]{3,}/g) ?? [])].map(w => w.replace(/(?<=\w{3})s$/, ''))
    p.cfg.query = input.value
    api.save()
    if (!query) return list.replaceChildren(node('p', 'note', 'Type a word or two, like “export” or “two customers”.'))
    if (!list.childElementCount) list.replaceChildren(node('p', 'note', 'Reading the newest reports.'))
    let got
    try { got = await ask('search', { query, symbol: sym, limit: 8 }) } catch (e) { if (mine === asked) list.replaceChildren(node('p', 'note bad', errorText(e))); return }
    if (mine !== asked) return
    const top = Math.max(...got.passages.map(h => h.score), 0.01)
    list.replaceChildren(...(got.passages.length ? got.passages.map(hit => {
      const text = hit.text.replace(/\s+/g, ' '), low = text.toLowerCase(), firsts = words.map(w => low.indexOf(w)).filter(i => i >= 0), from = Math.max(0, (firsts.length ? Math.min(...firsts) : 0) - 50), [doc, n] = hit.ref.split('#')
      const cut = `${from ? '…' : ''}${text.slice(from, from + 170)}`, parts = words.length ? cut.split(new RegExp(`(${words.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})`, 'ig')) : [cut], bar = node('u')
      bar.style.setProperty('--s', `${(100 * hit.score) / top}%`)
      return button('sr', '', () => openDoc(doc, sym, { n: +n }), el('div', '', node('span', '', `${hit.title}, paragraph ${n}`), node('span', '', hit.score.toFixed(2))), el('p', '', parts.map((t, i) => (i % 2 ? node('mark', '', t) : t))), bar)
    }) : [node('p', 'note', 'Nothing matches. Try words the filing would use.')]))
  }
  input.oninput = () => { clearTimeout(timer); timer = setTimeout(run, 400) }
  body.append(input, list)
  void run()
  return { draw() {}, off() { asked = -1; clearTimeout(timer) } }
}

function drawPage(body, p, d, _api, sym) {
  const paper = el('div', 'paper', node('h4', '', `${d.title}, income statement`), node('p', '', `As filed ${dayYear(d.filed)}`)), text = el('div', 'txt'), read = d.text.split('\n').map(t => t.trim()).filter(Boolean).map(t => node('div', 'r', t))
  const wide = Math.max(...d.rows.map(r => r.length)), plain = s => s.toLowerCase().replace(/\s+/g, ' ')
  // a heading over several columns: name the first column under it, not every one
  const spread = r => Array.from({ length: wide - 1 }, (_, i) => { const at = Math.floor((i * r.length) / (wide - 1)); return i && at === Math.floor(((i - 1) * r.length) / (wide - 1)) ? '' : r[at] })
  text.append(...read)
  for (const r of d.rows) {
    const head = r.length < wide && r.length > 1, row = el('div', `r${/^(gross (profit|margin)|operating income|net income|total (net )?(sales|revenues?))/i.test(r[0]) || !/\d,?\d{3}|\d\.\d/.test(r.join(' ')) ? ' s' : ''}`, (head ? ['', ...spread(r)] : [...r, '', '']).slice(0, 3).map(c => node('span', '', c)))
    const twin = read.find(t => r[1] && plain(t.textContent).startsWith(plain(r[0])))
    row.onpointerenter = () => { row.classList.add('hi'); twin?.classList.add('hi'); if (twin) text.scrollTop = twin.offsetTop - text.clientHeight / 2 }
    row.onpointerleave = () => { row.classList.remove('hi'); twin?.classList.remove('hi') }
    paper.append(row)
  }
  const go = button('lnk', '', () => openDoc(d.doc, sym, { n: d.n }), 'Read the whole report')
  text.append(go)
  body.append(el('div', 'two', paper, text))
  return idle
}

const showCell = (v, name) => (v == null ? '' : typeof v !== 'number' ? (/^\d{4}-\d\d-\d\d/.test(v) ? day(v) : String(v)) : /pct|percent/i.test(name) ? signed(v) : /margin/i.test(name) ? `${v.toFixed(1)}%` : v.toLocaleString(undefined, Math.abs(v) >= 1e6 ? { notation: 'compact', maximumFractionDigits: 1 } : { maximumFractionDigits: 2 }))
function resultTable(columns, rows) {
  const num = columns.map((_, i) => rows.some(r => typeof r[i] === 'number'))
  return el('table', 'res', el('thead', '', el('tr', '', columns.map((c, i) => node('th', num[i] ? 'num' : '', c.replaceAll('_', ' '))))), el('tbody', '', rows.map(r => el('tr', '', r.map((v, i) => node('td', num[i] ? 'num' : '', showCell(v, columns[i])))))))
}
/** Run a panel's query, after loading the tables it reads for the watchlist. A company that fails is only missing. */
async function loadQuery(p, _sym, api) {
  const sql = p.cfg.sql ?? EXAMPLES[0][1], list = api.watchlist(), parts = ['financials', 'insiders'].filter(t => sql.includes(t))
  if (/\bprices\b/.test(sql)) await ask('minis', { symbols: list }).catch(() => {})
  if (parts.length) await Promise.all(list.filter(s => !s.startsWith('^')).map(symbol => ask('company', { symbol, parts }).catch(() => {})))
  return ask('sql', { sql })
}
function drawQuery(body, p, d) {
  const { columns, rows } = d, sql = p.cfg.sql ?? EXAMPLES[0][1], num = columns.map((_, i) => i > 0 && rows.some(r => typeof r[i] === 'number'))
  let c = columns.findIndex((n, i) => num[i] && /pct|percent|margin/i.test(n))
  if (c < 0) c = num.lastIndexOf(true)
  if (!rows.length) body.append(node('p', 'note', 'The query returned no rows.'))
  else if ((p.cfg.as ?? 'bars') === 'bars' && c > 0) {
    const top = Math.max(...rows.map(r => Math.abs(r[c] ?? 0))) || 1, moves = /pct|percent/i.test(columns[c])
    body.append(node('div', 'dim', columns[c].replaceAll('_', ' ').replace(/^pct$/, 'Change, percent')), ...rows.slice(0, 40).map(r => {
      const v = r[c] ?? 0, bar = node('i')
      bar.style.cssText = `width:${(100 * Math.abs(v)) / top}%;background:var(--${moves ? (v < 0 ? 'down' : 'up') : 'accent'})`
      return el('div', 'hb', node('b', '', showCell(r[0], columns[0])), el('span', '', bar), node('span', moves ? tone(v) : '', showCell(r[c], columns[c])))
    }))
  } else body.append(resultTable(columns, rows.slice(0, 100)))
  body.append(button('lnk', '', () => set({ view: 'data', sql }), 'Edit the SQL'))
  return idle
}

/** The last eight quarters of one figure, oldest first, a missing one left empty. Both halves of a ratio must be in one
 *  currency. A company whose newest quarter is over a year old has no current figure, so it gets no line. */
function figureOf(rows, figure) {
  const at = q => q.slice(3) * 4 + +q[1], pick = (test, n) => rows.find(r => test.test(r.line) && /^Q/.test(r.period) && at(r.period) === n), sales = /^Total Revenue$|^Revenues?$/i
  const last = Math.max(0, ...rows.filter(r => /^Q/.test(r.period)).map(r => at(r.period))), today = new Date()
  if (last < today.getFullYear() * 4 + Math.ceil((today.getMonth() + 1) / 3) - 5) return []
  return Array.from({ length: 8 }, (_, i) => {
    const n = last - 7 + i, a = pick(sales, n), b = figure === 'revenue_growth' ? pick(sales, n - 4) : pick(figure === 'gross_margin' ? /^Gross Profit$/i : /^Operating Income/i, n), q = `Q${((n - 1) % 4) + 1} ${Math.floor((n - 1) / 4)}`
    if (!a?.value || !b?.value || a.currency !== b.currency) return [q, null]
    return [q, figure === 'revenue_growth' ? 100 * (a.value / b.value - 1) : (100 * b.value) / a.value]
  })
}
function drawCompare(body, p, d, api) {
  const figure = p.cfg.figure ?? 'gross_margin', lines = Object.entries(d).map(([s, rows]) => [s, figureOf(rows, figure)]), good = lines.filter(l => l[1].some(v => v[1] != null)), gone = lines.filter(l => !good.includes(l)).map(l => api.name(l[0]))
  if (!good.length) { body.append(node('p', 'note pad', 'These companies do not report this figure by quarter.')); return idle }
  const cv = el('canvas')
  body.append(cv)
  if (gone.length) body.append(node('div', 'aside', `Not reported by quarter: ${gone.join(', ')}`))
  return {
    draw() {
      const f = canvas(cv)
      if (!f) return
      const { x, w, tall, color, font } = f, right = 116, values = good.flatMap(l => l[1].map(v => v[1])).filter(v => v != null), lo0 = Math.min(...values), hi0 = Math.max(...values), pad = (hi0 - lo0) * 0.12 || 1, lo = lo0 - pad, hi = hi0 + pad
      const span = Math.max(...good.map(([, l]) => l.length - l.findIndex(v => v[1] != null))), X = back => w - right - (back * (w - 42 - right)) / Math.max(1, span - 1), Y = v => 16 + ((hi - v) / (hi - lo)) * (tall - 46), inks = [color('--accent'), color('--ink'), color('--ink3'), color('--up')]
      font(11)
      for (const v of nice(lo, hi, 4)) { x.strokeStyle = color(Math.abs(v) < 1e-6 ? '--ink3' : '--line'); x.beginPath(); x.moveTo(42, Y(v)); x.lineTo(w - right, Y(v)); x.stroke(); x.fillStyle = color('--ink3'); x.textAlign = 'right'; x.fillText(`${v.toFixed(0)}%`, 36, Y(v)) }
      x.textAlign = 'center'
      for (let back = 0; back < span; back += w < 420 ? 3 : 2) { x.fillStyle = color('--ink3'); x.fillText(back ? `${back} ago` : 'Latest', X(back), tall - 13) }
      const labels = good.map(([s, l], j) => {
        x.strokeStyle = x.fillStyle = inks[j]
        x.lineWidth = 2
        x.beginPath()
        let pen = false
        l.forEach(([, v], i) => { if (v != null) x[pen ? 'lineTo' : 'moveTo'](X(l.length - 1 - i), Y(v)); pen = v != null })
        x.stroke()
        l.forEach(([, v], i) => { if (v != null) { x.beginPath(); x.arc(X(l.length - 1 - i), Y(v), 2.6, 0, 7); x.fill() } })
        const [q, v] = l.findLast(q => q[1] != null)
        return { y: Y(v), name: api.name(s), v, q, ink: inks[j] }
      }).sort((a, b) => a.y - b.y)
      labels.forEach((l, i) => { if (i) l.y = Math.max(l.y, labels[i - 1].y + 32) })
      x.textAlign = 'left'
      for (const l of labels) {
        font(12, 600)
        x.fillStyle = l.ink
        let name = l.name
        while (name.length > 4 && x.measureText(name).width > right - 16) name = `${name.replace(/…$/, '').slice(0, -1).trimEnd()}…`
        x.fillText(name, w - right + 12, l.y - 7)
        font(12)
        x.fillStyle = color('--ink2')
        x.fillText(`${l.v.toFixed(1)}%, ${l.q}`, w - right + 12, l.y + 8)
      }
    }
  }
}

/** The little Markdown an answer uses: paragraphs, bullets, tables, headings, bold, code, and links to this desk's sources. */
function prose(text) {
  const inline = line => line.split(/(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)\s]+\))/).filter(Boolean).map(t => {
    const link = t.match(/^\[([^\]]+)\]\(([^)\s]+)\)$/)
    if (link) { if (!link[2].startsWith('#/market-desk?s=')) return link[1]; const a = node('a', '', link[1]); a.href = link[2]; return a }
    return t.startsWith('**') ? node('b', '', t.slice(2, -2)) : t.startsWith('`') && t.length > 2 ? node('code', '', t.slice(1, -1)) : t
  })
  const grid = t => {
    const [head, , ...rows] = t.split('\n').map(line => line.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim()))
    return el('table', 'res', el('thead', '', el('tr', '', head.map(c => el('th', '', inline(c))))), el('tbody', '', rows.map(r => el('tr', '', r.map(c => el('td', '', inline(c)))))))
  }
  return text.replace(/^::market-desk\{.*\}\s*$/gm, '').split(/\n{2,}|\n(?=\s*(?:[-*]|\d+\.|#+)\s)|(?<!\|\s*)\n(?=\|)/).map(t => t.trim()).filter(Boolean).map(t => (/^\|.*\n\|[\s:|-]+(\n|$)/.test(t) ? grid(t) : /^[-*]\s/.test(t) ? el('p', 'li', inline(t.slice(2))) : /^#+\s/.test(t) ? el('p', '', node('b', '', t.replace(/^#+\s*/, '').replaceAll('**', ''))) : el('p', '', inline(t))))
}
function drawAnswer(body, p, d) {
  if (!d) { body.append(el('div', 'none', node('span', '', 'Ask Hermes about a company and its answer stays here, with its sources.'), button('btn', '', () => send(SAMPLE), 'Ask the sample question'))); return idle }
  const cite = i => `#/market-desk?s=${d.id}-${i + 1}`
  body.append(el('p', '', node('b', '', d.question)), ...(d.answer ? prose(d.answer) : d.sources.map((s, i) => { const a = node('a', '', String(i + 1)); a.href = cite(i); return el('p', '', s.quote ?? s.title, ' ', a) })), node('p', 'dim', `${dayYear(d.created)}. Not investment advice.`))
  return idle
}

const spansOf = t => {
  const out = [], end = t.end ?? Math.max(...t.calls.map(c => c.end ?? c.start))
  let at = 0
  for (const c of [...t.calls].sort((a, b) => a.start - b.start)) {
    if (c.start - at > 0.05) out.push({ start: at, end: c.start })
    out.push({ ...c, end: c.end ?? end })
    at = Math.max(at, c.end ?? end)
  }
  if (end - at > 0.05) out.push({ start: at, end })
  return { spans: out, end: Math.max(end, 0.1) }
}
const noRun = body => { body.append(el('div', 'none', node('span', '', 'Ask Hermes a question about a company. Each step it takes shows up here.'))); return idle }
function drawTiming(body, p, t) {
  if (!t) return noRun(body)
  const { spans, end } = spansOf(t), detail = node('div', 'det', 'Click a step to see what Hermes sent.')
  let frame = 0
  const rows = spans.map(s => {
    const bar = node('i'), r = button(`tr${s.name ? ' t' : ''}`, '', () => { rows.forEach(o => o.classList.toggle('on', o === r)); detail.textContent = s.name ? JSON.stringify(s.args, null, 1).slice(0, 900) : 'The model reading what it has and deciding what to do next.' }, node('span', '', s.name ? stepName(s.name) : 'Thinking'), el('span', 'bar', bar), node('span', '', `${(s.end - s.start).toFixed(1)}s`))
    bar.style.cssText = `left:${(100 * s.start) / end}%;width:${(100 * (s.end - s.start)) / end}%`
    return r
  })
  body.append(node('p', 'dim', t.q || 'Your last question'), ...rows, detail)
  return {
    draw() {},
    play() {
      cancelAnimationFrame(frame)
      const from = performance.now(), go = now => {
        const k = ((now - from) / 5000) * end
        rows.forEach((r, i) => { r.querySelector('i').style.width = `${(100 * Math.max(0, Math.min(k, spans[i].end) - spans[i].start)) / end}%`; r.style.opacity = k < spans[i].start ? 0.25 : 1 })
        if (k < end) frame = requestAnimationFrame(go)
      }
      frame = requestAnimationFrame(go)
    },
    off() { cancelAnimationFrame(frame) }
  }
}
function drawCalls(body, p, t) {
  if (!t) return noRun(body)
  const { spans, end } = spansOf(t), calls = spans.filter(s => s.name), by = Map.groupBy(calls, c => c.name), top = Math.max(...calls.map(c => c.end - c.start), 0.01)
  for (const [name, list] of by) body.append(el('div', 'cl', node('span', '', stepName(name)), el('span', 'tk', list.map(c => { const i = node('i'); i.style.cssText = `left:${(99 * c.start) / end}%;height:${Math.max(4, 14 * Math.sqrt((c.end - c.start) / top))}px`; return i })), node('span', '', String(list.length))))
  body.append(el('div', 'log', calls.reverse().map(c => {
    const a = c.args ?? {}, about = a.symbols ? ` for ${[a.symbols].flat().join(', ')}` : a.query ? `: “${short(String(a.query), 46)}”` : ''
    return el('div', 'lg', node('span', 'dim', `${c.start.toFixed(1)}s`), node('span', c.failed ? 'down' : '', `${stepName(c.name)}${about}`), node('span', '', `${Math.round(1000 * (c.end - c.start)).toLocaleString()} ms`))
  })))
  return idle
}
const written = t => (t?.calls ?? []).filter(c => c.args?.sql || c.args?.code)
function drawCode(body, p, t) {
  const all = written(t), c = all[Math.min(p.cfg.nth ?? all.length - 1, all.length - 1)]
  if (!t) return noRun(body)
  if (!c) { body.append(el('div', 'none', node('span', '', 'Hermes wrote no code or SQL for its last answer.'))); return idle }
  const code = c.args.sql ? c.args.sql.replace(/\s+(FROM|WHERE|GROUP BY|QUALIFY|HAVING|ORDER BY|LIMIT)\s/gi, '\n$1 ') : c.args.code
  body.append(el('pre', 'code', c.args.sql ? code.split(/\b(select|from|where|group by|order by|limit|over|as|desc|partition by|filter|having|qualify|and|with)\b/i).map((s, i) => (i % 2 ? node('em', '', s) : s)) : code))
  if (c.table) body.append(resultTable(c.table.columns.slice(0, 6), c.table.rows.slice(0, 8).map(r => r.slice(0, 6))))
  else if (c.text) body.append(node('pre', 'det', c.text))
  return idle
}

/** Every kind of panel: what the list says about it, its first and smallest size, where its data comes from, how it draws. */
const replay = p => icon('play', 'Replay', () => p.view?.play?.(), 'opt')
const PANELS = {
  price_chart: { name: 'Price chart', group: 'Markets', about: 'Candles, volume, moving average and VWAP for one company.', size: [8, 12], min: [4, 7], company: true, every: 60000,
    load: (p, sym) => ask('candles', { symbol: sym, interval: p.cfg.interval ?? '1m' }).then(d => ({ ...d, minute: (p.cfg.interval ?? '1m') === '1m' })), draw: drawCandles, source: (d, p) => (p.cfg.interval === '1d' ? 'Yahoo' : `Yahoo, ${day(d.rows.at(-1)[0])} ${d.rows.at(-1)[0].slice(11, 16)}`),
    tools: (p, api) => [segments([['1m', '1m'], ['5m', '5m'], ['1d', '1D']], p.cfg.interval ?? '1m', k => { p.cfg.interval = k; p.cfg.count = 0; api.reload(p) }), replay(p)] },
  watchlist: { name: 'Watchlist', group: 'Markets', about: 'Your companies with today\u2019s candles. Click one and the other panels follow.', size: [4, 12], min: [3, 7], every: 60000, load: (p, sym, api) => ask('minis', { symbols: [...new Set([...api.watchlist(), '^GSPC', '^IXIC'])].slice(0, 20) }), draw: drawWatchlist, source: d => { const days = Object.values(d.symbols).map(q => q.day).sort(); return day(days.at(-1)) } },
  monthly_returns: { name: 'Month by month', group: 'Markets', about: 'Every month\u2019s return since 1999 for an index or a company, one row per year.', size: [4, 12], min: [3, 10], load: p => ask('months', { symbol: p.cfg.symbol ?? '^GSPC' }), draw: drawMonths, pad: true, source: () => '',
    tools: (p, api) => [choice('Index or company', [...new Set([...Object.keys(INDEX_NAMES), ...api.watchlist(), p.cfg.symbol ?? '^GSPC'])].map(s => [s, api.name(s)]), p.cfg.symbol ?? '^GSPC', s => { p.cfg.symbol = s; p.cfg.title = ''; api.reload(p) })] },
  market_map: { name: 'Market map', group: 'Markets', about: 'Every company of an index as a block, by sector. Size is market value, colour is the move.', size: [12, 17], min: [4, 8], every: 60000, draw: drawMap, source: d => `${d.missing ? `${d.missing} without a quote, ` : ''}${day(d.at)} ${d.at.slice(11, 16)}`,
    load: (p, sym, api) => ask('map', p.cfg.symbol === 'watchlist' ? { symbols: api.watchlist() } : { index: p.cfg.symbol ?? '^GSPC' }),
    tools: (p, api) => [choice('Index', MAPS, p.cfg.symbol ?? '^GSPC', s => { p.cfg.symbol = s; p.cfg.sector = p.cfg.title = ''; api.reload(p) }), segments([['day', 'Today'], ['year', '1 year']], p.cfg.span ?? 'day', k => { p.cfg.span = k; api.redraw(p) })] },
  headlines: { name: 'Headlines', group: 'Markets', about: 'The latest stories about one company.', size: [4, 9], min: [3, 6], company: true, pad: true, load: (p, sym) => ask('news', { symbol: sym }), source: () => 'Yahoo Finance',
    draw(body, p, rows) { body.append(el('div', 'news', rows.length ? rows.slice(0, 12).map(r => button('', '', link(r.url), r.title, node('small', '', `${day(r.published)}, ${r.source}`))) : node('p', 'note', 'No headlines right now.'))); return idle } },
  yields: { name: 'Treasury yields', group: 'Markets', about: 'What the US pays to borrow, from one month to 30 years.', size: [4, 8], min: [3, 7], load: (p, sym, api) => ask('markets', { symbols: api.watchlist() }).then(d => d.yields), source: d => day(d[0]?.date),
    draw(body, p, points) {
      const cv = el('canvas')
      if (points.length < 2) body.append(node('p', 'note pad', 'No yields right now.'))
      else body.append(cv)
      return { draw() {
        const f = points.length > 1 && canvas(cv)
        if (!f) return
        const { x, w, tall, color, font } = f, rates = points.map(q => q.rate), lo = Math.min(...rates) - 0.11, hi = Math.max(...rates) + 0.16, X = i => 30 + (i * (w - 60)) / (points.length - 1), Y = v => tall - 34 - ((v - lo) / (hi - lo)) * (tall - 66), every = Math.ceil(points.length / (w / 52))
        x.strokeStyle = x.fillStyle = color('--accent'); x.lineWidth = 2; x.beginPath(); points.forEach((q, i) => x[i ? 'lineTo' : 'moveTo'](X(i), Y(q.rate))); x.stroke()
        x.textAlign = 'center'; font(11)
        points.forEach((q, i) => { x.fillStyle = color('--accent'); x.beginPath(); x.arc(X(i), Y(q.rate), 2.8, 0, 7); x.fill(); if (i % every) return; x.fillStyle = color('--ink2'); x.fillText(q.rate.toFixed(2), X(i), Y(q.rate) - 12); x.fillStyle = color('--ink3'); x.fillText(q.term, X(i), tall - 14) })
      } }
    } },
  money_flow: { name: 'Where the money went', group: 'Filings', about: 'One period\u2019s revenue, traced through costs to what was left.', size: [8, 11], min: [5, 8], company: true, load: (p, sym) => ask('flow', { symbol: sym }), draw: drawFlow, source: d => `${d.form}, ${d.form === '10-K' ? 'year' : 'quarter'} to ${day(d.end)}` },
  filing_page: { name: 'Filing page', group: 'Filings', about: 'The income statement as filed, beside the text Hermes reads from it.', size: [6, 12], min: [4, 8], company: true, load: (p, sym) => ask('page', { symbol: sym }), draw: drawPage, source: d => d.title },
  filing_search: { name: 'Search the filings', group: 'Filings', about: 'Ranked passages for any words, with how strongly each matched.', size: [4, 12], min: [3, 8], company: true, pad: true, load: async () => true, draw: drawSearch, source: () => '' },
  compare: { name: 'Compare companies', group: 'Filings', about: 'One figure from the financial statements, company against company.', size: [4, 9], min: [4, 7], draw: drawCompare, source: () => 'By quarter', fold: true,
    load: async (p, sym, api) => Object.fromEntries(await Promise.all((p.cfg.symbols ?? api.watchlist().filter(s => !s.startsWith('^')).slice(0, 2)).map(async s => [s, (await ask('company', { symbol: s, parts: ['financials'] })).financials ?? []]))),
    tools: (p, api) => [choice('Figure', FIGURES, p.cfg.figure ?? 'gross_margin', k => { p.cfg.figure = k; api.redraw(p) })] },
  query: { name: 'Query', group: 'Your data', about: 'A SQL query as bars or a table, over prices, filings and your files.', size: [4, 9], min: [3, 6], pad: true, draw: drawQuery, source: () => '', fold: true, load: loadQuery,
    tools: (p, api) => { const on = p.cfg.sql ?? EXAMPLES[0][1], own = !EXAMPLES.some(e => e[1] === on); return [choice('Query', [...(own ? [[on, p.cfg.title || 'Your query']] : []), ...EXAMPLES.map(([n, q]) => [q, n])], on, q => { p.cfg.sql = q; p.cfg.title = ''; api.reload(p) }), segments([['bars', 'Bars'], ['table', 'Table']], p.cfg.as ?? 'bars', k => { p.cfg.as = k; api.redraw(p) })] } },
  answer: { name: 'Pinned answer', group: 'Hermes\u2019 work', about: 'A sourced answer, with its numbers still clickable.', size: [4, 11], min: [3, 7], pad: true, draw: drawAnswer, source: d => (d ? `Asked ${day(d.created)}` : ''), follows: true,
    load: async p => { const past = (await ask('library')).boards, id = p.cfg.board ?? past[0]?.id; return id ? ask('board', { id }) : null },
    tools: (p, api) => (p.data ? [icon('pin', p.cfg.board ? 'Showing this answer only. Click to follow the newest' : 'Keep showing this answer', () => { p.cfg.board = p.cfg.board ? undefined : p.data.id; api.reload(p) }, p.cfg.board ? 'keep' : '')] : []) },
  run_timing: { name: 'What took the time', group: 'Hermes\u2019 work', about: 'Each step of the last answer on a timeline.', size: [7, 14], min: [4, 9], pad: true, load: async () => state.trace, draw: drawTiming, source: t => (t ? `${spansOf(t).end.toFixed(1)} seconds in all` : ''), tools: p => [replay(p)], follows: true },
  tool_calls: { name: 'Tool calls', group: 'Hermes\u2019 work', about: 'Which tools Hermes used, when, and how long each took.', size: [5, 14], min: [3, 8], pad: true, load: async () => state.trace, draw: drawCalls, source: () => 'Last answer', follows: true },
  code: { name: 'What Hermes wrote', group: 'Hermes\u2019 work', about: 'The code or query behind the last answer, and what it returned.', size: [7, 11], min: [4, 8], pad: true, load: async () => state.trace, draw: drawCode, source: () => 'Last answer', follows: true,
    tools: (p, api) => { const all = written(p.data); return all.length > 1 ? [choice('Which one', all.map((c, i) => [String(i), `${i + 1} of ${all.length}`]), String(Math.min(p.cfg.nth ?? all.length - 1, all.length - 1)), i => { p.cfg.nth = +i; api.redraw(p) })] : [] } }
}

/* ---------- where panels sit ---------- */
const newId = () => crypto.randomUUID().slice(0, 8)
const starting = sym => {
  const p = (t, x, y, w, hh, cfg = {}) => ({ id: newId(), t, x, y, w, h: hh, cfg })
  return { at: 0, boards: [
    { n: 'Today', sym, p: [p('price_chart', 0, 0, 8, 12), p('watchlist', 8, 0, 4, 12), p('money_flow', 0, 12, 8, 11), p('answer', 8, 12, 4, 11), p('monthly_returns', 0, 23, 4, 12), p('filing_search', 4, 23, 4, 12), p('query', 8, 23, 4, 12)] },
    { n: 'Market map', sym, p: [p('market_map', 0, 0, 12, 18), p('price_chart', 0, 18, 8, 12), p('headlines', 8, 18, 4, 12)] },
    { n: 'Filings', sym, p: [p('filing_page', 0, 0, 7, 13), p('filing_search', 7, 0, 5, 13), p('money_flow', 0, 13, 7, 11), p('compare', 7, 13, 5, 11)] },
    { n: 'How Hermes worked', sym, p: [p('run_timing', 0, 0, 7, 15), p('tool_calls', 7, 0, 5, 15), p('code', 0, 15, 7, 12), p('answer', 7, 15, 5, 12)] }
  ] }
}
const hit = (a, b) => a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
/** Panels fall upward until something stops them. The one being held keeps its place and the rest make way. */
function settle(all, held) {
  const put = held ? [held] : []
  for (const p of all.filter(q => q !== held).sort((a, b) => a.y - b.y || a.x - b.x)) {
    while (put.some(q => hit(p, q))) p.y++
    while (p.y > 0 && !put.some(q => hit({ ...p, y: p.y - 1 }, q))) p.y--
    put.push(p)
  }
  if (held) while (held.y > 0 && !put.some(q => q !== held && hit({ ...held, y: held.y - 1 }, q))) held.y--
}
function gapFor(all, w, tall) {
  for (let y = 0; ; y++) for (let x = 0; x <= 12 - w; x++) if (!all.some(q => hit({ x, y, w, h: tall }, q))) return { x, y }
}
const bareLayout = L => ({ at: L.at, boards: L.boards.map(b => ({ n: b.n, sym: b.sym, look: b.look, p: b.p.map(({ id, t, x, y, w, h: tall, cfg, pin, o }) => ({ id, t, x, y, w, h: tall, cfg, pin, o })) })) })
const sound = L => Array.isArray(L?.boards) && L.boards.length > 0 && L.boards.every(b => Array.isArray(b?.p))

/** The board itself. It works on the page directly, because a drag moves panels on every frame. */
class Board {
  constructor(parts, setup, ui) {
    Object.assign(this, { ...parts, setup, ui, L: null, live: {}, maxed: null, placed: [], names: {}, dirty: 0, rev: 0, saving: null })
    this.api = { save: () => this.save(), follow: s => this.follow(s), looking: () => this.now.look || this.now.sym, name: s => { if (INDEX_NAMES[s]) return INDEX_NAMES[s]; const n = this.names[s] ?? known.names[s] ?? s; return n.length > 11 ? s : n }, watchlist: () => this.setup.watchlist, reload: p => this.load(p), redraw: p => this.redraw(p), filled: p => this.maxed === p.id }
    this.seen = new ResizeObserver(() => requestAnimationFrame(() => { if (!this.L || this.gone) return; const p = this.maxed && this.now.p.find(q => q.id === this.maxed); if (p) this.fill(p); else this.place() }))
    this.seen.observe(this.scroll)
    this.theme = new MutationObserver(() => this.now?.p.forEach(p => p.view?.draw()))
    this.theme.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
    this.clock = setInterval(() => { if (!document.hidden) this.now?.p.forEach(p => PANELS[p.t].every && Date.now() - (p.at ?? 0) >= PANELS[p.t].every && this.load(p, true)) }, 15000)
  }
  destroy() { this.flush(); this.gone = true; this.seen.disconnect(); this.theme.disconnect(); clearInterval(this.clock); clearTimeout(this.timer); clearTimeout(this.note); this.clear() }
  get now() { return this.L?.boards[this.L.at] }
  get cols() { return this.grid.clientWidth < 720 ? 6 : 12 }
  get cell() { return (this.grid.clientWidth + GAP) / this.cols }

  /** Read the saved boards, then place what Hermes asked for since. Runs again whenever Hermes finishes a tool. */
  async sync(reread) {
    if (!reread) await this.flush()
    const got = await ctx.rest('/board')
    if (this.gone || this.dirty || this.holding) return
    const fresh = sound(got.layout) ? got.layout : null
    if (!this.L || (fresh && got.rev !== this.rev)) { // first open, or another window saved a newer layout
      const at = this.L?.at
      this.fill(null)
      this.clear()
      this.L = fresh ?? starting(this.setup.watchlist.find(s => !s.startsWith('^')) ?? this.setup.watchlist[0])
      this.L.at = Math.min(Math.max(0, (at ?? this.L.at) | 0), this.L.boards.length - 1)
      this.L.boards.forEach(b => { b.p = b.p.filter(p => PANELS[p?.t]); b.p.forEach(p => { p.cfg ??= {} }) })
      this.placed = []
      this.show()
    } else if (fresh) {
      const gone = new Set(got.gone)
      for (const b of this.L.boards) for (const p of b.p.filter(q => gone.has(q.id))) this.take(p, b)
      this.place()
      this.ui()
    }
    this.rev = got.rev
    const mine = new Set(this.L.boards.flatMap(b => b.p.map(p => p.id)))
    for (const p of got.pending) if (PANELS[p.t] && !this.placed.includes(p.id)) { this.placed.push(p.id); if (!mine.has(p.id)) this.add(p.t, p.cfg ?? {}, p.id) }
  }
  save() { this.dirty++; clearTimeout(this.timer); this.timer = setTimeout(() => this.flush(), 500) }
  /** One save at a time: the next one needs the revision this one returns. */
  flush() { return (this.saving = Promise.resolve(this.saving).then(() => this.write())) }
  async write() {
    clearTimeout(this.timer)
    if (!this.dirty || !this.L) return
    const at = this.dirty, placed = [...this.placed]
    try {
      const got = await ctx.rest('/board', { method: 'POST', body: { layout: bareLayout(this.L), placed, rev: this.rev } })
      if (!got.ok) { // saved elsewhere since: that version wins, whole, over this window's last change
        this.dirty = 0
        this.rev = -1
        if (!this.gone) { await this.sync(true); this.say('This board was changed in another window. Showing that version.') }
        return
      }
      this.rev = got.rev
      if (this.dirty === at) this.dirty = 0
      this.placed = this.placed.filter(id => !placed.includes(id))
    } catch (e) {
      if (!this.warned) host.notify({ kind: 'warning', message: `Your board could not be saved. ${errorText(e)}` })
      this.warned = true
    }
  }

  symOf(p) { return p.pin || (p.t === 'price_chart' && this.now.look) || this.now.sym }
  follow(sym) {
    const index = sym.startsWith('^'), before = new Map(this.now.p.map(p => [p, this.symOf(p)]))
    this.now.look = index ? sym : '' // an index has a price and no filings, so only the chart follows it
    if (!index) this.now.sym = sym
    this.save()
    for (const p of this.now.p) if (PANELS[p.t].company && before.get(p) !== this.symOf(p)) { this.load(p) } else if (p.t === 'watchlist') this.redraw(p)
  }
  shown() {
    if (this.cols === 12) return this.now.p
    const put = [] // a narrow desk shows the same board in six columns, in its own order, and leaves the wide layout alone
    return this.order().map(p => {
      const w = p.w >= 6 ? 6 : 3, q = { id: p.id, w, h: p.h }
      find: for (let y = 0; ; y++) for (let x = 0; x <= 6 - w; x += 3) if (!put.some(z => hit({ x, y, w, h: p.h }, z))) { q.x = x; q.y = y; break find }
      put.push(q)
      return q
    })
  }
  order() { return [...this.now.p].sort((a, b) => (a.o ?? 1e6) - (b.o ?? 1e6) || a.y - b.y || a.x - b.x) }
  box(p) { return [p.x * this.cell, p.y * (ROW + GAP), p.w * this.cell - GAP, p.h * (ROW + GAP) - GAP] }
  put(e, [x, y, w, tall]) { e.style.transform = `translate(${x}px,${y}px)`; e.style.width = `${w}px`; e.style.height = `${tall}px` }
  spot(p) { return this.box(this.shown().find(q => q.id === p.id) ?? p) }
  place() {
    let low = 0
    for (const q of this.shown()) {
      const l = this.live[q.id]
      low = Math.max(low, q.y + q.h)
      if (l && !l.held && this.maxed !== q.id) this.put(l.e, this.box(q))
    }
    this.grid.style.height = `${low * (ROW + GAP) + 20}px`
  }

  clear() { for (const b of this.L?.boards ?? []) for (const p of b.p) this.unmount(p) }
  unmount(p) { p.asked = (p.asked ?? 0) + 1; p.view?.off?.(); p.view = null; const l = this.live[p.id]; if (l) { l.seen.disconnect(); l.e.remove(); delete this.live[p.id] } }
  show() {
    this.fill(null)
    this.clear()
    this.now.p.forEach(p => this.mount(p))
    this.place()
    this.scroll.scrollTop = 0
    this.ui()
  }
  mount(p, fresh) {
    const kind = PANELS[p.t], head = node('div', 'ph'), body = node('div', 'pb'), grip = node('div', 'rz'), e = el('section', `pn${fresh ? ' new' : ''}`, head, body, grip), l = this.live[p.id] = { e, head, body }
    e.setAttribute('aria-label', kind.name)
    head.tabIndex = 0
    head.setAttribute('role', 'group')
    head.setAttribute('aria-label', `${kind.name}. Arrow keys move it, Shift and arrows resize it, Delete removes it`)
    head.ondblclick = ev => { if (!ev.target.closest('button,select')) this.fill(this.maxed === p.id ? null : p) }
    head.onkeydown = ev => this.key(ev, p, head)
    this.grid.append(e)
    this.put(e, this.spot(p))
    this.grab(p, l, head, false)
    this.grab(p, l, grip, true)
    l.seen = new ResizeObserver(() => requestAnimationFrame(() => p.view?.draw()))
    l.seen.observe(e)
    if (p.data !== undefined) this.redraw(p)
    else this.head(p)
    this.load(p, p.data !== undefined)
  }
  /** Ask for a panel's data, then draw it. A quiet refresh leaves the old picture up, and keeps it if the source fails. */
  async load(p, quiet) {
    const kind = PANELS[p.t], l = this.live[p.id], sym = this.symOf(p), mine = p.asked = (p.asked ?? 0) + 1
    if (!l) return
    p.at = Date.now()
    if (!quiet) { p.view?.off?.(); p.view = null; p.data = undefined; this.fresh(l, p).append(node('p', 'note pad', kind.group === 'Filings' ? 'Reading SEC filings.' : 'Loading.')); this.head(p) }
    try {
      const data = await kind.load(p, sym, this.api)
      if (this.gone || p.asked !== mine) return
      if (quiet && p.view && !kind.every && JSON.stringify(data) === JSON.stringify(p.data)) return
      p.data = data
      if (data?.names) { Object.assign(this.names, data.names); this.now.p.forEach(q => q !== p && (PANELS[q.t].company || q.t === 'monthly_returns') && this.head(q)) }
      if (!quiet || !kind.every || this.maxed === p.id || !l.body.matches(':hover')) this.redraw(p) // a price tick waits while the pointer reads the panel
    } catch (e) {
      if (this.gone || p.asked !== mine || (quiet && p.view)) return
      this.fresh(l, p).append(el('div', 'none', node('span', '', errorText(e)), button('btn ghost', '', () => this.load(p), 'Try again')))
      this.head(p)
    }
  }
  fresh(l, p) { const b = node('div', `pb${PANELS[p.t].pad ? ' pad' : ''}`); b.scrollTop = l.body.scrollTop; l.body.replaceWith(b); return (l.body = b) }
  redraw(p) {
    const l = this.live[p.id]
    if (!l || p.data === undefined) return
    const top = l.body.scrollTop
    p.view?.off?.()
    this.head(p)
    const body = this.fresh(l, p)
    try {
      p.view = PANELS[p.t].draw(body, p, p.data, this.api, this.symOf(p))
      p.view.draw()
      body.scrollTop = top
    } catch (e) { // one panel that cannot draw says so, and the rest of the board keeps working
      console.error('market-desk panel', p.t, e)
      p.view = null
      body.replaceChildren(el('div', 'none', node('span', '', 'This panel could not be drawn.'), button('btn ghost', '', () => this.load(p), 'Try again')))
    }
  }
  head(p) {
    const kind = PANELS[p.t], { head } = this.live[p.id], had = head.contains(document.activeElement) ? document.activeElement.getAttribute('aria-label') : null, full = this.maxed === p.id, out = [node('b', kind.fold ? 'opt' : '', p.cfg.title && !kind.fold ? p.cfg.title : kind.name)]
    if (kind.company) {
      const on = this.symOf(p), list = [...new Set([...this.setup.watchlist, on])]
      out.push(choice('Company', list.map(s => [s, this.api.name(s)]), on, s => { p.cfg.title = ''; if (p.pin) { p.pin = s; this.save(); this.load(p) } else this.follow(s) }),
        icon('pin', p.pin ? 'Locked to this company. Click to follow the board' : 'Lock to this company', () => { p.pin = p.pin ? undefined : on; this.save(); this.head(p); if (this.symOf(p) !== on) this.load(p) }, p.pin ? 'keep' : ''))
    }
    let source = ''
    try { source = p.data === undefined || p.data === null ? '' : kind.source(p.data, p, this.api) } catch { /* odd data: the panel itself says what is wrong */ }
    out.push(node('span', 'su opt', source), node('span', 'sp'), ...(kind.tools?.(p, { ...this.api, reload: q => { this.save(); this.load(q) }, redraw: q => { this.save(); this.redraw(q) } }) ?? []), icon('max', full ? 'Back to the board' : 'Fill the desk', () => this.fill(full ? null : p)), icon('x', `Remove ${kind.name}`, () => this.remove(p)))
    head.replaceChildren(...out)
    if (had) [...head.querySelectorAll('[aria-label]')].find(e => e.getAttribute('aria-label') === had)?.focus()
  }

  add(t, cfg = {}, id = newId()) {
    this.fill(null)
    const kind = PANELS[t], [w, tall] = kind.size, b = this.now, p = { id, t, w, h: tall, cfg, ...gapFor(b.p, w, tall) }
    if (kind.company && cfg.symbol) p.pin = cfg.symbol.toUpperCase()
    b.p.push(p)
    this.mount(p, true)
    this.place()
    this.save()
    this.ui()
    this.scroll.scrollTo({ top: Math.max(0, this.spot(p)[1] - 60), behavior: still() ? 'auto' : 'smooth' })
    return p
  }
  take(p, b) { if (this.maxed === p.id) this.fill(null); this.unmount(p); b.p = b.p.filter(q => q !== p); settle(b.p) }
  remove(p) {
    const b = this.now, where = () => b.p.map(({ id, x, y, w, h: tall }) => ({ id, x, y, w, h: tall })), before = where()
    this.fill(null)
    this.take(p, b)
    const after = JSON.stringify(where())
    this.place()
    this.save()
    this.ui()
    this.say(`Removed ${PANELS[p.t].name}`, () => { // only this panel comes back; whatever changed since stays
      const untouched = JSON.stringify(where()) === after
      b.p.push(this.again(p))
      if (untouched) for (const q of b.p) Object.assign(q, before.find(o => o.id === q.id))
      else settle(b.p)
      this.save()
      if (this.now === b) this.show()
    })
  }
  /** A removed panel as new: its place and settings, none of its old data, which may be another company's by now. */
  again({ id, t, x, y, w, h: tall, cfg, pin, o }) { return { id, t, x, y, w, h: tall, cfg, pin, o } }
  say(text, undo) {
    clearTimeout(this.note)
    this.toast.replaceChildren(node('span', '', text), ...(undo ? [button('', '', () => { this.toast.classList.remove('on'); undo() }, 'Undo')] : []))
    this.toast.classList.add('on')
    this.note = setTimeout(() => this.toast.classList.remove('on'), 6000)
  }
  go(i) { if (i !== this.L.at) { this.fill(null); this.clear(); this.L.at = i; this.save(); this.show() } }
  rename(i, name) { this.L.boards[i].n = name.trim().slice(0, 30) || this.L.boards[i].n; this.save(); this.ui() }
  another() { if (this.L.boards.length >= 20) return this.say('20 boards is the most.'); this.fill(null); this.clear(); this.L.boards.push({ n: `Board ${this.L.boards.length + 1}`, sym: this.now.sym, p: [] }); this.L.at = this.L.boards.length - 1; this.save(); this.show() }
  discard() {
    const i = this.L.at, b = this.now
    this.fill(null)
    this.clear()
    this.L.boards.splice(i, 1)
    if (!this.L.boards.length) this.L.boards = starting(b.sym).boards
    this.L.at = Math.max(0, i - 1)
    this.save()
    this.show()
    this.say(`Deleted ${b.n}`, () => {
      if (this.L.boards.length >= 20) return this.say('20 boards is the most.')
      this.fill(null)
      this.clear()
      this.L.at = Math.min(i, this.L.boards.length)
      this.L.boards.splice(this.L.at, 0, { ...b, p: b.p.map(p => this.again(p)) })
      this.save()
      this.show()
    })
  }
  fill(p) {
    const old = this.maxed && this.now.p.find(q => q.id === this.maxed)
    if (!p && !this.maxed) return
    this.maxed = p?.id ?? null
    if (old && this.live[old.id] && old !== p) { this.live[old.id].e.classList.remove('max'); this.head(old) }
    if (p) { const { e } = this.live[p.id]; e.classList.add('max'); this.put(e, [-12, this.scroll.scrollTop - 12, this.scroll.clientWidth, this.scroll.clientHeight]); this.head(p); this.live[p.id].head.focus({ preventScroll: true }) }
    this.scroll.style.overflow = p ? 'hidden' : ''
    this.place()
  }

  key(ev, p, head) {
    if (ev.target !== head) return
    const by = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[ev.key], [mw, mh] = PANELS[p.t].min
    if (ev.key === 'Delete') { ev.preventDefault(); ev.stopPropagation(); return this.remove(p) }
    if (!by || this.maxed) return
    ev.preventDefault()
    ev.stopPropagation()
    if (ev.shiftKey) { p.w = Math.max(mw, Math.min(12 - p.x, p.w + by[0])); p.h = Math.max(mh, p.h + by[1]) }
    else {
      p.x = Math.max(0, Math.min(12 - p.w, p.x + by[0]))
      const next = by[1] && this.now.p.filter(q => q !== p && q.x < p.x + p.w && p.x < q.x + q.w && (by[1] < 0 ? q.y + q.h <= p.y : q.y >= p.y + p.h)).sort((a, b) => (by[1] < 0 ? b.y - a.y : a.y - b.y))[0]
      if (next) p.y = by[1] < 0 ? next.y : next.y + next.h
    }
    settle(this.now.p, p)
    settle(this.now.p)
    this.place()
    this.save()
  }
  /** Drag a panel by its title, or its corner to resize it. Everything else makes way while it moves. */
  grab(p, l, handle, resize) {
    handle.onpointerdown = ev => {
      if (ev.button || ev.target.closest('button,select') || this.maxed) return
      const { scroll, slot } = this, all = this.now.p, x0 = ev.clientX, y0 = ev.clientY, s0 = scroll.scrollTop, c = this.cell, k = 12 / this.cols, from = all.map(q => ({ x: q.x, y: q.y, w: q.w, h: q.h, o: q.o })), [x, y, w, tall] = this.spot(p), [mw, mh] = PANELS[p.t].min
      let on = false, last = ev, frame = 0
      const move = e => {
        const dx = e.clientX - x0, dy = e.clientY - y0 + scroll.scrollTop - s0
        last = e
        if (!on) {
          if (Math.hypot(dx, dy) < 5) return
          on = this.holding = l.held = true
          l.e.classList.add('lift')
          slot.style.display = 'block'
          getSelection()?.removeAllRanges()
        }
        this.put(l.e, resize ? [x, y, Math.max((c * mw) / k - GAP, w + dx), Math.max(mh * (ROW + GAP) - GAP, tall + dy)] : [x + dx, y + dy, w, tall])
        all.forEach((q, i) => Object.assign(q, from[i]))
        if (!resize && k !== 1) {
          const order = this.order().filter(q => q !== p), mid = y + dy + 18
          order.splice(this.shown().filter(q => { if (q.id === p.id) return false; const b = this.box(q); return mid > b[1] + b[3] / 2 || (mid > b[1] && x + dx + w / 2 > b[0] + b[2]) }).length, 0, p)
          order.forEach((q, i) => { q.o = i })
        } else {
          if (resize) { if (k === 1 || Math.abs(dx) > c) p.w = Math.max(mw, Math.min(12 - p.x, Math.round(((w + dx + GAP) / c) * k))); p.h = Math.max(mh, Math.round((tall + dy + GAP) / (ROW + GAP))) }
          else { p.x = Math.max(0, Math.min(12 - p.w, Math.round((x + dx) / c))); p.y = Math.max(0, Math.round((y + dy) / (ROW + GAP))) }
          settle(all, p)
        }
        this.place()
        this.put(slot, this.spot(p))
      }
      const edge = () => { // near the top or bottom, the board scrolls along
        const r = scroll.getBoundingClientRect(), by = last.clientY > r.bottom - 46 ? 9 : last.clientY < r.top + 46 ? -9 : 0
        if (on && by) { scroll.scrollTop += by; move(last) }
        frame = requestAnimationFrame(edge)
      }
      const end = () => {
        cancelAnimationFrame(frame)
        removeEventListener('pointermove', move)
        removeEventListener('pointerup', end)
        removeEventListener('pointercancel', end)
        if (!on) return
        this.holding = l.held = false
        l.e.classList.remove('lift')
        slot.style.display = 'none'
        settle(all)
        this.place()
        this.save()
      }
      addEventListener('pointermove', move)
      addEventListener('pointerup', end)
      addEventListener('pointercancel', end)
      frame = requestAnimationFrame(edge)
    }
  }
}

function BoardView({ setup }) {
  const now = useDesk(), scroll = useRef(null), grid = useRef(null), slot = useRef(null), toast = useRef(null), it = useRef(null), [, tell] = useState(0), [list, setList] = useState(false), [added, setAdded] = useState(''), [text, setText] = useState(''), [naming, setNaming] = useState(-1), [error, setError] = useState('')
  const sync = () => it.current?.sync().then(() => setError(''), e => it.current && !it.current.L && setError(errorText(e)))
  useLayoutEffect(() => {
    const b = it.current = new Board({ scroll: scroll.current, grid: grid.current, slot: slot.current, toast: toast.current }, setup, () => tell(n => n + 1))
    liveBoard = b
    return () => { b.destroy(); it.current = null; if (liveBoard === b) liveBoard = null }
  }, [])
  useEffect(() => { void sync() }, [now.tick])
  useEffect(() => { const back = () => void sync(); addEventListener('focus', back); return () => removeEventListener('focus', back) }, [])
  useEffect(() => { it.current?.now?.p.forEach(p => PANELS[p.t].follows && it.current.load(p, true)) }, [now.trace, now.tick])
  useEffect(() => {
    if (it.current && it.current.setup.watchlist.join() !== setup.watchlist.join()) { it.current.setup = setup; it.current.now?.p.forEach(p => p.t === 'watchlist' && it.current.load(p)) }
  }, [setup])
  const b = it.current, L = b?.L, group = name => Object.entries(PANELS).filter(([, k]) => k.group === name)
  const add = t => { b.add(t); setAdded(t); setTimeout(() => setAdded(a => (a === t ? '' : a)), 1200) }
  const wish = e => { e.preventDefault(); const t = text.trim(); if (t) { setText(''); setList(false); void send(`Add a panel to my Market Desk board: ${t}`) } }
  return h('div', { className: 'board', onKeyDown: e => { if (e.key === 'Escape' && b) b.maxed ? b.fill(null) : setList(false) } },
    h('div', { className: 'bbar' },
      h('div', { className: 'tabs' }, L?.boards.map((x, i) => naming === i ? h('input', { key: i, className: 'tab', defaultValue: x.n, autoFocus: true, maxLength: 30, 'aria-label': 'Board name', onFocus: e => e.target.select(), onBlur: e => { b.rename(i, e.target.value); setNaming(-1) }, onKeyDown: e => { e.stopPropagation(); if (e.key === 'Enter' || e.key === 'Escape') { if (e.key === 'Escape') e.currentTarget.value = x.n; e.currentTarget.blur() } } })
        : h('button', { key: i, className: 'tab', title: 'Double-click to rename', 'aria-current': i === L.at ? 'true' : undefined, onClick: () => b.go(i), onDoubleClick: () => setNaming(i) }, x.n))),
      L && h('button', { className: 'tool', title: 'New board', onClick: () => { b.another(); setList(true) } }, 'New'), h('span', { className: 'sp' }),
      L && h('button', { className: 'tool', title: 'Delete this board', onClick: () => b.discard() }, 'Delete'),
      L && h('button', { className: 'btn', 'aria-expanded': list, onClick: () => setList(!list) }, list ? 'Done' : 'Add panel')),
    h('div', { className: 'bscroll', ref: scroll }, h('div', { className: 'grid', ref: grid }, h('div', { className: 'slot', ref: slot })),
      error ? h('div', { className: 'none big' }, h('h1', null, 'Your board did not load'), h('span', null, error), h('button', { className: 'btn', onClick: sync }, 'Try again'))
        : L && !b.now.p.length && h('div', { className: 'none big' }, h('h1', null, 'An empty board'), h('span', null, 'Pick panels from the list, or tell Hermes what you want to see. Drag a panel by its title to move it, and by its corner to resize it.'), h('button', { className: 'btn', onClick: () => setList(true) }, 'Choose panels'))),
    h('aside', { className: `gal${list ? ' on' : ''}`, 'aria-label': 'Panels', inert: !list },
      h('b', null, 'Ask for one'), h('form', { className: 'say', onSubmit: wish }, h('input', { value: text, 'aria-label': 'Describe a panel', placeholder: 'AMD and NVIDIA gross margins', onChange: e => setText(e.target.value) }), h('button', { className: 'btn' }, 'Ask')),
      ['Markets', 'Filings', 'Your data', 'Hermes\u2019 work'].map(g => h(Fragment, { key: g }, h('h2', null, g), group(g).map(([t, k]) => h('button', { key: t, className: 'g', onClick: () => add(t) }, h('b', null, k.name), h('small', null, k.about), h('span', null, added === t ? 'Added' : 'Add')))))),
    h('div', { className: 'toast', ref: toast, role: 'status' }))
}
let liveBoard = null

/* ---------- Data ---------- */
function Data({ sql }) {
  const lib = useAsk('library', {}), [text, setText] = useState(sql), [ran, setRan] = useState(sql), got = useAsk('sql', { sql: ran })
  useEffect(() => { setText(sql); setRan(sql) }, [sql])
  return h('div', { className: 'split sqlv' },
    h('div', { className: 'side' }, h('h2', null, 'Examples'), EXAMPLES.map(([n, q]) => h('button', { key: n, className: 'item', 'aria-pressed': q === ran, onClick: () => { setText(q); setRan(q) } }, n)),
      h('h2', null, 'Tables'), h(Pane, { got: lib, wait: 'Loading.' }, d => d.tables.map(t => h('button', { key: t.name, className: 'item', title: t.columns.join(', '), onClick: () => { const q = `select * from ${t.name} limit 100`; setText(q); setRan(q) } }, h('code', null, t.name), h('small', null, `${t.rows.toLocaleString()} rows`))))),
    h('div', { className: 'sql' }, h('textarea', { value: text, spellCheck: false, 'aria-label': 'SQL', onChange: e => setText(e.target.value), onKeyDown: e => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); setRan(text) } } }),
      h('div', { className: 'acts' }, h('button', { className: 'btn', onClick: () => setRan(text) }, 'Run'), got.data && h('span', { className: 'dim' }, `${got.data.rows.length}${got.data.truncated ? '+' : ''} rows`)),
      h(Pane, { got, wait: 'Running.' }, d => h('div', { className: 'scroll' }, h(Table, { columns: d.columns, rows: d.rows })))))
}

/* ---------- command line ---------- */
/** What a typed line can mean: a query, a company, a day to compare from, a question, or words to find in filings. */
function parse(text, watchlist) {
  const t = text.trim(), low = t.toLowerCase(), name = s => known.names[s] ?? s, out = []
  const see = s => (state.view === 'board' && liveBoard?.L ? [`Show ${name(s)} on this board`, s, () => liveBoard.follow(s)] : [`Open ${name(s)}`, s, () => openCompany(s)])
  const rebase = i => [`Compare everything since ${day(known.dates[i])}`, 'Markets', () => set({ view: 'markets', since: known.dates[i], ...(i < known.dates.length - 1 - state.range ? { range: 1e9 } : {}) })]
  if (!t) return [...watchlist.slice(0, 2).map(see), [SAMPLE, 'Ask Hermes', () => send(SAMPLE)], ...(known.dates.length > 30 ? [rebase(known.dates.length - 25)] : [])]
  if (/^(select|with|from)\s/i.test(t)) return [['Run this query', 'Data', () => set({ view: 'data', sql: t })]]
  watchlist.filter(s => s.toLowerCase().startsWith(low) || (low.length > 2 && name(s).toLowerCase().startsWith(low))).slice(0, 3).forEach(s => out.push(see(s)))
  const m = low.match(/\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b/)
  if (m) {
    const md = `${String(MONTHS.findIndex(x => x.toLowerCase() === m[1]) + 1).padStart(2, '0')}-${m[2].padStart(2, '0')}`, year = [...new Set(known.dates.map(d => d.slice(0, 4)))].reverse().find(y => known.dates[0] <= `${y}-${md}` && `${y}-${md}` <= known.dates.at(-1))
    if (year) out.push(rebase(known.dates.findLastIndex(d => d <= `${year}-${md}`)))
    else if (!known.dates.length) out.push([`Compare everything since ${m[0]}`, 'Markets', () => set({ view: 'markets' })])
  }
  if (!out.length && /^\^?[a-z][a-z.\-]{0,6}$|^\d{3,6}\.[a-z]{1,3}$/i.test(t)) out.push(see(t.toUpperCase()))
  if (t.length > 2) out.push([`Ask: ${t}`, 'Hermes', () => send(t)], [`Search filings for “${t}”`, 'Filings', () => set({ view: 'filings', find: t })])
  // "nov 18" is a day; a sentence that mentions one is a question.
  return /\s/.test(t) && !(m && low.replace(m[0], '').replace(/^\s*(since|from)\s*$/, '').trim() === '') ? out.sort((a, b) => (b[1] === 'Hermes') - (a[1] === 'Hermes')) : out
}
function Command({ watchlist, input }) {
  useEffect(() => { // names and dates for what is typed, whichever page is open
    if (!known.dates.length) ask('markets', { symbols: watchlist }).then(d => { if (!known.dates.length) known = d }, () => {})
  }, [])
  const [text, setText] = useState(''), [on, setOn] = useState(false), [at, setAt] = useState(0), options = on ? parse(text, watchlist) : []
  const go = o => { if (o) { setText(''); input.current.blur(); o[2]() } }
  const step = by => setAt((at + by + options.length) % (options.length || 1))
  return h('div', { className: 'cmd' }, h('input', { ref: input, value: text, placeholder: 'Ticker, date, SQL or a question', 'aria-label': 'Ticker, date, SQL or a question', spellCheck: false, autoComplete: 'off', onFocus: () => { setOn(true); setAt(0) }, onBlur: () => setOn(false), onChange: e => { setText(e.target.value); setAt(0) },
    onKeyDown: e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); step(e.key === 'ArrowDown' ? 1 : -1) }
      else if (e.key === 'Enter' && !e.nativeEvent.isComposing) go(options[at])
      else if (e.key === 'Escape') { e.stopPropagation(); e.currentTarget.blur() }
    } }), h('kbd', null, '/'),
    options.length > 0 && h('div', { className: 'hints' }, options.map((o, i) => h('button', { key: o[0], tabIndex: -1, className: i === at ? 'sel' : '', onPointerEnter: () => setAt(i), onMouseDown: e => { e.preventDefault(); go(o) } }, h('span', null, o[0]), h('span', null, o[1])))))
}

/* ---------- setup ---------- */
function Setup({ setup, reload, done }) {
  const [email, setEmail] = useState(setup.email), [error, setError] = useState(''), busy = setup.install === 'installing'
  useEffect(() => {
    if (!busy) return
    const timer = setInterval(reload, 3000)
    return () => clearInterval(timer)
  }, [busy])
  const go = async e => {
    e.preventDefault()
    setError('')
    try {
      await ctx.rest('/settings', { method: 'POST', body: { email } })
      if (!setup.ready) await ctx.rest('/install', { method: 'POST' })
      await reload()
      if (setup.ready) done()
    } catch (err) { setError(errorText(err)) }
  }
  return h('form', { className: 'setup', onSubmit: go }, h('h1', null, setup.ready ? 'Which email should the SEC see?' : 'Set up Market Desk'),
    h('p', null, 'The SEC asks everyone who reads filings by program for a contact address. It is sent only to sec.gov. No account or key is needed.'),
    h('input', { type: 'email', required: true, value: email, placeholder: 'you@example.com', 'aria-label': 'Contact email', disabled: busy, onChange: e => setEmail(e.target.value) }),
    !setup.ready && h('p', null, 'The data tools take about 1.1 GB. They are kept apart from Hermes, so they cannot break your setup.'),
    (error || setup.error) && h(Note, { bad: true }, error || setup.error),
    h('div', { className: 'acts' }, h('button', { className: 'btn', disabled: busy }, busy ? 'Installing. This can take a few minutes.' : setup.ready ? 'Save' : 'Install'), setup.ready && setup.email && h('button', { type: 'button', className: 'btn ghost', onClick: done }, 'Cancel')))
}

/* ---------- page ---------- */
function Desk() {
  const now = useDesk(), [setup, setSetup] = useState(null), [error, setError] = useState(''), [editing, setEditing] = useState(false), [crowded, setCrowded] = useState(false)
  const root = useRef(null), input = useRef(null), sink = useRef(null)
  const reload = () => ctx.rest('/status').then(s => { setSetup(s); setError('') }, e => setError(errorText(e)))
  useEffect(() => { void reload() }, [])
  useEffect(() => {
    const check = () => {
      const r = root.current.getBoundingClientRect(), list = r.left > 420
      if (folded === null && list && innerWidth - r.left < 1140) { // too tight for a desk and a chat: fold the list once
        folded = 'folding'
        ctx.runAction?.('view.toggleSidebar')
      } else if (folded === 'folding' && !list) folded = true
      else if (folded === true && list) folded = false // the user wants it back
      fit(root.current)
      setCrowded(r.width < 760 && list)
    }
    const seen = new ResizeObserver(check)
    seen.observe(root.current)
    return () => seen.disconnect()
  }, [now.wide])
  const ready = setup?.ready && setup.email && !editing && !error
  // Desktop sends plain typing to the chat unless a field has the focus. A click on the desk parks it in a hidden one, so
  // 1 to 6 change the page and any other typing lands in the command line.
  const park = () => { if (!/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) && !document.activeElement?.closest('.mkd .ph') && getSelection()?.isCollapsed !== false) sink.current?.focus({ preventScroll: true }) }
  const keys = e => {
    if (e.metaKey || e.ctrlKey || e.altKey) return
    if (VIEWS[e.key - 1]) set({ view: VIEWS[e.key - 1][0] })
    else if (e.key === 'Escape' && now.view === 'company') set({ view: 'markets' })
    else if (e.key.length === 1) {
      input.current?.focus() // the keystroke itself then lands there
      if (e.key !== '/') return
    } else return
    e.preventDefault()
    e.stopPropagation()
  }
  const body = () => {
    if (error) return h('div', { className: 'blank' }, h('h1', null, 'Market Desk is not running'), h('p', null, 'Turn the plugin on for this agent in Hermes Market, then try again.'), h(Note, { bad: true }, error), h('button', { className: 'btn', onClick: reload }, 'Try again'))
    if (!setup) return h(Note, null, 'Opening Market Desk.')
    if (!ready) return h(Setup, { setup, reload, done: () => setEditing(false) })
    const sym = now.sym || setup.watchlist[0], at = now.view === 'company' ? 'markets' : now.view
    return h('div', { className: 'view', key: at }, { board: () => h(BoardView, { setup }), markets: () => h(DeskView, { setup, reload }), filings: () => h(Filings, { sym, doc: now.doc, find: now.find }), evidence: () => h(Evidence), data: () => h(Data, { sql: now.sql }) }[at]())
  }
  return h('div', { className: 'mkd', ref: root, onClick: ready ? park : undefined }, h('style', null, CSS),
    h('input', { ref: sink, className: 'sink', tabIndex: -1, readOnly: true, 'aria-hidden': true, onKeyDown: keys }),
    h('header', null, h('nav', { 'aria-label': 'Market Desk' }, VIEWS.map(([k, n], i) => h('button', { key: k, disabled: !ready, title: `${n} (${i + 1})`, 'aria-current': ready && now.view === k ? 'page' : undefined, onClick: () => set({ view: k }) }, n))),
      ready && h(Command, { watchlist: setup.watchlist, input }),
      ready && crowded && h('button', { className: 'tool', onClick: () => ctx.runAction?.('view.toggleSidebar') }, 'More room'),
      ready && !crowded && h('button', { className: 'tool', onClick: () => set({ wide: !now.wide }) }, now.wide ? 'Wider chat' : 'Wider desk'),
      ready && h('button', { className: 'tool', onClick: () => setEditing(true) }, 'Setup')),
    h('main', null, body()))
}

/* ---------- in the chat ---------- */
/** A number in an answer is a link this plugin's tool wrote: `#/market-desk?s=<board>-<n>`. Desktop gives every link in a
 *  reply `target="_blank"`, so the click is taken here. No other link is touched. */
const SOURCE_LINK = 'a[href^="#/market-desk?s="]'
function onLink(e) {
  const a = e.target instanceof Element && e.target.closest(SOURCE_LINK), [, id, n] = a ? a.getAttribute('href').match(/=([0-9a-f]{10})-(\d+)$/) ?? [] : []
  if (!a) return
  e.preventDefault()
  if (id) ask('board', { id }).then(b => { const s = b.sources[n - 1]; if (s) openSource(s) }, err => host.notify({ kind: 'error', message: errorText(err) }))
}
/** The end of an answer: what its sources leave open, and what to do next. It also styles the answer's source numbers. */
function AnswerCard({ attrs }) {
  const id = /^[0-9a-f]{10}$/.test(attrs.board ?? '') ? attrs.board : '', got = useAsk('board', { id }, !!id)
  if (!id) return null
  return h('div', { className: 'mkd-card' }, h('style', null, CARD_CSS), h(Pane, { got, wait: 'Loading the sources.' }, b => {
    const symbols = [...new Set(b.sources.filter(s => s.kind !== 'query').map(s => s.title.match(/^([A-Z0-9.\-]+) (?:10|20|40|8|6)-/)?.[1]).filter(Boolean))]
    return h(Fragment, null,
      b.unsettled.length > 0 && h(Fragment, null, h('p', null, 'What these sources don\u2019t settle'), h('ul', null, b.unsettled.map((u, i) => h('li', { key: i }, u)))),
      h('div', { className: 'acts' }, symbols.length > 0 && h('button', { className: 'main', onClick: () => draft(`Check for new SEC filings from ${symbols.join(', ')} every weekday at 5pm. Tell me only when one changes the answer to: ${b.question}`) }, 'Watch for changes'),
        h('button', { onClick: () => open({ view: 'evidence', board: b.id }) }, 'See the evidence')))
  }))
}

const CSS = `
.mkd{--accent:#0053fd;--accent-bg:#0053fd14;--up:#1f7a59;--down:#c4264f;--mark:#0053fd24;--quiet:#a2a4ae;--ink:var(--ui-text-primary);--ink2:var(--ui-text-secondary);--ink3:var(--ui-text-tertiary);--line:var(--ui-stroke-secondary);--line2:color-mix(in srgb,var(--ui-text-primary) 20%,transparent);--raise:color-mix(in srgb,var(--ui-text-primary) 6%,transparent);--panel:color-mix(in srgb,var(--ui-text-primary) 2.5%,transparent);--pop:var(--ui-bg-elevated,var(--ui-bg-card));--ground:var(--ui-bg-chrome,var(--ui-bg-card));container-type:size;height:100%;display:grid;grid-template-rows:52px minmax(0,1fr);color:var(--ink);font-size:13px;line-height:1.5;overflow:hidden;outline:0}
.dark .mkd{--accent:#4a84fe;--accent-bg:#4a84fe1f;--up:#55a583;--down:#e75e78;--mark:#4a84fe38;--quiet:#5c5c66}
.mkd *{box-sizing:border-box;scrollbar-width:thin;scrollbar-color:var(--line2) transparent}
.mkd button{font:inherit;color:inherit;background:none;border:0;padding:0;text-align:left;cursor:pointer}.mkd button:disabled{cursor:default}.mkd nav button:disabled,.mkd .btn:disabled{opacity:.5}
.mkd input,.mkd textarea,.mkd select{font:inherit;color:inherit;background:var(--panel);border:1px solid var(--line2);border-radius:7px;outline:0}.mkd input:focus,.mkd textarea:focus{border-color:var(--accent)}.mkd ::placeholder{color:var(--ink3);opacity:1}
.mkd :is(button,a):focus-visible{outline:2px solid var(--accent);outline-offset:2px;border-radius:4px}
.mkd :is(h1,h2,p){margin:0}.mkd h1{font-weight:600;font-stretch:108%;text-wrap:balance}.mkd h2{font-size:12px;font-weight:600;color:var(--ink2)}.mkd b{font-weight:600}
.mkd .up{color:var(--up)}.mkd .down{color:var(--down)}.mkd .dim,.mkd small{color:var(--ink3)}.mkd small{display:block;font-size:11.5px}.mkd .num{text-align:right;font-variant-numeric:tabular-nums}
.mkd .note{color:var(--ink3);padding:4px 0}.mkd .bad{color:var(--down)}.mkd main>.note,.mkd .view>.note{padding:22px}.mkd .lnk{color:var(--accent);white-space:nowrap}.mkd .lnk:hover{text-decoration:underline}
.mkd .btn{background:var(--accent);color:#fff;border-radius:7px;padding:7px 14px;font-weight:600}.mkd .btn:hover:enabled{filter:brightness(1.1)}.mkd .btn.ghost{background:none;color:var(--ink);box-shadow:inset 0 0 0 1px var(--line2)}.mkd .acts{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.mkd header{display:flex;align-items:center;gap:14px;padding:0 16px;border-bottom:1px solid var(--line);position:relative;z-index:20;min-width:0}
.mkd nav{display:flex;gap:2px;margin-left:-8px}.mkd nav button{padding:6px 11px;border-radius:6px;color:var(--ink2);font-weight:500;white-space:nowrap}.mkd nav button:hover:enabled{background:var(--raise);color:var(--ink)}.mkd nav [aria-current]{background:var(--accent-bg);color:var(--ink)}
.mkd .cmd{flex:1;max-width:560px;min-width:90px;margin-left:auto;position:relative}.mkd .cmd input{width:100%;height:34px;padding:0 40px 0 12px;text-overflow:ellipsis}.mkd kbd{position:absolute;right:9px;top:8px;font:11px/16px var(--font-mono,monospace);color:var(--ink3);border:1px solid var(--line2);border-radius:4px;padding:0 5px}
.mkd .hints{position:absolute;top:40px;right:0;left:0;min-width:min(340px,80cqw);background:var(--pop);border:1px solid var(--line2);border-radius:9px;padding:5px;box-shadow:0 14px 40px #0006}.mkd .hints button{display:flex;width:100%;gap:10px;padding:8px 10px;border-radius:6px;justify-content:space-between}.mkd .hints .sel{background:var(--accent-bg)}.mkd .hints span:last-child{color:var(--ink3);white-space:nowrap}
.mkd .tool{color:var(--ink2);padding:6px 4px;white-space:nowrap}.mkd .tool:hover{color:var(--ink)}
.mkd .sink{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none;padding:0;border:0}.mkd main{position:relative;min-height:0;overflow:hidden}.mkd .view{height:100%;animation:mkd-fade .3s both}@keyframes mkd-fade{from{opacity:0}}
.mkd .desk{height:100%;display:grid;grid-template-rows:auto minmax(200px,1fr) auto}
.mkd .dh{display:flex;align-items:flex-end;gap:16px;padding:18px 22px 6px;min-height:80px}.mkd .dh>div:first-child{min-width:0}.mkd .dh h1{font-size:25px;line-height:1.15;letter-spacing:-.01em}.mkd .dh p{margin-top:3px;color:var(--ink2)}
.mkd .px{margin-left:auto;text-align:right;white-space:nowrap}.mkd .px b{font-size:25px;line-height:1.15;display:block}
.mkd .rng{display:flex;gap:2px;margin-left:auto}.mkd .px+.rng{margin-left:0}.mkd .rng button{padding:4px 9px;border-radius:5px;color:var(--ink2)}.mkd .rng button:hover{color:var(--ink)}.mkd .rng [aria-pressed=true]{background:var(--raise);color:var(--ink);box-shadow:inset 0 0 0 1px var(--line2)}
.mkd .chart{position:relative;min-height:0;cursor:crosshair}.mkd canvas{position:absolute;inset:0;width:100%;height:100%;display:block}
.mkd .lab{position:absolute;right:14px;top:0;width:112px;display:flex;justify-content:space-between;padding:1px 6px;border-radius:4px;font-size:12px;line-height:18px;font-variant-numeric:tabular-nums;will-change:transform}.mkd .lab span{font-weight:500}.mkd .lab:hover,.mkd .lab.hot{background:var(--raise)}
.mkd .ev{position:absolute;top:0;left:0;width:20px;height:20px;margin-left:-10px;display:grid;place-items:center;will-change:transform}.mkd .ev i,.mkd .legend i{display:block;width:8px;height:8px;border:1.5px solid var(--ink2);transition:transform .15s}.mkd .ev:hover i{transform:scale(1.5)}.mkd .report i,.mkd .legend .f{background:var(--accent);border-color:var(--accent)}.mkd .sale i,.mkd .legend .t{border:0;width:0;height:0;border-left:5px solid transparent;border-right:5px solid transparent;border-top:8px solid var(--down)}
.mkd .tip{position:absolute;top:0;left:0;z-index:5;pointer-events:none;background:var(--pop);border:1px solid var(--line2);border-radius:7px;padding:7px 10px;font-size:12px;max-width:270px;opacity:0;transition:opacity .12s;box-shadow:0 8px 24px #0004}.mkd .tip.on{opacity:1}
.mkd .legend{display:flex;gap:16px;color:var(--ink3);font-size:12px;padding:0 22px;height:22px}.mkd .legend span{display:flex;align-items:center;gap:6px}
.mkd .low{display:grid;grid-template-columns:1fr 1fr 1.35fr;border-top:1px solid var(--line);height:252px}.mkd .low>section{display:flex;flex-direction:column;min-width:0;min-height:0;border-left:1px solid var(--line)}.mkd .low>section:first-child{border-left:0}.mkd .sh{display:flex;justify-content:space-between;gap:10px;padding:15px 20px 8px;white-space:nowrap}.mkd .sh h2{overflow:hidden;text-overflow:ellipsis}.mkd .sb{flex:1;min-height:0;overflow:auto;padding:0 20px 12px}
.mkd .mv{display:grid;grid-template-columns:52px 1fr 54px;align-items:center;width:100%;height:23px;border-radius:4px}.mkd .mv:hover{background:var(--raise)}.mkd .mv .t{position:relative;height:9px}.mkd .mv .t i{position:absolute;top:0;bottom:0;border-radius:1px;transition:width .5s,left .5s}.mkd .mv span:last-child{text-align:right;font-variant-numeric:tabular-nums}
.mkd .inline{display:flex;gap:6px;margin-top:8px}.mkd .inline input{flex:1;min-width:0;padding:5px 9px}.mkd .sb>.lnk{margin-top:6px}
.mkd .news button{display:block;width:100%;padding:5px 0;border-bottom:1px solid var(--line);line-height:1.35}.mkd .news button:hover{color:var(--accent)}
.mkd .row{display:grid;gap:10px;padding:5px 0;border-bottom:1px solid var(--line);width:100%;align-items:baseline}.mkd button.row:hover{background:var(--raise)}.mkd .file{grid-template-columns:50px 1fr 40px}.mkd .go{text-align:right;color:var(--accent)}.mkd .trade{grid-template-columns:46px minmax(0,1fr) auto 54px}.mkd .trade span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mkd .curve{width:100%;max-height:190px;display:block}.mkd .curve path{fill:none;stroke:var(--accent);stroke-width:2}.mkd .curve circle{fill:var(--accent)}.mkd .curve text{font-size:10.5px;text-anchor:middle;fill:var(--ink2)}.mkd .curve .dim{fill:var(--ink3)}
.mkd .bars{display:flex;align-items:flex-end;gap:6px;height:142px}.mkd .bars div{flex:1;display:flex;flex-direction:column;justify-content:flex-end;height:100%;text-align:center;font-size:11px;color:var(--ink3);min-width:0;white-space:nowrap}.mkd .bars i{display:block;background:var(--quiet);border-radius:2px 2px 0 0;margin:3px 0 5px;transition:height .5s cubic-bezier(.2,.8,.2,1)}.mkd .bars div:last-child{color:var(--ink)}.mkd .bars div:last-child i{background:var(--accent)}
.mkd .split{display:grid;grid-template-columns:270px minmax(0,1fr);height:100%}.mkd .split.sqlv{grid-template-columns:230px minmax(0,1fr)}.mkd .side{border-right:1px solid var(--line);padding:16px;overflow:auto;display:flex;flex-direction:column;gap:2px;min-height:0}.mkd .side>*{flex:none}.mkd .side h2{margin:12px 0 6px}.mkd .side input[type=search]{width:100%;height:34px;padding:0 10px}
.mkd .item{display:block;width:100%;padding:8px 10px;border-radius:7px;line-height:1.4}.mkd .item:hover{background:var(--raise)}.mkd .item[aria-pressed=true]{background:var(--accent-bg)}.mkd .item code{font:12px var(--font-mono,monospace);background:none;padding:0}
.mkd .drop{border:1px dashed var(--line2);border-radius:8px;padding:13px;color:var(--ink2);font-size:12.5px;cursor:pointer;margin-top:12px}.mkd .drop:hover,.mkd .drop.over{border-color:var(--accent);background:var(--accent-bg)}.mkd .drop input{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}
.mkd .read{overflow:auto;padding:22px 34px 80px;position:relative}.mkd .read>*:not(.quote){max-width:760px;margin-left:auto;margin-right:auto}.mkd .read h1{font-size:22px;line-height:1.25}.mkd .read h1+p{margin:4px auto 18px}.mkd .read h2{padding:14px 0 4px 46px}
.mkd .para{display:grid;grid-template-columns:34px 1fr;gap:12px;padding:9px 10px 9px 0;font-size:14px;line-height:1.62;border-radius:6px;color:var(--ink2)}.mkd .para>span{color:var(--ink3);font:11px/22px var(--font-mono,monospace);text-align:right}.mkd .para p{white-space:pre-line;overflow-wrap:anywhere}.mkd .lit{background:var(--accent-bg);color:var(--ink)}
.mkd mark{color:inherit;border-radius:2px;padding:0 1px;background:linear-gradient(var(--mark),var(--mark)) no-repeat 0 0/100% 100%;animation:mkd-sweep .9s cubic-bezier(.3,.7,.2,1) both}@keyframes mkd-sweep{from{background-size:0 100%}}.mkd .quote{position:absolute;z-index:4;padding:5px 11px;border-radius:6px}
.mkd .graph{position:absolute;inset:0;overflow:auto}.mkd .plane{position:relative}.mkd .plane svg{position:absolute;inset:0}.mkd .plane path{fill:none;stroke:var(--line2);stroke-width:1.2;animation:mkd-fade .5s both;transition:stroke .2s}.mkd .plane .stem{stroke-width:1.4}.mkd .plane .lit{stroke:var(--accent)}.mkd .ring{fill:none;stroke:var(--accent);stroke-width:2;animation:mkd-fade .4s both}.mkd .core{fill:var(--accent)}.mkd .busy{animation:mkd-beat 1.4s ease-in-out infinite}@keyframes mkd-beat{50%{opacity:.35}}
.mkd .spark{fill:var(--accent);animation:mkd-run .7s cubic-bezier(.45,0,.55,1) both}.mkd .spark.back{animation-direction:reverse;animation-name:mkd-back}@keyframes mkd-run{from{offset-distance:0%;opacity:1}99%{opacity:1}to{offset-distance:100%;opacity:0}}@keyframes mkd-back{from{offset-distance:0%;opacity:0}1%{opacity:1}to{offset-distance:100%;opacity:1}}
.mkd .q{position:absolute;font-size:20px;line-height:1.3;font-weight:600;font-stretch:108%;text-wrap:balance}.mkd .narrow .q{font-size:18px}.mkd .wk{position:absolute;width:120px;margin-left:-60px;text-align:center;animation:mkd-fade .4s both;transition:top .5s}.mkd .wk b{display:block}.mkd .wk small{line-height:1.35;overflow-wrap:anywhere;padding:0 8px}
.mkd .card{position:absolute;background:var(--panel);border:1px solid var(--line2);border-radius:9px;padding:11px 13px;overflow:hidden;display:flex;flex-direction:column;animation:mkd-land .55s cubic-bezier(.2,1.3,.4,1) .45s both;transition:left .5s,top .5s,width .5s,height .5s,border-color .15s}@keyframes mkd-land{from{opacity:0;transform:translateX(-22px) scale(.97)}}.mkd .card:hover{border-color:var(--accent)}.mkd .card .c{display:flex;justify-content:space-between;gap:8px;color:var(--ink3);font-size:11.5px;margin-bottom:4px;white-space:nowrap}.mkd .card .c span{overflow:hidden;text-overflow:ellipsis}.mkd .card .c b{color:var(--accent)}
.mkd .card p{line-height:1.42;font-size:12.5px;display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}.mkd .sm .card{padding:8px 13px}.mkd .sm .card p{-webkit-line-clamp:2}.mkd .card table{width:100%;font-size:12px;font-variant-numeric:tabular-nums}.mkd .card td{padding:1px 0;border:0;white-space:nowrap}.mkd .card td+td{text-align:right;padding-left:12px}
.mkd .past{position:absolute;right:16px;top:12px;max-width:220px;height:30px;padding:0 8px;color:var(--ink2);background:var(--pop);font-size:12px}
.mkd .sql{padding:18px 24px;overflow:auto;min-width:0}.mkd .sql textarea{width:100%;height:168px;resize:vertical;border-radius:8px;padding:13px;font:12.5px/1.6 var(--font-mono,monospace);white-space:pre-wrap;overflow-wrap:anywhere}.mkd .sql .acts{margin-top:10px}.mkd .scroll{overflow-x:auto;margin-top:14px}
.mkd table{border-collapse:collapse}.mkd .scroll table{min-width:min(620px,100%)}.mkd th{font-weight:600;color:var(--ink3);text-align:left;font-size:12px}.mkd th,.mkd td{padding:6px 22px 6px 0;border-bottom:1px solid var(--line);white-space:nowrap}.mkd th.num{text-align:right}.mkd .scroll tr{animation:mkd-in .35s both}@keyframes mkd-in{from{opacity:0;transform:translateY(5px)}}
.mkd .blank,.mkd .setup{height:100%;width:min(500px,88%);margin:0 auto;display:grid;align-content:center;justify-items:start;gap:14px}.mkd .blank h1{font-size:23px;line-height:1.2}.mkd .setup h1{font-size:27px;line-height:1.2}.mkd :is(.blank,.setup) p{color:var(--ink2);font-size:14px}.mkd :is(.blank,.setup) .bad{color:var(--down)}.mkd .setup input{width:100%;height:42px;border-radius:8px;padding:0 13px;font-size:15px}
.mkd .board{height:100%;position:relative;display:grid;grid-template-rows:46px minmax(0,1fr);overflow:clip}
.mkd .bbar{display:flex;align-items:center;gap:4px;padding:0 14px;border-bottom:1px solid var(--line);min-width:0}
.mkd .bbar .tabs{display:flex;gap:2px;overflow-x:auto;scrollbar-width:none;min-width:0}
.mkd .bbar .tab{padding:5px 11px;border-radius:6px;color:var(--ink2);font-weight:500;white-space:nowrap}
.mkd .bbar .tab:hover{color:var(--ink)}
.mkd .bbar .tab[aria-current]{background:var(--raise);color:var(--ink);box-shadow:inset 0 0 0 1px var(--line2)}
.mkd .bbar .sp{flex:1}
.mkd .bbar .btn{padding:5px 13px;white-space:nowrap}
.mkd .bscroll{overflow:auto;position:relative;overflow-anchor:none}
.mkd .grid{position:relative;margin:12px}
.mkd .pn{position:absolute;top:0;left:0;background:var(--ground);border:1px solid var(--line);border-radius:9px;display:grid;grid-template-rows:36px minmax(0,1fr);overflow:hidden;transition:transform .28s cubic-bezier(.2,.8,.2,1),width .28s cubic-bezier(.2,.8,.2,1),height .28s cubic-bezier(.2,.8,.2,1),border-color .15s,box-shadow .2s;container-type:size}
.mkd .pn.new{animation:mkd-drop .5s cubic-bezier(.2,.9,.3,1) both}
@keyframes mkd-drop{from{opacity:0;scale:.96}}
.mkd .pn.lift{z-index:9;transition:box-shadow .2s;box-shadow:0 18px 46px #0008;border-color:var(--accent);cursor:grabbing}
.mkd .pn.max{z-index:12;border-radius:0;border-color:transparent}
.mkd .slot{position:absolute;top:0;left:0;border-radius:9px;background:var(--accent-bg);border:1px dashed var(--accent);transition:transform .16s,width .16s,height .16s;display:none}
.mkd .ph{display:flex;align-items:center;gap:9px;padding:0 6px 0 13px;cursor:grab;touch-action:none;user-select:none;min-width:0}
.mkd .ph:focus-visible{outline-offset:-2px;border-radius:9px}
.mkd .ph b{font-weight:600;white-space:nowrap}
.mkd .ph .su{color:var(--ink3);font-size:12px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;flex:0 1 auto;min-width:0}
.mkd .ph .sp{flex:1 1 0}
.mkd .ph select,.mkd .ph .seg button{font-size:12px}
.mkd .ph select{background:none;border:0;color:var(--ink);font-weight:600;padding:3px 2px;border-radius:5px;cursor:pointer;outline-offset:0;field-sizing:content;min-width:44px;flex:0 1 auto;text-overflow:ellipsis}
.mkd .ph select option{background:var(--pop);color:var(--ink)}
.mkd .seg{display:flex;gap:1px;flex:none}
.mkd .seg button{padding:2px 7px;border-radius:5px;color:var(--ink3)}
.mkd .seg button:hover{color:var(--ink)}
.mkd .seg button[aria-pressed=true]{background:var(--raise);color:var(--ink);box-shadow:inset 0 0 0 1px var(--line2)}
.mkd .ic{width:24px;height:24px;display:grid;place-items:center;border-radius:5px;color:var(--ink3);flex:none;opacity:0;transition:opacity .12s}
.mkd .ic svg{width:12px;height:12px;stroke:currentColor;fill:none;stroke-width:1.5}
.mkd .pn:hover .ic,.mkd .pn:focus-within .ic,.mkd .ic.keep{opacity:1}
.mkd .ic:hover{background:var(--raise);color:var(--ink)}
.mkd .ic.keep{color:var(--accent)}
.mkd .pb{position:relative;min-height:0;min-width:0;overflow:auto;border-top:1px solid var(--line)}
.mkd .pb.pad{padding:10px 13px}
.mkd .rz{position:absolute;right:0;bottom:0;width:18px;height:18px;cursor:nwse-resize;touch-action:none;z-index:3}
.mkd .rz::after{content:"";position:absolute;right:4px;bottom:4px;width:7px;height:7px;border-right:1.5px solid var(--ink3);border-bottom:1.5px solid var(--ink3);opacity:0;transition:opacity .15s}
.mkd .pn:hover .rz::after{opacity:1}
.mkd .max .rz{display:none}
.mkd .pb canvas{cursor:crosshair}
.mkd .pn .tip{font-size:11.5px}
.mkd .quoteline{position:absolute;left:14px;top:8px;display:flex;align-items:baseline;gap:9px;pointer-events:none;z-index:2;white-space:nowrap}
.mkd .quoteline b{font-size:21px;font-weight:600;line-height:1.1;font-variant-numeric:tabular-nums}
.mkd .quoteline small{color:var(--ink3);font-size:11.5px}
.mkd .quoteline i{font-style:normal;color:var(--accent)}
@container (max-width:470px){.mkd .quoteline small{display:none}
.mkd .opt{display:none!important}}
.mkd .wr{display:grid;grid-template-columns:minmax(72px,1fr) minmax(24px,1.25fr) 68px 52px;align-items:center;gap:10px;width:100%;padding:0 13px;border-bottom:1px solid var(--line);height:max(34px,calc((100cqh - 38px)/10))}
.mkd .wr:hover{background:var(--raise)}
.mkd .wr[aria-current]{background:var(--accent-bg)}
@container (max-width:310px){.mkd .wr{gap:7px;padding:0 9px;grid-template-columns:minmax(60px,1fr) minmax(0,.6fr) 66px 48px}}
.mkd .wr span:nth-child(n+3){text-align:right;font-variant-numeric:tabular-nums}
.mkd .wr b{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mkd .wr canvas{position:static;width:100%;height:24px;cursor:pointer}
.mkd .heat{display:grid;grid-template-columns:34px repeat(12,1fr);gap:2px;height:calc(100% - 24px);min-height:290px;font-size:10px;color:var(--ink3);text-align:center}
.mkd .heat i{border-radius:1.5px;min-height:0}
.mkd .heat i:hover{outline:1.5px solid var(--ink)}
.mkd .heat span{display:grid;place-items:center;min-height:0;overflow:visible;line-height:1}
.mkd .hf{display:flex;justify-content:space-between;height:24px;align-items:end;font-size:12px;color:var(--ink3);position:sticky;bottom:0}
.mkd .pb input[type=search]{width:100%;height:32px;border-radius:7px;border:1px solid var(--line2);background:var(--bg);padding:0 10px;outline:0}
.mkd .pb input[type=search]:focus{border-color:var(--accent)}
.mkd .sr{display:block;width:100%;padding:8px 0 7px;position:relative}
.mkd .sr:hover p{color:var(--ink)}
.mkd .sr div{display:flex;justify-content:space-between;color:var(--ink3);font-size:11.5px}
.mkd .sr p{margin:1px 0 6px;color:var(--ink2);line-height:1.4;font-size:12.5px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.mkd .sr mark{background:var(--mark);color:inherit;border-radius:2px}
.mkd .sr u{display:block;height:2px;background:var(--line)}
.mkd .sr u::after{content:"";display:block;height:100%;width:var(--s);background:var(--accent);animation:mkd-grow .5s both}
@keyframes mkd-grow{from{width:0}}
.mkd .two{display:grid;grid-template-columns:1fr 1fr;height:100%}
.mkd .two>div{overflow:auto;padding:14px}
.mkd .paper{background:#f4f3ef;color:#1c1c1e;font:11.5px/1.35 Georgia,"Times New Roman",serif}
.mkd .paper h4{margin:0 0 2px;font-size:12.5px;text-align:center}
.mkd .paper p{margin:0 0 10px;text-align:center;font-size:10.5px;color:#5b5b60}
.mkd .paper .r,.mkd .txt .r{display:grid;padding:3px 5px;border-radius:2px;cursor:default}
.mkd .paper .r{grid-template-columns:1fr 74px 74px;border-bottom:1px solid #00000012}
.mkd .paper .r span:nth-child(n+2){text-align:right}
.mkd .paper .r.s{font-weight:700}
.mkd .paper .r.hi{background:#0053fd26}
.mkd .txt{border-left:1px solid var(--line)}
.mkd .txt .r{font:11.5px/1.35 var(--font-mono,monospace);color:var(--ink2);white-space:nowrap;padding:3px 5px}
.mkd .txt .r.hi{background:var(--accent-bg);color:var(--ink)}
@container (max-width:460px){.mkd .two{grid-template-columns:1fr;height:auto}
.mkd .txt{border-left:0;border-top:1px solid var(--line)}}
.mkd .pb .res{margin:0;min-width:100%;font-size:12.5px}
.mkd .pb .res th,.mkd .pb .res td{padding:5px 14px 5px 0}
.mkd .pb .res th:last-child,.mkd .pb .res td:last-child{padding-right:0}
.mkd .hb{display:grid;grid-template-columns:minmax(52px,auto) 1fr 62px;gap:10px;align-items:center;height:26px}
.mkd .hb i{display:block;height:11px;border-radius:2px;animation:mkd-grow .5s both}
.mkd .hb span:last-child{text-align:right;font-variant-numeric:tabular-nums}
.mkd .tr{display:grid;grid-template-columns:minmax(106px,150px) 1fr 44px;gap:10px;align-items:center;height:27px;width:100%;border-radius:4px}
.mkd .tr:hover,.mkd .tr.on{background:var(--raise)}
.mkd .tr span:last-child{text-align:right;font-variant-numeric:tabular-nums;color:var(--ink2)}
.mkd .tr .bar{position:relative;height:11px}
.mkd .tr .bar i{position:absolute;top:0;bottom:0;border-radius:2px;min-width:3px;background:var(--quiet)}
.mkd .tr.t .bar i{background:var(--accent)}
.mkd .ax{position:relative;height:18px;color:var(--ink3);font-size:11px;margin-left:min(160px,calc(106px + 10px));}
.mkd .det{color:var(--ink2);font:11.5px/1.5 var(--font-mono,monospace);white-space:pre-wrap;overflow-wrap:anywhere;border-top:1px solid var(--line);margin-top:8px;padding-top:8px}
.mkd .cl span:first-child{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.mkd .cl{display:grid;grid-template-columns:118px 1fr 22px;gap:10px;align-items:center;height:26px}
.mkd .cl .tk{position:relative;height:14px;border-bottom:1px solid var(--line)}
.mkd .cl .tk i{position:absolute;bottom:0;width:3px;border-radius:1px 1px 0 0;background:var(--accent)}
.mkd .cl span:last-child{text-align:right}
.mkd .lg{display:grid;grid-template-columns:44px 1fr 64px;gap:8px;padding:4px 0;border-top:1px solid var(--line);font-size:12px;color:var(--ink2)}
.mkd .lg span:last-child{text-align:right;font-variant-numeric:tabular-nums}
.mkd .code{font:12px/1.6 var(--font-mono,monospace);background:var(--bg);border-radius:7px;padding:10px 12px;white-space:pre-wrap;overflow-wrap:anywhere;margin:0 0 10px}
.mkd .code em{font-style:normal;color:var(--accent)}
.mkd .pans p{margin:0 0 9px;line-height:1.55;font-size:13.5px}
.mkd .pans .dim{font-size:12px}
.mkd .none{height:100%;display:grid;place-content:center;justify-items:start;gap:10px;color:var(--ink2);padding:16px;max-width:320px;margin:auto}
.mkd .none.big{position:absolute;inset:0;max-width:420px}
.mkd .none h1{margin:0;font-size:23px;line-height:1.2;color:var(--ink);font-weight:600;font-stretch:108%}
.mkd .gal{position:absolute;top:46px;right:0;bottom:0;width:min(350px,100%);background:var(--pop);border-left:1px solid var(--line2);z-index:15;transform:translateX(102%);visibility:hidden;transition:transform .3s cubic-bezier(.2,.8,.2,1),visibility .3s;overflow:auto;padding:14px 16px 30px;box-shadow:-18px 0 40px #0003}
.mkd .gal.on{transform:none;visibility:visible}
.mkd .gal h2{margin:18px 0 4px}
.mkd .gal .g{display:grid;grid-template-columns:1fr auto;gap:0 10px;width:100%;padding:8px 10px;margin:0 -10px;width:calc(100% + 20px);border-radius:7px}
.mkd .gal .g:hover{background:var(--raise)}
.mkd .gal .g small{color:var(--ink3);grid-column:1;line-height:1.4;display:block}
.mkd .gal .g b{font-weight:600}
.mkd .gal .g>span{grid-row:1/3;grid-column:2;align-self:center;color:var(--accent);white-space:nowrap}
.mkd .gal .say{display:flex;gap:7px;margin-top:9px}
.mkd .gal input{flex:1;min-width:0;height:34px;border-radius:7px;border:1px solid var(--line2);background:var(--bg);padding:0 10px;outline:0}
.mkd .gal input:focus{border-color:var(--accent)}
.mkd .toast{position:absolute;left:50%;bottom:18px;transform:translate(-50%,70px);background:var(--pop);border:1px solid var(--line2);border-radius:8px;padding:8px 14px;display:flex;gap:14px;z-index:16;transition:transform .3s cubic-bezier(.2,.8,.2,1);box-shadow:0 10px 30px #0005;white-space:nowrap}
.mkd .toast.on{transform:translate(-50%,0)}
.mkd .toast button{color:var(--accent);font-weight:600}
@media(max-width:820px){.mkd .gal{top:46px}}
.mkd .bbar .tab[aria-current]{border:0}.mkd .bbar input.tab{width:130px;padding:4px 10px}.mkd .bbar .tool{padding:5px 8px}.mkd .pn .pad{padding:10px 13px}.mkd .aside{position:absolute;left:14px;bottom:8px;color:var(--ink3);font-size:11.5px;pointer-events:none}
.mkd .quoteline i{margin:0 8px 0 10px}.mkd .quoteline small{display:inline}.mkd .ph select{height:auto}.mkd .txt .lnk{margin-top:10px;font-family:var(--font-sans,inherit)}.mkd .pans a,.mkd .pb p a{color:var(--accent);font-weight:700;text-decoration:none;background:var(--accent-bg);border-radius:4px;padding:0 4px;font-size:11px}.mkd .pb p{margin:0 0 9px}.mkd .pb p.li{padding-left:14px;position:relative}.mkd .pb p.li::before{content:"\\2022";position:absolute;left:3px;color:var(--ink3)}
.mkd .pb>.lnk{margin-top:8px}.mkd .hb>span:nth-child(2){min-width:0}.mkd .log{margin-top:12px}.mkd .code{background:var(--raise)}.mkd .paper .r span:nth-child(n+2){white-space:nowrap}.mkd .txt .r{white-space:pre-wrap}.mkd .heat i{display:block}.mkd .gal .g:hover{background:var(--raise)}.mkd .bscroll>.none.big{display:grid}
.mkd .pn canvas.map{position:absolute;inset:0 6px 30px 8px;width:calc(100% - 14px);height:calc(100% - 30px)}.mkd .mf{position:absolute;left:12px;right:10px;bottom:5px;height:22px;display:flex;align-items:center;gap:12px;color:var(--ink3);font-size:11.5px;white-space:nowrap}.mkd .mf .lnk{margin:0}.mkd .key{display:flex;gap:1px}.mkd .key i{color:#fff;font-size:10px;line-height:18px;font-weight:500;font-style:normal;min-width:38px;text-align:center}
@container (max-width:460px){.mkd .mf>span:first-child{display:none}.mkd .key i{min-width:28px}}
@container (max-width:1000px){.mkd .bars div{white-space:normal;line-height:1.25}}
@container (max-width:808px){.mkd header{gap:8px;padding:0 12px}.mkd nav button{padding:6px 8px}.mkd .low{grid-template-columns:1fr 1.3fr;overflow:auto;grid-auto-rows:252px}.mkd .low>section:nth-child(2){order:3;grid-column:1/-1;border-left:0;border-top:1px solid var(--line)}.mkd .split,.mkd .split.sqlv{grid-template-columns:200px minmax(0,1fr)}.mkd .read{padding:18px 18px 60px}}
@container (max-width:640px){.mkd nav button{padding:6px 5px}.mkd kbd{display:none}.mkd .cmd input{padding-right:10px}}
@container (max-height:640px){.mkd .low{height:204px}.mkd .bars{height:106px}}
@media (prefers-reduced-motion:reduce){.mkd *{animation:none!important;transition:none!important}.mkd .spark{display:none}}
`
const CARD_CSS = `
a[href^="#/market-desk?"]{display:inline-block;font-size:11px;line-height:16px;min-width:17px;padding:0 4px;text-align:center;border-radius:4px;background:#0053fd14;color:#0053fd;font-weight:700;margin:0 1px;vertical-align:1px;text-decoration:none}.dark a[href^="#/market-desk?"]{background:#4a84fe1f;color:#4a84fe}a[href^="#/market-desk?"]:hover{background:#0053fd;color:#fff}.dark a[href^="#/market-desk?"]:hover{background:#4a84fe}
.mkd-card{border-top:1px solid var(--ui-stroke-secondary);padding-top:9px;margin:10px 0 6px;font-size:13px;line-height:1.5;color:var(--ui-text-secondary)}.mkd-card p{margin:0}.mkd-card ul{margin:3px 0 0;padding-left:17px;list-style:disc}.mkd-card .bad{color:var(--ui-red)}
.mkd-card .acts{display:flex;gap:8px;flex-wrap:wrap;margin-top:12px}.mkd-card button{font:inherit;font-weight:600;color:var(--ui-text-primary);background:none;border:0;border-radius:7px;padding:6px 14px;cursor:pointer;box-shadow:inset 0 0 0 1px color-mix(in srgb,var(--ui-text-primary) 20%,transparent)}.mkd-card button:hover{background:color-mix(in srgb,var(--ui-text-primary) 6%,transparent)}.mkd-card .main,.mkd-card .main:hover{background:#0053fd;color:#fff;box-shadow:none}.dark .mkd-card .main{background:#4a84fe}
`

const TOOLS = new Set(['market_data', 'market_search', 'market_sql', 'market_add_file', 'market_cite', 'market_board'])

export default {
  id: ID,
  name: 'Market Desk',
  description: 'Prices, SEC filings and your own files beside the chat. Every number in an answer opens where it came from.',
  register(context) {
    ctx = context
    try { state.trace = ctx.storage?.get?.('trace', null) ?? null } catch { /* nothing kept */ }
    const onTool = done => event => {
      const name = event?.payload?.name
      if (!name) return
      clock(event, done)
      if (name === 'market_board') { if (done) set({ tick: state.tick + 1, ...(event.payload.args?.action === 'add' ? { view: 'board' } : {}) }) }
      else if (TOOLS.has(name)) watchTool(event, done)
    }
    ctx.onEvent('message.start', begin)
    ctx.onEvent('tool.start', onTool(false))
    ctx.onEvent('tool.complete', onTool(true))
    ctx.onEvent('message.complete', event => {
      finish(event) // a turn that ended without citing: keep what it found, stop the motion
      if (state.run && !state.run.done && state.run.sid === (event.session_id ?? '')) set({ run: { ...state.run, done: true } })
    })
    document.addEventListener('click', onLink)
    ctx.onDispose(() => {
      document.removeEventListener('click', onLink)
      closeDesk?.()
      listeners.clear()
    })
    ctx.registerMany([
      { id: 'open', area: PALETTE_AREA, data: { id: 'market-desk.open', label: 'Open Market Desk', keywords: ['market', 'stocks', 'finance', 'sec', 'filings', 'terminal', 'prices'], run: () => open() } },
      { id: 'answer', area: TRANSCRIPT_DIRECTIVE_AREA, data: { name: ID, render: props => h(AnswerCard, props) } },
      { id: 'question', area: COMPOSER_AREAS.middleware, data: { handler: sent => { lastAsk = String(sent?.text ?? '').trim(); askedAt = performance.now(); return sent } } } // reads the question so Evidence can show it
    ])
  }
}
