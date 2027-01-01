"""Sample the actual sprite through tool output, selections, wraps and delayed follow."""
from pathlib import Path
import sys
import os
from playwright.sync_api import sync_playwright

root = Path(__file__).resolve().parents[1]
source = (Path(sys.argv[1]) if len(sys.argv)>1 else root/'desktop/plugin.js').read_text(encoding='utf-8')
module = '''const COMPOSER_AREAS={top:'anchor',middleware:'submit'}, PALETTE_AREA='palette';
const host={state:{busyBySession:{subscribe(cb){cb({current:true});return ()=>{}}}}};
const useComposerSession=()=>({sessionId:'current'}), useRef=x=>({current:x}),
 useEffect=f=>effects.push(f), createElement=(t,p)=>{
 if(typeof t==='function')return t(p);
 const e=document.createElement(t);p.ref.current=e;Object.assign(e.style,p.style);return e
};
''' + '\n'.join(line for line in source.splitlines() if not line.startswith('import '))

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE', pw.chromium.executable_path))
    page = browser.new_page(offline=True)
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.set_content('''<style>
      body,form{margin:0}main,section,#vp{position:absolute;inset:0}
      #vp{overflow:auto;bottom:60px}article{font:16px/20px monospace;overflow-wrap:anywhere}
      #dock{position:absolute;bottom:0;left:10%;width:80%}form{height:60px}
    </style><main data-chat-surface data-chat-landing="false">
      <section data-slot="composer-bounds"><div id="vp" data-slot="aui_thread-viewport">
        <article data-slot="aui_message-group"><div id="tool"></div></article>
      </div></section><div id="dock" data-slot="composer-dock"><form data-slot="composer-surface">
        <div contenteditable id="draft" data-slot="composer-rich-input"></div></form></div></main>''')
    page.evaluate('''async src=>{
      let seed=17;Math.random=()=>((seed=Math.imul(seed,1664525)+1013904223>>>0)/2**32);
      window.effects=[];const hooks={};tool.textContent='tool output '.repeat(900);vp.scrollTop=vp.scrollHeight;
      const plugin=(await import(URL.createObjectURL(new Blob([src],{type:'text/javascript'})))).default;
      plugin.register({register:r=>hooks[r.area]=r,onDispose:f=>window.dispose=f});
      document.querySelector('form').append(hooks.anchor.render());effects.forEach(f=>f());
      window.bird=document.querySelector('button');const c=bird.querySelector('canvas');
      window.painted=()=>new Uint32Array(c.getContext('2d').getImageData(0,0,c.width,c.height).data.buffer).some(v=>v>>>24);
    }''', module)
    page.wait_for_function('painted()', timeout=4000)
    page.evaluate('''()=>{
      // Simulate the next pose still decoding at the moment a wrap resizes the canvas.
      const images=HTMLImageElement.prototype,width=Object.getOwnPropertyDescriptor(images,'naturalWidth');
      Object.defineProperty(images,'naturalWidth',{...width,get(){return window.decoding?0:width.get.call(this)}});
      window.stats={frames:0,blank:0,dim:0,blocked:0}; window.poses=new Set();
      getSelection().selectAllChildren(tool);
      function check(){
        const r=bird.getBoundingClientRect(),x=r.x+r.width/2,y=r.y+r.height/2;
        stats.frames++;poses.add(bird.dataset.pose);
        if(!r.width||getComputedStyle(bird).visibility!=='visible'||!painted())stats.blank++;
        if(+bird.style.opacity<.85)stats.dim++;
        const editor=dock.getBoundingClientRect();
        if(document.elementFromPoint(x,y)!==bird||document.elementFromPoint(x-65,y)!==tool||!dock.contains(document.elementFromPoint(editor.x+10,editor.y+4)))stats.blocked++;
        window.frame=requestAnimationFrame(check);
      }check();
    }''')
    page.wait_for_timeout(300)
    page.locator('#draft').focus()
    for i in range(10):
        page.keyboard.insert_text('line ')
        page.evaluate('''i=>{
          window.decoding=i===2;tool.append(' more output '.repeat(60));vp.scrollTop=vp.scrollHeight-64;
          dock.style.width=(i%2?42:48)+'%';dock.firstElementChild.style.height=(i%2?60:80)+'px';
          dock.toggleAttribute('data-thread-scrolled-up',true);
        }''', i)
        page.wait_for_timeout(90)
        page.evaluate("window.decoding=false;vp.scrollTop=vp.scrollHeight;dock.removeAttribute('data-thread-scrolled-up')")
        page.wait_for_function("bird.getBoundingClientRect().bottom<=dock.getBoundingClientRect().top",timeout=800)
        page.wait_for_timeout(70)
    page.evaluate('cancelAnimationFrame(frame)')
    for scrolled in [False,True]:
        page.evaluate("flag=>dock.toggleAttribute('data-thread-scrolled-up',flag)",scrolled)
        page.wait_for_timeout(570)
        x,y=page.evaluate('''()=>{const b=bird.getBoundingClientRect();return [b.x+b.width/2,b.y+b.height/2]}''')
        page.mouse.click(x,y);page.locator('[data-icarus-flight]').wait_for(timeout=1400)
        page.keyboard.press('Escape');page.locator('[data-icarus-flight]').wait_for(state='detached');page.locator('#draft').focus()
    result = page.evaluate('''()=>{dispose();return {...stats,poses:poses.size,editing:document.activeElement===draft}}''')
    browser.close()
    print(result)
    assert not errors and result['editing'] and result['frames']>10, errors
    assert not any(result[k] for k in ('blank','dim','blocked')) and result['poses']>1, result
