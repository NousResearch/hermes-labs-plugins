const assert=require('node:assert/strict'),fs=require('node:fs');
const make=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
const box={w:960,h:670,left:80,right:880,size:88,rail:570,ceiling:515};
const durations=[],first=[];
for(let seed=1;seed<=35;seed++){
 let j=seed,b=make(()=>((j=(Math.imul(j,1664525)+0x3c6ef35f)>>>0)/4294967296));
 let last='',start=0,n=0,lastWake=-1000,depart=-1000,x,asleep=0,keys=new Set();
 for(let i=1;i<=20*710;i++){
  const t=i/20;if(i%15===0)b.point(200+i%155,44,false);if(seed%3===0&&i%5===0)b.type();
  const s=b.tick(.05,box,{working:seed%2===1,calm:seed%4!==0,now:t+600});
  if(s.state==='sleep'){
   if(last!=='sleep'){if(!n)first.push(t);assert(t-lastWake>90);start=t;n++;x=s.x}
   assert(!s.air&&!s.mote&&s.pose.startsWith('nap'));keys.add(s.pose);assert.equal(s.x,x);assert.equal(s.y,box.rail-box.size*154/384);
   if(s.dream>0)asleep++;
  }else if(last==='sleep'){
   const d=t-start;durations.push(d);assert(d>=30&&d<=60.001,d);assert.equal(s.state,'rest');lastWake=t
  }
  if(s.state==='roam'&&last!=='roam'){assert(t-depart>=60-1e-8);depart=t}
  last=s.state
 }
 assert(n>=2&&asleep>900&&keys.size>=19,JSON.stringify({n,asleep,keys:keys.size}));
}
assert(Math.min(...durations)<35&&Math.max(...durations)>55&&new Set(first).size>12);
for(const event of ['pet','drag','pause','reading','reduced','send']){
 const b=make(()=>.45),step=(o={})=>b.tick(1/60,box,{calm:true,...o});let s;
 for(let i=0;i<150*60;i++){s=step();if(s.dream>.95)break}
 assert(s.dream>.95);
 if(event==='pet')b.pet(true);if(event==='drag')b.carry(435,208);if(event==='pause')b.settle();if(event==='send')b.send(true);
 for(let i=0;i<70;i++)s=step({reading:event==='reading',still:event==='reduced'});
 assert(!s.dream&&s.state!=='sleep');if(event==='drag')assert.equal(s.state,'carried');
}
console.log('Timed naps',durations.length,'range',Math.min(...durations),Math.max(...durations),'first',Math.min(...first),Math.max(...first),'wake and reduced motion OK');
