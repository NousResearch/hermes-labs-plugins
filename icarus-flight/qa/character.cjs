const assert=require('node:assert/strict'),fs=require('node:fs');
const create=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
const r={w:1080,h:704,left:80,right:980,size:100,rail:628,ceiling:157};
const poses=new Set(),handed=new Set(),acts=new Set();let runs=0;
for(let seed=1;seed<=24;seed++){
 let j=seed;const b=create(()=>((j=(1664525*j+0x3c6ef35f)>>>0)/4294967296));
 let prev,gear=[],footing=null;const fps=[30,60,90][seed%3];
 for(let n=0;n<fps*125;n++){
  const s=b.tick(1/fps,r,{calm:true});acts.add(s.state);poses.add(s.pose);
  if(s.pose?.startsWith('stride')&&prev?.pose?.startsWith('stride')){
   const phase=Number(s.pose.slice(6)),was=Number(prev.pose.slice(6));
   const advance=((phase-was+32)%32)*r.size*(1.96/7.19)/32;
   assert(Math.abs((s.x-prev.x)*s.face-advance)<.01,'drifting stance');
  }
  if(s.pose?.startsWith('pivot')){
   assert(!s.air);if(footing!==null)assert.equal(s.x,footing,'moving the root during a foot pivot');footing=s.x;
   handed.add(s.face);
  }else footing=null;
  if(s.state==='gear'&&s.pose.startsWith('pilot'))gear.push(Number(s.pose.slice(5)));
  if(s.state==='roam'&&prev?.state!=='roam'){
   assert(gear.includes(15)&&gear.includes(21)&&gear.length>18,'missing deliberate pull-down before launch');
   assert(gear.every((v,i)=>i===0||v>=gear[i-1]&&v-gear[i-1]<=1),'skipped or reversed goggles');gear=[];runs++;
  }
  if(s.state==='roam'&&s.air)assert(s.aviator);
  if(prev?.state==='roam'&&s.state!=='roam')assert(['unclip','skid'].includes(s.state));
  prev=s;
 }
}
assert.deepEqual([...handed].sort(),[-1,1]);
for(let i=1;i<24;i++)assert(poses.has('pivot'+String(i).padStart(2,'0')));
for(const k of ['ruffle','peck','hop','sleep','gear','unclip'])assert(acts.has(k),k);
for(const what of ['typing','reading','still','noRoom']){
 const b=create(()=>.42);let s;
 for(let i=0;i<20*60;i++){s=b.tick(1/60,r,{calm:true});if(s.pose==='pilot09')break}
 assert.equal(s.pose,'pilot09');
 if(what==='typing'){
  b.type();assert.equal(b.tick(1/60,r,{calm:true}).state,'gear','keep fitting goggles on input');continue
 }
 for(let i=0;i<130;i++){s=b.tick(1/60,what==='noRoom'?{...r,rail:110,ceiling:0}:r,{calm:true,[what]:true});assert(!s.air&&!s.mote&&!s.pose?.startsWith('pilot'),what)}
}
console.log('PASS',runs,'goggles and return sequences, both pivot directions, idle variety, preflight guards');
