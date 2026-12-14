import { COMPOSER_AREAS, PALETTE_AREA, useComposerSession, host } from '@hermes/plugin-sdk'
import { createElement, useEffect, useRef } from 'react'

// The host owns the chat. Only the ornament and transparent flight layer belong to us.
export default {
  id: 'icarus-flight',
  name: 'Icarus',
  description: 'Fly with Iggy (short for Icarus), the little aviator in crimson silk.',
  register(ctx) {
    const key = Symbol.for('icarus-flight.dispose')
    globalThis[key]?.()
    const skies = new Set()
    const patrol = {}
    const frames = Array.from({ length: 12 }, (_, i) => {
      const img = new Image()
      img.src = ART['bird' + String(i).padStart(2, '0')]
      return img
    })
    const poses = {}
    for(const [k,src] of Object.entries(ART)){
      if(k.startsWith('bird'))continue
      const image=new Image();image.src=src;poses[k]=image
    }
    let disposed=false, current=null, pending, owner=null
    let manner='work'
    try{const s=localStorage.getItem('icarus-flight.manner');if(['work','playful','pause'].includes(s))manner=s}catch{}
    function choose(next){
      manner=next;try{localStorage.setItem('icarus-flight.manner',next)}catch{}
      skies.forEach(s=>s.repose())
    }
    for(const [name,label] of [['work','Work mode'],['playful','Playful mode'],['pause','Pause companion']]){
      ctx.register({id:'manner-'+name,area:PALETTE_AREA,data:{id:'icarus-flight.'+name,label:'Icarus: '+label,keywords:['iggy','bird','companion'],run(){choose(name)}}})
    }
    const active=()=>[...skies].find(s=>s.dock.contains(document.activeElement)) || (current?.available()?current:[...skies].find(s=>s.available()))
    function play(sky){
      if(disposed||!sky?.available())return
      if(owner && owner!==sky)owner.close(false)
      current=owner=sky;sky.open()
    }
    function Anchor() {
      const ref = useRef(null)
      const {sessionId} = useComposerSession()
      const id = useRef(sessionId)
      id.current = sessionId
      useEffect(() => {
        const dock = ref.current?.closest('[data-slot="composer-dock"]')
        const scope = dock?.closest('[data-composer-owner]')?.dataset.composerOwner
        const surface = dock?.closest('[data-chat-surface]') || (scope && document.querySelector(`[data-chat-surface][data-composer-surface-id="${CSS.escape(scope)}"]`))
        const bounds = surface?.querySelector('[data-slot="composer-bounds"]')
        if (!bounds || disposed) return
        const sky = icarusSky(dock, bounds, frames, poses, patrol, () => play(sky), () => { current = sky }, () => id.current, () => { if (owner === sky) owner=null },()=>manner)
        skies.add(sky)
        return () => {
          if (skies.delete(sky)) sky.destroy()
          if (current === sky) current = null
        }
      }, [])
      useEffect(()=>{const dock=ref.current?.closest('[data-slot="composer-dock"]');if(owner?.dock===dock)owner.close(false)},[sessionId])
      return createElement('div', { 'data-icarus': 'perch', ref, style: { display: 'none' } })
    }

    function dispose() {
      if (disposed) return
      disposed = true
      cancelAnimationFrame(pending)
      try { owner?.close(false) } finally {
        skies.forEach(s => s.destroy())
        skies.clear()
        current = null
        if (globalThis[key] === dispose) delete globalThis[key]
      }
    }
    globalThis[key] = dispose
    ctx.onDispose(dispose)
    ctx.register({ id: 'iggy', area: COMPOSER_AREAS.top, render: () => createElement(Anchor) })
    // The terminal pass-through sees sends, not Enter presses (IME, completion, newline).
    // Never inspect, retain or change the draft, even when the game is open.
    ctx.register({ id: 'flight', area: COMPOSER_AREAS.middleware, order: 10000,
      data: { handler(draft) { active()?.send(); return draft } } })
    ctx.register({ id: 'play', area: PALETTE_AREA, data: {
      id: 'icarus-flight.play', label: 'Play Icarus', keywords: ['iggy', 'game', 'flight'],
      run() { cancelAnimationFrame(pending); pending = requestAnimationFrame(()=>play(active())) }
    } })
  }
}

