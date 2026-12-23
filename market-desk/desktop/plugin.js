/**
 * Market Desk for Hermes Desktop: a page docked beside the chat. The chat is the analyst; this shows what it read.
 *
 * - `::market-desk{board="id"}` in a reply draws the numbered sources. Each one opens the exact passage or query here.
 * - Data comes from this plugin's backend through `ctx.rest`, so it works the same with a remote Hermes.
 * - Plain JavaScript on purpose: Desktop loads this file as it is, with no build step.
 */
import { host, PALETTE_AREA, TRANSCRIPT_DIRECTIVE_AREA } from '@hermes/plugin-sdk'
import { createElement as h, Fragment, useEffect, useRef, useState, useSyncExternalStore } from 'react'

const ID = 'market-desk'
const VIEWS = [['markets', 'Markets'], ['company', 'Company'], ['filings', 'Filings'], ['evidence', 'Evidence'], ['data', 'Data']]
const MONTHS = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split(' ')
const REPORTS = ['10-K', '10-Q', '20-F', '40-F']
const EXAMPLES = [
  ['Move since a date', "select symbol, round(100 * (max_by(close, date) / min_by(close, date) - 1), 1) as pct\nfrom prices\nwhere date >= current_date - 30 and symbol not like '^%'\ngroup by symbol order by pct"],
  ['Worst days', "select symbol, date, round(close, 2) as close,\n  round(100 * (close / lag(close) over (partition by symbol order by date) - 1), 1) as pct\nfrom prices where symbol not like '^%'\nqualify pct is not null\norder by pct limit 12"],
  ['Gross margin by quarter', "select symbol, period,\n  round(max(value) filter (line = 'Total Revenue') / 1e9, 1) as revenue_bn,\n  round(100 * max(value) filter (line = 'Gross Profit') / max(value) filter (line = 'Total Revenue'), 1) as gross_margin\nfrom financials where period like 'Q%'\ngroup by all having revenue_bn is not null\norder by symbol, right(period, 4) desc, period desc"],
  ['Insider sales', "select symbol, name, sum(shares)::bigint as shares, round(sum(shares * price))::bigint as proceeds\nfrom insiders where type = 'Sale'\ngroup by all order by proceeds desc"]
]

/* ---------- state shared by the page, the chat card and the palette ---------- */
let state = { view: 'markets', sym: '', doc: null, board: null, sql: EXAMPLES[0][1], tick: 0, activity: '' }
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

