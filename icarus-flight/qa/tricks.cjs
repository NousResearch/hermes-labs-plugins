const assert=require('node:assert/strict'),fs=require('node:fs');
const make=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
const types=new Set(),seen=new Set();let events=0;
for(let seed=1;seed<31;seed++){
 let j=seed,b=make(()=>((j=(1664525*j+0x3c6ef35f)>>>0)/4294967296));
 const r={w:1072,h:724,left:625,right:798,ceiling:0,landing:true,rail:368,size:100};
 let prev,onset=0,skid=0,firstX=0;
 for(let i=0;i<7200;i++){
  const s=b.tick(1/60,r,{calm:true});
  if(s.state==='roam'&&prev?.state!=='roam'){onset++;events++;types.add(s.trick)}
  if(s.barrel!=null){seen.add(s.barrel);assert(s.air&&s.bank==null&&s.state==='roam');assert(s.y<230)}
  if(s.state==='skid'){
   if(prev?.state!=='skid'){skid++;firstX=s.x}
   assert(s.x>=r.left-.1&&s.x<=r.right+.1);assert(!s.air);assert(Math.abs(s.y+154/384*r.size-r.rail)<.01);
   if(prev?.state==='skid')assert(Math.abs(s.x-prev.x)<13,'skid jumped');
  }else if(prev?.state==='skid')assert(Math.abs(prev.x-firstX)>30,'feet must slide');
  prev=s;
 }
 assert(onset>=2);assert(skid<=Math.ceil(onset/2));
}
assert.deepEqual([...types].sort(),['barrel','glide','skid','swoop']);assert.equal(seen.size,33);console.log('PASS: 33 roll frames, grounded skids, 4 variations over',events,'ambient flights');
