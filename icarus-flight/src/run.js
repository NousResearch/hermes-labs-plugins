// Horizontal unit = one pair of pillars. Vertical unit = height of the active message pane.
// The body is the hitbox; decorative wing tips and the trailing fork can skim the brass.
function newRun(seed, emit, rushSpeed=.8, cooldown=0){
 const f={y:.51,v:0,distance:0,t:0,speed:.672,gates:[],count:0,charge:0,rush:0,cooldown,dead:false,impact:'',flap,step,retry};
 // Only the remaining active-play time survives a retry in this overlay.
 function retry(nextSeed){return newRun(nextSeed,emit,rushSpeed,f.cooldown)}
 const rand=()=>((seed=Math.imul(seed>>>0,1664525)+1013904223>>>0)/4294967296);
 let index=0,previous=.52,queuedFlap=false;
 function spawn(){
  const hard=1-Math.exp(-index/27);
  let y=[.515,.37,.592,.415,.64,.48,.34][index];
  if(y===undefined){let offset=(.08+rand()*(.14+hard*.075))*(rand()>.5?1:-1);y=previous+offset;if(y>.725||y<.275)y=previous-offset;y=Math.min(.735,Math.max(.265,y))}
  f.gates.push({x:1.04+index,y,half:.201-.061*hard,passed:false,id:index});index++;previous=y;
 }
 for(let i=0;i<7;i++)spawn();
 function flap(){
  if(f.dead)return;
  if(!f.rush){f.v=-.785;emit('flap')}
  // Keep a tap inside the last opening, but never steer the automatic arc.
  else if(f.rush===1&&f.gates.find(g=>!g.passed).x-f.distance<=.127)queuedFlap=true;
 }
 function die(reason){f.impact=reason;f.dead=true;emit('death')}
 function step(dt){
  if(f.dead)return;
  f.t+=dt;const fast=f.rush>0;
  if(f.cooldown>0){
   f.cooldown-=dt;
   if(f.cooldown<1e-9)f.cooldown=0; // Discard roundoff on the final tick.
  }
  f.speed=fast?rushSpeed:.672+.208*(1-Math.exp(-f.count/28));
  f.distance+=dt*f.speed;
  if(fast){
   // Follow a smooth arc between the last exit and the next opening. Return control at an exit.
   const to=f.gates.find(g=>!g.passed),from=f.gates[f.gates.indexOf(to)-1];
   const u=Math.min(1,Math.max(0,(f.distance-from.x-.128)/.78));
   const y=from.exitY+(to.y-from.exitY)*u*u*(3-2*u);f.v=(y-f.y)/dt;f.y=y;
  }else{f.v=Math.min(1.16,f.v+2.6*dt);f.y+=f.v*dt}
  if(f.y<.018)return die('ceiling');if(f.y>.982)return die('floor');
  for(const g of f.gates){
   if(g.passed)continue;
   const dx=g.x-f.distance;
   if(dx>.127)break;
   if(Math.abs(f.y-g.y)>g.half-.016)return die('column');
   if(dx<=-.127){
    g.passed=true;g.exitY=f.y;f.count++;emit(Math.abs(f.y-g.y)<.04?'perfect':'pass');
    if(fast){
     if(--f.rush===0){
      f.v=-.23;emit('manual');
      if(queuedFlap){queuedFlap=false;flap()}
     }
    }else if(!f.cooldown&&++f.charge===3){f.charge=0;f.rush=3;f.cooldown=60;emit('rush')}
   }
   break;
  }

  if(f.gates[0].x<f.distance-1.7){f.gates.shift();spawn()}
 }
 return f
}
