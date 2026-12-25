"""Check seated pose, clear click target and minute limit in the actual bundle."""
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
      let seed=17; Math.random=()=>((seed=(Math.imul(seed,1664525)+0x3c6ef35f)>>>0)/2**32);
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
    # Follow real shelf pixels and controls through two automatic takeoffs.
    observed=[];departures=[];frames=set();last='';caught=False
    for i in range(900):
        if i%3==0:page.keyboard.press('a')
        page.clock.run_for(110)
        snap=page.evaluate("""()=>{const b=document.querySelector('button'),s=sample(),rail=dock.getBoundingClientRect().top;return {...s,pose:b.dataset.pose,footHit:document.elementFromPoint(s.x,rail+6)===b,now:performance.now()}}""")
        assert snap['visible'] and snap['editing'] and not errors, (snap,errors)
        a=snap['action']
        if a=='roam' and last!='roam':departures.append(snap['now'])
        if snap['pose'].startswith('ledge'):
            assert not snap['footHit'] and abs(snap['y']-start['y'])<1, snap
            frames.add(snap['pose'])
            if not caught:
                page.mouse.click(snap['x'],736)
                assert not page.locator('[data-icarus-flight]').count();page.locator('#draft').focus();caught=True
        if last!=a:observed.append((round(snap['now']/1000,1),a))
        last=a
        if len(departures)>=2:break
    print(observed,len(frames),'sampled seat poses',departures)
    assert len(departures)==2 and departures[1]-departures[0]>=60000
    assert caught and len(frames)>27 and 'sit' in [a for t,a in observed]
    page.evaluate('dispose()');browser.close()
