"""Shipped Work companion: keep walking and flying over a long thread while typing."""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
source = (root / 'desktop/plugin.js').read_text(encoding='utf-8')
module = '''
const COMPOSER_AREAS={top:'anchor',middleware:'submit'}, PALETTE_AREA='palette';
const host={state:{busyBySession:{subscribe(cb){cb({current:false});return ()=>{}}}}};
const useComposerSession=()=>({sessionId:'current'}), useRef=x=>({current:x}),
      useEffect=f=>window.effects.push(f), createElement=(t,p)=>{
  if(typeof t==='function')return t(p);
  const e=document.createElement(t);p.ref.current=e;Object.assign(e.style,p.style);return e
};
''' + '\n'.join(line for line in source.splitlines() if not line.startswith('import '))

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE', pw.chromium.executable_path))
    page = browser.new_page(viewport=dict(width=1120, height=800), offline=True)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.clock.install(time='2026-01-01T00:00:00Z')
    page.clock.pause_at('2026-01-01T00:00:01Z')
    page.set_content('''<style>
      body,form{margin:0}main,section,#vp{position:absolute;inset:0}
      /* Leave 90px above the rail after the 4px message gutter. */
      #vp{bottom:164px;overflow:auto}article{height:80px}
      #dock{position:absolute;bottom:16px;left:90px;right:90px}form{height:54px}
      #draft{white-space:pre-wrap;overflow-wrap:anywhere}
    </style><main data-chat-surface data-chat-landing="false">
      <section data-slot="composer-bounds"><div id="vp" data-slot="aui_thread-viewport"></div></section>
      <div id="dock" data-slot="composer-dock"><div data-slot="composer-root">
        <form data-slot="composer-surface"><div contenteditable="true" id="draft" data-slot="composer-rich-input"></div></form>
      </div></div></main>''')
    page.evaluate('''async src=>{
      let seed=17; Math.random=()=>((seed=(Math.imul(seed,1664525)+1013904223)>>>0)/2**32);
      for(let i=0;i<40;i++)vp.insertAdjacentHTML('beforeend',`<article data-slot="aui_message-group">Message ${i}</article>`);
      vp.scrollTop=vp.scrollHeight;
      window.effects=[];const hooks={};
      const plugin=(await import(URL.createObjectURL(new Blob([src],{type:'text/javascript'})))).default;
      plugin.register({register:r=>hooks[r.area]=r,onDispose:f=>window.dispose=f});
      document.querySelector('form').append(hooks.anchor.render());effects.forEach(f=>f());
      const bird=document.querySelector('button[aria-label="Play Icarus"]');
      window.inputs=[];window.clicks=0;window.blurs=0;
      draft.oninput=e=>{if(e.isTrusted)inputs.push(performance.now())};draft.onblur=()=>blurs++;
      // An underlying transcript control that accepts clicks without blurring the editor.
      vp.onmousedown=e=>e.preventDefault();vp.onclick=e=>{if(e.isTrusted&&e.target.closest('article'))clicks++};
      window.sample=()=>{
        const r=bird.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
        return {action:bird.dataset.action,x,y,visible:bird.checkVisibility({visibilityProperty:true,opacityProperty:true}),
          through:getComputedStyle(bird).pointerEvents==='none',message:!!document.elementFromPoint(x,y)?.closest('article'),
          gap:dock.getBoundingClientRect().top-vp.lastElementChild.getBoundingClientRect().bottom,
          editing:document.activeElement===draft&&!document.querySelector('[data-icarus-flight]')};
      };draft.focus();
    }''', module)
    page.clock.run_for(240)
    start = page.evaluate('sample()')
    assert start['action'] and start['gap'] == 94, start
    text = 'work in progress ' * 8 + 'done'
    samples, crossing = [], []
    for char in text:
        page.keyboard.press('Space' if char == ' ' else char)
        page.clock.run_for(160)
        s = page.evaluate('sample()')
        assert s['editing'] and s['gap'] == 94 and not errors, (s, errors)
        samples.append(s)
        # Roam includes a few grounded frames at takeoff and touchdown.
        if s['action'] == 'roam' and s['y'] < start['y'] - 1:
            assert s['visible'] and s['through'], s
            if s['message']:
                if not crossing:
                    page.mouse.click(s['x'], s['y'])
                crossing.append(s['x'])
    inputs, clicks, blurs, draft = page.evaluate('[inputs, clicks, blurs, draft.textContent]')
    assert not blurs and draft == text and len(inputs) == len(text), (blurs, draft, len(inputs))
    duration = inputs[-1] - inputs[0]
    assert duration >= 18000 and max(b-a for a,b in zip(inputs,inputs[1:])) <= 161, inputs
    actions = [s['action'] for s in samples]
    before = samples[:actions.index('roam')] if 'roam' in actions else samples
    walk = [s['x'] for s in before if s['action'] == 'walk' and s['visible']]
    lift = max((start['y']-s['y'] for s in samples if s['action']=='roam' and s['message']), default=0)
    def span(xs):
        return max(xs)-min(xs) if xs else 0
    print(f'{len(inputs)} trusted inputs over {duration}ms, gap={start["gap"]}px, draft and focus intact, '
          f'actions={list(dict.fromkeys(actions))}, walk={span(walk):.1f}px, lift={lift:.1f}px, '
          f'transcript crossing={span(crossing):.1f}px, clicks={clicks}')
    page.evaluate('dispose()')
    browser.close()
    assert not errors, errors
    assert span(walk)>5 and any(s['action']=='gear' and s['visible'] for s in before), 'No walking/preflight while typing'
    assert lift>150 and span(crossing)>150 and clicks==1, 'Expected tall, click-through flight over messages'
    assert min(s['y'] for s in samples if s['action']=='roam') < 150, 'The olive chase never reached the upper part of the chat'
