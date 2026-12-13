// Pure entrance sampler. `face` is the sprite mirror, not the heading baked into roll.
function iggyTakeoff(age,from,to){
 const t=Math.max(0,age),end=2.75,bank=from.x>to.x,dir=bank?-1:1;
 const progress=(a,b)=>Math.min(1,Math.max(0,(t-a)/(b-a)));
 const ease=(a,b)=>{const u=progress(a,b);return u*u*(3-2*u)};
 const frame=(name,i)=>name+String(i).padStart(2,'0');
 if(t>=end)return {x:to.x,y:to.y,size:to.size,face:1,tilt:-.08,pose:'fly04',beat:'ready',done:true};
 let {x,y,size,face,pose}=from,tilt=0,beat='turn';
 if(t<.34){
  // A click may catch his attention halfway through an existing pivot.
  const start=pose.startsWith('pivot')?+pose.slice(5):['front','shut','tilt'].includes(pose)?24:0;
  if(pose.startsWith('nap')){
   if(t>=.025)pose=t<.16?frame('nap',Math.round(+pose.slice(3)*(1-ease(.025,.16)))):frame('pivot',Math.round(24*progress(.16,.34)));
  }else if(pose.startsWith('ledge')){
   // Fold the dangling legs back under him before he reaches for the goggles.
   if(t>=.05)pose=frame('ledge',Math.round(Math.min(16,+pose.slice(5))*(1-ease(.05,.33))));
  }else if(t>=.025)pose=frame('pivot',Math.round(start+(24-start)*progress(.04,.32)));
 }else if(t<1.22){
  // Switch mirror only while looking straight at us. Let the goggles click
  // into place before the little heel-hop baked into frames 16..21.
  face=dir;
  beat=t<1?'goggles':'crouch';
  pose=frame('pilot',Math.floor(15*progress(.34,.91))+Math.round(6*progress(1,1.18)));
  const tuck=.085*ease(1.09,1.21);
  size=from.size*(1-tuck);y+=from.size*tuck*154/384;
 }else{
  // Spring vertically before crossing the pane; carry the spin over the crest.
  const lift=ease(1.22,1.94),drop=ease(1.94,2.49),settle=ease(2.49,end);
  const floor=from.y+from.size*.085*154/384,high=Math.min(from.y,to.y);
  const loft=Math.max(to.size*.58,to.size*.94-(from.y-high)*.18);
  const crest=high-Math.min(loft,Math.max(0,high-to.size*.65));
  y=floor+(crest-floor)*lift+(to.y-crest)*drop+to.size*.064*(drop-settle);
  size=from.size*.915+(to.size-from.size*.915)*ease(1.22,2.36)
       +to.size*.11*(ease(1.22,1.72)-ease(1.72,2.35));
  // Only the right-hand departure needs a hairpin. Reach zero horizontal
  // velocity at the frontal roll frame, then coast right into the hover.
  const radius=bank?Math.min(to.size*.68,Math.max(0,to.x-to.size*.58)):0;
  x=from.x+(to.x-radius-from.x)*ease(1.22,bank?2.2:end)+radius*ease(2.2,end);
  face=dir;
  tilt=-.4*(ease(1.22,1.36)-ease(1.36,1.94))-.08*ease(2.41,2.62);
  if(t<1.34){
   beat='lift';pose=frame('fly',Math.floor(3*progress(1.22,1.34)));
  }else if(t<1.99){
   beat='barrel';pose=frame('barrel',Math.floor(33*progress(1.34,1.99)));
  }else if(bank&&t<2.41){
   beat='bank';pose=frame('roll',Math.floor(21*progress(1.99,2.41)));
  }else{
   beat='settle';face=1;
   // Barrel ends at fly03; the bank exits at fly11. Match both wing phases.
   const phase=bank?11+5*progress(2.41,end):3+13*progress(1.99,end);
   pose=frame('fly',Math.round(phase)%12);
  }
 }
 return {x,y,size,face,tilt,pose,beat,done:false};
}
