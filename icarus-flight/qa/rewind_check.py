"""Sample browser-paint positions along the impulse and its inverse without reading the chat."""
from pathlib import Path
from io import BytesIO
from PIL import Image
import os
from playwright.sync_api import sync_playwright
src=(Path(__file__).resolve().parents[1]/'src/landing.js').read_text(encoding='utf-8')
with sync_playwright() as pw:
 b=pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE', pw.chromium.executable_path));p=b.new_page(viewport=dict(width=1100,height=760));p.set_default_timeout(5000)
 p.set_content('<style>body{margin:0;background:#131417;color:white}main{width:1100px;height:720px}article{position:absolute;left:100px;top:128px;width:900px;font:16px/23px system-ui;overflow:hidden}p{margin:0}</style><main><div data-slot="aui_response-group" style="position:absolute;inset:0 0 auto;height:664px;clip-path:inset(10px 0px 0px)"><article data-slot="aui_assistant-message-content"><div class="aui-md prose" style="overflow:hidden"><p>'+('A swift flew west across the waves. '*72)+'</p></div></article></div></main><footer></footer>')
 p.evaluate(src+'''\nwindow.effect=typeBurst(document.querySelector('main'),document.querySelector('footer'),{top:0,left:0},1,710,1100,105,false);
 window.sample=age=>{effect.draw(age,{beat:'land'});let out={};for(const rule of document.querySelector('[data-icarus-letters]')?.sheet.cssRules||[]){let key=rule.selectorText.split('(')[1].split(')')[0];if(!CSS.highlights.has(key))continue;const [dx,dy]=rule.style.textShadow.match(/-?[0-9.]+(?=px)/g).map(Number);for(const r of CSS.highlights.get(key)){let box=r.getBoundingClientRect();out[r.startOffset]=[box.x+dx,box.y+dy+box.height/2,dx,dy]}}return out};void 0''')
 def snap(t):return p.evaluate('sample',t)
 snap(0);blast=snap(.44);ground=snap(2.02);hold=snap(2.42);print('Airborne / on floor / held:',len(blast),len(ground),len(hold));assert len(blast)>=300 and len(ground)==len(blast) and ground==hold
 assert sum(650<y<711 for x,y,dx,dy in ground.values())>=len(ground)*.95 and sum(dy<-70 for x,y,dx,dy in blast.values())>150
 # Shadows must paint OUTSIDE the hidden paragraph, not just have the right coordinates.
 strip=Image.open(BytesIO(p.screenshot(clip=dict(x=0,y=684,width=1100,height=26)))).convert('L')
 assert sum(strip.histogram()[105:])>500,'the pile vanished behind the paragraph clip'
 # Each character retraces its own arc, though different lines respond at different times.
 samples=[snap(2.55+i*.025) for i in range(124)]
 errors=[min(((r[k][0]-v[0])**2+(r[k][1]-v[1])**2)**.5 for r in samples if k in r) for k,v in blast.items()]
 assert max(errors)<13, max(errors)
 assert sum(0<len(r)<len(blast) for r in samples)>=32,'show at least 800ms of progressive reassembly'
 assert not snap(5.75) and p.evaluate('CSS.highlights.size===0&&!document.querySelector("[data-icarus-letters]")&&document.getAnimations().length===0');print('PASS: blast, fall, ground dwell, reverse arcs and full cleanup');b.close()