function open(patch = {}) {
  set(patch)
  if (typeof host.openWorkspace !== 'function') {
    host.notify({ kind: 'warning', message: 'Update Hermes Desktop to open Market Desk.' })
    return
  }
  closeDesk = host.openWorkspace(ID, {
    title: 'Market Desk',
    minWidth: '34rem',
    dock: { pane: 'workspace', pos: 'left' },
    onClose: () => { closeDesk = null },
    render: () => h(Desk)
  })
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
const Section = ({ title, side, children }) => h('section', null, h('header', null, h('h2', null, title), side && h('span', { className: 'dim' }, side)), h('div', null, children))

/* ---------- the chart: one canvas for the whole list or a single company ---------- */
const L = 14, T = 12
function nice(a, b, n) {
  const s = (b - a) / n || 1, p = 10 ** Math.floor(Math.log10(s)), m = [1, 2, 2.5, 5, 10].find(x => x * p >= s) * p, out = []
  for (let v = Math.ceil(a / m) * m; v <= b; v += m) out.push(v)
  return out
}
function Chart({ dates, series, currency, from, base, events, onBase, onOpen }) {
  const box = useRef(null), canvas = useRef(null), now = useRef({ lines: {}, dom: null, from }), draw = useRef(() => {})
  const [size, setSize] = useState([0, 0])
  const [hover, setHover] = useState(null)
  const names = Object.keys(series), one = names.length === 1, last = dates.length - 1, right = one ? 58 : 122, foot = one && events?.length ? 58 : 24
  const [W, H] = size
  useEffect(() => {
    const seen = new ResizeObserver(([e]) => setSize([e.contentRect.width, e.contentRect.height]))
    seen.observe(box.current)
    return () => seen.disconnect()
  }, [])
  const target = {}
  let lo = Infinity, hi = -Infinity
  for (const s of names) {
    const start = series[s][base] ?? series[s].find(v => v != null)
    target[s] = series[s].map(v => (v == null ? null : 100 * (v / start - 1)))
    for (let i = from; i <= last; i++) if (target[s][i] != null) { lo = Math.min(lo, target[s][i]); hi = Math.max(hi, target[s][i]) }
  }
  const pad = (hi - lo) * 0.07 || 1, dom = [lo - pad, hi + pad]
  const x = (i, f = from) => L + ((i - f) / Math.max(1, last - f)) * (W - L - right)
  const y = (v, d = dom) => T + ((d[1] - v) / (d[1] - d[0])) * (H - T - foot)
  const hot = hover?.name

  draw.current = () => {
    const g = canvas.current?.getContext('2d')
    if (!g || !W) return
    const css = getComputedStyle(box.current), c = n => css.getPropertyValue(n).trim(), n = now.current, d = n.dom ?? dom
    const q = Math.min(2, devicePixelRatio || 1)
    if (canvas.current.width !== Math.round(W * q) || canvas.current.height !== Math.round(H * q)) { canvas.current.width = Math.round(W * q); canvas.current.height = Math.round(H * q) }
    g.setTransform(q, 0, 0, q, 0, 0)
    g.clearRect(0, 0, W, H)
    g.font = `11px ${css.fontFamily}`
    g.textBaseline = 'middle'
    const start = one ? series[names[0]][base] ?? series[names[0]].find(v => v != null) : 0
    const lines = one ? nice(start * (1 + d[0] / 100), start * (1 + d[1] / 100), 7).map(p => [100 * (p / start - 1), money(p, currency === 'USD' ? currency : '', p < 10 ? 2 : 0)]) : nice(d[0], d[1], 5).map(v => [v, pct(v, 0) || '0%'])
    for (const [v, text] of lines) {
      g.strokeStyle = c('--ui-stroke-secondary')
      g.lineWidth = !one && Math.abs(v) < 1e-6 ? 1.6 : 0.7
      g.beginPath(); g.moveTo(L, y(v, d)); g.lineTo(W - right, y(v, d)); g.stroke()
      g.fillStyle = c('--ui-text-tertiary')
      g.textAlign = 'left'
      g.fillText(text, one ? W - right + 8 : L, one ? y(v, d) : y(v, d) - 8)
    }
    g.textAlign = 'center'
    let used = -99
    for (let i = Math.ceil(n.from) + 1; i <= last; i++) {
      const at = x(i, n.from)
      if (dates[i].slice(5, 7) !== dates[i - 1].slice(5, 7) && at - used > 50 && at < W - right - 10) { g.fillText(MONTHS[+dates[i].slice(5, 7) - 1], at, H - foot + 13); used = at }
    }
    g.save()
    g.beginPath(); g.rect(L, 0, W - L - right + 2, H - foot + 4); g.clip()
    g.lineJoin = 'round'
    for (const s of [...names].sort((a, b) => (a === hot) - (b === hot))) {
      const lit = one || s === hot
      g.strokeStyle = lit ? c('--ui-accent') : c('--ui-text-tertiary')
      g.globalAlpha = lit ? 1 : hot ? 0.35 : 0.75
      g.lineWidth = lit ? 2.1 : 1.3
      g.beginPath()
      let pen = false
      const line = n.lines[s] ?? target[s]
      for (let i = Math.floor(n.from); i <= last; i++) {
        if (line[i] == null) { pen = false; continue }
        pen ? g.lineTo(x(i, n.from), y(line[i], d)) : g.moveTo(x(i, n.from), y(line[i], d))
        pen = true
      }
      g.stroke()
    }
    g.globalAlpha = 1
    const rule = (i, dash) => { g.strokeStyle = dash ? c('--ui-accent') : c('--ui-text-tertiary'); g.lineWidth = 1; g.setLineDash(dash ? [3, 4] : []); g.beginPath(); g.moveTo(x(i, n.from), T); g.lineTo(x(i, n.from), H); g.stroke(); g.setLineDash([]) }
    if (!one && base > from) rule(base, true)
    if (hover) rule(hover.i, false)
    g.restore()
  }
  // Lines glide to a new starting day or range; a new set of companies is drawn at once.
  useEffect(() => {
    const n = now.current, same = n.dom && names.every(s => n.lines[s]?.length === target[s].length)
    if (!same || still()) { n.lines = target; n.dom = dom; n.from = from; draw.current(); return }
    const was = { lines: n.lines, dom: n.dom, from: n.from }, t0 = performance.now()
    let frame = requestAnimationFrame(function step(t) {
      const k = Math.min(1, Math.max(0, (t - t0) / 420)), e = 1 - (1 - k) ** 3, mix = (a, b) => (a == null || b == null ? b : a + (b - a) * e)
      n.lines = Object.fromEntries(names.map(s => [s, target[s].map((v, i) => mix(was.lines[s][i], v))]))
      n.dom = [mix(was.dom[0], dom[0]), mix(was.dom[1], dom[1])]
      n.from = mix(was.from, from)
      draw.current()
      if (k < 1) frame = requestAnimationFrame(step)
    })
    return () => cancelAnimationFrame(frame)
  }, [series, from, base])
  useEffect(() => { draw.current() }, [W, H, hover])
  useEffect(() => { // the theme can change under an open page
    const seen = new MutationObserver(() => draw.current())
    seen.observe(document.documentElement, { attributes: true, attributeFilter: ['class', 'style', 'data-theme'] })
    return () => seen.disconnect()
  }, [])

  const at = hover?.i ?? last
  const labels = one ? [] : names.filter(s => target[s][at] != null).map(s => ({ s, v: target[s][at], y: y(target[s][at]) })).sort((a, b) => a.y - b.y)
  labels.forEach((l, i) => { if (i) l.y = Math.max(l.y, labels[i - 1].y + 18) })
  for (let i = labels.length - 1, floor = H - foot + 6; i >= 0; i--) { labels[i].y = Math.min(labels[i].y, floor); floor = labels[i].y - 18 }
  const move = e => {
    if (e.target.closest('button')) return
    const r = box.current.getBoundingClientRect(), px = e.clientX - r.left, py = e.clientY - r.top
    if (px > W - right) return setHover(null)
    const i = Math.max(from, Math.min(last, Math.round(from + ((px - L) / (W - L - right)) * (last - from))))
    let name = null, best = 16
    if (!one) for (const s of names) { const gap = Math.abs(y(target[s][i] ?? 1e9) - py); if (gap < best) { best = gap; name = s } }
    setHover({ i, name })
  }
  const price = one ? series[names[0]] : null
  return h('div', {
    className: 'chart', ref: box, onPointerMove: move, onPointerLeave: () => setHover(null),
    onClick: e => { if (!one && hover && !e.target.closest('button')) hover.name ? onOpen(hover.name) : onBase(hover.i) }
  },
    h('canvas', { ref: canvas, role: 'img', 'aria-label': one ? `${names[0]} price, ${dayYear(dates[from])} to ${dayYear(dates[last])}` : `Change since ${dayYear(dates[base])}: ${labels.map(l => `${l.s} ${pct(l.v)}`).join(', ')}` }),
    W > 0 && labels.map(l => h('button', { key: l.s, className: `lab${l.s === hot ? ' hot' : ''}`, style: { transform: `translateY(${l.y - 9}px)` }, onClick: () => onOpen(l.s), onPointerEnter: () => setHover({ i: last, name: l.s }) },
      h('b', null, l.s), h('span', { className: tone(l.v) }, pct(l.v)))),
    W > 0 && (events ?? []).filter(e => e.i >= from).map(e => h('button', { key: e.key, className: `ev ${e.kind}`, title: e.text, 'aria-label': e.text, style: { transform: `translate(${x(e.i) - 10}px, ${H - (e.kind === 'sale' ? 20 : 38)}px)` }, onClick: e.go }, h('i'))),
    hover && h('div', { className: 'tip', style: { transform: `translate(${Math.max(4, Math.min(W - 190, x(hover.i) - 80))}px, 2px)` } },
      one ? h(Fragment, null, h('b', null, price[hover.i] == null ? '' : money(price[hover.i], currency)), ' ', dayYear(dates[hover.i]))
        : h(Fragment, null, h('b', null, dayYear(dates[hover.i])), h('span', { className: 'dim' }, hot ? `Click to open ${hot}` : 'Click to compare from here'))))
}

const RANGES = [['1M', 21], ['3M', 63], ['1Y', 1e9]]
const Ranges = ({ range, onRange, children }) => h('div', { className: 'rng' }, children,
  RANGES.map(([n, k]) => h('button', { key: n, 'aria-pressed': range === k, onClick: () => onRange(k) }, n)))
const fromOf = (dates, range) => Math.max(0, dates.length - 1 - range)

/* ---------- Markets ---------- */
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
function Markets({ setup, reload }) {
  const got = useAsk('markets', { symbols: setup.watchlist })
  const first = setup.watchlist.find(s => !s.startsWith('^')) ?? ''
  const news = useAsk('news', { symbol: first })
  const [range, setRange] = useState(1e9)
  const [since, setSince] = useState(null)
  if (got.error) return h('div', { className: 'blank' }, h('h1', null, 'Prices did not load'), h(Note, { bad: true }, got.error), h('div', { className: 'acts' }, h('button', { className: 'btn', onClick: () => set({ tick: state.tick + 1 }) }, 'Try again'), h(EditList, { setup, reload })))
  return h(Pane, { got, wait: 'Loading a year of prices. The first time takes a little longer.' }, data => {
    const from = fromOf(data.dates, range), base = Math.max(from, since ? data.dates.indexOf(since) : from), last = data.dates.length - 1
    const moves = Object.entries(data.series).map(([s, v]) => [s, 100 * (v[last] / v[last - 1] - 1)]).sort((a, b) => a[1] - b[1])
    const top = Math.max(0.01, ...moves.map(m => Math.abs(m[1])))
    return h('div', { className: 'desk' },
      h('div', { className: 'head' },
        h('div', null, h('h1', null, base > from ? `Since ${day(data.dates[base])}` : { 21: 'The last month', 63: 'The last three months' }[range] ?? 'The last year'),
          h('p', null, base > from ? 'Click another day to compare from there.' : 'Click any day to compare everything from that day.')),
        h(Ranges, { range, onRange: k => { setRange(k); setSince(null) } }, base > from && h('button', { onClick: () => setSince(null) }, 'Reset'))),
      h(Chart, { dates: data.dates, series: data.series, from, base, onBase: i => setSince(data.dates[i]), onOpen: s => set({ view: 'company', sym: s }) }),
      h('div', { className: 'low' },
        h(Section, { title: 'Last session', side: day(data.dates[last]) },
          h(EditList, { setup, reload }),
          data.missing.length > 0 && h(Note, null, `No prices for ${data.missing.join(', ')}.`),
          moves.map(([s, v]) => h('button', { key: s, className: 'mv', onClick: () => set({ view: 'company', sym: s }) }, h('b', null, s),
            h('span', { className: 'bar' }, h('i', { className: tone(v), style: { width: `${(Math.abs(v) / top) * 50}%`, left: v < 0 ? `${50 - (Math.abs(v) / top) * 50}%` : '50%' } })), h('span', { className: tone(v) }, pct(v))))),
        h(Section, { title: 'Treasury yields', side: day(data.yields[0]?.date) }, h(Curve, { points: data.yields })),
        h(Section, { title: `${first} headlines`, side: 'Yahoo Finance' }, h(Pane, { got: news, wait: 'Loading headlines.' }, rows => rows.length ? rows.slice(0, 10).map((r, i) => h('button', { key: i, className: 'item', onClick: link(r.url) }, r.title, h('small', null, `${day(r.published)}, ${r.source}`))) : h(Note, null, 'No headlines right now.')))))
  })
}
function Curve({ points }) {
  if (points.length < 2) return h(Note, null, 'No yields right now.')
  const w = 240, tall = 130, rates = points.map(p => p.rate), lo = Math.min(...rates), span = Math.max(0.2, Math.max(...rates) - lo)
  const x = i => 22 + (i * (w - 44)) / (points.length - 1), y = v => tall - 34 - ((v - lo) / span) * (tall - 66)
  return h('svg', { viewBox: `0 0 ${w} ${tall}`, className: 'curve', role: 'img', 'aria-label': points.map(p => `${p.term} ${p.rate.toFixed(2)}%`).join(', ') },
    h('path', { d: `M${points.map((p, i) => `${x(i)} ${y(p.rate)}`).join('L')}` }),
    points.map((p, i) => h('g', { key: p.term }, h('circle', { cx: x(i), cy: y(p.rate), r: 2.8 }), h('text', { x: x(i), y: y(p.rate) - 10 }, p.rate.toFixed(2)), h('text', { x: x(i), y: tall - 8, className: 'dim' }, p.term))))
}

/* ---------- Company ---------- */
const openDoc = (doc, symbol, extra = {}) => open({ view: 'filings', doc: { doc, symbol, ...extra }, ...(symbol ? { sym: symbol } : {}) })
function Company({ sym }) {
  const got = useAsk('markets', { symbols: [sym] }), sec = useAsk('company', { symbol: sym })
  const [range, setRange] = useState(1e9)
  const facts = sec.data ?? { errors: {} }
  const trades = (facts.insiders ?? []).filter(r => r.type === 'Sale' || r.type === 'Purchase')
  return h('div', { className: 'desk' }, h(Pane, { got, wait: `Loading ${sym}.` }, data => {
    const line = data.series[sym]
    if (!line) return h(Note, { bad: true }, `No prices for ${sym}. Check the ticker.`)
    const last = line.length - 1, move = 100 * (line[last] / line[last - 1] - 1), from = fromOf(data.dates, range), events = [], taken = new Set()
    // A company often files its report and an 8-K on one day: the report takes the marker.
    for (const f of [...(facts.filings ?? [])].sort((a, b) => REPORTS.includes(b.form) - REPORTS.includes(a.form))) {
      const i = data.dates.indexOf(f.filed)
      if (i < 0 || taken.has(i)) continue
      taken.add(i)
      events.push({ key: f.accession, i, kind: REPORTS.includes(f.form) ? 'report' : 'event', text: `${f.form} filed ${day(f.filed)}. Click to read.`, go: () => openDoc(f.accession, sym) })
    }
    const byDay = Map.groupBy ? Map.groupBy(trades.filter(r => r.type === 'Sale'), r => r.date) : new Map()
    for (const [d, rows] of byDay) {
      const i = data.dates.indexOf(d), total = rows.reduce((a, r) => a + (r.shares ?? 0) * (r.price ?? 0), 0)
      if (i >= 0) events.push({ key: `s${d}`, i, kind: 'sale', text: `${rows[0].name} sold $${(total / 1e6).toFixed(2)}M on ${day(d)}`, go: () => set({ view: 'data', sql: `select * from insiders where symbol = '${sym}' order by date desc` }) })
    }
    return h(Fragment, null,
      h('div', { className: 'head' }, h('div', null, h('h1', null, sym), h('p', null, `Close of ${dayYear(data.dates[last])}`)),
        h('div', { className: 'px' }, h('b', null, money(line[last], data.currency[sym])), h('span', { className: tone(move) }, `${pct(move)} on the day`)), h(Ranges, { range, onRange: setRange })),
      h(Chart, { dates: data.dates, series: data.series, currency: data.currency[sym], from, base: from, events }),
      events.length > 0 && h('div', { className: 'legend' }, h('span', null, h('i', { className: 'report' }), 'Annual or quarterly report'), h('span', null, h('i', { className: 'event' }), 'Other filing'), byDay.size > 0 && h('span', null, h('i', { className: 'sale' }), 'Insider sale')))
  }),
    h('div', { className: 'low' },
      h(Section, { title: 'Revenue' }, facts.errors.financials ? h(Note, { bad: true }, facts.errors.financials) : h(Pane, { got: sec, wait: 'Reading SEC filings.' }, d => h(Revenue, { rows: d.financials }))),
      h(Section, { title: 'Insider trades', side: 'Form 4' }, facts.errors.insiders ? h(Note, { bad: true }, facts.errors.insiders) : h(Pane, { got: sec, wait: 'Reading SEC filings.' }, () => trades.length ? trades.map((r, i) => h('div', { key: i, className: 'item row trade' }, h('span', { className: 'dim' }, day(r.date)), h('span', null, r.name), h('span', { className: r.type === 'Sale' ? 'down' : 'up' }, r.type), h('span', { className: 'num' }, r.shares?.toLocaleString()))) : h(Note, null, 'No open-market buys or sales in the last dozen forms.'))),
      h(Section, { title: 'Filings', side: h('button', { className: 'lnk', onClick: () => draft(`Check for new SEC filings from ${sym} every weekday at 5pm. Tell me only when there is one, and what matters in it.`) }, 'Watch') },
        facts.errors.filings ? h(Note, { bad: true }, facts.errors.filings) : h(Pane, { got: sec, wait: 'Reading SEC filings.' }, d => d.filings.length ? d.filings.map(f => h('button', { key: f.accession, className: 'item row', onClick: () => openDoc(f.accession, sym) }, h('b', null, f.form), h('span', { className: 'dim' }, dayYear(f.filed)))) : h(Note, null, 'No recent company reports. Funds file under different forms.')))))
}
function Revenue({ rows }) {
  const all = (rows ?? []).filter(r => r.line === 'Total Revenue')
  const quarters = all.filter(r => r.period[0] === 'Q'), shown = (quarters.length > 1 ? quarters : all.filter(r => r.period[0] === 'F')).slice(0, 7).reverse()
  if (!shown.length) return h(Note, null, 'This company reports no single revenue line the SEC data can compare.')
  const top = Math.max(...shown.map(r => r.value)), cur = new Set(shown.map(r => r.currency))
  if (cur.size > 1) return h(Note, null, 'These years are reported in different currencies, so they are not drawn on one chart. See Data.')
  const unit = [...cur][0]
  return h(Fragment, null, h('div', { className: 'bars' }, shown.map(r => h('div', { key: r.period }, h('span', null, (r.value / 1e9).toFixed(r.value < 1e10 ? 1 : 0)), h('i', { style: { height: `${(r.value / top) * 72}%` } }), h('small', null, `${r.period.slice(0, 2)} ${r.period.slice(5)}`)))),
    h(Note, null, unit === 'USD' ? 'In billions of dollars.' : unit ? `In billions of ${unit}.` : 'In billions.', quarters.length <= 1 && ' Yearly: no comparable quarterly figure in its filings.'))
}

/* ---------- Filings and the user's own documents ---------- */
function Filings({ sym, doc }) {
  const lib = useAsk('library', {}), [text, setText] = useState(''), [query, setQuery] = useState(''), [over, setOver] = useState(false), [busy, setBusy] = useState(false)
  const own = doc && !doc.symbol, found = useAsk('search', own ? { query, doc: doc.doc, limit: 12 } : { query, symbol: sym, limit: 12 }, !!query)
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
const openSource = s => (s.kind === 'query' ? open({ view: 'data', sql: s.sql }) : openDoc(s.doc, /^[A-Z0-9.\-]+ (10|20|40|8|6)-/.test(s.title) ? s.title.split(' ')[0] : '', { n: s.n, quote: s.quote }))
function Evidence({ board }) {
  const lib = useAsk('library', {}), id = board ?? lib.data?.boards[0]?.id, got = useAsk('board', { id }, !!id)
  if (!id) return h(Pane, { got: lib, wait: 'Loading.' }, () => h('div', { className: 'blank' }, h('h1', null, 'Nothing gathered yet'), h('p', null, 'Ask Hermes about a company. The sources behind its answer land here, each linked to the exact paragraph or query.'), h('button', { className: 'btn', onClick: () => draft('How exposed is NVIDIA to China after the new export rules?') }, 'Try a question')))
  return h('div', { className: 'evidence' }, h(Pane, { got, wait: 'Loading the sources.' }, b => h(Fragment, null, h('h1', null, b.question),
    h('div', { className: 'cards' }, b.sources.map((s, i) => h('button', { key: i, className: 'card', onClick: () => openSource(s) }, h('span', { className: 'c' }, h('span', null, s.kind === 'query' ? s.title : `${s.title}${s.section ? `, ${s.section}` : ''}`), h('b', null, i + 1)),
      s.kind === 'query' ? h(Table, { columns: s.columns, rows: s.rows.slice(0, 5) }) : h('p', null, s.quote)))),
    b.unsettled.length > 0 && h('div', { className: 'gap' }, h('h2', null, 'What these sources don\u2019t settle'), h('ul', null, b.unsettled.map((u, i) => h('li', { key: i }, u)))))),
    lib.data?.boards.length > 1 && h('div', { className: 'past' }, h('h2', null, 'Earlier questions'), lib.data.boards.filter(b => b.id !== id).map(b => h('button', { key: b.id, className: 'item', onClick: () => set({ board: b.id }) }, b.question, h('small', null, day(b.created))))))
}
function Table({ columns, rows }) {
  return h('table', null, h('thead', null, h('tr', null, columns.map((c, i) => h('th', { key: i, className: typeof rows[0]?.[i] === 'number' ? 'num' : '' }, c)))),
    h('tbody', null, rows.map((r, j) => h('tr', { key: j }, r.map((v, i) => h('td', { key: i, className: typeof v === 'number' ? 'num' : '' }, v == null ? '' : typeof v === 'number' ? (/pct|margin/.test(columns[i]) ? pct(v).replace(/^\+(?=.*)/, /margin/.test(columns[i]) ? '' : '+') : v.toLocaleString(undefined, { maximumFractionDigits: 4 })) : String(v)))))))
}

/* ---------- Data ---------- */
function Data({ sql }) {
  const lib = useAsk('library', {}), [text, setText] = useState(sql), [ran, setRan] = useState(sql), got = useAsk('sql', { sql: ran })
  useEffect(() => { setText(sql); setRan(sql) }, [sql])
  return h('div', { className: 'split' },
    h('div', { className: 'side' }, h('h2', null, 'Examples'), EXAMPLES.map(([n, q]) => h('button', { key: n, className: 'item', 'aria-pressed': q === ran, onClick: () => { setText(q); setRan(q) } }, n)),
      h('h2', null, 'Tables'), h(Pane, { got: lib, wait: 'Loading.' }, d => d.tables.map(t => h('button', { key: t.name, className: 'item', title: t.columns.join(', '), onClick: () => { const q = `select * from ${t.name} limit 100`; setText(q); setRan(q) } }, h('code', null, t.name), h('small', null, `${t.rows.toLocaleString()} rows`))))),
    h('div', { className: 'sql' }, h('textarea', { value: text, spellCheck: false, 'aria-label': 'SQL', onChange: e => setText(e.target.value), onKeyDown: e => { if ((e.metaKey || e.ctrlKey) && e.key === 'Enter') { e.preventDefault(); setRan(text) } } }),
      h('div', { className: 'acts' }, h('button', { className: 'btn', onClick: () => setRan(text) }, 'Run'), got.data && h('span', { className: 'dim' }, `${got.data.rows.length}${got.data.truncated ? '+' : ''} rows`)),
      h(Pane, { got, wait: 'Running.' }, d => h('div', { className: 'scroll' }, h(Table, { columns: d.columns, rows: d.rows })))))
}

/* ---------- command line ---------- */
function Command({ watchlist }) {
  const [text, setText] = useState(''), [on, setOn] = useState(false), [at, setAt] = useState(0), t = text.trim(), options = []
  if (/^(select|with|from)\s/i.test(t)) options.push(['Run this query', 'Data', () => set({ view: 'data', sql: t })])
  else if (t) {
    const up = t.toUpperCase()
    watchlist.filter(s => s.startsWith(up)).slice(0, 4).forEach(s => options.push([`Open ${s}`, 'Company', () => set({ view: 'company', sym: s })]))
    if (/^\^?[A-Za-z][A-Za-z.\-]{0,6}$/.test(t) && !watchlist.includes(up)) options.push([`Open ${up}`, 'Company', () => set({ view: 'company', sym: up })])
    options.push([`Ask: ${t}`, 'Hermes', () => send(t)])
    if (/\s/.test(t)) options.reverse()
  }
  const go = o => { if (o) { setText(''); setOn(false); o[2]() } }
  return h('div', { className: 'cmd' }, h('input', { value: text, placeholder: 'Ticker, SQL or a question', 'aria-label': 'Ticker, SQL or a question', onFocus: () => setOn(true), onBlur: () => setOn(false), onChange: e => { setText(e.target.value); setAt(0); setOn(true) },
    onKeyDown: e => { if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); setAt((at + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % (options.length || 1)) } else if (e.key === 'Enter' && !e.nativeEvent.isComposing) go(options[at]); else if (e.key === 'Escape') { e.stopPropagation(); e.currentTarget.blur() } } }),
    on && options.length > 0 && h('div', { className: 'hints' }, options.map((o, i) => h('button', { key: o[0], tabIndex: -1, className: i === at ? 'sel' : '', onMouseDown: e => { e.preventDefault(); go(o) } }, h('span', null, o[0]), h('span', { className: 'dim' }, o[1])))))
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
  const now = useDesk(), [setup, setSetup] = useState(null), [error, setError] = useState(''), [editing, setEditing] = useState(false)
  const reload = () => ctx.rest('/status').then(s => { setSetup(s); setError('') }, e => setError(errorText(e)))
  useEffect(() => { void reload() }, [])
  const body = () => {
    if (error) return h('div', { className: 'blank' }, h('h1', null, 'Market Desk is not running'), h('p', null, 'Turn the plugin on for this agent in Hermes Market, then try again.'), h(Note, { bad: true }, error), h('button', { className: 'btn', onClick: reload }, 'Try again'))
    if (!setup) return h(Note, null, 'Opening Market Desk.')
    if (!setup.ready || !setup.email || editing) return h(Setup, { setup, reload, done: () => setEditing(false) })
    const sym = now.sym || setup.watchlist[0]
    return { markets: () => h(Markets, { setup, reload }), company: () => h(Company, { key: sym, sym }), filings: () => h(Filings, { sym, doc: now.doc }), evidence: () => h(Evidence, { board: now.board }), data: () => h(Data, { sql: now.sql }) }[now.view]()
  }
  const ready = setup?.ready && setup.email && !editing && !error
  return h('div', { className: 'mkd' }, h('style', null, CSS),
    h('div', { className: 'top' }, h('nav', { 'aria-label': 'Market Desk' }, VIEWS.map(([k, n]) => h('button', { key: k, disabled: !ready, 'aria-current': ready && now.view === k ? 'page' : undefined, onClick: () => set({ view: k }) }, n))),
      ready && h(Command, { watchlist: setup.watchlist }), ready && h('button', { className: 'lnk', onClick: () => setEditing(true) }, 'Setup')),
    now.activity && h('div', { className: 'activity', role: 'status' }, now.activity),
    h('main', null, body()))
}

/** The numbered sources under an answer in the chat. */
function SourcesCard({ attrs }) {
  const id = /^[0-9a-f]{10}$/.test(attrs.board ?? '') ? attrs.board : '', got = useAsk('board', { id }, !!id)
  if (!id) return null
  return h('div', { className: 'mkd-card' }, h('style', null, CARD_CSS), h(Pane, { got, wait: 'Loading the sources.' }, b => h(Fragment, null,
    b.sources.map((s, i) => h('button', { key: i, onClick: () => openSource(s) }, h('b', null, i + 1), h('span', null, s.kind === 'query' ? s.title : s.quote, h('small', null, s.kind === 'query' ? 'Query on your desk' : `${s.title}${s.section ? `, ${s.section}` : ''}, paragraph ${s.n}`)))),
    b.unsettled.length > 0 && h('div', { className: 'gap' }, h('small', null, 'What these sources don\u2019t settle'), h('ul', null, b.unsettled.map((u, i) => h('li', { key: i }, u)))),
    h('button', { className: 'all', onClick: () => open({ view: 'evidence', board: b.id }) }, 'See the evidence'))))
}

const CSS = `
.mkd{--a:var(--ui-accent);--l:var(--ui-stroke-secondary);--t2:var(--ui-text-secondary);--t3:var(--ui-text-tertiary);--hov:color-mix(in srgb,var(--ui-text-primary) 6%,transparent);--sel:color-mix(in srgb,var(--ui-accent) 14%,transparent);--up:var(--ui-green,#3f9a74);--down:var(--ui-red);container-type:size;height:100%;display:flex;flex-direction:column;color:var(--ui-text-primary);font-size:13px;line-height:1.5;overflow:hidden}
.mkd *{box-sizing:border-box}.mkd button{font:inherit;color:inherit;background:none;border:0;padding:0;text-align:left;cursor:pointer}.mkd button:disabled{opacity:.5;cursor:default}
.mkd input,.mkd textarea{font:inherit;color:inherit;background:var(--hov);border:1px solid var(--l);border-radius:7px;padding:6px 10px;width:100%;outline:0}.mkd input:focus,.mkd textarea:focus{border-color:var(--a)}
.mkd :is(button,a):focus-visible{outline:2px solid var(--a);outline-offset:1px;border-radius:4px}
.mkd h1{font-size:21px;font-weight:600;line-height:1.25;margin:0;text-wrap:balance}.mkd h2{font-size:12px;font-weight:600;margin:0;color:var(--t2)}.mkd p{margin:0}
.mkd .dim,.mkd small{color:var(--t3)}.mkd small{display:block;font-size:11.5px}.mkd .up{color:var(--up)}.mkd .down{color:var(--down)}.mkd .num{text-align:right;font-variant-numeric:tabular-nums}
.mkd .note{color:var(--t3);padding:10px 0}.mkd .bad{color:var(--down)}.mkd main>.note{padding:20px}.mkd .lnk{color:var(--a);white-space:nowrap}.mkd .lnk:hover{text-decoration:underline}
.mkd .btn{background:var(--a);color:var(--ui-accent-foreground,#fff);border-radius:7px;padding:6px 14px;font-weight:600}.mkd .btn.ghost{background:none;color:inherit;box-shadow:inset 0 0 0 1px var(--l)}.mkd .acts{display:flex;gap:10px;align-items:center;margin-top:10px}
.mkd .top{display:flex;gap:12px;align-items:center;padding:8px 14px;border-bottom:1px solid var(--l)}.mkd nav{display:flex;gap:2px}.mkd nav button{padding:5px 10px;border-radius:6px;color:var(--t2);font-weight:500}.mkd nav button:hover:enabled{background:var(--hov)}.mkd nav [aria-current]{background:var(--sel);color:var(--ui-text-primary)}
.mkd .cmd{position:relative;flex:1;min-width:90px;max-width:420px;margin-left:auto}.mkd .hints{position:absolute;z-index:20;top:calc(100% + 5px);left:0;right:0;background:var(--ui-bg-elevated,var(--ui-bg-card));border:1px solid var(--l);border-radius:9px;padding:4px;box-shadow:0 12px 32px #0005}.mkd .hints button{display:flex;justify-content:space-between;gap:10px;width:100%;padding:7px 9px;border-radius:6px}.mkd .hints .sel{background:var(--sel)}
.mkd .activity{padding:5px 16px;color:var(--t2);border-bottom:1px solid var(--l);background:var(--sel)}
.mkd main{flex:1;min-height:0;position:relative;overflow:hidden}
.mkd .desk{height:100%;display:flex;flex-direction:column}.mkd .head{display:flex;align-items:flex-end;gap:16px;padding:14px 18px 4px}.mkd .head p{color:var(--t2)}.mkd .px{margin-left:auto;text-align:right}.mkd .px b{display:block;font-size:21px;line-height:1.25;font-weight:600}
.mkd .rng{display:flex;gap:2px;margin-left:auto}.mkd .px+.rng{margin-left:0}.mkd .rng button{padding:3px 8px;border-radius:5px;color:var(--t2)}.mkd .rng [aria-pressed=true]{background:var(--hov);color:var(--ui-text-primary)}
.mkd .chart{position:relative;flex:1;min-height:170px;cursor:crosshair}.mkd canvas{position:absolute;inset:0;width:100%;height:100%}
.mkd .lab{position:absolute;top:0;right:8px;width:106px;display:flex;justify-content:space-between;padding:0 6px;font-size:12px;line-height:18px;border-radius:4px;font-variant-numeric:tabular-nums}.mkd .lab.hot,.mkd .lab:hover{background:var(--hov)}
.mkd .ev{position:absolute;top:0;left:0;width:20px;height:20px;display:grid;place-items:center}.mkd .ev i,.mkd .legend i{display:block;width:8px;height:8px;border:1.5px solid var(--t2)}.mkd .report i,.mkd i.report{background:var(--a);border-color:var(--a)}.mkd .sale i,.mkd .legend i.sale{border:0;width:0;height:0;border-left:5px solid transparent;border-right:5px solid transparent;border-top:8px solid var(--down)}
.mkd .tip{position:absolute;top:0;left:0;pointer-events:none;background:var(--ui-bg-elevated,var(--ui-bg-card));border:1px solid var(--l);border-radius:7px;padding:4px 9px;font-size:12px;white-space:nowrap}.mkd .tip .dim{display:block}
.mkd .legend{display:flex;gap:16px;color:var(--t3);font-size:12px;padding:2px 18px 8px}.mkd .legend span{display:flex;align-items:center;gap:6px}
.mkd .low{display:grid;grid-template-columns:1fr .9fr 1.3fr;height:36%;min-height:190px;border-top:1px solid var(--l)}.mkd .low section{display:flex;flex-direction:column;min-width:0;min-height:0}.mkd section>div{flex:1;min-height:0;overflow:auto;padding:0 16px 12px}.mkd .low section+section{border-left:1px solid var(--l)}.mkd section>header{display:flex;justify-content:space-between;gap:8px;padding:11px 16px 6px}
.mkd .mv{display:grid;grid-template-columns:54px 1fr 56px;align-items:center;width:100%;line-height:23px;border-radius:4px}.mkd .mv:hover,.mkd button.item:hover{background:var(--hov)}.mkd .mv>:last-child{text-align:right;font-variant-numeric:tabular-nums}.mkd .bar{position:relative;height:9px}.mkd .bar i{position:absolute;top:0;bottom:0;border-radius:1px;background:currentColor}
.mkd .item{display:block;width:100%;padding:6px 8px;margin:0 -8px;width:calc(100% + 16px);border-radius:6px;line-height:1.4}.mkd .item[aria-pressed=true]{background:var(--sel)}.mkd .row{display:grid;grid-template-columns:52px 1fr;gap:8px}.mkd .trade{grid-template-columns:48px 1fr 60px 66px}
.mkd .inline{display:flex;gap:6px;margin-bottom:8px;width:100%}
.mkd .curve{width:100%;max-height:170px}.mkd .curve path{fill:none;stroke:var(--a);stroke-width:2}.mkd .curve circle{fill:var(--a)}.mkd .curve text{font-size:11px;text-anchor:middle;fill:var(--t2)}.mkd .curve text.dim{fill:var(--t3)}
.mkd .bars{display:flex;align-items:flex-end;gap:6px;height:132px}.mkd .bars div{flex:1;min-width:0;height:100%;display:flex;flex-direction:column;justify-content:flex-end;text-align:center;font-size:11px}.mkd .bars i{display:block;background:var(--t3);opacity:.6;border-radius:2px 2px 0 0;margin:2px 0 4px}.mkd .bars div:last-child i{background:var(--a);opacity:1}.mkd .bars small{font-size:10.5px;white-space:nowrap}
.mkd .split{display:grid;grid-template-columns:230px minmax(0,1fr);height:100%}.mkd .side{border-right:1px solid var(--l);padding:14px 18px;overflow:auto;display:flex;flex-direction:column;gap:6px}.mkd .side>*{flex:none}.mkd .side h2{margin-top:8px}
.mkd .drop{border:1px dashed var(--l);border-radius:8px;padding:11px;color:var(--t2);cursor:pointer;margin-top:8px}.mkd .drop:hover,.mkd .drop.over{border-color:var(--a);background:var(--sel)}.mkd .drop input{position:absolute;width:1px;height:1px;opacity:0;pointer-events:none}
.mkd .read{overflow:auto;padding:18px 24px 60px;position:relative}.mkd .read h2{margin:18px 0 4px 40px}.mkd .para{display:grid;grid-template-columns:30px 1fr;gap:10px;padding:7px 8px 7px 0;max-width:780px;border-radius:6px;color:var(--t2);font-size:13.5px;line-height:1.6}.mkd .para>span{color:var(--t3);font-size:11px;text-align:right;line-height:22px}.mkd .para p{white-space:pre-line;overflow-wrap:anywhere}.mkd .lit{background:color-mix(in srgb,var(--a) 7%,transparent);color:var(--ui-text-primary)}.mkd mark{background:color-mix(in srgb,var(--a) 26%,transparent);color:inherit;border-radius:2px}.mkd .quote{position:absolute;z-index:3;padding:4px 10px}
.mkd .sql{padding:14px 18px;display:flex;flex-direction:column;min-width:0;height:100%;overflow:hidden}.mkd .sql textarea{height:150px;flex:none;resize:vertical;font:12.5px/1.55 var(--font-mono,monospace)}.mkd .scroll{overflow:auto;margin-top:10px;min-height:0}
.mkd table{border-collapse:collapse;width:100%}.mkd th{color:var(--t3);font-weight:500;font-size:12px;text-align:left}.mkd th,.mkd td{padding:5px 16px 5px 0;border-bottom:1px solid var(--l);white-space:nowrap}
.mkd .evidence{height:100%;overflow:auto;padding:18px}.mkd .cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px;margin:14px 0}.mkd .card{border:1px solid var(--l);border-radius:9px;padding:10px 12px;background:var(--ui-bg-card);overflow:hidden;display:flex;flex-direction:column;justify-content:flex-start}.mkd .card:hover{border-color:var(--a)}.mkd .card .c{display:flex;justify-content:space-between;color:var(--t3);font-size:11.5px;margin-bottom:4px}.mkd .card .c b{color:var(--a)}.mkd .card p{display:-webkit-box;-webkit-line-clamp:6;-webkit-box-orient:vertical;overflow:hidden}.mkd .card td,.mkd .card th{padding:2px 10px 2px 0;border:0;font-size:12px}
.mkd .gap{color:var(--t2);margin:6px 0 18px}.mkd .gap ul{margin:3px 0 0;padding-left:17px;list-style:disc}.mkd .past{border-top:1px solid var(--l);padding-top:12px}
.mkd .blank,.mkd .setup{max-width:460px;margin:12cqh auto 0;padding:0 20px;display:grid;gap:12px;justify-items:start}.mkd .blank p,.mkd .setup p{color:var(--t2)}
@container (max-width:720px){.mkd .low{grid-template-columns:1fr 1.2fr}.mkd .low section:nth-child(2){display:none}.mkd .split{grid-template-columns:180px minmax(0,1fr)}.mkd nav button{padding:5px 7px}.mkd .read{padding:16px 14px 50px}}
@container (max-width:520px){.mkd .top{flex-wrap:wrap}.mkd .cmd{order:3;flex-basis:100%;max-width:none}}
`
const CARD_CSS = `
.mkd-card{border:1px solid var(--ui-stroke-secondary);border-radius:10px;padding:6px;margin:8px 0;font-size:13px;line-height:1.45;color:var(--ui-text-primary)}
.mkd-card button{display:flex;gap:10px;width:100%;text-align:left;padding:7px 8px;border-radius:7px;font:inherit;color:inherit;background:none;border:0;cursor:pointer}.mkd-card button:hover{background:color-mix(in srgb,var(--ui-text-primary) 6%,transparent)}
.mkd-card b{color:var(--ui-accent);min-width:14px}.mkd-card button>span{display:-webkit-box;-webkit-line-clamp:4;-webkit-box-orient:vertical;overflow:hidden}.mkd-card small{display:block;color:var(--ui-text-tertiary);font-size:11.5px}
.mkd-card .gap{padding:7px 8px;color:var(--ui-text-secondary)}.mkd-card ul{margin:2px 0 0;padding-left:17px;list-style:disc}.mkd-card .all{color:var(--ui-accent)}.mkd-card .note{padding:7px 8px;margin:0}
`

const DOING = { market_data: a => `Looking up ${(a.symbols ?? []).join(', ') || 'market data'}`, market_search: a => `Searching ${a.symbol ? `${a.symbol}'s filings` : 'your documents'} for "${a.query ?? ''}"`, market_sql: () => 'Running a query', market_add_file: () => 'Reading a file', market_cite: () => 'Checking every quote against its source' }

export default {
  id: ID,
  name: 'Market Desk',
  description: 'Prices, SEC filings and your own files beside the chat. Every source in an answer opens where it came from.',
  register(context) {
    ctx = context
    const mine = event => (typeof event?.payload?.name === 'string' && event.payload.name in DOING ? event.payload : null)
    ctx.onEvent('tool.start', event => {
      const call = mine(event)
      if (call) set({ activity: DOING[call.name](call.args ?? {}) })
    })
    ctx.onEvent('tool.complete', event => {
      const call = mine(event)
      if (!call) return
      const cited = call.name === 'market_cite' && closeDesk
      set({ activity: '', tick: state.tick + 1, ...(cited ? { view: 'evidence', board: null } : {}) })
    })
    ctx.onDispose(() => {
      closeDesk?.()
      listeners.clear()
    })
    ctx.registerMany([
      { id: 'open', area: PALETTE_AREA, data: { id: 'market-desk.open', label: 'Open Market Desk', keywords: ['market', 'stocks', 'finance', 'sec', 'filings', 'terminal', 'prices'], run: () => open() } },
      { id: 'sources', area: TRANSCRIPT_DIRECTIVE_AREA, data: { name: ID, render: props => h(SourcesCard, props) } }
    ])
  }
}
