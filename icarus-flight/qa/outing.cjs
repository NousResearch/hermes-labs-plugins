const fs=require('node:fs'),assert=require('node:assert/strict');
const make=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
const rect={w:1060,h:670,left:99,right:967,rail:610,size:102,ceiling:172};
let totals=[];
for(let seed=1;seed<=60;seed++){
 let j=seed*30301,rand=()=>((j=(1664525*j+1013904223)>>>0)/4294967296);
 const fps=[24,30,60,90][seed%4],dt=1/fps,b=make(rand),dir=new Set(),tours=[],banks=new Set();let prev,walk=0,caught=0,slept=0;
 for(let i=0;i<145*fps+slept;i++){
  // Normal pointer activity elsewhere must not keep a companion frozen.
  if(i%fps===0&&seed%2)b.point(405+(i/fps)%80,83,false);
  const s=b.tick(dt,rect,{calm:true});if(s.state==='sleep')slept++;
  if(s.state==='walk'&&prev?.state==='walk'&&s.x!==prev.x){walk+=dt;dir.add(Math.sign(s.x-prev.x))}
  if(s.state==='roam'&&prev?.state!=='roam')tours.push(i*dt);
  if(s.bank!=null)banks.add(s.bank);
  if(s.sparkle==='catch'){
   caught++;
   assert(s.air&&s.y<=rect.size*1.1,'reach the top on every catch');
   assert(Math.hypot(s.x-prev.mote.x,s.y-prev.mote.y)<rect.size*.46,'meet the olive');
  }
  if(s.air)assert(Math.min(s.y,s.x,rect.w-s.x)>=rect.size*.59*s.depth);
  if(s.mote)assert(s.mote.y>0&&s.mote.y<rect.rail&&s.mote.x>0&&s.mote.x<rect.w);
  prev=s;
 }
 totals.push([walk,tours.length,tours[0]??145]);
 assert(walk>28&&dir.size===2,`seed ${seed}: walked ${walk.toFixed(1)} seconds`);
 assert(tours[0]>=6-dt&&tours[0]<=12.1&&tours.length>=2&&tours.length<=3,JSON.stringify(tours));
 assert.equal(caught+Number(prev.state==='roam'&&!!prev.mote),tours.length);assert(banks.size>=12);assert(slept>=30*fps-1&&slept<=60*fps+1,'one bounded nap');
}
console.log('mean walk seconds / sorties / first takeoff (145 awake seconds):',totals[0].map((_,i)=>+(totals.reduce((s,r)=>s+r[i],0)/totals.length).toFixed(2)));
for(const calm of [true,false])for(const working of [true,false]){
 const b=make(()=>.5),chat={...rect,size:88,ceiling:rect.rail-80},ground=chat.rail-chat.size*154/384;
 const strides=new Set(),tricks=new Set(),corners=new Set();let xs=[],lift=0,landings=0,preflight=false,prev;
 for(let i=0;i<165*30;i++){
  if(i%3===0)b.type();
  const s=b.tick(1/30,chat,{calm,working});
  assert(s.y<=ground,'stay above the editor');
  if(!s.mote&&s.pose?.startsWith('stride'))strides.add(s.pose);
  if(s.state==='gear'&&s.mote?.y<chat.ceiling)preflight=true;
  if(s.air){
   xs.push(s.x);lift=Math.max(lift,ground-s.y);tricks.add(s.trick);
   assert(s.y>=chat.size*.59*s.depth&&s.x>0&&s.x<chat.w);
   assert(Math.abs(s.y-prev.y)<chat.rail*.04,'smooth climb and descent');
  }
  if(s.sparkle==='catch'){
   assert(s.y<chat.size&&prev.mote.y<chat.size,'both bird and olive reach the top of dense chat');
   if(Math.min(s.x,chat.w-s.x)<chat.w*.22)corners.add(s.x<chat.w/2?'left':'right');
  }
  if(s.sparkle==='land'){
   assert(Math.max(...xs)-Math.min(...xs)>chat.w*.35&&lift>chat.rail*.35,'high crossing over text');
   landings++;xs=[];lift=0;
  }
  prev=s;
 }
 assert(strides.size>12,'ordinary strides continue between keystrokes');
 assert(preflight&&landings>=2&&tricks.size>=2,'complete distinct tricks while typing');
 assert.equal(corners.size,2,'visit both upper corners');
}
for(const blocked of ['reading','still']){
 const b=make(()=>.5);for(let i=0;i<3000;i++){
  if(i%3===0)b.type();const s=b.tick(1/30,rect,{calm:true,working:true,[blocked]:true});
  assert(!s.air&&!s.mote,blocked);assert.equal(s.state,'rest');
 }
}
for(let seed=1;seed<=16;seed++){
 let j=seed,b=make(()=>((j=(1664525*j+0x3c6ef35f)>>>0)/4294967296));
 const welcome={...rect,left:625,right:798,ceiling:0,landing:true,rail:368,size:100};
 let xs=[],prev;
 for(let i=0;i<1100;i++){
  const s=b.tick(1/30,welcome,{calm:true});
  if(s.state==='roam')xs.push(s.x);
  if(s.air&&s.x<610)assert(s.y<205,'leave the welcome heading clear');
  if(s.mote&&prev?.mote)assert(Math.hypot(s.mote.x-prev.mote.x,s.mote.y-prev.mote.y)<55,'spark should not teleport');
  prev=s;
 }
 assert(Math.max(...xs)-Math.min(...xs)>welcome.w*.38,'cross the sky, not just the right corner');
}
console.log('60 unattended walks, spark catches, bank coverage, 16 welcome screens and quiet guards PASS');
