const assert=require('node:assert/strict'),fs=require('node:fs');
const arc=Function(fs.readFileSync('src/landing.js','utf8')+';return crashPath')();
let n=0;
for(const width of [290,520,1080])for(const height of [250,480,720])for(const landing of [true,false])for(const frac of [.018,.4,.85,.982]){
 const rail=height*(landing?.53:.95),size=Math.min(96,width*.19,rail*.44),left=.14*width,right=.86*width,hit={x:width*.41,y:rail-.72*size};
 const path=arc({x:width*.235,y:height*frac,left,right,rail,size,hit}),seen=new Set();let jumped=false,previous;
 for(let j=0;j<210;j++){
  const s=path(j/60);seen.add(s.beat);assert(Number.isFinite(s.x)&&Number.isFinite(s.y));
  if(s.beat==='hop'&&s.y+size*154/384<rail-5)jumped=true;
  if(s.beat!=='fall'){assert(s.x>=left&&s.x<=right);assert(s.y+size*154/384<=rail+.01)}
  if(previous)assert(Math.hypot(s.x-previous.x,s.y-previous.y)<Math.max(width,height)*.17,'teleport');previous=s;
 }
 for(const b of ['fall','land','shake','hop','smile'])assert(seen.has(b),b);
 assert(jumped);assert.equal(previous.frame,39);n++;
}
console.log(n,'fall paths: high/low impact, rail registration, shake, hops, smile PASS');
