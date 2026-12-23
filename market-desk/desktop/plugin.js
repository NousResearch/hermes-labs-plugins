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
const VIEWS = [['markets', 'Markets'], ['company', 'Company'], ['filings', 'Filings'], ['evidence', 'Evidence'], ['data', 'Data']]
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
let state = { view: 'markets', sym: '', range: 1e9, since: null, find: '', doc: null, board: null, run: null, sql: EXAMPLES[0][1], tick: 0, floor: 544, wide: true }
let known = { dates: [], names: {} } // what the chart last loaded, for the command line
let lastAsk = ''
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
  set({ run, tick: done ? state.tick + 1 : state.tick, board: run.board, ...(fresh && closeDesk ? { view: 'evidence' } : {}) })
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
  const rebase = i => [`Compare everything since ${day(known.dates[i])}`, 'Markets', () => set({ view: 'markets', since: known.dates[i], ...(i < known.dates.length - 1 - state.range ? { range: 1e9 } : {}) })]
  if (!t) return [...watchlist.slice(0, 2).map(s => [`Open ${name(s)}`, s, () => openCompany(s)]), [SAMPLE, 'Ask Hermes', () => send(SAMPLE)], ...(known.dates.length > 30 ? [rebase(known.dates.length - 25)] : [])]
  if (/^(select|with|from)\s/i.test(t)) return [['Run this query', 'Data', () => set({ view: 'data', sql: t })]]
  watchlist.filter(s => s.toLowerCase().startsWith(low) || (low.length > 2 && name(s).toLowerCase().startsWith(low))).slice(0, 3).forEach(s => out.push([`Open ${name(s)}`, s, () => openCompany(s)]))
  const m = low.match(/\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})\b/)
  if (m) {
    const md = `${String(MONTHS.findIndex(x => x.toLowerCase() === m[1]) + 1).padStart(2, '0')}-${m[2].padStart(2, '0')}`, year = [...new Set(known.dates.map(d => d.slice(0, 4)))].reverse().find(y => known.dates[0] <= `${y}-${md}` && `${y}-${md}` <= known.dates.at(-1))
    if (year) out.push(rebase(known.dates.findLastIndex(d => d <= `${year}-${md}`)))
  }
  if (!out.length && /^\^?[a-z][a-z.\-]{0,6}$|^\d{3,6}\.[a-z]{1,3}$/i.test(t)) out.push([`Open ${t.toUpperCase()}`, 'Company', () => openCompany(t.toUpperCase())])
  if (t.length > 2) out.push([`Ask: ${t}`, 'Hermes', () => send(t)], [`Search filings for “${t}”`, 'Filings', () => set({ view: 'filings', find: t })])
  // "nov 18" is a day; a sentence that mentions one is a question.
  return /\s/.test(t) && !(m && low.replace(m[0], '').replace(/^\s*(since|from)\s*$/, '').trim() === '') ? out.sort((a, b) => (b[1] === 'Hermes') - (a[1] === 'Hermes')) : out
}
function Command({ watchlist, input }) {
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
  // 1 to 5 change the page and any other typing lands in the command line.
  const park = () => { if (!/INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName) && getSelection()?.isCollapsed !== false) sink.current?.focus({ preventScroll: true }) }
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
    return h('div', { className: 'view', key: at }, { markets: () => h(DeskView, { setup, reload }), filings: () => h(Filings, { sym, doc: now.doc, find: now.find }), evidence: () => h(Evidence), data: () => h(Data, { sql: now.sql }) }[at]())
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
.mkd{--accent:#0053fd;--accent-bg:#0053fd14;--up:#1f7a59;--down:#c4264f;--mark:#0053fd24;--quiet:#a2a4ae;--ink:var(--ui-text-primary);--ink2:var(--ui-text-secondary);--ink3:var(--ui-text-tertiary);--line:var(--ui-stroke-secondary);--line2:color-mix(in srgb,var(--ui-text-primary) 20%,transparent);--raise:color-mix(in srgb,var(--ui-text-primary) 6%,transparent);--panel:color-mix(in srgb,var(--ui-text-primary) 2.5%,transparent);--pop:var(--ui-bg-elevated,var(--ui-bg-card));container-type:size;height:100%;display:grid;grid-template-rows:52px minmax(0,1fr);color:var(--ink);font-size:13px;line-height:1.5;overflow:hidden;outline:0}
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

const TOOLS = new Set(['market_data', 'market_search', 'market_sql', 'market_add_file', 'market_cite'])

export default {
  id: ID,
  name: 'Market Desk',
  description: 'Prices, SEC filings and your own files beside the chat. Every number in an answer opens where it came from.',
  register(context) {
    ctx = context
    ctx.onEvent('tool.start', event => { if (TOOLS.has(event?.payload?.name)) watchTool(event, false) })
    ctx.onEvent('tool.complete', event => { if (TOOLS.has(event?.payload?.name)) watchTool(event, true) })
    ctx.onEvent('message.complete', event => { // a turn that ended without citing: keep what it found, stop the motion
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
      { id: 'question', area: COMPOSER_AREAS.middleware, data: { handler: sent => { lastAsk = String(sent?.text ?? '').trim(); return sent } } } // reads the question so Evidence can show it
    ])
  }
}
