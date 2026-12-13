const assert=require('node:assert/strict'),fs=require('node:fs');
const make=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
const r={w:1080,h:710,left:80,right:971,size:100,rail:620,ceiling:156};
function series(seed,calm){
 let j=seed,b=make(()=>((j=(1664525*j+0x3c6ef35f)>>>0)/4294967296)),episodes=[],prev,last=0,slept=0;
 for(let i=0;i<20*900+slept;i++){
  const working=seed%2===0; // A full 15-minute agent run, no user input to wake Iggy.
  if(!working&&i%40===0)b.point(110+i%67,32,false);
  const s=b.tick(.05,r,{calm,working});
  if(s.state==='sleep')slept++;
  if(s.state==='roam'&&prev!=='roam'){
   episodes.push({gap:+(i*.05-last).toFixed(2),kind:s.trick,slept});last=i*.05;
  }else if(last&&i*.05-last<60-1e-8&&s.state!=='roam')assert(!s.mote&&s.state!=='gear','early preflight');
  prev=s.state;
 }
 return episodes;
}
for(const calm of [true,false]){
 const sets=Array.from({length:96},(_,i)=>series((i+1)*87191,calm));
 const all=sets.flat(),gaps=sets.flatMap(a=>a.slice(1).filter((e,i)=>e.slept===a[i].slept).map(e=>e.gap));
 for(const a of sets)for(const e of a.slice(1))assert(e.gap>=60&&e.gap<=150,'all flights, including interrupted schedules');const kinds=new Set(all.map(s=>s.kind));
 const lo=61,hi=74;
 const fewest=Math.min(...sets.map(seq=>seq.length));
 assert(fewest>=Math.floor(900/hi),`only ${fewest} flights in 15 awake minutes`);
 for(const seq of sets)assert(seq[0].gap>=5.95&&seq[0].gap<=12.1,`first flight ${seq[0].gap}`);
 console.log(calm?'Work':'Playful',all.length,'flights, non-nap gaps',Math.min(...gaps),Math.max(...gaps),'example:',sets[0].slice(0,11).map(v=>v.kind).join(' '));
 assert(kinds.size>=4);assert(Math.min(...gaps)>=lo-.08&&Math.max(...gaps)<=hi+.12,'outside spacing bounds');
 // The full scouting and gear sequence takes about three seconds after cooldown.
 assert(Math.max(...gaps)-Math.min(...gaps)>10);
 for(let pos=0;pos<10;pos++)assert.equal(new Set(sets.map(s=>s[pos].kind)).size,kinds.size,'fixed slot '+pos);
 const pairs=new Set();for(const seq of sets)for(let i=1;i<seq.length;i++){
  const a=seq[i-1].kind,b=seq[i].kind;assert.notEqual(a,b);pairs.add(a+'-'+b);
 }
 assert.equal(pairs.size,kinds.size*(kinds.size-1));
}
