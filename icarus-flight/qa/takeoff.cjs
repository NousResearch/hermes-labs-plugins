const assert=require('node:assert/strict'),fs=require('node:fs');
const sample=Function(fs.readFileSync('src/takeoff.js','utf8')+';return iggyTakeoff')();
const art=new Set(Object.keys(JSON.parse(fs.readFileSync('desktop/plugin.js','utf8').split('\nconst ART=').pop().trim().slice(0,-1))));
for(const [x,y,face,pose,targetY] of [[790,630,-1,'rest',331],[790,335,1,'front',369],[90,475,-1,'pivot06',331],[790,630,1,'nap24',331]]){
 const from=Object.freeze({x,y,face,pose,size:100}),to=Object.freeze({x:252,y:targetY,size:124});
 const at=t=>sample(t,from,to),frames=Array.from({length:169},(_,i)=>at(i/60));
 assert.deepEqual(frames[0],{...from,tilt:0,beat:'turn',done:false});
 const end=frames.findIndex(s=>s.done);
 assert(end/60>=2.25&&end/60<=2.8);
 assert.deepEqual(frames[end],at(8));
 assert.deepEqual(frames[end],{...to,face:1,pose:'fly04',beat:'ready',tilt:-.08,done:true});
 const seen=name=>[...new Set(frames.filter(s=>s.pose.startsWith(name)).map(s=>+s.pose.slice(name.length)))];
 const sequence=n=>Array.from({length:n},(_,i)=>i);
 if(pose==='rest'){const keys=seen('pivot');assert.equal(keys[0],0);assert.equal(keys.at(-1),24);assert(keys.length>=17&&keys.every((v,i)=>!i||v-keys[i-1]<=2))}
 if(pose==='front')assert(seen('pivot').every(i=>i===24));
 assert.deepEqual(seen('pilot'),sequence(22));assert.deepEqual(seen('barrel'),sequence(33));
 assert.deepEqual(seen('roll'),x>to.x?sequence(21):[]);
 let peak=y,left=x,last=frames[0];
 for(const s of frames){
  assert(art.has(s.pose),s.pose);
  assert(Math.hypot(s.x-last.x,s.y-last.y)<21 && Math.abs(s.tilt-last.tilt)<.1 && Math.abs(s.size-last.size)<4);
  // The rendered bank itself reverses yaw. Mirroring it twice would fly tail-first.
  const bank=s.pose.startsWith('roll'),facing=bank&&+s.pose.slice(4)>10?-s.face:s.face;
  if(bank)assert.equal(s.face,-1);
  assert((s.x-last.x)*facing>=-.01,`backwards at ${s.pose}`);
  peak=Math.min(peak,s.y);left=Math.min(left,s.x);last=s;
 }
 assert(peak>=160&&peak<Math.min(y,to.y)-45);
 if(x>to.x)assert(left<to.x-30&&left>to.size*.55);
 assert(Math.hypot(to.x-frames[end-1].x,to.y-frames[end-1].y)<1);
 console.log(`PASS ${pose} (${x},${y}) -> (${to.x},${to.y}), ready ${end/60}s sampled at 60 Hz, apex y=${peak.toFixed(1)}, min x=${left.toFixed(1)}`);
}
