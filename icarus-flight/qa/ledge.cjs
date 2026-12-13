const assert=require('node:assert/strict'),fs=require('fs');
const make=Function(fs.readFileSync('src/companion.js','utf8')+';return messenger')();
const r={w:1072,h:724,rail:632,size:88,left:105,right:970,ceiling:610};
for(const calm of [true,false])for(const working of [true,false]){
 const m=make(()=>.42),seen=new Set(),flights=[],seats=[];let last,x;
 for(let i=0;i<60*160;i++){
  if(i%7===0)m.type();const s=m.tick(1/60,r,{working,calm,now:500+i/60});
  if(s.state==='roam'&&last!==s.state)flights.push(i/60);
  if(s.state==='sit'){
   if(last!==s.state){seats.push(i/60);x=s.x}
   assert(Math.abs(s.x-x)<.1&&!s.air);assert(Math.abs(s.y+154/384*r.size-r.rail)<.01);
   if(s.pose.startsWith('ledge'))seen.add(s.pose);
  }
  last=s.state;
 }
 assert.equal(seen.size,64);assert(seats.length>1&&seats[0]<21);
 assert(flights.length>=2&&flights.every((t,i)=>!i||t-flights[i-1]>=60));
 console.log({calm,working,flights,seats,frames:seen.size});
}
