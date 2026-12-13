// Icarus | A pair of opposed meridian clocks. The zero line is the lip
// of the stop; positive engraving coordinates always run AWAY from the gap.
function makeMeridian() {
  const turn = Math.PI * 2, unit = 64, dpi = 3;
  const ink = '#100f16', ivory = '#fff1c6';
  let plate;

  // Cache the chasing and engine turning, not a screen-sized layer per gate.
  function engrave(length, light) {
    const sheet = new OffscreenCanvas(unit * dpi, length * dpi);
    const g = sheet.getContext('2d');
    g.scale(dpi, dpi);
    g.translate(32, 0);
    g.lineJoin = g.lineCap = 'round';
    function ramp(gradient, stops) {
      stops.forEach((color, i) => gradient.addColorStop(i / (stops.length - 1), color));
      return gradient;
    }
    const metal = r => ramp(g.createLinearGradient(-r, 0, r, 0), [
      '#61391d','#cd8b41','#ffdc8c','#ffffd8','#d59b50','#915224',
      '#efbb65','#b37839','#74401e','#3d2217','#b57a36','#ffe296','#653b1e'
    ]);
    const brass = metal(32), wire = metal(24);
    const enamel = ramp(g.createLinearGradient(-27,0,27,0), [
      '#070e1c','#153744','#0a212e','#28616b','#173f4c','#0f2a3b',
      '#091b2a','#06101e','#112730','#050e19','#1f4b54','#080f1a'
    ]);
    function rect(x,y,w,h,color) {
      g.fillStyle = color;
      g.fillRect(x,y,w,h);
    }
    function paint(path, fill, edge, weight = 1) {
      if (typeof path === 'string') path = new Path2D(path);
      if (fill) { g.fillStyle = fill; g.fill(path); }
      if (edge) { g.strokeStyle = edge; g.lineWidth = weight; g.stroke(path); }
    }
    function disc(x,y,r,fill,edge,weight) {
      const p = new Path2D();
      p.arc(x,y,r,0,turn);
      paint(p,fill,edge,weight);
    }
    function mirror(fn) {
      g.save(); fn(); g.scale(-1,1); fn(); g.restore();
    }

    // Blued steel flutes, bright-cut edges and a graduated scale.
    rect(-32,0,64,length,light ? '#241714' : '#b27b3d');
    rect(-31,0,62,length,ink);
    rect(-29,0,58,length,enamel);
    mirror(() => {
      rect(25,0,4,length,metal(29));
      rect(24,0,2,length,'#1a1415');
      rect(27,0,.85,length,'#ffe69e');
      rect(21,0,1,length,'#709598');
      rect(14,0,.85,length,'#cd9654');
      rect(11,0,2,length,'#030f1c98');
      for (let y = 80; y < length; y += 6) {
        const big = (y-80) % 30 === 0;
        rect(big ? 16 : 18.5,y,big ? 5 : 2.5,1,big ? '#f1c67e' : '#839287');
      }
    });
    for (let y = 108; y < length + 84; y += 180) {
      g.save(); g.translate(0,y);
      mirror(() => {
        paint('M0 0 Q16 45 0 90 Q-16 135 0 180',null,'#82baba77',.9);
        paint('M0 22 Q11 56 0 90 Q-11 124 0 158',null,'#b68b50',.85);
        paint('M0 66 Q2 88 10 90 Q2 92 0 114',wire);
      });
      paint('M0 84 L3 90 L0 96 L-3 90Z','#143946',ivory,.75);
      disc(0,90,1.2,ivory);
      for (const p of [32,42,52,128,138,148]) disc(0,p,1,'#ffda8f');
      g.restore();
    }
    // A pair of champlevé plumes converging into the long index.
    rect(-31,0,62,100,ramp(g.createLinearGradient(0,53,0,100),['#070914','#071020ce','#05152600']));
    mirror(() => {
      paint('M1 59 Q19 68 23 46 C35 91 8 88 0 143Z',wire,ink,2);
      paint('M4 69 Q21 67 23 56 C25 84 8 88 3 113Z',enamel,'#f7ce80',1);
      for (let k=0; k<4; k++) {
        const y = 71 + k*6;
        paint(`M4 ${y+9} Q${19-k*2} ${y-1} ${21-k*2} ${y-9} Q${19-k*2} ${y} 4 ${y+13}`,wire);
      }
      paint('M29 42 C17 68 36 76 17 92 C32 85 31 73 30 67 C28 58 34 53 29 42Z',brass,ink,1.3);
      paint('M28 60 Q32 81 23 87',null,'#ffe5a3',1.2);
      paint('M1 65 Q11 99 0 146Z',wire,ink,1);
    });
    paint('M0 72 L2.5 91 L0 128 L-2.5 91Z',ivory);
    // Recessed chronometer: coin rim, minute track, sunburst and cabochons.
    g.save(); g.translate(0,41);
    const bezel = ramp(g.createLinearGradient(-20,23,20,-23),[
      '#814620','#ffcf72','#fffee0','#9e5726','#532f1a','#dfa157','#fff0a2'
    ]);
    disc(0,0,31,bezel,ink,2);
    disc(0,0,28,'#543018','#ffe6a5',1);
    disc(0,0,25.5,enamel,ink,1.5);
    disc(0,0,19,'#081422','#c49757',.9);
    for (let i=0;i<48;i++) {
      rect(-.65,26,1.3,1.6,'#ffdb89');
      rect(-.6, i%4 ? 22 : 20,1.2,i%4 ? 2 : 4,i%4 ? '#caaf7d' : ivory);
      if (!(i%3)) {
        paint(`M-3 5 L0 ${i%6 ? 12 : 18} L3 5`,i%6 ? '#bf7539' : '#f4cc78');
        paint('M0 5 L0 15 L2 5','#7d4226');
      }
      g.rotate(turn/48);
    }
    disc(0,0,8,bezel,ink);
    disc(0,0,5,'#8f2b16','#653019');
    disc(-1,1,3,'#ff9634');
    disc(-2,2,1.6,ivory);
    g.restore();
    // Volutes behind the porcelain light bar; the lip itself stays flat.
    mirror(() => {
      paint('M2 11 C12 16 23 34 29 23 C35 12 20 9 20 17 C20 22 27 21 25 17 C29 18 27 24 23 22 Q16 17 15 8Z',brass,ink,1.3);
      paint('M14 14 Q28 33 30 19 Q29 12 23 15',null,'#ffdf91',1.1);
    });
    paint('M-31 0 H31 V10 L26 14 H-26 L-31 10Z',brass,ink,1.7);
    rect(-30,2,60,7,'#542814');
    rect(-28,3,56,4,'#ffa333');
    rect(-26,3,52,2.7,'#fff9c8');
    rect(-30,.3,60,1.2,light ? '#301811' : '#ffe4a5');
    mirror(() => {
      rect(23,1,5,9,brass);
      disc(25.5,5,1.45,ivory,ink,.85);
    });
    // Warm the glass from the jewel outward, fading into the enamel neck.
    const fire = ramp(g.createRadialGradient(0,38,0,0,38,59),[
      '#fff8bc','#ffac36b0','#ff772668','#ff6c1700'
    ]);
    return {sheet, length, light, fire};
  }

  const pointer = new Path2D('M-1.7 9 L0 23 L2 9 L0 6Z');
  const sparkle = new Path2D('M0 -6 Q.7 -.6 8 0 Q.7 .6 0 6 Q-.7 .6 -8 0 Q-.7 -.6 0 -6Z');
  return function draw(c,x,top,bottom,height,width,phase,light,heat) {
    const size = width / unit, reach = Math.max(top,height-bottom) / size;
    if (!(size > 0 && reach > 0)) return;
    if (!plate || plate.light !== light || reach > plate.length)
      plate = engrave(Math.ceil(reach / 512)*512,light);
    const tick = phase * 4, step = Math.floor(tick);
    const angle = (step + Math.min(1,(tick-step)*5)) * turn/48;
    const pulse = .5 + .5*Math.sin(phase*3);
    function end(y,dir,h) {
      if (h <= 0) return;
      c.save();
      c.translate(x,y); c.scale(size,dir*size);
      const clip = new Path2D();
      clip.rect(-32,0,64,h/size); c.clip(clip);
      c.drawImage(plate.sheet,0,0,64*dpi,h/size*dpi,-32,0,64,h/size);
      const alpha = c.globalAlpha;
      if (heat > 0) {
        c.globalAlpha = alpha*heat*(.56+.27*pulse);
        c.fillStyle = plate.fire; c.fillRect(-32,0,64,97);
      }
      c.globalAlpha = alpha*(.28+.55*pulse);
      c.fillStyle = ivory; c.fillRect(-22,3,44,3.5);
      c.translate(0,41); c.rotate(dir*angle);
      c.globalAlpha = alpha;
      c.strokeStyle = ink; c.lineWidth = 2; c.stroke(pointer); c.fill(pointer);
      c.rotate(-dir*angle); c.translate(-17,-24);
      c.globalAlpha = alpha*pulse*pulse; c.fill(sparkle);
      c.restore();
    }
    end(top,-1,top);
    end(bottom,1,height-bottom);
  };
}
