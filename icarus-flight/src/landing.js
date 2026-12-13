// Iggy's crash choreography, in CSS pixels. The toe plane is fixed in every grounded cel.
function crashPath({x,y,left,right,rail,size,hit}){
 const clamp=u=>Math.max(0,Math.min(1,u)),ease=u=>(u=clamp(u),u*u*(3-2*u));
 const floor=rail-size*154/384,impact=Math.min(right,Math.max(left,hit.x));
 const high=Math.max(size*.46,Math.min(y-size*.24,hit.y-size*1.33,floor-size*1.6));
 const bounce=y>high+size*.74,apex=bounce?.39:.16,duration=apex+.49;
 const dir=impact<=(left+right)/2?1:-1,space=dir>0?right-impact:impact-left;
 const step=Math.min(space*.485,size*1.27);
 return function pose(age){
  const t=age-duration;
  if(t<0){
   const v=clamp(age/apex),u=clamp((age-apex)/(duration-apex));
   return {beat:'fall',x:x+(impact-x)*ease(age/(duration*.83)),
    y:high+(y-high)*(1-v)**2+(floor-high)*u*u,
    angle:(bounce?-1.32:-.38)*Math.sin(Math.PI*v)+.96*Math.sin(Math.PI*u*.93),u,dir:1};
  }
  const common={x:impact,y:floor,angle:0,dir,t};
  if(t<.29)return {...common,beat:'land',frame:Math.floor(7*t/.29)};
  if(t<.87)return {...common,beat:'shake',frame:7+Math.floor(13*(t-.29)/.58)};
  if(t<1.57){
   const j=(t-.87)/.35,i=Math.floor(j),u=j-i,arc=Math.sin(Math.PI*clamp((u-.14)/.69));
   return {...common,beat:'hop',x:impact+dir*step*(i+ease((u-.14)/.69)),y:floor-size*(i?.27:.39)*arc,
    frame:20+Math.min(7,Math.floor(8*u))};
  }
  const q=clamp((t-1.57)/.49);
  return {...common,x:impact+dir*2*step,beat:'smile',frame:28+Math.round(11*q)};
 }
}