function icarusInput(dock){
  return dock.querySelector('[data-slot="composer-surface"]')||dock.querySelector('form')||dock
}
// The outer drawer is the actual clipping box. Its contents stay mounted at
// full height when folded; the second drawer inside the editor is not a rail.
function icarusPerchRect(dock){
  const base=icarusInput(dock).getBoundingClientRect()
  const shelf=dock.querySelector(':scope > .status-drawer, :scope > [data-slot="composer-status-stack"]')
  const edge=shelf?.getBoundingClientRect()
  if(!edge?.height||!edge.width||edge.top>=base.top||getComputedStyle(shelf).visibility==='hidden')return base
  // Portal aligns these edges; Classic can inset the card differently.
  const card=shelf.querySelector('[data-slot="composer-status-stack"] > div')?.getBoundingClientRect()
  const rim=card?.width?card:base
  return {top:edge.top,left:rim.left,right:rim.right,width:rim.width}
}

function icarusSky(dock, bounds, frames, poses, patrol, play, activate, getSession, released, manner) {
  const events = new AbortController()
  const on = (node, name, fn) => node.addEventListener(name, fn, { signal: events.signal, capture: true })
  const surface = bounds.closest('[data-chat-surface]')
  const behavior = messenger(Math.random, patrol)
  const motion = matchMedia('(prefers-reduced-motion: reduce)')
  const tau = 2 * Math.PI
  const layer = (tag, css, parent = bounds) => {
    const el = document.createElement(tag)
    el.style.cssText = `position:absolute;pointer-events:none;${css}`
    parent.append(el)
    return el
  }
  // composer-bounds is a paint containment root; negative z puts the sky
  // above its background but below the transparent, selectable thread.
  const sky = layer('canvas', 'inset:0;z-index:-1;width:100%;height:100%')
  // Extend the host's own spacer rather than padding message bubbles or
  // translating the dock. The thread keeps its native scroll anchoring.
  const runway=document.createElement('style');
  const perchId='iggy-'+Math.random().toString(36).slice(2);
  sky.dataset.icarusPerch=perchId;
  runway.textContent=`[data-slot="composer-bounds"]:has(>canvas[data-icarus-perch="${perchId}"][data-clearance]) [data-slot="aui_composer-clearance"]{min-height:calc(var(--thread-last-message-clearance,0px) + 40px)}`;
  bounds.append(runway);
  const wake = layer('canvas', 'inset:0;z-index:31;width:100%;height:100%',surface)
  const bird = layer('button', 'left:0;top:0;z-index:32;pointer-events:auto;background:none;border:0;border-radius:50%;padding:0;cursor:pointer;outline-offset:2px;overflow:visible;touch-action:none;-webkit-app-region:no-drag',surface)
  bird.type = 'button'
  bird.setAttribute('aria-label', 'Play Icarus')
  bird.setAttribute('aria-description','Click Iggy to play. Drag him and release to let him fly home.')
  const sprite = layer('canvas', 'left:50%;top:50%;translate:-50% -50%', bird)
  for (const el of [sky, wake, sprite]) el.setAttribute('aria-hidden', 'true')
  const bg = sky.getContext('2d'), fx = wake.getContext('2d'), wing = sprite.getContext('2d')
  const motes = Array.from({ length: 54 }, () => [Math.random(), Math.random(), Math.random()])
  const sparks = [], trail = []
  let w, h, size, gold, light, frame, last=0, clock=0, phase=0, glow=0, rail, geometry, top, left, face, cur, pointer, grab, ignore=0, reaction=0, gift=0
  let returning=false, burst=0, hovering=false, running=false, visible=true, dirty=true
  let lastSky=-1, hadFx=false, dead=false

  let working=false, game=null,scrolledSince=null,clearAt=0,quietTimer,offscreen=false
  function room(){
    const box=bounds.getBoundingClientRect(),scale=box.width/w||1
    const groups=bounds.querySelectorAll('[data-slot="aui_message-group"]')
    let bottom=0
    for(let i=groups.length-1;i>=0;i--){const rect=groups[i].getBoundingClientRect();if(!rect.height)continue
      // The last message can include an empty action footer. Measure the
      // painted content too, but never read the message or the draft.
      const items=groups[i].querySelectorAll('[data-slot="aui_assistant-message-content"],[data-slot="aui_user-inline-text"]');
      const ink=items[items.length-1]?.getBoundingClientRect();
      const edge=ink?.height&&rect.bottom-ink.bottom<48*scale?ink.bottom:rect.bottom;
      bottom=Math.max(0,(edge-box.top)/scale+4);break}
    return bottom
  }
  function repose(){returning=false;behavior.settle();hovering=false;burst=glow=gift=0;trail.length=sparks.length=0;fx.clearRect(0,0,w,h);refresh()}
  function close(restore=true) {
    if(!game)return
    const old=game;game=null;old.destroy();released();refresh()
    if(restore&&dock.isConnected)dock.querySelector('[data-slot="composer-rich-input"]')?.focus({preventScroll:true})
  }
  function open(){
    if(game){game.focus();return}
    const rect=bird.getBoundingClientRect();
    const spriteBox={left:rect.left,top:rect.top,width:rect.width,height:rect.height,size:size||80,
     face:cur?.face||1,pose:cur?.pose||'rest',perched:!!(cur&&!cur.air&&rect.width&&!bird.hidden&&bird.style.visibility!=='hidden'&&bird.style.pointerEvents!=='none')}
    behavior.settle();hovering=false;returning=false;grab=null;sparks.length=trail.length=0;burst=gift=0;fx.clearRect(0,0,w,h)
    bird.hidden=true;bird.style.visibility='hidden'
    const pilots=frames.map((im,i)=>poses['fly'+String(i).padStart(2,'0')]||im)
    try{game=messageFlight(bounds,dock,pilots,close,spriteBox,poses);refresh()}catch(e){bird.style.visibility='';released();refresh();throw e}
  }
  const unbusy=host.state.busyBySession.subscribe(state=>{
    const next=!!state[getSession()]
    if(working&&!next&&running&&!game&&!grab&&!returning){behavior.response();burst=manner()==='work'?0:14;glow=.53}
    if(next!==working){clearAt=0;refresh()}
    working=next
  })
  function fit(c, width, height, ratio) {
    c.canvas.width = Math.ceil(width * ratio)
    c.canvas.height = Math.ceil(height * ratio)
    c.setTransform(ratio, 0, 0, ratio, 0, 0)
  }
  function star(c, px, py, r) {
    c.beginPath()
    for (let i = 0; i < 8; i++) {
      const a = i * tau / 8, d = i % 2 ? r * .24 : r
      c.lineTo(px + Math.cos(a) * d * .78, py + Math.sin(a) * d)
    }
    c.closePath(); c.fill()
  }
  function dial(cx, cy, radius, angle) {
    bg.save(); bg.translate(cx, cy); bg.rotate(angle)
    const sun = bg.createRadialGradient(0, 0, 0, 0, 0, radius * 1.4)
    sun.addColorStop(0, gold); sun.addColorStop(1, gold + '00')
    bg.globalAlpha = .046; bg.fillStyle = sun
    bg.fillRect(-radius * 1.4, -radius * 1.4, radius * 2.8, radius * 2.8)
    bg.fillStyle = bg.strokeStyle = gold
    bg.lineWidth = .8
    for (const ratio of [.42, .46, .72, .96, 1]) {
      bg.globalAlpha = ratio === 1 ? .13 : .07
      bg.beginPath(); bg.arc(0, 0, ratio * radius, 0, tau); bg.stroke()
    }
    for (let i = 0; i < 96; i++) {
      bg.rotate(tau / 96)
      const ray = i % 8 === 0
      bg.globalAlpha = ray ? .125 : .075
      bg.beginPath(); bg.moveTo(radius * (ray ? .45 : .97), 0)
      bg.lineTo(radius * (ray ? 1.18 : i % 2 ? 1.02 : 1.06), 0); bg.stroke()
      if (ray) {
        star(bg, radius * .72, 0, 5)
        bg.beginPath(); bg.moveTo(radius * .46, 0); bg.lineTo(radius * .72, -6)
        bg.lineTo(radius * .96, 0); bg.lineTo(radius * .72, 6); bg.closePath(); bg.stroke()
      }
    }
    bg.restore()
  }
  function paintSky() {
    bg.clearRect(0, 0, w, h)
    const r = Math.min(w * .20, h * .27, 174)
    dial(w - r * .06, r * .13, r, .17+(working&&!motion.matches?clock*.08:0))
    dial(-r * .33, h * .80, r * .84, -.24)
    bg.fillStyle = gold
    for (const [u, v, k] of motes) {
      const px = u * w + 7 * Math.sin(clock * .33 + v * 40)
      const py = ((v + 1 - (clock * (.005 + k * .009)) % 1) % 1) * h
      bg.globalAlpha = (.34 + .21 * Math.sin(k * 90 + clock * 1.6)) * (.5 + Math.abs(u - .5))
      if (k > .83) star(bg, px, py, k * 4)
      else { bg.beginPath(); bg.arc(px, py, .5 + k, 0, tau); bg.fill() }
    }
    lastSky = clock
  }

  function measure(){
    const box=bounds.getBoundingClientRect(),outer=surface.getBoundingClientRect(),bar=icarusPerchRect(dock)
    w=bounds.clientWidth;h=bounds.clientHeight
    const scale=box.width/w||1
    left=(box.left-outer.left)/scale;top=(box.top-outer.top)/scale
    rail=(bar.top-box.top)/scale
    const width=bar.width/scale,offset=(bar.left-box.left)/scale
    const landing=surface.hasAttribute('data-chat-landing')?surface.dataset.chatLanding==='true':rail<h*.64
    size=Math.min(landing?108:88,Math.max(68,width*.157),width*.31,rail*.83)
    const reserve=!landing&&manner()!=='pause'&&width>95&&rail>46&&!dock.matches('[data-popped-out]')
    if(reserve!==sky.hasAttribute('data-clearance')){
      // A hot-loaded plugin can enter an already-settled thread. Follow only
      // the added spacer and only if the user was actually at the bottom.
      const vp=bounds.querySelector('[data-slot="aui_thread-viewport"]')
      const pinned=reserve&&vp&&!dock.hasAttribute('data-thread-scrolled-up')&&vp.scrollHeight-vp.clientHeight-vp.scrollTop<=1.5
      const before=pinned?vp.scrollHeight:0
      sky.toggleAttribute('data-clearance',reserve)
      if(pinned&&vp.scrollHeight>before)vp.scrollTop=vp.scrollHeight-vp.clientHeight
    }
    const start=Math.max(size*.52,offset+(landing?width*.64:size*.57)),end=Math.min(w-size*.52,offset+width-size*.57)
    geometry={w,h,left:Math.min(start,end),right:end,rail,size,landing,ceiling:room()};clearAt=clock+.12
    running=manner()!=='pause'&&visible&&!document.hidden&&w>110&&rail>46&&width>95&&!dock.matches('[data-popped-out]')&&!dock.closest('[data-pane-hidden]')
    sky.hidden=!running;wake.hidden=bird.hidden=!running||!!game
    bird.style.visibility=game?'hidden':''
    if(game)running=false
    if(!running){last=0;return}
    light=!document.documentElement.classList.contains('dark');gold=light?'#ae610d':'#ffca64'
    const ratio=Math.min(2,window.devicePixelRatio||1)
    Object.assign(wake.style,{left:left+'px',top:top+'px',width:w+'px',height:h+'px'})
    if(bg.canvas.width!==Math.ceil(w*Math.min(1.5,ratio))||bg.canvas.height!==Math.ceil(h*Math.min(1.5,ratio))){
      fit(bg,w,h,Math.min(1.5,ratio));fit(fx,w,h,Math.min(1.5,ratio));trail.length=sparks.length=0
    }
    const dim=size*1.46
    sprite.style.width=sprite.style.height=dim+'px'
    sprite.style.filter=light?'contrast(1.1) drop-shadow(0 1px 1.5px #57361688)':'drop-shadow(0 1px 2px #06090ce6) drop-shadow(0 0 3px #ffb54052)'
    bird.style.width=size*.74+'px';bird.style.height=size*.72+'px';paintSky()
  }
  function refresh(){
    if(dead)return
    clearTimeout(quietTimer);cancelAnimationFrame(frame);dirty=true;frame=requestAnimationFrame(draw)
  }
  function halo(x,y,r,a){
    const g=fx.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,gold);g.addColorStop(.24,gold+'6e');g.addColorStop(1,gold+'00');fx.save();fx.globalAlpha=a;fx.fillStyle=g;fx.fillRect(x-r,y-r,2*r,2*r);fx.restore()
  }
  function effects(s,dt,still){
    if(still){fx.clearRect(0,0,w,h);return}
    const {x,y,air,sparkle}=s
    if(sparkle==='land'){burst+=9;glow=.66}
    if(sparkle==='gift'){gift=1;burst+=12}
    if(sparkle==='catch'){burst=16;glow=1}
    if(s.state==='gear'&&s.pose==='pilot15')glow=.32
    if(air){trail.push({x,y,t:clock});burst+=s.state==='send'?2:1}
    const active=s.brake||s.mote||s.flash||air||burst||trail.length||sparks.length||glow||s.offer||s.invitation||gift||hovering||working||s.state==='sleep'
    if(!active&&!hadFx)return
    hadFx=!!active;fx.clearRect(0,0,w,h);fx.save()
    if(!air&&s.state!=='ride'){
      const p=Math.min(1,.23+glow*.47+(hovering?.30:0))
      fx.save();fx.translate(x+s.face*size*.06,rail);fx.scale(1,.105);halo(0,0,size*.42,p);fx.restore()
      if(hovering||working||glow>.02)halo(x+s.face*size*.077,y,size*.35,.17+glow*.24)
    }
    if(s.brake>0){
     fx.save();fx.translate(x,rail-2);fx.scale(-s.face,1);fx.strokeStyle=gold;fx.lineWidth=1.6;
     for(let j=0;j<4;j++){
      const q=(clock*4.7+j*.26)%1;fx.globalAlpha=(1-q)*Math.sqrt(s.brake);
      fx.beginPath();fx.moveTo(3+size*.64*q,-j);fx.lineTo(14+size*q,-j-2);fx.stroke();
      fx.fillStyle=light?'#b17c49':'#ffe1a6';fx.beginPath();fx.arc(size*q*.92,-5-q*(6+2*j),2+6*q,0,tau);fx.fill()
     }
     fx.restore()
    }
    if(s.cork!=null){
     const phase=tau*s.cork;fx.save();fx.globalAlpha=.69*Math.sin(phase*.5);fx.translate(x,y);fx.strokeStyle=gold;fx.lineWidth=1.6;
     fx.beginPath();fx.ellipse(0,0,size*.27,size*.48,-.37,phase-2.1,phase+.25);fx.stroke();fx.restore()
    }
    if(s.mote){
      const m=s.mote,r=size*.094*m.strength
      if(r>.01){
        // A gilded olive with two little enamel leaves, not a HUD marker.
        halo(m.x,m.y,3.6*r,.58*m.strength)
        fx.save();fx.translate(m.x,m.y);fx.scale(r,r);fx.rotate(.46+.15*Math.sin(clock*5))
        fx.lineWidth=.11;fx.strokeStyle='#74410b';fx.lineJoin='round'
        for(const d of [-1,1]){
          fx.save();fx.translate(0,-.9);fx.scale(d,1);fx.rotate(.16*Math.sin(clock*17+d))
          fx.beginPath();fx.moveTo(0,0);fx.quadraticCurveTo(.21,-.79,1.16,-.78)
          fx.quadraticCurveTo(.77,-.02,0,0);fx.fillStyle=d===1?'#91bf45':'#cfdf63';fx.fill()
          fx.strokeStyle='#f9d769';fx.lineWidth=.085;fx.stroke();fx.restore()
        }
        const fruit=fx.createRadialGradient(-.3,-.42,.04,-.12,-.18,1.16)
        fruit.addColorStop(0,'#fffde3');fruit.addColorStop(.31,'#ffe169');fruit.addColorStop(.69,'#f5a500');fruit.addColorStop(1,'#a74706')
        fx.fillStyle=fruit;fx.beginPath();fx.ellipse(0,0,.82,1.09,0,0,tau);fx.fill();fx.stroke()
        fx.lineWidth=.075;fx.strokeStyle='#ffed99';fx.stroke();fx.fillStyle='#fffde3';star(fx,-.4,-.45,.26+.12*Math.sin(clock*8));fx.restore()
      }
    }
    if(s.flash){
      const {x,y,life:k}=s.flash,r=size*(.14+.57*(1-(1-k)**3));
      halo(x,y,r*1.16,(1-k)**3*.75);fx.save();fx.translate(x,y);fx.rotate(k*.46);
      fx.lineWidth=1.1;fx.fillStyle=fx.strokeStyle=gold;fx.globalAlpha=.77*(1-k)**2;
      for(let i=0;i<12;i++){fx.rotate(tau/12);fx.beginPath();fx.arc(0,0,r*.68,.06,.46);fx.stroke();
       fx.beginPath();fx.moveTo(r*.55,0);fx.lineTo(r*.81,0);fx.stroke();star(fx,r,0,(i%3?2.4:5)*(1-k))}
      fx.restore()
    }
    if(s.invitation){const a=s.invitation;fx.save();fx.translate(a.x,a.y-2);fx.strokeStyle=gold;fx.fillStyle=gold;fx.lineWidth=1.25;fx.globalAlpha=.74;fx.beginPath();fx.arc(0,-10,11,.25,Math.PI-.25);fx.stroke();star(fx,11,-6,4);star(fx,-11,-6,3);fx.restore()}
    if(s.offer){const a=s.offer;halo(a.x,a.y-4,16,.82);fx.fillStyle=light?gold:'#fff5b6';star(fx,a.x,a.y-4,4.6+Math.sin(clock*13)*1.1)}
    if(gift>0){
      const a=1-gift,px=x+size*s.face*.22,py=y-size*(.32+a*.46);fx.save();fx.translate(px,py);fx.scale(size*.010,size*.010);fx.strokeStyle=gold;fx.fillStyle=gold;fx.lineWidth=1.2;fx.globalAlpha=Math.min(1,gift*2.6);fx.beginPath();fx.moveTo(0,7);fx.bezierCurveTo(-19,-5,-6,-13,0,-5);fx.bezierCurveTo(6,-13,19,-5,0,7);fx.stroke();star(fx,6,-7,3);fx.restore();gift=Math.max(0,gift-dt*1.1)
    }
    if(s.dream){
      // Three staggered, hand-stroked Zs. Paint in the click-through wake,
      // not the sprite canvas: the trail can drift beyond the helmet.
      const side=x>w*.5?-1:1,baseY=rail-size*.76
      const lift=Math.min(size*.62,Math.max(0,baseY-15))
      fx.save();fx.lineCap=fx.lineJoin='round'
      for(let j=0;j<3;j++){
        const age=s.elapsed-1.12-j*1.12
        if(age<0)continue
        const q=(age/3.36)%1,alpha=s.dream*Math.min(1,q*6,(1-q)*3.4)
        const r=size*(.038+.059*q),x0=x+side*size*(.19+.34*q+.05*Math.sin(7*q+j)),y0=baseY-lift*q
        fx.save();fx.translate(Math.max(12,Math.min(w-12,x0)),Math.max(12,y0))
        fx.rotate(-.17+.19*Math.sin(6*q+j));fx.scale(r,r);fx.globalAlpha=alpha
        fx.beginPath();fx.moveTo(-.75,-.84);fx.quadraticCurveTo(.1,-.92,.73,-.81)
        fx.lineTo(-.77,.77);fx.quadraticCurveTo(-.04,.69,.81,.82)
        fx.strokeStyle=light?'#fffaf0cf':'#241308d9';fx.lineWidth=.79;fx.stroke()
        fx.strokeStyle=light?'#98520d':'#ffdb8b';fx.lineWidth=.42;fx.stroke();fx.restore()
      }
      fx.restore()
    }
    while(trail.length&&clock-trail[0].t>.43)trail.shift()
    fx.fillStyle=fx.strokeStyle=gold
    for(let i=1;i<trail.length;i++){
      const a=trail[i-1],b=trail[i];fx.globalAlpha=(a.y<geometry.ceiling?.26:.53)*(1-(clock-a.t)/.43)
      for(const k of [-1,1]){fx.beginPath();fx.moveTo(a.x,a.y+k*Math.sin(a.t*15)*5);fx.lineTo(b.x,b.y+k*Math.sin(b.t*15)*5);fx.stroke()}
    }
    for(let j=0;j<burst&&sparks.length<105;j++){
      const vx=(Math.random()-.5)*101,vy=-Math.random()*85
      sparks.push({x:x+vx*.14,y:y+vy*.12,vx,vy,life:.36+Math.random()*.56,r:.9+Math.random()*3.5})
    }
    burst=0
    for(let i=sparks.length-1;i>=0;i--){const p=sparks[i];p.life-=dt*1.32;if(p.life<=0){sparks.splice(i,1);continue}p.x+=p.vx*dt;p.y+=p.vy*dt;p.vy+=120*dt;fx.globalAlpha=p.life;fx.fillStyle=p.r>3.8&&!light?'#fff3bd':gold;star(fx,p.x,p.y,p.r*Math.sqrt(p.life))}
    fx.restore();glow=Math.max(0,glow-dt*1.95)
  }
  function draw(now){
    const measured=dirty
    if(dirty){dirty=false;measure()}
    if(!running||dead)return
    const still=motion.matches,calm=manner()==='work'
    const handling=!!grab||returning
    // Auto-follow can lag streaming cards or a growing composer by a few frames.
    // Only a sustained scrolled-up signal from the dock means reading history.
    const scrolled=dock.hasAttribute('data-thread-scrolled-up')
    if(!scrolled)scrolledSince=null
    else scrolledSince??=now
    const reading=!handling&&(offscreen||(scrolled&&now-scrolledSince>=350))
    if(!still&&visible&&!offscreen){
      // Rest includes head turns and planted pivots, even on busy turns.
      if(!handling&&reading)quietTimer=setTimeout(()=>{frame=requestAnimationFrame(draw)},260)
      else frame=requestAnimationFrame(draw)
    }
    if(!measured&&last&&now-last<(cur?.dream>.99?30:14))return
    const dt=last?Math.min(.125,(now-last)/1000):0;last=now;clock+=dt
    if(clock>=clearAt){geometry.ceiling=room();clearAt=clock+((working||cur?.air) ? .12 : .35)}
    if(!reading&&!still&&!calm&&clock-lastSky>.18)paintSky()
    const s=cur=behavior.tick(dt,geometry,{still,reading,working,calm,phase,now:now/1000})
    if(returning&&s.state!=='return'&&s.state!=='carried')returning=false
    if(still||reading){trail.length=sparks.length=0;gift=glow=burst=0}
    if(s.air)phase+=dt*(s.state==='carried'?3:4.4+Math.sin(clock*6)*.95);else phase=0
    const bank=s.bank!=null?'roll'+String(s.bank).padStart(2,'0'):null
    const spin=s.barrel!=null?'barrel'+String(s.barrel).padStart(2,'0'):null
    const beat=Math.floor(phase*12)%12
    const flight=s.aviator?poses['fly'+String(beat).padStart(2,'0')]:frames[beat]
    const landing=s.state==='return'?(s.pose.startsWith('bird')?frames[+s.pose.slice(4)]:poses[s.pose]):null
    const image=landing||(spin?poses[spin]:bank?poses[bank]:(s.air?flight:poses[s.pose]));
    bird.style.transform=`translate3d(${s.x+left}px,${s.y+top}px,0) translate(-50%,-50%)`
    if(bird.dataset.action!==s.state)bird.dataset.action=s.state
    const view=landing?s.pose:spin||bank||(s.air?'wing':s.pose)
    if(bird.dataset.pose!==view)bird.dataset.pose=view
    if(bird.dataset.facing!==String(s.face))bird.dataset.facing=String(s.face)
    // A tall tool card can extend below the perch. Keep the body clickable
    // regardless of the card rectangle; only the aerial pass yields clicks.
    bird.style.pointerEvents=grab||(!s.air&&s.state!=='ride')?'auto':'none'
    bird.style.opacity=reading?'.2':s.air&&!grab?'.93':'1'
    if(image?.naturalWidth){
      // Assigning canvas dimensions erases the bitmap, even at the same size.
      // Keep the previous frame until we can replace it in this very paint.
      const dim=size*1.46,ratio=Math.min(2,window.devicePixelRatio||1)
      if(sprite.width!==Math.ceil(dim*ratio)||sprite.height!==Math.ceil(dim*ratio))fit(wing,dim,dim,ratio)
      else wing.clearRect(0,0,dim,dim)
      wing.save();wing.translate(dim*.5,dim*.5)
      const ankle=s.air?0:size*(154/384)
      wing.translate(0,ankle);wing.scale((s.bankFace&&bank?s.bankFace:s.face)*s.squeeze*(s.depth||1),s.squash*(s.depth||1));wing.rotate(s.tilt);wing.translate(0,-ankle)
      // Maintain the 384-unit animation scale; the outer 32px are overscan for wing and scarf arcs.
      const span=size*448/384
      wing.drawImage(image,-span/2,-span/2,span,span)
      // The wing catches a moving band of light as it breathes. Clip to the actual feathers.
      if(!still&&!s.air&&s.excited>0){
        const k=Math.min(1,1-s.excited/.85)
        const spot=(-.18+.48*Math.min(1,k*1.7))*size
        const light=wing.createLinearGradient(spot-9,14,spot+10,5)
        light.addColorStop(0,'#ffeea500');light.addColorStop(.45,'#fff3bc');light.addColorStop(1,'#fff6d300')
        wing.globalCompositeOperation='source-atop';wing.globalAlpha=.57*Math.sin(k*Math.PI)
        wing.fillStyle=light;wing.fillRect(-size*.48,-size*.33,size*.94,size*.5)
      }
      wing.restore()
    }
    effects(s,dt,still||reading)
  }
  function point(e){const b=bounds.getBoundingClientRect(),scale=b.width/w||1;return {x:(e.clientX-b.left)/scale,y:(e.clientY-b.top)/scale}}
  function flutter(){if(!motion.matches&&running){burst=Math.min(10,burst+4);glow=1}}
  on(dock,'focusin',activate);on(dock,'pointerdown',activate)
  on(dock,'input',e=>{
    if(!e.target.closest('[data-slot="composer-rich-input"]'))return
    activate()
    if(!running||grab||returning)return
    behavior.type();if(manner()==='playful'&&cur?.state!=='sleep')flutter()
  })
  on(bounds,'scroll',()=>{clearAt=0})
  on(window,'focus',e=>{if(e.target===window){offscreen=false;refresh()}})
  on(surface,'pointermove',e=>{
    if(!running||!w||motion.matches||e.pointerType==='touch'&&!grab)return
    const p=point(e)
    if(grab&&grab.id===e.pointerId){
      if(Math.hypot(e.clientX-grab.x,e.clientY-grab.y)>6)grab.dragging=true
      if(grab.dragging){
        behavior.carry(p.x,p.y);bird.style.cursor='grabbing'
        if(!grab.awake){grab.awake=true;refresh()}
      }
    }else if(!e.buttons){
      const el=e.target
      const blank=el===bounds||el.matches?.('[data-slot="aui_thread-content"],[data-slot="aui_thread-viewport"],[data-slot="thread"]')
      behavior.point(p.x,p.y,!!blank)
    }
  })
  on(surface,'pointerleave',e=>{if(e.target===surface&&!grab){behavior.leave();hovering=false}})
  on(bird,'pointerenter',()=>{hovering=true;behavior.pet(true);flutter()})
  on(bird,'pointerleave',()=>{hovering=false;behavior.pet(false)})
  on(bird,'pointerdown',e=>{if(!e.isPrimary||e.button!==0||motion.matches)return;ignore=0;grab={id:e.pointerId,x:e.clientX,y:e.clientY};bird.setPointerCapture(e.pointerId)})
  function drop(e){
    if(!grab||e?.pointerId!=null&&e.pointerId!==grab.id)return
    const dragged=grab.dragging;grab=null;bird.style.cursor='pointer'
    if(!dragged)return
    // Capture ends on release. Keep the return visible over the transcript
    // without claiming clicks or mistaking a pinned scroll for user intent.
    if(e?.type==='pointerup'){const p=point(e);behavior.carry(p.x,p.y)}
    returning=true;behavior.release();behavior.pet(false);hovering=false
    ignore=performance.now()+400;flutter();refresh()
  }
  for(const k of ['pointerup','pointercancel','lostpointercapture'])on(bird,k,drop)
  on(window,'blur',e=>{if(e.target!==window)return;offscreen=true;drop();behavior.leave();hovering=false;refresh()})
  on(bird,'mousedown',e=>e.preventDefault())
  on(bird,'click',e=>{if(e.detail&&performance.now()<ignore){e.preventDefault();return}activate();play()})
  on(document,'visibilitychange',refresh);on(motion,'change',refresh);on(window,'resize',refresh)
  for(const im of [...frames,...Object.values(poses)])on(im,'load',refresh)
  const resize=new ResizeObserver(refresh);resize.observe(bounds);resize.observe(dock);resize.observe(icarusInput(dock))
  const attrs=new MutationObserver(refresh);attrs.observe(document.documentElement,{attributeFilter:['class']});attrs.observe(dock,{attributeFilter:['data-popped-out','data-thread-scrolled-up']});attrs.observe(surface,{attributeFilter:['data-chat-landing']})
  const intersection=new IntersectionObserver(([entry])=>{visible=entry.isIntersecting;refresh()});intersection.observe(dock)
  refresh()
  return {
    dock,refresh,open,close,repose,available:()=>bounds.isConnected&&bounds.clientWidth>0&&dock.clientWidth>0&&!dock.closest('[data-pane-hidden]'),
    send(){close(false);if(!motion.matches&&running&&!grab&&!returning){const nod=manner()==='work';behavior.send(nod);burst=nod?0:10;glow=nod?.23:.72}},
    destroy(){dead=true;unbusy();close(false);events.abort();resize.disconnect();attrs.disconnect();intersection.disconnect();clearTimeout(quietTimer);cancelAnimationFrame(frame);for(const c of [sky,wake,sprite])c.width=c.height=0;runway.remove();sky.remove();wake.remove();bird.remove()}
  }
}
