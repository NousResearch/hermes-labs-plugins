// Icarus — a pane-local transparent overlay. The transcript and composer remain in place.
function messageFlight(bounds,dock,frames,close,origin,poses){
 const host=bounds.closest('[data-chat-surface]'),root=document.createElement('div');
 root.dataset.icarusFlight='';root.dataset.overlaySurface='';root.tabIndex=-1;
 root.setAttribute('role','application');root.setAttribute('aria-label','Icarus. Tap or press Space to flap. Escape returns to chat.');
 root.style.cssText='position:absolute;inset:0;z-index:31;display:block;overflow:hidden;isolation:isolate;outline:none;touch-action:none;user-select:none;-webkit-app-region:no-drag;container-type:size';
 const sh=root.attachShadow({mode:'open'});
 const paths={close:'M5 5l14 14M5 19 19 5',sound:'M3 9h4l5-4v14l-5-4H3z M15 8q4 4 0 8m3-11q7 7 0 14',mute:'M3 9h4l5-4v14l-5-4H3z M16 9l6 6m-6 0 6-6',pause:'M8 5v14M16 5v14',resume:'M7 4l12 8-12 8z'};
 const icon=k=>`<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="${paths[k]}"/></svg>`;
 sh.innerHTML=`<style>
 /* Sample the transcript at the measured shadow host, not inside its isolated canvas layer. */
 :host{backdrop-filter:none;transition:backdrop-filter 80ms ease-out}
 :host([data-mode]:not([data-mode="over"])){backdrop-filter:blur(4px);transition:backdrop-filter 520ms cubic-bezier(.3,0,.2,1)}
 *{box-sizing:border-box}#pane{position:absolute;inset:0;overflow:hidden;--amber:#ffda91;--type:#fff6e1;--ground:rgba(19,18,23,.90);--line:#ffdc993e;color:var(--type);font:inherit;cursor:pointer}
 #pane.light{--amber:#884409;--ground:#fff9e9ed;--type:#291c13;--line:#8c622855}
 #pane:before{content:'';position:absolute;inset:0;pointer-events:none;background:linear-gradient(180deg,#0d0e1663,rgba(10,11,16,.41) 30%,#10101a26 68%,#0c0d146b);opacity:0;transition:opacity 80ms ease-out}
 #pane.light:before{background:linear-gradient(#fef4df73,#fff9eb65,#f4ebd050)}
 :host([data-mode]:not([data-mode="over"])) #pane:before{opacity:1;transition-duration:520ms}
 #pane:not(.over) header,:host([data-mode="ready"]) .hint{animation:fade 420ms ease-out both}
 canvas{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}#pane:after{content:'';position:absolute;pointer-events:none;inset:0;border-block:1px solid var(--line);background:linear-gradient(180deg,#fdba4a0c,transparent 4%,transparent 96%,#fdba4a10)}
 header,.score,.tools,.hint,#meter{display:flex;align-items:center}header{position:absolute;inset:14px 15px auto;justify-content:space-between;gap:5px;pointer-events:none}
 .score,.tools,.hint{background:var(--ground);border:1px solid var(--line);border-radius:12px;box-shadow:0 3px 18px #0002;white-space:nowrap;line-height:1}
 .score{height:42px;gap:10px;padding:0 13px;color:var(--amber);font-size:13px;font-variant-numeric:tabular-nums}.score svg{width:25px}.score b{font-size:21px;color:var(--type);font-weight:600}.best{opacity:.84;color:var(--type);font-size:12px}#meter{height:18px;border-left:1px solid var(--line);padding-left:12px;gap:4px}#meter i{display:block;width:11px;height:7px;transform:skewX(-23deg);border:1px solid var(--amber);opacity:.45}#meter .on{background:var(--amber);opacity:1;box-shadow:0 0 7px #ffb74580}#rush{display:none;color:var(--amber);font-size:11px;font-weight:650}#rush:not(:empty){display:inline}
 .tools{pointer-events:auto;padding:1px;gap:1px}button{all:unset;display:grid;place-items:center;cursor:pointer;width:38px;height:38px;border-radius:10px;color:inherit;box-sizing:border-box}button:hover,button:focus-visible{background:#eba94330;color:var(--amber)}button:focus-visible{outline:2px solid var(--amber)}[hidden]{display:none!important}
 .hint{position:absolute;left:50%;top:69%;transform:translate(-50%,-50%);font-size:clamp(13px,2.5cqh,17px);padding:11px 18px;gap:11px;max-width:94%;pointer-events:none}.hint strong{font-weight:620}.hint small{font-size:12px;color:var(--amber);font-variant-numeric:tabular-nums}.hint:before{content:'';width:7px;height:7px;transform:rotate(45deg);background:var(--amber);box-shadow:0 0 10px #ffc0408c}.over .hint,.paused .hint{top:52%;padding:16px 22px;flex-wrap:wrap;justify-content:center}.over .hint{animation:fade .23s ease;top:clamp(88px,19%,138px);padding:11px 18px}.over#pane{background:transparent}.over .hint:before{display:none}.over .hint strong{font-size:20px}.over .hint small{font-weight:600;font-size:14px}
 /* Keep the departure shrine's pediment and the first gate in view. */
 @container(min-width:820px) and (min-height:390px){:host([data-mode="ready"]) .hint{top:21%;left:46%}}
 @container(max-width:819px){:host([data-mode="ready"]) .hint{top:clamp(71px,18%,116px);left:46%;font-size:13px;padding:9px 12px;white-space:nowrap}:host([data-mode="ready"]) .hint small{display:none}}
 .over .hint{pointer-events:auto;gap:10px;max-width:calc(100% - 20px);padding:9px 11px 9px 16px}
 .over .tools{display:none}.over .hint small{font-size:12px;font-weight:500;white-space:normal}
 #replay{display:flex;gap:6px;align-items:center;justify-content:center;width:auto;min-width:92px;height:40px;padding:0 14px;color:var(--ground);background:var(--amber);font-weight:650;border-radius:9px;pointer-events:auto}
 #replay:hover{filter:brightness(1.1)}#replay:active{transform:scale(.96)}#replay[hidden]{display:none}
 @container(max-width:565px){.over .hint{flex-direction:row;top:clamp(106px,22%,150px);gap:8px}.over .hint small{order:3;flex-basis:100%;text-align:center}}
 @keyframes fade{from{opacity:0}to{opacity:1}}
 @container(max-width:565px){header{inset:8px 8px auto}.score{gap:7px;padding:0 9px}.best,.score svg{display:none}.hint{gap:6px;padding:10px 12px;flex-direction:column}.hint:before{display:none}button{width:33px;height:34px}.score{height:38px}#meter{padding-left:7px}#meter i{width:8px}}
 @container(max-width:355px){.score{gap:6px}.hint{white-space:normal;text-align:center}}
 @media(prefers-reduced-motion:reduce){:host,#pane:before{transition:none!important}header,.hint{animation:none!important}}
 </style><div id="pane"><canvas></canvas><header><div class="score"><svg fill="currentColor" viewBox="0 0 60 34"><path d="M0 1l19 3 11 10L41 4 60 1 47 12l-9 1-8 10-8-10-9-1Z M10 14l10 1 10 12 10-12 10-1-9 9-4 1-7 10-7-10-4-1Z M30 1l4 5-4 5-4-5Z"/></svg><b id="points">0</b><span class="best">Best <span id="best">0</span></span><span id="meter" aria-label="Solar rush"><i></i><i></i><i></i></span><span id="rush"></span></div><div class="tools"><button type="button" id="audio"></button><button type="button" id="pause" hidden></button><button type="button" id="exit" title="Return to chat (Esc)" aria-label="Return to chat">${icon('close')}</button></div></header><div class="hint" aria-live="polite"><strong>Tap or Space to flap</strong><small>One life · Fly through the gaps</small><button type="button" id="replay" hidden>Replay</button></div></div>`;
 const $=s=>sh.querySelector(s),pane=$('#pane'),hint=$('.hint'),cv=$('canvas'),c=cv.getContext('2d'),abort=new AbortController(),drawPair=makeMeridian(),music=makeSound(),reduced=matchMedia('(prefers-reduced-motion: reduce)').matches;
 const on=(el,k,fn,capture=false)=>el.addEventListener(k,fn,{signal:abort.signal,capture});
 const clamp=(x,a=0,b=1)=>Math.min(b,Math.max(a,x)),tau=Math.PI*2;
 const read=(k,d)=>{try{return localStorage.getItem('icarus-flight.overlay.'+k)??d}catch{return d}};
 const save=(k,v)=>{try{localStorage.setItem('icarus-flight.overlay.'+k,v)}catch{}};
 let mode='ready',f,record=+read('best',0)||0,onAir=read('audio','yes')==='yes',light,dead=false,raf,last=0,age=0,clock=0,acc=0,phase=0,burst=0,flame=0,exitTimer=0;
 let W,H,X,unit,size,ratio,homeX,homeY,guide=0,mark=false;
 const sparks=[],pips=[...sh.querySelectorAll('#meter i')];
 let landing=null,revealAt=0;
 // Let the takeoff run across the lip of the dock, which is below the clipped
 // game canvas. Only the bird can paint there. It never takes pointer input.
 let launching=!reduced&&!!origin.perched,queued=false,entryTime=0,hoverAt=0;
 const actor=document.createElement('canvas'),ac=actor.getContext('2d');
 actor.style.cssText='position:absolute;z-index:34;pointer-events:none;transform-origin:center;translate:-50% -50%';
 actor.setAttribute('aria-hidden','true');actor.dataset.icarusLaunch='';
 function finishLaunch(){
  launching=false;actor.remove();actor.width=actor.height=0;phase=4;hoverAt=clock;
  root.dataset.launch='ready';delete root.dataset.cel;hint.hidden=false;
  if(queued){queued=false;action()}
 }
 function endScene(){landing?.clear();landing=null}
 const seed=()=>(Math.random()*4294967296)>>>0;
 function label(button,name,key){button.innerHTML=icon(key);button.setAttribute('aria-label',name);button.title=name}
 function soundIcon(){label($('#audio'),onAir?'Mute':'Enable sound',onAir?'sound':'mute')}
 function announce(title,sub){$('strong').textContent=title;$('small').textContent=sub}
 function state(next){
  if(mode==='over'&&next==='play')revealAt=clock;
  if(next!=='ready')delete root.dataset.launch;
  if(next!=='over')endScene();
  mode=next;root.dataset.mode=mode;age=0;last=0;acc=0;
  const live=next==='play';hint.hidden=live||launching;pane.classList.toggle('over',next==='over');pane.classList.toggle('paused',next==='paused');
  $('#pause').hidden=!(live||next==='paused');label($('#pause'),live?'Pause':'Resume',live?'pause':'resume');
  $('#replay').hidden=next!=='over';
  if(next==='over'){
   focus();announce(`${mark?'New best · ':''}${f.count} ${f.count===1?'gate':'gates'}`,'Tap elsewhere to close');
   if(reduced&&poses.recover39){
    const still=poses.recover39.cloneNode();still.alt='';still.style.cssText='width:48px;height:48px;object-fit:contain';hint.prepend(still)
   }
  }else hint.querySelector('img')?.remove();
  if(next==='paused')announce('Paused','Tap to continue');
  music.mode(next==='paused'?'pause':next==='ready'?'title':next);
 }
 function pulse(n,red=false){if(reduced)return;for(let j=0;j<n;j++){
  const a=Math.random()*tau,u=(.45+Math.random())*size*1.75;sparks.push({x:X,y:H*f.y,vx:Math.cos(a)*u,vy:Math.sin(a)*u,t:.42+Math.random()*.45,red})
 }}
 function event(k){
  if(k==='flap'){phase=1;music.event('flap');return}
  if(k==='death'){mark=f.count>record;if(mark){record=f.count;save('best',record)}music.event('death');pulse(28,true);state('over');
   if(!reduced){
    landing=iggyLanding({bounds,dock,host,root,frames,poses,x:X,y:f.y*H,w:W,h:H,light,ratio,stepSize:size});
   }
   return}
  if(k==='rush'){music.event('fever');pulse(32);guide=0;return}
  if(k==='manual'){guide=1.2;return}
  burst=1;pulse(record>0&&f.count===record+1?23:k==='perfect'?16:9);music.event(k==='perfect'?'perfect':'ring',f.count)
 }
 function focus(){if(root.isConnected)root.focus({preventScroll:true})}
 function action(replay=false){
  if(mode==='over'&&!replay)return;
  focus();
  if(launching){if(!queued)music.enable(onAir);queued=true;return}
  if(mode==='paused'){state('play');return}
  if(mode!=='play'){
   if(mode==='over')f=f.retry(seed());
   sparks.length=0;phase=guide=flame=burst=0;mark=false;
   music.enable(onAir);state('play');music.event('start');
  }
  f.flap()
 }
 function pause(){if(mode==='play')state('paused');else if(mode==='paused'){state('play');focus()}}
 function measure(){
  const b=bounds.getBoundingClientRect(),d=dock.getBoundingClientRect(),s=host.getBoundingClientRect();
  if(landing)endScene();
  if(!b.width||!b.height||!host.clientWidth){if(root.isConnected&&!dead)queueMicrotask(()=>{if(!dead)close(false)});return}
  const scale=s.width/host.clientWidth||1,dy=(d.top-b.top)/scale;
  W=b.width/scale;H=b.height/scale;
  // The empty-chat editor is centered. A real transcript has an anchored dock below the flight area.
  if(d.height&&dy>0&&dy<H&&(host.dataset.chatLanding==='false'||dy>H*.55))H=dy;
  Object.assign(root.style,{left:(b.left-s.left)/scale+'px',top:(b.top-s.top)/scale+'px',width:W+'px',height:H+'px'});
  ratio=Math.min(devicePixelRatio||1,2);cv.width=Math.round(W*ratio);cv.height=Math.round(H*ratio);c.setTransform(ratio,0,0,ratio,0,0);
  light=!document.documentElement.classList.contains('dark');pane.classList.toggle('light',light);
  X=W*.235;unit=Math.min(W*.435,H*.74);unit=Math.max(W*.19,unit);size=Math.min(H*.153,W*.201,unit*.305);
  homeX=clamp((origin.left+origin.width*.5-b.left)/scale,origin.size*.5,W-origin.size*.5);
  homeY=(icarusPerchRect(dock).top-b.top)/scale-origin.size*154/384;
  if(launching){
   const dim=Math.ceil(Math.max(origin.size,size*1.18)*1.7);
   actor.style.width=actor.style.height=dim+'px';actor.width=actor.height=Math.ceil(dim*ratio);
   actor.style.left=root.style.left;actor.style.top=root.style.top;
   ac.setTransform(ratio,0,0,ratio,actor.width/2,actor.height/2)
  }
 }
 function spark(x,y,r){c.beginPath();c.moveTo(x,y-r);c.lineTo(x+r*.21,y-r*.18);c.lineTo(x+r*.74,y);c.lineTo(x+r*.18,y+r*.2);c.lineTo(x,y+r);c.lineTo(x-r*.18,y+r*.2);c.lineTo(x-r*.74,y);c.lineTo(x-r*.21,y-r*.18);c.closePath();c.fill()}
 function lightAt(x,y,r,strength){c.save();c.globalAlpha*=strength;const g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,'#fff1a1ca');g.addColorStop(.3,'#ffb62c55');g.addColorStop(1,'#ff9f1300');c.fillStyle=g;c.fillRect(x-r,y-r,2*r,2*r);c.restore()}
 function draw(dt){
  if(launching){
   entryTime+=dt*(queued?1.65:1);
   const step=iggyTakeoff(entryTime,{x:homeX,y:homeY,size:origin.size,face:origin.face,pose:origin.pose},{x:X,y:f.y*H,size:size*1.13});
   if(step.done)finishLaunch();
   else{
    const z=step.size*448/384,im=poses[step.pose]||frames[0];
    actor.style.transform=`translate3d(${step.x}px,${step.y}px,0)`;
    if(im?.naturalWidth){
     ac.clearRect(-actor.width,-actor.height,actor.width*2,actor.height*2);ac.save();
     ac.rotate(step.tilt);ac.scale(step.face,1);ac.shadowColor='#130e19a8';ac.shadowBlur=5;ac.shadowOffsetY=2;
     ac.drawImage(im,-z/2,-z/2,z,z);ac.restore()
    }
    root.dataset.cel=step.pose;root.dataset.launch=step.beat;
    if(entryTime<1.77)revealAt=clock;
   }
  }
  const ready=mode==='ready',ended=mode==='over';
  const x=X,y=f.y*H+(ready&&!reduced?Math.sin((clock-hoverAt)*3.2)*5:0);
  c.clearRect(0,0,W,H);
  const col=light?'#a2550f':'#ffda89';
  const entry=reduced?1:clamp((clock-(origin.perched ? .25 : 0))/.84);
  const scenery=entry*entry*(3-2*entry)*(ended?(reduced?0:clamp(1-age/.24)):1);
  paintIsles(c,poses,W,H,f.distance,clock,reduced,light,scenery,x,y);
  if(flame>.01){c.save();c.globalAlpha=flame*.34;let g=c.createLinearGradient(0,0,0,H);g.addColorStop(0,'#ffb43788');g.addColorStop(.39,'#ffb44000');g.addColorStop(1,'#ff9d1738');c.fillStyle=g;c.fillRect(0,0,W,H);c.restore()}
  // Keep the reveal continuous even if the first flap interrupts the fly-in.
  const reveal=reduced?1:clamp((clock-revealAt)/.48);
  c.save();c.globalAlpha=reveal*reveal*(3-2*reveal)*(ended?clamp(1-age/.31):1);
  if(reveal>0)for(const g of f.gates){
   const gx=X+(g.x-f.distance)*unit;if(gx<-unit*.12||gx>W+unit*.12)continue;
   const top=(g.y-g.half)*H,bottom=(g.y+g.half)*H;
   drawPair(c,gx,top,bottom,H,unit*.148,clock+g.id*1.3,light,flame);
   if(!g.passed){
    const sy=g.y*H,goal=record>0&&g.id===record;
    c.save();c.globalAlpha*=.89;c.fillStyle=col;lightAt(gx,sy,21,.86);
    if(goal){
     // The first gate beyond a previous best wears the aviator's wings. No extra HUD or rule.
     c.translate(gx,sy);const scale=clamp(size/80,.55,1);c.scale(scale,scale);
     c.lineCap='round';c.lineWidth=1.55;c.strokeStyle=col;
     for(const sign of [-1,1]){
      c.save();c.scale(sign,1);
      for(let j=0;j<3;j++){c.beginPath();c.moveTo(7,2+j*3);c.quadraticCurveTo(15-j,1+j*3,23-j*4,-8+j*5);c.stroke()}
      c.restore()
     }
     c.fillStyle=light?'#006472':'#70f5ff';c.shadowColor='#25bdd6';c.shadowBlur=8;spark(0,0,10);
     c.fillStyle=light?'#fff7dc':'#fff';spark(0,0,5)
    }else spark(gx,sy,6+(reduced?0:Math.sin(clock*3+g.id)*1.5));
    c.restore()
   }
  }
  c.restore();
  if(!ended&&!launching){c.save();lightAt(x,y,size*(.77+flame*.39),.46+flame*.36);c.translate(x,y);c.rotate(ready?-.08:clamp(f.v*.55,-.38,.74));let img=frames[Math.floor(phase)%12];if(img.naturalWidth){let z=size*(448/384)*(ready?1.13:1);c.shadowColor='#1a1011bd';c.shadowBlur=7;c.shadowOffsetY=3;c.drawImage(img,-z/2,-z/2,z,z)}c.restore()}
  for(let i=sparks.length-1;i>=0;i--){let p=sparks[i];p.t-=dt;if(p.t<=0){sparks.splice(i,1);continue}p.x+=(p.vx-unit*.21)*dt;p.y+=p.vy*dt;p.vy+=size*1.88*dt;c.globalAlpha=clamp(p.t*2);c.fillStyle=p.red?'#ff8646':col;spark(p.x,p.y,2+p.t*3)}c.globalAlpha=1;
  if(mode==='play'&&burst>.08){c.save();c.globalAlpha=burst;c.fillStyle=light?'#7e4400':'#fff5c3';c.shadowColor=light?'white':'black';c.shadowBlur=4;c.textAlign='center';c.font='bold 17px system-ui';c.fillText('+1',x+size*.38,y-size*.35-24*(1-burst));c.restore()}
  if(mode==='play'&&(guide>0||f.rush===1)){
   c.save();c.font='600 14px system-ui';c.textAlign='center';c.fillStyle=light?'#fff7dded':'#201c19eb';c.beginPath();c.roundRect(W*.5-78,H-50,156,32,15);c.fill();c.fillStyle=col;c.fillText(f.rush>0?'Get ready to flap':'Tap to flap',W*.5,H-29);c.restore()
  }
  if(ended&&landing)landing.draw(age);
  const text=(q,v)=>{const e=$(q);if(e.textContent!==String(v))e.textContent=String(v)};
  text('#points',f.count);text('#best',record);
  text('#rush',f.rush?'RUSH '+f.rush:f.cooldown?`↻ ${Math.ceil(f.cooldown)}s`:'CHARGE');
  const n=f.rush||f.charge;pips.forEach((e,i)=>e.classList.toggle('on',i<n))
 }
 function tick(now){if(dead)return;raf=requestAnimationFrame(tick);let dt=last?clamp((now-last)*.001,0,.075):0;
  if(!launching&&mode!=='play'&&mode!=='over'&&last&&dt<.031)return;last=now;age+=dt;
  if(mode==='paused'||(mode==='over'&&age>7))return;
  clock+=dt;phase+=dt*(mode==='ready'?14:f.v<0?32:19);burst=Math.max(0,burst-dt*2.45);guide=Math.max(0,guide-dt);flame+=((f.rush?1:0)-flame)*dt*5;
  if(mode==='play'){acc+=dt;while(acc>=1/120&&mode==='play'){acc-=1/120;f.step(1/120)}music.step(clamp((f.speed-.672)/.21),clamp(f.v,-1,1),f.rush)}
  if(W&&H)draw(dt)
 }
 function outside(e){if(!e.composedPath().includes(root))close(false)}
 on(document,'pointerdown',outside,true);on(document,'focusin',outside,true);
 on(root,'keydown',e=>{if(e.metaKey||e.ctrlKey||e.altKey||e.isComposing)return;
  if(e.code==='Escape'){e.preventDefault();e.stopPropagation();close();return}
  if(e.composedPath().some(n=>n.tagName==='BUTTON')&&['Space','Enter'].includes(e.code))return;
  if(['Space','ArrowUp','KeyW','Enter','KeyP','KeyM'].includes(e.code)){e.preventDefault();e.stopPropagation();if(e.repeat)return;if(e.code==='KeyP')pause();else if(e.code==='KeyM')$('#audio').click();else action()}
 });
 on(root,'pointerdown',e=>{
  if(!e.isPrimary||e.button!==0||e.composedPath().some(n=>n.tagName==='BUTTON'))return;
  e.preventDefault();e.stopPropagation();
  if(mode==='over'){close();return}
  action()
 });
 on($('#replay'),'click',e=>{e.stopPropagation();if(mode==='over')action(true)});
 on(root,'click',e=>{e.stopPropagation();if(mode==='over'&&!e.composedPath().includes($('#replay')))close()});on(root,'wheel',e=>e.stopPropagation());
 on($('#exit'),'click',()=>close());on($('#pause'),'click',()=>{pause();focus()});on($('#audio'),'click',()=>{onAir=!onAir;save('audio',onAir?'yes':'no');soundIcon();if(mode!=='ready')music.enable(onAir);focus()});
 function lostFocus(){if(mode==='play')pause();else if(mode==='over')endScene()}
 on(bounds,'scroll',()=>{if(mode==='over')endScene()},true);
 on(window,'blur',lostFocus);on(document,'visibilitychange',()=>{if(document.hidden)lostFocus()});
 const observer=new ResizeObserver(()=>{measure();if(W&&H&&!dead)draw(0)});observer.observe(bounds);observer.observe(dock);
 const theme=new MutationObserver(measure);theme.observe(document.documentElement,{attributes:true,attributeFilter:['class']});
 host.append(root);f=newRun(seed(),event);soundIcon();measure();state('ready');focus();
 if(launching){host.append(actor);draw(0)}else root.dataset.launch='ready';
 raf=requestAnimationFrame(tick);
 return {focus,destroy(){dead=true;actor.remove();endScene();abort.abort();cancelAnimationFrame(raf);observer.disconnect();theme.disconnect();music.dispose();cv.width=cv.height=0;root.remove()}}
}