// Each displaced character is the browser's own glyph, painted as an offset shadow.
// Geometry only: no text getter, copied glyphs, changes to editable content or selection.
function typeBurst(bounds,dock,box,scale,rail,width,size,light){
 const list=[],title=dock.querySelector('.discovery-landing-heading');
 const zones=title?[title]:Array.from(bounds.querySelectorAll('[data-slot="aui_assistant-message-content"] .aui-md.prose,[data-slot="aui_user-inline-text"]')).reverse();
 const clamp=(x,a,b)=>Math.min(b,Math.max(a,x));
 const fallback={x:width*.46,y:rail-size*1.12};
 const noop={hit:fallback,empty:true,draw(){},clear(){}};
 if(!globalThis.Highlight||!globalThis.CSS?.highlights||!zones.length)return noop;
 // Start at the last visible row. A long reply's first lines can be behind
 // the pinned question, and the last paragraph may extend below the dock.
 let budget=1700,remainingNodes=220;
 const edge=box.top+(rail-7)*scale;
 for(const zone of zones.slice(0,20)){
  const rect=zone.getBoundingClientRect();if(rect.bottom<box.top||rect.top>=edge||!rect.height)continue;
  const nodes=document.createTreeWalker(zone,NodeFilter.SHOW_TEXT);
  for(let n=nodes.lastChild();n&&budget>0&&remainingNodes-->0;n=nodes.previousNode()){
   const el=n.parentElement;
   if(!n.length||!el||el.closest('button,svg,textarea,input,select,[contenteditable],[aria-hidden="true"],[data-slot="composer-surface"],pre,code,[hidden],script,style'))continue;
   const range=document.createRange();range.selectNodeContents(n);const rect=range.getBoundingClientRect();
   if(!rect.width||rect.bottom<=box.top||rect.top>=edge||getComputedStyle(el).visibility!=='visible')continue;
   let end=n.length;
   if(rect.bottom>edge){
    let lo=0,hi=end;
    while(lo<hi){const mid=(lo+hi)>>>1;range.setStart(n,mid);range.setEnd(n,mid+1);if(range.getBoundingClientRect().bottom<=edge)lo=mid+1;else hi=mid}
    end=lo
   }
   for(let i=end-1;i>=0&&budget>0;i--){
    budget--;range.setStart(n,i);range.setEnd(n,i+1);const r=range.getBoundingClientRect();
    const x=(r.left+r.width*.5-box.left)/scale,y=(r.top+r.height*.5-box.top)/scale;
    if(y<Math.min(62,rail*.24))break;
    if(r.width<2*scale||y>rail-7||x<18||x>width-18||r.height>80*scale)continue;
    const last=list.at(-1);if(last&&last.x===x&&last.y===y&&last.range.startContainer===n){last.range.setStart(n,i);continue}
    list.push({x,y,range:range.cloneRange(),h:r.height/scale})
   }
  }
  if(list.length>=1250||!budget||remainingNodes<=0)break
 }
 if(!list.length)return noop;
 const wanted=title?width*.40:width*.34;
 const rank=p=>Math.abs(p.x-wanted)*.78+Math.abs(p.y-(rail-size*1.05))*.34-p.h*.91;
 const target=list.reduce((a,b)=>rank(a)<rank(b)?a:b);
 const hit={x:target.x,y:target.y};
 const radius=title?Math.min(222,width*.31):Math.min(265,width*.44);
 const glyphs=list.map(p=>({...p,d:Math.hypot(p.x-hit.x,.89*(p.y-hit.y))})).filter(p=>p.d<radius).sort((a,b)=>a.d-b.d).slice(0,title?82:360);
 // Pair nearby glyphs on the same baseline. Every pair has its own trajectory
 // and can touch the rail without dragging a higher row underground.
 const rows=new Map(),chosen=[];
 for(const p of glyphs){
  const row=Math.round(p.y)*2+Number(p.x<hit.x);
  if(!rows.has(row))rows.set(row,[]);
  rows.get(row).push(p)
 }
 for(const row of rows.values()){
  row.sort((a,b)=>a.x-b.x);
  for(let i=0;i<row.length;){
   const p=row[i++],next=row[i];
   const other=!title&&next&&next.x-p.x<18?row[i++]:null;
   chosen.push({...p,ranges:other?[p.range,other.range]:[p.range],right:other?.x??p.x})
  }
 }
 // Start the return at the top of the displaced passage. Each arc plays
 // backward on its own clock, then the line seals left to right.
 chosen.sort((a,b)=>Math.round(a.y)-Math.round(b.y)||a.x-b.x);
 const room=[];
 const token='icarus-'+Math.random().toString(36).slice(2)+'-';
 let sheet=null,begin=null,done=false;
 function clear(){
  for(const p of chosen)if(p.key)CSS.highlights.delete(p.key);
  for(const anim of room)anim.cancel();room.length=0;
  sheet?.remove();sheet=null;done=true;chosen.length=0
 }
 function start(age){
  begin=age;sheet=document.createElement('style');sheet.dataset.icarusLetters='';
  sheet.textContent=chosen.map((_,i)=>`::highlight(${token+i}) { color: transparent; text-shadow: none; }`).join('\n');document.head.appendChild(sheet);
  if(!sheet.sheet||sheet.sheet.cssRules.length!==chosen.length){clear();return}
  // Chromium clips highlight shadows to the element’s normal paint bounds. Reserve
  // ink overflow with an invisible shadow, not by changing layout or editing nodes.
  const parents=new Set(glyphs.map(p=>p.range.startContainer.parentElement));
  const clips=new Set();
  for(const el of parents){
   for(let a=el;a&&a!==bounds&&a!==dock&&!a.matches('[data-slot="aui_thread-viewport"]');a=a.parentElement){
    if(!clips.has(a)&&a.matches('.aui-md,[data-slot="aui_assistant-message-content"],[data-slot="aui_assistant-message-root"],[data-slot="aui_user-inline-text"]')&&getComputedStyle(a).overflow==='hidden')clips.add(a)
   }
  }
  // Open only the message's ink clipping, never its scroll viewport. Canceling
  // the animation releases the original cascade, even on early retry.
  // Desktop pins the user question with a top inset on the response. Preserve
  // that edge while allowing the bottom 22px of the pile onto the input rim.
  const responses=new Set([...parents].map(el=>el.closest('[data-slot="aui_response-group"]')).filter(Boolean));
  for(const el of responses){
   const inset=/^inset\(([-.\d]+px) 0px 0px(?: 0px)?\)$/.exec(getComputedStyle(el).clipPath);
   if(!inset)continue;
   const extra=Math.max(0,Math.ceil((edge-el.getBoundingClientRect().bottom)/scale)+9);
   const mask={clipPath:`inset(${inset[1]} 0px -${extra}px 0px)`};
   room.push(el.animate([mask,mask],{duration:6500,fill:'both'}))
  }
  for(const el of clips){
   const ink={overflow:'clip',overflowClipMargin:'420px'};
   if(getComputedStyle(el).display==='block')ink.display='flow-root';
   room.push(el.animate([ink,ink],{duration:6500,fill:'both'}))
  }
  for(const el of parents){
   if(!el?.animate)continue;
   const shadow='-380px -390px 0 transparent,380px -390px 0 transparent,0 540px transparent';
   room.push(el.animate([{textShadow:shadow},{textShadow:shadow}],{duration:6500,fill:'both'}))
  }
  chosen.forEach((p,i)=>{
   p.key=token+i;p.rule=sheet.sheet.cssRules[i].style;
   const side=p.x<hit.x?-1:1;
   p.delay=Math.min(.23,p.d*.00093);
   p.finish=4.26+1.23*i/Math.max(1,chosen.length-1);
   p.air=.90+Math.random()*.36;
   p.lift=Math.min(p.y-17,size*(.98+Math.random()*1.94));
   p.spin=(Math.random()-.5)*size*.46;
   const roomX=side<0?p.x-14:width-p.right-14;
   p.dx=side*Math.min(roomX,Math.min(size*3.18,roomX)*(.09+Math.random()*.91));
   // A low irregular heap, with a few loose letters on either end.
   const mound=Math.max(0,1-Math.abs(p.x+p.dx-hit.x)/(size*3.3));
   p.drop=rail-p.y-Math.max(7,p.h*.39)-Math.random()*(7+25*mound);
   p.rebound=(.07+Math.random()*.17)*size;
   p.color=i%5===0?(light?'#a25e05':'#ffcb65'):i%7===0?(light?'#006b87':'#93efff'):(light?'#191829':'#fff6df');
  })
 }
 function draw(age,pose){
  if(done)return;
  if(begin===null){
   if(pose.beat==='fall'&&(!pose.u||pose.y+size*.34<hit.y))return;
   start(age)
  }
  const time=age-begin;
  if(time>=5.57){clear();return}
  // Run the same clock backward: reverse the little bounces first, then the
  // ballistic arc. Stagger in reading order instead of snapping the wall shut.
  const back=time>=2.54;

  for(const p of chosen){
   const t=back?(p.finish-time)*(p.air+.395)/1.70:time-p.delay;
   if(t<0){if(p.active){CSS.highlights.delete(p.key);p.active=false}continue}
   if(!p.active){CSS.highlights.set(p.key,new Highlight(...p.ranges));p.active=true}
   const u=clamp(t/p.air,0,1),v=clamp((t-p.air)/.255,0,1),w=clamp((t-p.air-.255)/.14,0,1);
   const rebound=4*p.rebound*(v*(1-v)+.22*w*(1-w));
   const dx=clamp(p.dx*(.92*u*(1.7-.7*u)+.065*v+.015*w)+p.spin*Math.sin(2*Math.PI*u),9-p.x,width-9-p.right);
   const dy=Math.max(14-p.y,p.drop*u*u-4*p.lift*u*(1-u)-rebound);
   // A single sweep across the still pile signals the change of direction.
   const sweep=Math.abs((time-2.07)/.51-(p.x+p.dx)/width)<.078;
   const lock=back&&t<.16;
   const color=lock?(light?'#a86300':'#ffdc8a'):sweep||back&&t<p.air+.35?(light?'#00666d':'#92f8eb'):p.color;
   const glint=lock||sweep?`, ${dx.toFixed(1)}px ${dy.toFixed(1)}px 5px ${color}`:'';
   p.rule.textShadow=`${dx.toFixed(1)}px ${dy.toFixed(1)}px 0 ${color}${glint}`
  }
 }
 return {hit,draw,clear}
}

