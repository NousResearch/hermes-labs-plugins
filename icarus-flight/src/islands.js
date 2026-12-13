// The Hesperides. World positions use gate distance, not frame count: scenery
// slows and accelerates with the route, stops on pause, and never hits Iggy.
function islandLayout(w,h,distance,seconds,reduced){
 const result=[],d=reduced?0:distance,t=reduced?0:seconds;
 const planes=[
  // departure X, altitude, size, speed, spacing, landmark sequence
  [.123,.215,.146,.018,.978,[1,0,2,0,1,2]],
  [.879,.26,.213,.044,.934,[2,1,0,2,0,1]],
  [.489,.835,.281,.095,.866,[0,1,2,1,0,2]]
 ];
 for(let level=0;level<planes.length;level++){
  const [start,alt,span,speed,space,order]=planes[level];
  const scroll=d*speed,base=Math.floor((scroll-start)/space);
  for(let i=Math.max(0,base);i<=base+2;i++){
   const phase=i*4.718+level*2.39;
   const x=w*(start+i*space-scroll+.023*Math.sin(i*9.21));
   const size=Math.min(h*span,w*span*.92)*(1+.066*Math.sin(i*17.3));
   if(x+size*.62<0||x-size*.62>w)continue;
   const y=h*(alt+(level===2 ? .009 : .026)*Math.sin(i*7.91))+
    size*.018*Math.sin(phase+t*(.47+.14*level));
   result.push({index:i,id:order[i%order.length],level,x,y,size,phase})
  }
 }
 return result
}

function paintIsles(c,images,w,h,distance,seconds,reduced,light,opacity,iggyX,iggyY){
 if(opacity<=0)return;
 const layers=islandLayout(w,h,distance,seconds,reduced),t=reduced?0:seconds;
 c.save();c.globalAlpha=opacity;
 // A translucent bank of cool air separates the golden clockwork from chat.
 const air=c.createLinearGradient(0,0,0,h);
 air.addColorStop(0,light?'#8abfd542':'#132b5380');
 air.addColorStop(.46,light?'#fff2da52':'#23416544');
 air.addColorStop(1,light?'#aac7e55c':'#36568175');
 c.fillStyle=air;c.fillRect(0,0,w,h);
 for(const {x,y,id,size:s,level,phase} of layers){
  const im=images['isle'+level+id];if(!im?.naturalWidth)continue;
  // Dim close passes smoothly without ever disappearing under the pilot.
  const separation=Math.hypot(x-iggyX,y-iggyY)/(s*.56+h*.145);
  const a=reduced?1:Math.min(1,Math.max(0,(separation-.24)/.82));
  const depth=opacity*[.294,.384,.498][level]*(.16+.84*a*a*(3-2*a));
  c.save();c.translate(x,y);c.scale(s,s);c.globalAlpha=depth;
  c.drawImage(im,-.5,-.5,1,1);
  if(id===2){
   const glow=c.createRadialGradient(0,-.17,.004,0,-.17,.16);
   glow.addColorStop(0,'#fff4c9');glow.addColorStop(.18,'#ffe19ba8');glow.addColorStop(1,'#ffc47600');
   c.globalAlpha=depth*(.34+.07*Math.sin(t*1.7+phase));c.fillStyle=glow;c.fillRect(-.16,-.33,.32,.32)
  }
  c.restore()
 }
 c.restore()
}
