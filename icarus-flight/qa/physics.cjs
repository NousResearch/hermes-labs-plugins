const assert=require('node:assert/strict'),fs=require('fs');const newRun=Function(fs.readFileSync('src/run.js','utf8')+';return newRun')();
const dt=1/120;for(const limit of ['floor','ceiling','column']){
 const log=[],r=newRun(1,e=>log.push(e));r.flap();if(limit==='column'){r.gates[0].x=.001;r.y=.19}
 for(let i=0;i<400;i++){if(limit==='ceiling'&&i%16===0)r.flap();r.step(dt)}
 assert.equal(r.impact,limit);assert.equal(r.dead,true);assert.equal(r.count,0);assert.equal(log.filter(e=>e==='death').length,1);
}
let runs=0,cycles=0,minGap=Infinity,retries=0;
for(const [hz,speed] of [[120,.8],[60,.58],[90,1.04]])for(let seed=1;seed<=40;seed++){
 const events=[];let r=newRun(seed,e=>events.push(e),speed),start=-Infinity,charge=0,automatic=0,starts=0,retried=false;
 r.flap();
 for(let i=1;i<=hz*120&&r.count<72;i++){
  const g=r.gates.find(g=>!g.passed),auto=automatic>0;
  // On selected runs miss the first handoff and immediately retry in the same overlay.
  const miss=seed===1&&!retried&&r.count>=6;
  if(!auto&&!miss&&r.v>=-.09&&r.y>g.y+.05)r.flap();
  const early=automatic===1&&g.x<=r.distance&&starts===2;
  events.length=0;
  if(early)r.flap(); // Repeated taps inside the last opening should queue one flap.
  r.step(1/hz);
  if(r.dead){
   assert(miss,JSON.stringify([seed,hz,r.count,r.impact,r.y]));
   const left=r.cooldown;r.step(90);assert.equal(r.cooldown,left);
   r=r.retry(seed);assert.equal(r.cooldown,left);assert.equal(r.count,0);r.flap();retried=true;retries++;continue;
  }
  assert(r.gates.length<10);
  if(auto)assert.equal(r.speed,speed);
  if(g.passed){
   assert(r.distance-g.x>=.127&&r.distance-g.x<.127+r.speed/hz);
   assert(['pass','perfect'].includes(events.shift()));
   if(auto){
    assert(Math.abs(r.y-g.y)<1e-12);
    if(--automatic===0){
     assert.deepEqual(events.splice(0),early?['manual','flap']:['manual']);
     assert.equal(r.v,early?-.785:-.23);cycles++;
    }
   }else if(i-start>=60*hz&&++charge===3){
    assert.equal(events.shift(),'rush');minGap=Math.min(minGap,(i-start)/hz);
    start=i;starts++;charge=0;automatic=3;
   }
  }
  assert.deepEqual(events,[]);assert.equal(r.rush,automatic);assert.equal(r.charge,charge);
  assert(Math.abs(r.cooldown-Math.max(0,60-(i-start)/hz))<1e-8,'60s cooldown from rush start');
 }
 assert.equal(retried,seed===1);assert.equal(starts,2);assert.equal(r.count,72);runs++;
}
console.log(`${runs} seeded runs, ${cycles} rush handoffs, ${retries} retries, shortest start gap ${minGap.toFixed(3)}s, buffered flap and one-hit collisions OK`);
