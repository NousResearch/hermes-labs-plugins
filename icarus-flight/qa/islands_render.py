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
 p.evaluate("""()=>{window.shots=[];let orig=CanvasRenderingContext2D.prototype.drawImage;CanvasRenderingContext2D.prototype.drawImage=function(im,...args){if([304,464,704].includes(im.naturalWidth)){let m=this.getTransform();shots.push([im.naturalWidth,m.e,m.f,this.globalAlpha])}return orig.call(this,im,...args)}}""")
 for light,w,h,reduced in [(False,1280,820,False),(True,1280,820,False),(False,420,760,True),(True,710,650,True)]:
  p.set_viewport_size(dict(width=w,height=h));p.emulate_media(reduced_motion='reduce' if reduced else 'no-preference');p.evaluate('flag=>{document.documentElement.classList.toggle("dark",!flag);shots=[];hooks.palette.data.run()}',light);flight=p.locator('[data-icarus-flight]');flight.wait_for();p.wait_for_function("document.querySelector('[data-icarus-flight]')?.dataset.launch==='ready' ",timeout=5000);p.wait_for_timeout(250);imgs=p.evaluate('shots.slice(-3)');assert [r[0] for r in imgs]==[304,464,704],imgs;print(w,light,reduced,'ready',imgs);assert all(abs(r[3]-target)<.001 for r,target in zip(imgs,[.294,.384,.498]))
  p.keyboard.press('Space');p.wait_for_timeout(315);positions=p.evaluate('shots.slice(-3)');print('play',positions)
  if reduced:assert imgs==positions
  else:assert all(im[1]>b[1] for im,b in zip(imgs,positions))
  p.keyboard.press('p');p.wait_for_timeout(135);n=p.evaluate('shots.length');p.wait_for_timeout(220);assert n==p.evaluate('shots.length');p.keyboard.press('Escape');p.wait_for_timeout(85);assert p.evaluate('shots.length')==n
 assert not errors,errors;print('Real bundle: 3 depths behind gameplay; static on pause, close and reduced motion; light/dark PASS');b.close()
