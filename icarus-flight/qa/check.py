from pathlib import Path
import os
from playwright.sync_api import sync_playwright
base=Path(__file__).resolve().parents[1]
source=(base/'desktop/plugin.js').read_text(encoding='utf-8')
module='''const COMPOSER_AREAS={top:'anchor',middleware:'submit'},PALETTE_AREA='palette';
const host={state:{busyBySession:{subscribe(cb){cb({});return ()=>{}}}}};
const useComposerSession=()=>({sessionId:'current'}),useRef=x=>({current:x}),useEffect=f=>window.effects.push(f),createElement=(t,p)=>{if(typeof t==='function')return t(p);let e=document.createElement(t);p.ref.current=e;Object.assign(e.style,p.style);return e};
'''+'\n'.join(l for l in source.splitlines() if not l.startswith('import '))
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE', pw.chromium.executable_path));p=b.new_page(viewport=dict(width=1150,height=810),has_touch=True);p.set_default_timeout(5400);errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 p.set_content('''<html class="dark"><style>body{background:#14151a;color:white}main{position:absolute;left:20%;top:50px;right:0;bottom:10px;isolation:isolate}section{position:absolute;inset:0;contain:layout paint}form{position:absolute;bottom:0;left:10%;width:80%;height:90px;background:#7772}</style><button id="away">Navigation</button><main data-chat-surface><section data-slot="composer-bounds"><article data-slot="aui_message-group" data-test="sample" style="margin:140px 80px 0;font:26px system-ui"><span data-slot="aui_user-inline-text">A quiet afternoon at the workshop.</span></article></section><form data-slot="composer-dock"><div data-slot="composer-rich-input" contenteditable>Keep this draft.</div></form></main></html>''')
 p.evaluate('''async src=>{window.effects=[];window.hooks={};let plugin=(await import(URL.createObjectURL(new Blob([src],{type:'text/javascript'})))).default;plugin.register({register:r=>hooks[r.area]=r,onDispose:f=>window.dispose=f});document.querySelector('form').append(hooks.anchor.render());window.offs=effects.map(f=>f());}''',module)
 bird=p.get_by_role('button',name='Play Icarus');flight=p.locator('[data-icarus-flight]');form=p.locator('form');before=form.bounding_box();p.locator('[contenteditable]').focus();bird.click();flight.wait_for();assert flight.bounding_box()['height']>600 and not p.locator('dialog').count();assert form.bounding_box()==before;assert flight.get_attribute('data-mode')=='ready'
 p.wait_for_function('''()=>document.querySelector('[data-icarus-flight]')?.dataset.cel?.startsWith('pilot')''',timeout=1400)
 assert flight.locator('#points').inner_text()=='0' and not flight.locator('.hint').is_visible()
 p.wait_for_function('''()=>document.querySelector('[data-icarus-flight]')?.dataset.cel?.startsWith('barrel')''');assert flight.get_attribute('data-mode')=='ready'
 p.wait_for_function('''()=>document.querySelector('[data-icarus-flight]')?.dataset.launch==='ready' ''');assert flight.locator('.hint').is_visible();print('Preflight: goggles, roll, safe hover PASS')
 flight.tap(position={'x':250,'y':310});p.wait_for_timeout(350);assert flight.get_attribute('data-mode')=='play';p.keyboard.press('p');assert flight.get_attribute('data-mode')=='paused';p.keyboard.press('p');p.wait_for_function('''()=>document.querySelector('[data-icarus-flight]')?.dataset.mode==='over' ''');p.keyboard.press('Space');assert flight.get_attribute('data-mode')=='over';p.wait_for_timeout(195);p.keyboard.press('Space');assert flight.get_attribute('data-mode')=='over','a flap must not retry';flight.get_by_role('button',name='Replay').tap();assert flight.get_attribute('data-mode')=='play','Replay should start a new run';p.keyboard.press('Escape');assert not flight.count() and form.inner_text()=='Keep this draft.'
 p.evaluate('''()=>{const el=document.createElement('div');el.dataset.slot='aui_message-group';el.style.cssText='position:absolute;left:10%;bottom:90px;height:100px;width:80%';document.querySelector('section').append(el)}''');
 p.wait_for_timeout(440);assert bird.is_visible() and bird.evaluate("b=>getComputedStyle(b).pointerEvents==='auto'");bird.click();flight.wait_for();p.keyboard.press('Escape');assert not flight.count()
 p.evaluate('document.querySelector("div[data-slot=aui_message-group]").remove()');p.wait_for_function("document.querySelector('main button').style.pointerEvents==='auto'");print('Crowded transcript: visible, launches during overlap and stays clickable after clearance PASS')
 for w,h in [(440,721),(840,540),(1024,768)]:
  p.set_viewport_size(dict(width=w,height=h));p.evaluate('document.documentElement.classList.toggle("dark");hooks.palette.data.run()');flight.wait_for();bb=flight.bounding_box();assert abs(bb['x']-w*.2)<1 and abs(bb['width']-w*.8)<1;assert flight.locator('#meter i').count()==3;flight.locator('#audio').click();p.locator('#away').click();assert not flight.count()
 # Early input queues a single flap; canceling a live preflight leaves no actor.
 p.set_viewport_size(dict(width=1100,height=780));bird.wait_for();p.wait_for_timeout(180);bird.click();flight.wait_for();p.keyboard.press('Space');p.wait_for_timeout(210);assert flight.get_attribute('data-mode')=='ready' and p.locator('[data-icarus-launch]').count()==1
 p.keyboard.press('Escape');assert not flight.count() and not p.locator('[data-icarus-launch]').count();p.wait_for_timeout(100);bird.click();p.keyboard.press('Space');p.wait_for_function("document.querySelector('[data-icarus-flight]')?.dataset.mode==='play'");assert not p.locator('[data-icarus-launch]').count();p.keyboard.press('Escape');print('Early flap and Escape during preflight PASS')
 # On a real text node, retry during a burst must cancel the native highlights and leave the DOM intact.
 p.set_viewport_size(dict(width=1100,height=780));p.evaluate('''()=>{window.refNode=document.querySelector('article span').firstChild;window.otherRange=new Range();otherRange.selectNodeContents(refNode);CSS.highlights.set('unrelated',new Highlight(otherRange))}''')
 for action in ('retry','escape','reduce'):
  p.emulate_media(reduced_motion='reduce' if action=='reduce' else 'no-preference');p.evaluate('hooks.palette.data.run()');flight.wait_for();p.keyboard.press('Space');p.wait_for_function('''()=>document.querySelector('[data-icarus-flight]')?.dataset.mode==='over' ''')
  if action=='reduce':
   assert not p.locator('[data-icarus-launch]').count();p.wait_for_timeout(940);assert p.locator('[data-icarus-landing]').count()==0 and flight.locator('.hint img').count()==1
  else:
   p.wait_for_function('CSS.highlights.size>3');assert p.locator('[data-icarus-landing]').count()==1
  if action=='retry':
   flight.locator('#replay').click();assert flight.get_attribute('data-mode')=='play' and not p.locator('[data-icarus-launch]').count()
  p.keyboard.press('Escape');assert not flight.count() and not p.locator('[data-icarus-landing]').count()
  assert p.evaluate('''()=>CSS.highlights.size===1&&CSS.highlights.has('unrelated')&&document.querySelector('article span').firstChild===refNode&&refNode.data==='A quiet afternoon at the workshop.' ''');assert form.inner_text()=='Keep this draft.'
 print('Crash: glyph scatter, retry/Escape cleanup, reduced motion, host highlights, draft and message identity PASS')
 # Game over: flaps are inert. Only explicit activation of Replay starts another run.
 for target in ('canvas','score','elsewhere','keyboard'):
  p.emulate_media(reduced_motion='reduce');p.set_viewport_size(dict(width=440,height=721));p.evaluate('hooks.palette.data.run()');flight.wait_for();p.keyboard.press('Space');p.wait_for_function("document.querySelector('[data-icarus-flight]')?.dataset.mode==='over'")
  replay=flight.get_by_role('button',name='Replay');assert replay.is_visible();p.keyboard.press('Enter');p.keyboard.press('ArrowUp');assert flight.get_attribute('data-mode')=='over'
  if target=='canvas':flight.tap(position={'x':155,'y':380})
  if target=='score':
   rect=flight.locator('.score').bounding_box();p.mouse.click(rect['x']+14,rect['y']+12)
  if target=='elsewhere':p.locator('#away').click()
  if target=='keyboard':
   replay.focus();p.keyboard.press('Enter');assert flight.get_attribute('data-mode')=='play';p.keyboard.press('Escape')
  assert not flight.count() and form.inner_text()=='Keep this draft.'
 print('Game over: tap-away, score, outside, keyboard Replay and draft PASS')
 p.set_viewport_size(dict(width=1100,height=780))
 p.emulate_media(reduced_motion='no-preference')
 p.evaluate('''()=>{let wall=document.createElement('div');wall.dataset.slot='aui_assistant-message-content';wall.style.cssText='position:absolute;left:60px;top:-230px;width:740px;font:16px/22px sans-serif';wall.innerHTML='<div class="aui-md prose"></div>';for(let i=0;i<7;i++){let para=document.createElement('p');para.textContent='A swift crossed the harbor. '.repeat(21);wall.firstChild.append(para)}document.querySelector('section').append(wall);hooks.palette.data.run()}''');flight.wait_for();p.keyboard.press('Space');p.wait_for_function('CSS.highlights.size>8');p.wait_for_timeout(305)
 ys=p.evaluate('''()=>[...CSS.highlights].filter(([k])=>k.startsWith('icarus-')).flatMap(([,v])=>[...v].map(r=>r.getBoundingClientRect().y))''');print('Wall of text:',len(ys),'glyphs',sorted(set(ys)));assert len(ys)>=275 and len(set(ys))>=7 and min(ys)>290 and max(ys)<form.bounding_box()['y'];p.keyboard.press('Escape');assert p.evaluate('CSS.highlights.size')==1
 p.evaluate('hooks.palette.data.run()');flight.wait_for();p.evaluate('dispose();for(const f of offs)f?.()');assert not p.locator('canvas,[data-icarus-flight]').count() and not errors,errors;print('Pane bounds, touch, pause, death, restart, Escape, draft, palette, theme, resize, teardown PASS');b.close()
