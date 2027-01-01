"""Installed-bundle regression: native drawer shape, busy scroll and drag flight."""
from pathlib import Path
import os
from playwright.sync_api import sync_playwright
import sys
root=Path(__file__).resolve().parents[1]
source=next((Path(v) for v in sys.argv[1:] if not v.startswith('--')),root/'desktop/plugin.js').read_text(encoding='utf-8')
module='''const COMPOSER_AREAS={top:'anchor',middleware:'submit'},PALETTE_AREA='palette';
const host={state:{busyBySession:{subscribe(cb){window.busy=b=>cb({current:b});busy(true);return ()=>{}}}}};
const useComposerSession=()=>({sessionId:'current'}),useRef=x=>({current:x}),useEffect=f=>window.effects.push(f),createElement=(t,p)=>{if(typeof t==='function')return t(p);let e=document.createElement(t);p.ref.current=e;Object.assign(e.style,p.style);return e};
'''+'\n'.join(l for l in source.splitlines() if not l.startswith('import '))
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE', pw.chromium.executable_path));p=b.new_page(viewport=dict(width=1120,height=800));errors=[];p.on('pageerror',lambda e:errors.append(str(e)))
 p.set_content('''<style>body{margin:0}main,section{position:absolute;inset:0}#dock{position:absolute;bottom:16px;left:90px;right:90px}form{height:54px;margin:0}#drawer{overflow:hidden}#stack{height:220px}article{position:absolute;bottom:209px;height:60px;width:100%}</style>
 <main data-chat-surface data-chat-landing="false"><section data-slot="composer-bounds"><div id="vp" data-slot="aui_thread-viewport"><article data-slot="aui_message-group">A swift</article></div></section>
 <div id="dock" data-slot="composer-dock"><div id="drawer" class="status-drawer" style="height:26px"><div id="stack" data-slot="composer-status-stack">2 Background</div></div><div data-slot="composer-root"><form data-slot="composer-surface"><input data-slot="composer-rich-input"></form></div></div></main>''')
 p.evaluate('''async src=>{window.effects=[];window.hooks={};let plugin=(await import(URL.createObjectURL(new Blob([src],{type:'text/javascript'})))).default;plugin.register({register:r=>hooks[r.area]=r,onDispose:f=>window.dispose=f});document.querySelector('form').append(hooks.anchor.render());window.offs=effects.map(f=>f());window.bird=document.querySelector('button');window.sample=()=>{let t=bird.getBoundingClientRect();return [bird.dataset.action,t.x+t.width/2,t.y+t.height/2,t.y+t.height/2+t.height/.72*154/384-drawer.getBoundingClientRect().top,getComputedStyle(bird).visibility,bird.style.opacity]}}''',module)
 p.wait_for_function('!!bird.dataset.action');p.wait_for_timeout(260);assert not errors,errors
 for height in [26,220,0,26]:
  p.evaluate('h=>{drawer.style.height=h+"px";document.querySelector("article").style.bottom=(183+h)+"px"}',height);p.wait_for_timeout(150)
  v=p.evaluate('sample()');print('drawer',height,'foot error',round(v[3],3));assert abs(v[3])<1 and v[4]=='visible',v
 if '--game' in sys.argv:
  # Run the actual bundled game on a virtual display clock. Only the frame
  # source is replaced: all input is dispatched through the overlay's key handler.
  result=p.evaluate("""()=>{
   let time=performance.now(),queue=new Map(),index=0;const request=window.requestAnimationFrame,cancel=window.cancelAnimationFrame;
   window.requestAnimationFrame=f=>{queue.set(++index,f);return index};window.cancelAnimationFrame=i=>queue.delete(i);
   const frame=n=>{for(let j=0;j<n;j++){time+=1000/60;const a=[...queue.values()];queue.clear();a.forEach(f=>f(time))}};
   bird.click();const game=document.querySelector('[data-icarus-flight]'),sh=game.shadowRoot,actor=document.querySelector('[data-icarus-launch]');
   const rect=actor.getBoundingClientRect(),error=rect.top+rect.height/2+88*154/384-drawer.getBoundingClientRect().top;
   const key=(code='Space')=>game.dispatchEvent(new KeyboardEvent('keydown',{code,bubbles:true}));
   const hud=()=>[game.dataset.mode,sh.querySelector('#points').textContent,sh.querySelector('#rush').textContent,sh.querySelectorAll('#meter i.on').length];
   frame(182);key();frame(1);for(let i=0;i<300;i++){if([40,76,105,133,169,218,253].includes(i))key();frame(1)}
   const charge=hud();frame(225);key('KeyP');const before=hud();frame(90);const after=hud();key('KeyP');frame(150);const loss=hud();
   window.qaRetry=()=>{sh.querySelector('#replay').click();frame(2);const retry=hud();key('Escape');window.requestAnimationFrame=request;window.cancelAnimationFrame=cancel;return retry};
   return {error,charge,before,after,loss}
  }""");print(result);assert abs(result['error'])<1 and result['charge']==['play','3','RUSH 3',3] and result['before']==result['after'] and result['before'][:2]==['paused','6'] and result['loss'][0]=='over',result
  p.wait_for_timeout(240);retry=p.evaluate('qaRetry()');print('retry',retry);assert retry[:2]==['play','0'] and retry[2:]==result['loss'][2:] and retry[2].startswith('↻')
  assert not errors,errors;b.close();sys.exit()
 p.evaluate('''()=>{document.querySelector('input').focus();document.querySelector('input').blur();window.follow=setInterval(()=>vp.dispatchEvent(new Event('scroll')),60)}''')
 v=p.evaluate('sample()');p.mouse.move(*v[1:3]);p.mouse.down();p.mouse.move(188,180,steps=16);p.wait_for_timeout(120);v=p.evaluate('sample()');assert v[0]=='carried' and abs(v[2]-180)<5,v
 p.evaluate('''()=>{window.route=[];function frame(){route.push(sample());if(route.length<240)requestAnimationFrame(frame)}frame()}''');p.mouse.up();p.mouse.move(4,10);p.wait_for_timeout(2300)
 route=p.evaluate('route');path=[v for v in route if v[0]=='return'];print('return frames',len(path),'last',route[-1]);assert len(path)>12 and abs(path[0][2]-180)<12 and abs(path[-1][3])<10 and abs(route[-1][3])<1 and all(v[4]=='visible' and float(v[5])>.85 for v in route) and not p.locator('[data-icarus-flight]').count(),route[::10]
 p.wait_for_function("bird.dataset.pose==='wing'||/^(barrel|roll)/.test(bird.dataset.pose)",timeout=23000);print('busy flight',p.evaluate('sample()'))
 p.evaluate("clearInterval(follow);dock.setAttribute('data-thread-scrolled-up','')");p.wait_for_function("bird.dataset.action==='rest' && bird.style.opacity==='0.2' && bird.style.pointerEvents==='auto'");assert p.evaluate("sample()[4]==='visible'");p.evaluate('dispose()');assert not errors,errors;b.close()
