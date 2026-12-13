const assert=require('node:assert/strict'),fs=require('node:fs');
const src=fs.readFileSync('src/overlay.js','utf8');
assert(src.includes('paintIsles('),'flight currently omits the three floating islands');
assert(src.indexOf('paintIsles(')<src.indexOf('drawPair(c,gx'),'scenery paints behind gates');
const layout=Function(fs.readFileSync('src/islands.js','utf8')+';return islandLayout')();
for (const [W,H] of [[1072,642],[350,560],[1550,535],[630,370]]) {
 const sample=(d,t=0,reduced=false)=>layout(W,H,d,t,reduced);
 const first=sample(0);assert.deepEqual(new Set(first.map(p=>p.id)),new Set([0,1,2]));
 const features=first.filter(p=>p.index===0);assert.equal(features.length,3);
 const speeds=features.map(p=>p.x-sample(1).find(q=>q.level===p.level&&q.index===p.index).x);
 assert(speeds[0]>0 && speeds[1]>speeds[0]*1.7 && speeds[2]>speeds[1]*1.7);
 assert(features[1].size>features[0].size&&features[2].size>features[1].size);
 assert.deepEqual(sample(0,0,true),sample(10,18,true));
 const seen=new Set();let prev=first;
 for(let j=1;j<=2000;j++){
  const next=sample(j*.025,j*.036);let n=0;
  for(const p of next){
   const a=prev.find(q=>q.level===p.level&&q.index===p.index);
   assert(p.y>0&&p.y<H&&p.size>0&&p.size<W*.6);
   assert(p.size<=H*.31 && (p.y+p.size*.5<H*.415||p.y-p.size*.5>H*.65),'reserve a clear middle flight lane');
   if(!a)assert(p.x-p.size*.5>=W-4,'must enter offscreen');
   else assert(Math.abs(a.x-p.x)<W*.018&&Math.abs(a.y-p.y)<H*.01,'popping');
   if(p.x>=0&&p.x<=W){n++;seen.add(p.id)}
  }
  assert(n>=1,'empty sky');prev=next;
 }
 assert.equal(seen.size,3);console.log(W,H,'CSS px/gate:',speeds.map(Math.round),'3 layers, 50 gates, offscreen entry, reduced motion PASS');
}
