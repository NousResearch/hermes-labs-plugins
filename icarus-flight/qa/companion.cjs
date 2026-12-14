const fs=require('node:fs'),assert=require('node:assert/strict');const create=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
for(const start of ['send','roam']){
 const patrol={},rect={w:960,h:600,left:80,right:880,rail:550,size:96};
 let b=create(()=>.5,patrol),now=1000,s;
 const tick=(calm=false)=>b.tick(.025,rect,{calm,now:now+=.025});
 if(start==='send')b.send();
 for(let i=0;i<500;i++){s=tick(start==='roam');if(s.state===start)break}
 assert.equal(s.state,start);const due=now+60;assert.equal(patrol.nextAllowed,due);
 b.settle(); // mode change or game interrupts the flight
 for(let i=0;i<600;i++){s=tick();assert(!s.mote&&!s.air)}
 b=create(()=>.5,patrol);b.carry(355,240);assert.equal(tick().state,'carried');
 b.release();assert.equal(tick().state,'return');
 for(let i=0;i<600;i++){s=tick(true);assert(!s.mote&&s.state!=='roam')}
 now=due-.05;b.send();s=tick();assert.equal(s.state,'rest');assert(!s.air);
 assert.equal(patrol.nextAllowed,due,'nod and drag do not restart cooldown');
 for(let i=0;i<200;i++){s=tick();assert.notEqual(s.state,'send','no queued arc');if(s.state==='roam')break}
 assert.equal(s.state,'roam','resume after cooldown on the shared clock');
 b.send();assert.equal(tick().state,'rest','mid-flight send nods');
 now=patrol.nextAllowed-.025;b.send();assert.equal(tick().state,'send','eligible at exactly 60 seconds');
 for(let i=0;i<120;i++)s=tick();assert(!s.air&&s.state!=='send','arc lands');
 b.send();b.carry(370,205);assert.equal(tick().state,'carried','drag supersedes simultaneous send');
}
for(let seed=1;seed<61;seed++){
 let x=seed;const rand=()=>((x=(Math.imul(1664525,x)+0x3c6ef35f)>>>0)/4294967296);
 const b=create(rand);const fixture={w:seed%2?1072:310,h:684,left:52,right:seed%2?1008:260,rail:590,size:seed%2?100:69};const seen=new Set();let flights=0,state='',min=10000,max=0;
 for(let i=0;i<3600;i++){
  const s=b.tick(1/30,fixture);assert(s.x>0&&s.x<fixture.w&&s.y>0&&s.y<=fixture.rail+2,JSON.stringify(s));seen.add(s.state);if(s.state==='roam'&&state!=='roam')flights++;state=s.state;
  if(s.state==='walk'){min=Math.min(s.x,min);max=Math.max(s.x,max)}
  if(i===0)assert.equal(s.face,-1);
 }
 assert(seen.has('walk')&&seen.has('rest')&&seen.has('roam'),[...seen]);assert(max-min>20);assert.equal(flights,2,'Playful flights in two minutes');
 b.send();assert.equal(b.tick(.02,fixture).state,'rest','cooling send nods');
 for(let i=0;i<100;i++){const s=b.tick(.033,fixture,{still:true});assert.equal(s.face,-1);assert(!s.air)}
}
{
 const b=create(()=>.46),rect={w:960,h:600,left:80,right:880,rail:550,size:96};let s=b.tick(.01,rect);
 function wait(t){for(let i=0;i<Math.round(t*60);i++)s=b.tick(1/60,rect)}
 b.point(552,249,true);wait(2.6);assert.notEqual(s.state,'ride');
 b.pet(true);wait(.04);b.pet(false);b.point(610,259,true);wait(2);assert.notEqual(s.state,'ride');
 b.pet(true);wait(.25);b.pet(false);b.point(615,260,true);wait(2);assert.equal(s.state,'ride');
 for(let i=1;i<25;i++){b.point(615-i*2,260,true);wait(.033)}assert.equal(s.state,'ride');assert(s.x<590);
 b.point(182,130,true);wait(.12);assert.equal(s.state,'return');wait(1.8);assert(!s.air);
 b.carry(360,225);wait(.2);assert.equal(s.state,'carried');b.release();wait(1.8);assert(!s.air);
 b.pet(true);wait(.25);b.pet(false);b.point(600,220,false);wait(2);assert.notEqual(s.state,'ride');
}
// The braking stroke lowers the toes in one direction; no late mirror or free fall.
for(const [hz,x,y] of [[30,190,108],[60,860,250],[120,500,530]]){
 const b=create(()=>.5),rect={w:1060,h:670,left:99,right:967,rail:610,size:88,ceiling:499};
 const tick=()=>b.tick(1/hz,rect,{working:true}),ground=rect.rail-rect.size*154/384;
 b.carry(x,y);tick();b.release();const path=[];
 for(let i=0;i<2*hz;i++){const s=tick();path.push(s);if(s.sparkle==='land')break}
 const flare=path.filter(s=>s.pose?.startsWith('flare')&&s.air);
 assert(flare.length>=.55*hz,'give the final wingbeat time to read');
 assert(ground-flare[0].y<=rect.size*.55&&ground-flare[0].y>=10,'brake just above rim');
 assert.equal(new Set([...flare,path.at(-1)].map(s=>s.face)).size,1,'hold heading through contact');
 assert(flare.every((s,i)=>!i||s.y>=flare[i-1].y),'no upward twitch');
 assert(ground-flare.at(-Math.round(hz*.2)).y<5,'float the last few pixels');
 assert.equal(path.at(-1).y,ground);assert.equal(path.at(-1).sparkle,'land');
}
// Pointer capture can report coordinates outside the sky. Launch from the
// displayed bird, not the raw pointer, even just after editing a busy chat.
for(const [x,y,typed] of [[360,225,false],[600,900,false],[1100,-100,true]]){
 const b=create(()=>.5),rect={w:1060,h:670,left:99,right:967,rail:610,size:88,ceiling:499};
 const step=()=>b.tick(1/60,rect,{calm:true,working:true}),ground=rect.rail-rect.size*154/384;
 if(typed)b.type();b.pet(true);b.carry(x,y);let prev=step();assert.equal(prev.state,'carried');
 const start=prev;let high=prev.y,air=0,landed=false;
 if(typed)b.carry(740,260); // last pointermove and release in the same frame
 b.release();b.pet(false);
 for(let i=0;i<116;i++){
  const s=step(),travel=Math.hypot(s.x-prev.x,s.y-prev.y);
  assert(travel<=(i===0||s.sparkle==='land'?1:22),'jump on return');
  if(s.sparkle==='land'){assert.equal(s.y,ground);assert(s.x>=rect.left&&s.x<=rect.right);landed=true;break}
  assert.equal(s.state,'return');if(s.air)air++;high=Math.min(high,s.y);prev=s;
 }
 assert(air>50&&landed,'fly home and land');
 if(start.y===ground)assert(high<ground-10&&high>=rect.ceiling+rect.size*.59,'compact return arc');
}
{
 const b=create(()=>.49),rect={w:1040,h:700,left:105,right:930,rail:590,size:108};let s=b.tick(.01,rect);const directions=new Set(),seen=new Set();let prev=s;
 for(let j=0;j<60*86;j++){
  s=b.tick(1/60,rect);seen.add(s.pose);
  if(s.state==='walk'&&s.pose?.startsWith('stride')&&prev.state==='walk'&&Math.abs(s.x-prev.x)>.001){assert.equal(Math.sign(s.x-prev.x),s.face);directions.add(s.face)}
  if(s.pose?.startsWith('pivot')&&prev.state==='walk'&&s.state==='walk')assert.equal(s.x,prev.x);
  prev=s;
 }
 assert.deepEqual([...directions].sort(),[-1,1]);for(const pose of ['pivot02','pivot06','pivot10','front'])assert(seen.has(pose),pose);
 b.settle();b.pet(true);for(let i=0;i<42;i++)s=b.tick(1/60,rect);assert.equal(s.pose,'front');
}
{
 const b=create(()=>.3),rect={w:980,h:650,left:71,right:910,rail:590,size:100,ceiling:317};let s,flights=0,last='',slept=false;
 for(let i=0;i<30*240;i++){
  const working=i<110*30;
  if(working&&i%300===0)b.type();
  s=b.tick(1/30,rect,{calm:true,working});
  if(s.state==='sleep')slept=true;
  if(s.state==='roam'&&working&&last!=='roam')flights++;last=s.state
 }
 assert.equal(flights,2,'occasional input while busy must not starve flights');assert(slept&&s.state!=='sleep','nap ends on its own');
 b.type();assert.notEqual(b.tick(1/30,rect,{calm:true}).state,'sleep');
}
{
 const b=create(()=>.3),rect={w:980,h:650,left:71,right:910,rail:590,size:100,ceiling:317};
 function step(opts={}){return b.tick(1/30,rect,{calm:true,...opts})}
 for(let i=0;i<210;i++)step();for(let i=0;i<360;i++)assert.equal(step({reading:true}).state,'rest');
 for(let i=0;i<60;i++)assert.notEqual(step().state,'roam','finish preflight after reading');
 for(let i=0;i<60;i++)step();assert.equal(step().state,'roam','reading must not reset the deadline');rect.ceiling=550;assert(step().air,'text growth must not ground a flight');
 b.send(true);for(let i=0;i<10;i++)assert(!step().air,'Work send nod is grounded');
 rect.rail=110;rect.ceiling=0;assert(!step().air);
 for(let i=0;i<1200;i++)assert.notEqual(step().state,'roam');
 rect.rail=590;rect.ceiling=317;
 b.pet(true);for(let i=0;i<9;i++)step();b.pet(false);b.point(600,220,true);for(let i=0;i<60;i++)step();assert.equal(step().state,'ride');
 b.type();for(let i=0;i<160;i++)assert(!step().air,'no delayed flight when typing interrupts a ride');
}
console.log('60 simulations: bidirectional walking, planted pivot, front, flight, bounds, send, reduced motion, invitation, cursor ride, flick, drag, release PASS')
