// Local behavioral animation, in CSS pixels and seconds. No timers, document or chat data.
function messenger(random=Math.random,patrol={}){
 const pick=(a,b)=>a+(b-a)*random(), {abs,min,max,sin,cos,PI}=Math;
 const bound=(x,l,h)=>min(h,max(l,x)),smooth=u=>u*u*(3-2*u),mix=(a,b,t)=>a+(b-a)*t;
 let t=0,state='rest',age=0,until=1.25,face=-1,direction=-1,turn=0,u=.92,target=u,walk=0,flight=null,walks=0;
 let nextTour=pick(6,12),nextBlink=pick(1.3,2.8),lastType=-20,lastTouch=0,lastOffer=-20;
 // Naps use their own clock. Passing the pointer over the thread, streaming
 // and drafting aren't requests to wake him. Petting him is.
 let nextNap=pick(92,115),napStart=0,napEnd=0,wakeRequested=false;
 let quietAt=0,scout=null,stroll=1,gearAt=null,lastBit='',peek=false;
 let previousTrick='',twoBack='',slide=null,walkStreak=0;
 let nextSeat=16,seatedAt=null;
 function nextTrick(){
  // Re-roll after each departure, not a shuffled playlist. Penalize A/B/A without
  // excluding it, so no position or next move ever becomes forced.
  const pool=['barrel','skid','glide','swoop'].filter(x=>x!==previousTrick);
  let chosen=pool[Math.floor(random()*pool.length)];
  if(chosen===twoBack&&random()<.65)chosen=pool.filter(x=>x!==chosen)[Math.floor(random()*2)];
  twoBack=previousTrick;previousTrick=chosen;return chosen
 }
 function quiet(){quietAt=t;scout=null;gearAt=null;if(state==='gear'||state==='unclip')go('rest',1.2)}
 function restTime(calm){return calm?pick(1.65,3.65):pick(.65,1.9)}
 let pointer=null,hover=false,offer=null,grab=null,drop=null,shortHop=0,sendPending=false,excited=0,prev=null;
 let sparkle=null,actions=0,approach=false,glance=0,land=0,fold=0;
 function go(s,end=1){if(s==='walk')walk=0;state=s;age=0;until=end}
 function turnTo(dir){if(dir!==face){turn=.145;face=dir}}
 function touch(){if(t-lastTouch>80)excited=.48;lastTouch=t}
 let invited=-1, visiting=null, yaw=-1, attention=0, helloUntil=1.05,hoverSince=0;
 // Signed yaw is continuous through the frontal view. A reversing bird must finish
 // the turn before the stride resumes; the foot contact doesn't slide backwards.
 const frame=(name,n)=>name+String(n).padStart(2,'0');
 function pivot(to,dt){
  // Finish the support change before reversing. A complete turn must pass through frame 24.
  const goal=to*yaw<0?0:to,rate=dt/.414;
  yaw+=bound(goal-yaw,-rate,rate);if(abs(yaw-goal)<.001)yaw=goal
 }
 function gaze(){
  if(yaw!==0)return frame('pivot',Math.round((1-abs(yaw))*24));
  return t>=nextBlink?'shut':attention>1.03&&attention%3.55<1.78?'tilt':'front'
 }
 function dismount(){invited=-1;if(visiting){visiting=null;drop=prev;}}
 function point(x,y,empty=false){
  if(!pointer||pointer.empty!==empty||Math.hypot(pointer.x-x,pointer.y-y)>2){
   if(visiting&&(!empty||Math.hypot(pointer.x-x,pointer.y-y)>Math.max(20,(t-pointer.t)*770)))dismount();
   pointer={x,y,t,empty};touch()
  }
 }
 function leave(){dismount();pointer=null;offer=null;hover=false;approach=false}
 function pet(value){
  if(value){quiet();hoverSince=t;touch();glance=.65;excited=.4;offer=null;if(state==='sleep')wakeRequested=true}
  else if(hover&&t-hoverSince>=.16&&!grab&&!flight){invited=t+2.2;glance=.72}
  hover=value
 }
 function type(){
  // Acknowledge a new burst without resetting the current stride, gear or flight.
  const first=t-lastType>3;dismount();touch();offer=null;lastType=t;
  if(first&&!grab&&!scout&&state==='rest'){glance=.19;excited=.32}
 }
 function send(nod=false){quiet();invited=-1;visiting=null;touch();sendPending=!nod;offer=null;grab=drop=null;shortHop=nod?.2:0;lastType=nod?t:-20;if(nod)go('rest',.42)}
 function response(){helloUntil=t+1.64;if(state!=='sleep'&&!flight&&!grab){excited=.8;shortHop=.34;glance=.62}}
 function carry(x,y){fold=0;quiet();sendPending=false;invited=-1;visiting=drop=null;touch();grab={x,y};flight=offer=null;go('carried')}
 function release(){
  if(!grab)return;
  // A captured pointer can be well outside the window. Continue from the
  // rendered carry and let this explicit gesture supersede a prior keystroke.
  drop=prev?.state==='carried'?prev:grab;grab=null;hover=false;lastType=-20;touch()
 }
 function settle(keepTour=false){fold=0;if(state==='sleep'||!keepTour)nextNap=t+pick(92,115);slide=null;quiet();yaw=face;attention=0;invited=-1;visiting=null;flight=grab=drop=offer=null;sendPending=false;shortHop=0;hover=false;pointer=null;u=bound(u,.07,.93);face=u>.5?-1:1;go('rest',1.8);if(!keepTour)nextTour=t+pick(6,12);lastTouch=t}
 function tick(dt,b,opts={}){
  t+=dt;age+=dt;const {w,h,left,right,size,rail}=b,span=max(1,right-left),safe=size*.49;
  // Only the hard floor spans mounts and paused animation clocks (seconds).
  const now=opts.now??t,cooling=now<(patrol.nextAllowed??0);
  if(sendPending&&cooling)send(true); // Consume this send as a nod, never queue it.
  const base=rail-size*(154/384),px=left+span*u,ts=opts.still,reading=opts.reading;
  const airY=max(safe,base),dirX=(v,delta)=>v>delta?1:v< -delta?-1:face;
  const pace=.545*size,stride=size*(1.96/7.19),halfStep=stride/(span*2);
  function footfall(goal){
   // An unprompted walk ends in double support. Do not slide the last toe up to a pixel target.
   const steps=Math.round((goal-u)/halfStep);
   return u+bound(steps,-Math.floor(u/halfStep),Math.floor((1-u)/halfStep))*halfStep
  }
  // Chat is fly-through; reserve the heading only on the welcome screen.
  const floorOfText=max(0,b.ceiling||0),skyTop=b.landing?floorOfText:0,moteTop=skyTop+size*.29;
  const free=rail-skyTop>size*(b.landing?2.4:1.13)&&w>size*2.25;
  if(!free&&scout)quiet();
  if(opts.working)touch();
  const typing=t-lastType<2.25;
  if(!free&&state==='roam')settle(true);
  if(typing&&!grab){
    // Do not replay a dropped cursor flight after the author stops typing.
    drop=visiting=offer=null;invited=-1;approach=false;
    if(state==='ride'||state==='visit')go('rest',2.2);
    // A nod switches a flight to rest; ordinary typing leaves it alone.
    if(flight&&state==='rest'){flight=null;u=bound(((prev?.x??px)-left)/span,.05,.95);yaw=face}
  }
  if(ts){settle();u=.92;face=-1;return prev={x:left+span*u,y:base,face,state:'rest',pose:'front',squash:1,squeeze:1,tilt:0,air:false,alt:0}}
  if(reading){if(state!=='rest'||flight||grab||sendPending||drop||hover||invited>t)settle(true);quiet();lastTouch=t;return prev={x:px,y:base,face,state:'rest',pose:'rest',squash:1,squeeze:1,tilt:0,air:false,alt:0}}
  if(t>nextBlink+.12)nextBlink=t+pick(2.2,5.5);
  sparkle=null;turn=max(0,turn-dt);glance=max(0,glance-dt);shortHop=max(0,shortHop-dt);excited=max(0,excited-dt);land=max(0,land-dt);
  const close=pointer&&Math.hypot(pointer.x-px,pointer.y-base)<size*2.7;
  function takeoff(kind,end,seconds,from=prev){
   const startX=from?.x??px,startY=from?.y??base;
   const side=kind==='roam'&&scout?scout.dir:startX>w*.5?-1:1;
   const far=side<0?pick(.085,.17):pick(.83,.915);
   const summit=pick(.16,.32);
   const trick=kind==='roam'?nextTrick():'glide';
   if(trick==='skid')end=side<0?pick(.105,.26):pick(.74,.895);
   flight={sx:startX,sy:startY,side,far,summit,end,bend:pick(-1,1),style:Math.floor(random()*3),trick};
   scout=null;offer=null;approach=false;go(kind,seconds);
   if(kind==='roam'||kind==='send'){
    // Charge at departure even if interrupted. Manual returns are exempt.
    patrol.nextAllowed=now+60;nextTour=t+pick(61,74)
   }
  }
  const welcome=pointer?.empty&&!hover&&pointer.x>safe&&pointer.x<w-safe&&pointer.y>size*.9&&pointer.y<rail-size*1.04;
  if(visiting&&(!welcome||t-visiting.t>6))dismount();
  if(!flight&&!visiting&&!grab&&!typing&&welcome&&t<invited&&t-pointer.t>.72){
   visiting={x:px,y:base,t};offer=null;invited=-1;go('visit');nextTour=max(nextTour,t+10)
  }
  if(visiting){
   const k=bound(age/.89,0,1),q=smooth(k),arrival=k>=1;
   const tx=pointer.x-(arrival?0:face*size*.047),ty=pointer.y-size*(154/384)-1;
   const lag=arrival&&prev?.state==='ride'?1-Math.exp(-dt*20):1;
   const x=mix(prev?.x??px,mix(visiting.x,tx,q),lag),y=mix(prev?.y??base,max(safe,mix(visiting.y,ty,q)-sin(q*PI)*size*.93),lag);
   if(!arrival)face=tx>=visiting.x?1:-1;else state='ride';
   if(!arrival)yaw=face;else pivot(0,dt);attention=age-.89;
   const pose=!arrival?'bow':gaze();
   return prev={state,x,y,face,pose,tilt:arrival?0:-.28*cos(q*PI),squash:1-.09*sin(bound((age-.89)/.24,0,1)*PI),squeeze:1,air:!arrival,alt:1,sparkle:arrival&&prev?.state!=='ride'?'land':null};
  }
  if(sendPending){sendPending=false;takeoff('send',pick(.74,.94),2.58)}
  else if(drop){
   const x=bound(drop.x,safe,w-safe),y=bound(drop.y,safe,airY);drop=null;
   // Keep the last carried heading. A low drop gets a small catch of air,
   // not a full-speed dive or a mirror flip on the last frame.
   const height=max(0,base-y),approach=.44+min(.64,height/970);
   takeoff('return',bound((x+face*size*.44-left)/span,.05,.95),approach+.72,{x,y});
   flight.heading=face;flight.phase=opts.phase??0;
   flight.gap=min(size*.45,max(size*.17,height*.57),max(0,base-safe));
  }
  if(grab){
   const x=bound(grab.x,safe,w-safe),y=bound(grab.y,safe,airY);
   if(prev&&abs(x-prev.x)>1)face=x>prev.x?1:-1;
   return prev={x,y,face,state:'carried',air:true,tilt:-.12,squeeze:1,squash:1,alt:1}
  }
  if(fold>0&&!flight){
   fold=max(0,fold-dt);
   return prev={state,x:px,y:base,face,pose:frame('flare',37-Math.round(9*fold/.24)),air:false,tilt:0,squash:1,squeeze:1,alt:0}
  }
  // Only tuck at a planted profile, never halfway through a turn, landing or trick.
  if(state==='rest'&&t>=nextNap&&!hover&&!offer&&!scout&&!flight&&t>invited&&
     yaw===face&&land<=0&&shortHop<=0&&t>=helloUntil&&rail>size){
   napStart=now;napEnd=now+pick(30,60);wakeRequested=false;nextNap=t+pick(215,300);
   peek=false;attention=0;excited=0;go('sleep')
  }
  if(state==='sleep'){
   // Use monotonic elapsed seconds rather than counting frames.
   if(wakeRequested){
    // Reverse only as far as the head has dipped when petted on the way down.
    napEnd=min(napEnd,now+.94*bound((now-napStart)/1.27,0,1));wakeRequested=false
   }
   const elapsed=Math.max(0,now-napStart),leftToSleep=napEnd-now
   if(leftToSleep>0){
    const k=bound(Math.min(elapsed/1.27,leftToSleep/.94),0,1),breath=sin(elapsed*1.78);
    const dream=smooth(bound((elapsed-1.1)/.65,0,1))*smooth(bound((leftToSleep-.82)/.7,0,1));
    return prev={state,x:px,y:base,face,pose:frame('nap',Math.round(24*k)),air:false,
     squash:1+dream*.024*breath,squeeze:1-dream*.009*breath,tilt:0,alt:0,dream,elapsed}
   }
   nextNap=t+pick(150,260);nextTour=max(nextTour,t+pick(6,11));nextSeat=max(nextSeat,t+12);
   nextBlink=t+pick(1,2);helloUntil=0;lastTouch=t;glance=0;go('rest',1.1)
  }
  const idle=t-quietAt;
  const canExplore=!cooling&&!flight&&!hover&&!offer&&free&&t>invited&&state!=='sleep';
  if(!canExplore&&scout)quiet();
  if(state==='skid'&&slide){
   const q=bound(age/.74,0,1),travel=1-(1-q)**3;
   u=bound(slide.start+face*slide.length*travel,.04,.96);
   if(q<1)return prev={state,x:left+span*u,y:base,face,air:false,pose:frame('skid',Math.round(19*q)),tilt:0,squash:1,squeeze:1,alt:0,brake:1-travel};
   slide=null;go('unclip')
  }
  if(state==='unclip'){
   const i=21-min(21,Math.floor(age*27));
   if(age<.825)return prev={state,x:px,y:base,face,air:false,pose:frame('pilot',i),tilt:0,squash:1,squeeze:1,alt:0};
   yaw=0;helloUntil=t+.55;go('rest',restTime(opts.calm));
   nextSeat=t+.48
  }
  // Settle onto the rim after folding the goggles away. The feet cross the
  // rim in the artwork; the button and the body anchor never move below it.
  if(state==='rest'&&t>=nextSeat&&!flight&&!hover&&!offer&&!scout&&t>invited&&
     nextTour-t>11&&span>size*.9&&land<=0&&shortHop<=0){
   seatedAt=null;go('sit');nextSeat=t+pick(30,38)
  }
  if(state==='sit'){
   pivot(0,dt)
   if(yaw===0&&seatedAt===null)seatedAt=t
   const k=seatedAt===null?-1:Math.floor((t-seatedAt)*22)
   // 16 frames down, two full loops, then stand via the same planted poses.
   if(k<128){
    const i=k<16?k:k<112?16+(k-16)%48:127-k
    return prev={state,x:px,y:base,face:yaw===0?face:Math.sign(yaw),pose:k<0?gaze():frame('ledge',i),air:false,tilt:0,squash:1,squeeze:1,alt:0}
   }
   // Finish standing facing forward. Don't replay an old glance or nod.
   peek=false;shortHop=0;attention=0;helloUntil=t+.55;go('rest',restTime(opts.calm))
  }
  if(canExplore&&!scout&&t>=nextTour-3.85&&state==='walk'&&yaw===face){
   // Complete the support step instead of restarting the stride midair for a new target.
   const remaining=(Math.floor(walk*2+1)-walk*2)*halfStep;
   if(abs(target-u)>remaining)target=u+face*remaining;
  }
  if(canExplore&&!scout&&t>=nextTour-3.14&&state!=='walk'){
   const dir=px>w*.5?-1:1;
   scout={at:t,dir};turnTo(dir);target=footfall(bound(u+dir*Math.min(.31,size*.83/span),.015,.985));go('walk',2);
  }
  if(scout&&t-scout.at>=1.24){
   if(state!=='gear'){go('gear',2);gearAt=null;face=scout.dir}
   pivot(0,dt);
   if(yaw===0&&gearAt===null)gearAt=t;
   const k=gearAt===null?-1:t-gearAt;
   if(k<1.29||t<nextTour){
    const idx=k<.82?Math.floor(19*k):k<.994?15:min(21,16+Math.floor((k-.994)*24));
    const mote={x:bound(px+face*size*.65,15,w-15),y:max(moteTop,base-size*(.43+.12*sin(7*age))),strength:1};
    return prev={state,x:px,y:base,face,pose:k<0?gaze():frame('pilot',idx),tilt:0,air:false,squash:1,squeeze:1,alt:0,mote};
   }
   yaw=face;gearAt=null;
   const dest=b.landing?pick(.25,.88):scout.dir<0?pick(.44,.71):pick(.29,.56);
   takeoff('roam',dest,pick(4.25,5.05));
  }
  if(!flight&&!scout&&!(canExplore&&t>=nextTour-4.75&&state==='rest')&&!(welcome&&t<invited)&&age>until&&state!=='sleep'){
   if(state==='walk'){target=u;go('rest',restTime(opts.calm))}
   else if(state==='rest'&&!hover&&!offer&&(typing||!opts.working)&&(!opts.calm||idle>1.2)){
    const a=random();actions++;
    if(actions===1||(!walkStreak&&a<.92)||a<(walkStreak>=3?.31:.73)){
     walkStreak++;
     walks++;direction=walks===1?-1:u>.72?-1:u<.28?1:random()<.71?-direction:direction;
     const distance=min(span*pick(.32,.62),size*pick(1.55,3.45));
     target=footfall(bound(u+direction*distance/span,.018,.982));
     stroll=pick(.85,1.24);turnTo(direction);go('walk',abs(target-u)*span/(pace*stroll)+1);
    }
    else{
     // No idle playlist: a quick investigation, spring, feather shake or glance.
     walkStreak=0;const bits=['peck','hop','ruffle','watch'].filter(k=>k!==lastBit);
     lastBit=bits[Math.floor(random()*bits.length)];
     go(lastBit,({peck:.61,hop:.59,ruffle:1.04,watch:1.32})[lastBit]);
    }
   }else if(state!=='rest')go('rest',pick(.95,2.6))
  }

  if(flight){
   const f=flight,q=bound(age/until,0,1),p=smooth(bound((q-.043)/.957,0,1));
   const end=left+span*f.end;
   if(state==='return'){
    // Match descent speed at the start of the brake, then bleed it off
    // quadratically. The final stroke opens the wings and extends both feet.
    const approach=until-.72,v=min(1,age/approach),k=bound((age-approach)/.72,0,1);
    const entry=base-f.gap,rate=2*f.gap*approach/.72;
    const y=k>0?base-f.gap*(1-k)**2:mix(f.sy,entry,smooth(v))-rate*v*v*(1-v);
    const x=mix(f.sx,end,smooth(q)) + f.heading*size*.16*sin(PI*q)**2;
    // Complete a whole number of strokes from the live carried phase, so
    // the transition always matches the wings-up pose, even on a short drop.
    const cycle=mix(f.phase,Math.round(f.phase+approach*3.1),v);
    const pose=k>0?frame('flare',Math.floor(28*k)):frame('bird',Math.round(cycle*12)%12);
    face=f.heading;
    if(q>=1){
     u=f.end;yaw=face;flight=null;fold=.24;helloUntil=t+1.4;go('rest',pick(1.1,2.5));
     return prev={state,x:end,y:base,face,pose:'flare28',air:false,squeeze:1,squash:1,tilt:0,alt:0,sparkle:'land'}
    }
    const tilt=-.12*(1-smooth(v))+.27*sin(PI*v)**2*bound((base-f.sy)/size,0,1);
    return prev={state,air:true,x:bound(x,safe,w-safe),y:bound(y,safe,base),face,pose,tilt,squeeze:1,squash:1,alt:1-k}
   }
   if(q>=1&&state==='roam'){
    u=f.end;face=-f.side;yaw=face;flight=null;
    if(f.trick==='skid'&&span>size*.95){
     slide={start:u,length:min(.63,1.24*size/span)};go('skid');
     return prev={state,x:end,y:base,face,air:false,pose:'skid00',tilt:0,squash:1,squeeze:1,alt:0,brake:1,sparkle:'land'}
    }
    go('unclip');
    return prev={state,x:end,y:base,face,air:false,pose:'pilot21',tilt:0,squash:.94,squeeze:1,alt:0,sparkle:'land'};
   }
   if(q>=1){u=f.end;face=u>.5?-1:1;yaw=face;helloUntil=t+1.4;flight=null;land=.32;go('rest',pick(1.1,2.5));sparkle='land';return prev={x:end,y:base,pose:'bow',air:false,squeeze:1,squash:.87,tilt:0,face,state,sparkle,alt:0}}
   if(state==='roam'){
    // In chat, catch the olive at the crest just before banking. On the
    // landing page keep the heading clear and catch it on the way back.
    const ease=v=>smooth(bound(v,0,1)),pad=size*(b.landing?.56:.74),dist=base-skyTop-pad;
    const far=bound(f.far*w,pad,w-pad),catchAt=b.landing?.707:.41;
    function path(v){
     const advance=ease((v-(b.landing?.145:0))/(b.landing?.355:.5));
     const back=ease((v-.5)/(b.landing?.325:.50));
     const x=bound(v<.5?mix(f.sx,far,advance):mix(far,end,back),pad,w-pad);
     if(!b.landing){
      // Ease through the apex, then let a swoop dive and pull up before touchdown.
      const descent=ease((v-catchAt)/(1-catchAt)),loft=ease(v/catchAt)*(1-descent);
      const dip=f.trick==='swoop'?.45*sin(PI*descent)**2:0;
      const rise=max(0,dist-size*(f.summit-.16));
      return {x,y:base-rise*loft*(1+f.bend*.34*(1-loft)-dip)}
     }
     const loft=ease(v/.245)*ease((1-v)/.225);
     const wave=f.style===0?sin(2*PI*v):f.style===1?sin(4*PI*v+.3):cos(3*PI*v);
     const dip=f.trick==='swoop'?(.5-.5*cos(4*PI*v))*.185:0;
     const y=base-dist*loft*(.8+wave*.137+f.bend*.035-dip);
     return {x,y:bound(y,skyTop+pad,base)}
    }
    const v=bound((q-.022)/.951,0,1),pt=path(v),ahead=path(min(1,v+.006)),behind=path(max(0,v-.006));
    const turning=v>=.414&&v<=.586,air=q>.019&&q<.976;
    const cork=f.trick==='barrel'&&v>=.189&&v<=.399?(v-.189)/.21:null;
    const barrel=cork===null?null:Math.round(32*cork);
    if(cork!==null)pt.y=max(min(base,skyTop+pad),pt.y-size*.24*sin(PI*cork)**2);
    const bank=turning?Math.round((v-.414)/.172*20):null;
    face=v<.5?f.side:-f.side;
    const tilt=turning?0:bound(Math.atan2(ahead.y-behind.y,abs(ahead.x-behind.x)+4)*.57,-.65,.59);
    const lead=.082*ease(q/.155),light=path(min(catchAt,v+lead)),tail=ease((catchAt-v)/.12);
    const aheadSign=b.landing?f.side*(1-2*ease((v-.385)/.12)):f.side;
    const mote=v<catchAt?{x:bound(light.x+aheadSign*size*(.30+.26*tail*(1-ease(v/.19))),12,w-12),y:max(moteTop,light.y-size*(.04+tail*(.32+.12*sin(v*27)))),strength:1}:null;
    const caught=v>=catchAt&&!f.caught;if(caught)f.caught=true;
    return prev={state,air,x:pt.x,y:pt.y,face,trick:f.trick,barrel,cork,pose:'pilot21',aviator:true,bank,bankFace:f.side,mote,tilt:air?tilt:0,
     squash:air?1:.89,squeeze:1,alt:sin(PI*v),sparkle:caught?'catch':null,
     depth:min(1+.22*sin(PI*v)**3,(pt.y-skyTop)/pad),flash:v>=catchAt&&v<catchAt+.19?{x:light.x+aheadSign*size*.30,y:light.y-size*.04,life:(v-catchAt)/.19}:null};
   }
   const up=sin(PI*p);let x,y;
   {
    const far=f.far*w;
    // The fast send arc belongs to Playful mode.
    x=p<.5?mix(f.sx,far,smooth(2*p)):mix(far,end,smooth(2*p-1));
    const lift=max(0,base-size*.6);
    y=mix(f.sy,base,p)-lift*up*(1-f.summit+.20*sin(2*PI*p));

   }
   x=bound(x,safe,w-safe);y=bound(y,safe,base);
   let dx=x-(prev?.x??x),dy=y-(prev?.y??y);
   if(abs(dx)>dt*12)turnTo(dx<0?-1:1);
   const air=q>.045&&q<.974,tilt=air?bound(Math.atan2(dy,Math.abs(dx)+dt*180)*.78,-.59,.55):0;
   return prev={state,air,x,y,face,pose:'bow',tilt,squeeze:1-.26*sin(PI*turn/.145),squash:air?1:.87,alt:up,sparkle:p>.46&&p<.54?'arc':null}
  }
  if(hover&&state==='walk')go('rest',1.05);
  if(!scout&&close&&!hover&&!offer&&(!opts.calm||t<invited)&&pointer&&t-pointer.t>.4&&t-pointer.t<2.6&&t-lastOffer>3.4&&t-lastType>.6&&!opts.working&&state!=='sleep'){
   const distance=abs(pointer.x-px);
   if(distance>size*.65&&abs(pointer.y-rail)<size*1.3&&pointer.x>left-size*.24&&pointer.x<right+size*.24){
    const sign=pointer.x>px?1:-1;target=bound((pointer.x-left-sign*size*.49)/span,0,1);
    if((target-u)*sign>0){offer={x:left+span*target+sign*size*.34,y:rail-3,at:t};lastOffer=t;turnTo(sign);approach=true;go('walk',abs(target-u)*span/pace+1)}
   }
  }
  if(offer&&t-offer.at>4){offer=null;approach=false}
  if(state==='walk'&&!hover&&yaw===face){
   const d=target-u,remain=abs(d)*span;
   const speed=pace*(scout?1.54:approach?1.23:stroll);
   const easeInOut=smooth(min(1,walk*2,remain/(stride*.5)));
   const travel=min(remain,speed*dt*(.52+.48*easeInOut));
   u+=Math.sign(d)*travel/span;walk+=travel/stride;
   if(abs(u-target)<.00001){if(offer){go('peck',.68);approach=false}else{peek=!scout&&random()<.37;go('rest',restTime(opts.calm));glance=.51}}}
  else if(state==='rest'&&close&&!hover&&t-pointer.t<1.7)turnTo(dirX(pointer.x-px,size*.28));
  else if(state==='rest'&&!hover&&t-pointerTime()>1.6&&(u<.16||u>.84))turnTo(u>.50?-1:1);
  function pointerTime(){return pointer?.t??-15}
  let squash=1+.014*sin(t*3.4),tilt=0,pose='rest',lift=0;
  if(state==='walk'){pose=frame('stride',Math.round(walk*32)%32);squash=1}
  else if(state==='peck'){
   pose=frame('dab',min(12,Math.floor(13*age/until)));
   if(offer&&age>until*.44){sparkle='gift';offer=null}
  }else if(state==='ruffle'){pose=frame('ruffle',min(21,Math.floor(22*age/until)));}
  else if(state==='hop'){const k=bound(age/until,0,1);lift=size*.21*sin(PI*bound((k-.25)/.5,0,1));pose=frame('spring',Math.round(12*k))}
  else if(shortHop){lift=size*.057*sin(shortHop*PI/.34);pose=shortHop>.135?'bow':'look'}
  else if(hover||glance>0||state==='watch'||opts.working||close&&pointer.y<base-6){pose='look';tilt=hover?-.085-.04*sin(age*6):-.023}
  if(t>=nextBlink&&state==='rest')pose='blink';
  if(land>0){squash-=.115*sin(land/.32*PI);pose=land>.12?'bow':'rest'}
  const looking=!scout&&(state==='rest'||state==='watch')&&!shortHop&&!land&&(hover||t<helloUntil||state==='watch'||(peek&&age>.34&&age<until&&t-lastType>1&&!close));
  attention=looking?attention+dt:0;
  pivot(looking?0:face,dt);
  if(looking||yaw!==face){pose=gaze();tilt=0;lift=0;}
  else if(state==='rest'&&pose==='look'&&opts.working&&!hover&&!shortHop){pose='rest';tilt=-.03+.025*sin(t*2)}
  const rendered=yaw===0?face:(yaw>0?1:-1);
  // Match root travel to the actual sampled pose, never a continuously sliding sprite.
  const correction=pose.startsWith('stride')?face*(Math.round(walk*32)/32-walk)*stride:0;
  const mote=scout?{x:bound(left+span*u+scout.dir*size*(.64+.17*sin((t-scout.at)*4)),14,w-14),y:max(moteTop,base-size*(.42+.13*sin((t-scout.at)*8))),strength:bound((t-scout.at)*4,0,1)}:null;
  return prev={state,x:left+span*u+correction,y:base-lift,face:rendered,pose,tilt,air:false,squash,squeeze:1,alt:0,sparkle,offer,excited,mote,invitation:welcome&&t<invited?pointer:null}
 }
 return {tick,point,leave,pet,type,send,carry,release,response,settle}
}