function iggyLanding({bounds,dock,host,root,frames,poses,x,y,w,h,light,ratio,stepSize}){
 const box=bounds.getBoundingClientRect(),scale=box.width/w||1;
 const bar=icarusPerchRect(dock);
 const rail=Math.max(46,Math.min(box.height/scale,(bar.top-box.top)/scale));
 const size=Math.max(28,Math.min(108,stepSize*1.09,bar.width/scale*.23,rail*.36));
 const left=Math.max(size*.53,(bar.left-box.left)/scale+size*.59),right=Math.max(left,(bar.right-box.left)/scale-size*.59);
 const letters=typeBurst(bounds,dock,box,scale,rail,w,size,light);
 const plan=crashPath({x,y,left,right,rail,size,hit:letters.hit});
 const layer=document.createElement('canvas');layer.dataset.icarusLanding='';layer.setAttribute('aria-hidden','true');
 const height=Math.max(rail+3,h);layer.style.cssText=`position:absolute;pointer-events:none;left:${root.style.left};top:${root.style.top};width:${w}px;height:${height}px;z-index:33;`;
 layer.width=Math.round(w*ratio);layer.height=Math.round(height*ratio);host.appendChild(layer);
 const c=layer.getContext('2d');c.setTransform(ratio,0,0,ratio,0,0);c.imageSmoothingQuality='high';
 function draw(age){
  const p=plan(age),fall=p.beat==='fall';
  layer.dataset.beat=p.beat;layer.dataset.cel=fall?'fall':String(p.frame);
  letters.draw(age,p);c.clearRect(0,0,w,height);
  if(letters.empty&&!fall&&p.t<.87){
   // An empty chat has no real glyphs to displace. Toss our own name, not mock text.
   c.save();c.font='bold 19px Georgia, serif';c.textAlign='center';
   for(let j=0;j<12;j++){
    const u=Math.min(1,p.t/(.52+.03*j)),d=j%2?-1:1;
    c.save();c.globalAlpha=1-u*u;c.fillStyle=j%3===0?(light?'#a25e05':'#ffcb65'):(light?'#191829':'#fff6df');
    c.translate(p.x+d*u*size*(.7+.18*j),rail-15-size*(1.28+(j%4)*.49)*4*u*(1-u));
    c.rotate(d*u*4);c.fillText('ICARUS'[j%6],0,0);c.restore()
   }
   c.restore()
  }
  if(!fall){
   const k=Math.max(0,1-p.t/.29),shine=light?'#c17816':'#ffd68c';
   c.save();c.translate(p.x,rail);c.fillStyle='rgba(87,52,17,.23)';c.beginPath();c.ellipse(0,0,size*.23,2.1,0,0,Math.PI*2);c.fill();
   if(k>0){c.globalAlpha=k;c.lineWidth=1.8;c.strokeStyle=shine;c.beginPath();c.ellipse(0,0,size*(.88-.75*k),size*(.09-.084*k),0,Math.PI,2*Math.PI);c.stroke()}
   if(p.t<.84){
    for(let i=0;i<12;i++){const q=Math.min(1,p.t/(.47+.033*i)),d=i%2?-1:1;
     c.save();c.translate(d*size*(.14+q*(.36+.079*i)),-size*(.14+(.46+.17*(i%4))*4*q*(1-q)));c.rotate(q*7+i);c.globalAlpha=1-q;c.fillStyle=i%3?shine:'#51cdd9';c.fillRect(-2,-2,4+i%3,4);c.restore()}
   }
   c.restore()
  }
  const image=fall?frames[Math.floor(age*31)%12]:poses['recover'+String(p.frame).padStart(2,'0')];
  if(!image?.naturalWidth)return;
  const impact=fall?0:Math.max(0,1-p.t/.16);
  c.save();c.translate(p.x+Math.sin(p.t*132||0)*impact*3.2,p.y);c.scale(p.dir,1);c.rotate(p.angle);c.shadowColor='#29101e52';c.shadowBlur=4;c.shadowOffsetY=2;
  const sz=size*448/384;c.drawImage(image,-sz/2,-sz/2,sz,sz);c.restore()
 }
 return {draw,clear(){letters.clear();layer.remove();layer.width=layer.height=0}}
}
