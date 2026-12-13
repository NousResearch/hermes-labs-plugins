// Icarus — “A thread of gold”. D major, four lilting pulses to a bar.
function makeSound() {
  'use strict';
  // Bass, then the strings from left to right. The second eight bars turn
  // the opening descent around and carry the tune back up to the sun.
  const strings = [
    [38,57,62,64,66,69,74], [37,57,61,64,69,71,76],
    [35,54,59,62,66,69,74], [31,55,59,62,66,69,74],
    [42,57,62,64,66,69,74], [40,55,59,62,64,66,71],
    [31,55,59,62,64,69,71], [33,52,57,62,64,69,73],
    [35,54,59,61,62,66,69], [31,55,59,62,66,69,74],
    [38,57,62,64,66,69,74], [33,57,61,64,69,71,76],
    [40,55,59,62,64,66,71], [31,55,59,62,66,69,74],
    [33,52,57,62,64,69,73], [38,54,57,62,64,66,69]
  ];
  // [eighth, pitch, length]. The short-short-long pickup returns in inversion.
  const song = [
    [[0,69,2],[2,74,1],[3,76,4],[8,74,1],[9,69,2]],
    [[0,71,2],[2,69,1],[3,64,5],[10,66,1],[11,69,1]],
    [[0,74,4],[5,73,1],[6,71,3],[9,69,2]],
    [[0,66,5],[6,64,2],[8,62,3]],
    [[0,69,2],[2,74,1],[3,76,3],[6,78,3],[10,76,1]],
    [[0,71,5],[6,67,2],[8,69,1],[9,71,2]],
    [[0,74,4],[5,71,1],[6,69,4]],
    [[0,64,5],[8,66,1],[9,69,2]],
    [[0,71,2],[2,74,1],[3,78,5],[9,76,2]],
    [[0,74,3],[3,71,2],[5,69,1],[6,67,4]],
    [[0,66,2],[2,69,1],[3,74,4],[8,76,1],[9,78,2]],
    [[0,81,4],[5,76,1],[6,73,3],[9,69,2]],
    [[0,67,2],[2,71,1],[3,76,5],[9,74,2]],
    [[0,71,3],[4,69,1],[5,71,1],[6,74,4]],
    [[0,76,3],[3,74,2],[5,73,1],[6,69,3],[9,64,2]],
    [[0,62,6],[9,66,1],[10,69,1],[11,71,1]]
  ];
  const picking = [[1,0,3,5,0,4,2,0,3,6,5,0], [2,3,0,5,4,0,1,0,4,3,0,5]];
  const bells = [69,71,74,76,78,81,83,86];
  const hz = n => 440 * 2 ** ((n - 69) / 12);
  let ctx, master, hall, score, fx, breeze, air, noise, harp, reed, velvet;
  let scene = 'title', enabled = false, disposed = false, timer = null;
  let next = 0, pulse = 0, speed = 0, tilt = 0, fever = 0, lastFlap = -1;

  function gain(level, out) {
    const g = ctx.createGain();
    g.gain.value = level;
    g.connect(out);
    return g;
  }
  function pan(position, out) {
    if (!position || !ctx.createStereoPanner) return out;
    const p = ctx.createStereoPanner();
    p.pan.value = position;
    p.connect(out);
    return p;
  }
  function wave(partials) {
    return ctx.createPeriodicWave(new Float32Array(partials.length), new Float32Array(partials));
  }
  function init() {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try { ctx = new AC(); } catch (_) { return; }
    const limiter = ctx.createDynamicsCompressor();
    limiter.threshold.value = -13;
    limiter.knee.value = 12;
    limiter.ratio.value = 5;
    limiter.attack.value = .003;
    limiter.release.value = .19;
    limiter.connect(ctx.destination);
    master = gain(.77, limiter);
    hall = gain(1, master);
    fx = gain(1, hall);
    score = gain(1, hall);
    harp = wave([0,1,.43,.19,.06,.12,.04,.025]);
    reed = wave([0,1,.19,.10,.025,.03]);
    velvet = wave([0,1,.42,.22,.085,.035]);

    // Diffuse stereo reflections and two quiet, staggered answers. No samples.
    const rate = ctx.sampleRate;
    const impulse = ctx.createBuffer(2, Math.floor(rate * 1.9), rate);
    for (let ch = 0; ch < 2; ch++) {
      const data = impulse.getChannelData(ch);
      for (let i = Math.floor(.024 * rate); i < data.length; i++) {
        data[i] = (Math.random()*2-1) * (1-i/data.length) ** 3;
      }
    }
    const verb = ctx.createConvolver();
    verb.buffer = impulse;
    hall.connect(verb);
    verb.connect(gain(.23, master));
    for (const [time, level, side] of [[.37,.135,-.56],[.559,.085,.56]]) {
      const delay = ctx.createDelay();
      delay.delayTime.value = time;
      hall.connect(delay);
      delay.connect(gain(level, pan(side, master)));
    }
    noise = ctx.createBuffer(1, rate * 2, rate);
    const data = noise.getChannelData(0);
    for (let i=0; i<data.length; i++) data[i] = Math.random()*2-1;
    breeze = gain(0, master);
    air = ctx.createBiquadFilter();
    air.type = 'bandpass';
    air.Q.value = .71;
    air.connect(breeze);
    const wind = ctx.createBufferSource();
    wind.buffer = noise;
    wind.loop = true;
    wind.connect(air);
    wind.start();
  }

  // Every struck or bowed voice has a finite lifetime on the audio clock.
  function envelope(t, level, attack, sustain, decay, out) {
    const g = gain(0, out);
    const peak = t + attack;
    g.gain.setValueAtTime(0,t);
    g.gain.linearRampToValueAtTime(level,peak);
    if (sustain) g.gain.linearRampToValueAtTime(level*.82,peak+sustain);
    g.gain.exponentialRampToValueAtTime(.0001,peak+sustain+decay);
    return g;
  }
  function tone(t, f, shape, level, decay, out, side=0, attack=.004, hold=0, end=f) {
    const osc = ctx.createOscillator();
    if (typeof shape === 'string') osc.type = shape;
    else osc.setPeriodicWave(shape);
    osc.frequency.setValueAtTime(f,t);
    if (end !== f) osc.frequency.exponentialRampToValueAtTime(end,t+Math.min(.12,decay*.65));
    osc.connect(envelope(t,level,attack,hold,decay,pan(side,out)));
    osc.start(t);
    osc.stop(t+attack+hold+decay+.01);
  }
  function brush(t, from, to, level, duration, out, side=0, attack=.003) {
    const src = ctx.createBufferSource(), filter = ctx.createBiquadFilter();
    src.buffer = noise;
    filter.type = 'bandpass';
    filter.Q.value = 1.4;
    filter.frequency.setValueAtTime(from,t);
    filter.frequency.exponentialRampToValueAtTime(to,t+duration*.74);
    src.connect(filter);
    filter.connect(envelope(t,level,attack,0,duration,pan(side,out)));
    src.start(t,Math.random()*.5);
    src.stop(t+duration+attack);
  }
  function pluck(t, note, level, side, out) {
    const f = hz(note);
    tone(t,f,harp,level,1.45,out,side);
    tone(t,f*2.006,'sine',level*.29,.36,out,-side);
  }
  function arrange(t, bar, i, beat, boost) {
    const playing = scene === 'play', c = strings[bar];
    const energy = boost ? 1 : speed;
    if (!i) {
      tone(t,hz(c[0]),velvet,playing ? .171 : .11,.82,score,0,.05,beat*9);
      // Slow beating between the low strings, like wind in a resonator.
      for (const j of [2,4,5]) {
        const f = hz(c[j]-12);
        tone(t,f,reed,.044,1.3,score,-.44,.36,beat*7);
        tone(t,f*1.004,'sine',.035,1.2,score,.44,.42,beat*7);
      }
    }
    const pick = picking[(bar>>1)%2][i];
    if (pick && (playing || i%3 !== 1)) {
      pluck(t,c[pick],i%3 ? .058 : .082,(pick-3)*.14,score);
    }
    if (boost && i%3 === 1) pluck(t,c[3+(i%4)]+12,.051,.42,score);
    for (const [on,n,len] of song[bar]) {
      if (i !== on) continue;
      const f = hz(n);
      tone(t,f*.986,reed,.096,.64,score,.09,.065,beat*(len-.55),f);
      tone(t,f*1.003,'sine',.033,.81,score,-.24,.11,beat*(len-.6));
      if (bar >= 8 || boost) tone(t,f/2,harp,.047,.74,score,-.25);
    }
    if (!playing) return;
    // Frame drum, palm response, then a little brass escapement between beats.
    if (i===0 || i===6 || (i===10 && energy>.33)) {
      tone(t,149,'sine',i===0 ? .225 : .167,.46,score,0,.003,0,57);
      brush(t,870,190,.104,.14,score);
    }
    if (i===3 || i===9 || (i===5 && bar%2) || (i===11 && energy>.68)) {
      tone(t,226,'sine',i%3 ? .063 : .11,.29,score,-.21,.003,0,i===9 ? 131 : 149);
      brush(t,1800,670,.091,.18,score,-.19);
    }
    if (i%3===2 || (energy>.55 && i%3===1)) {
      const side = i%2 ? -.31 : .31;
      tone(t,i%2 ? 2190 : 2860,'sine',.016,.038,score,side,.001);
      brush(t,5800,3100,.053,.061,score,side);
    }
  }
  function pump() {
    const now = ctx.currentTime;
    const playing = scene === 'play';
    const lift = playing && fever > 0;
    const rush = playing ? speed*.55 + Math.abs(tilt)*.35 + (lift ? .52 : 0) : 0;
    breeze.gain.setTargetAtTime(scene==='over' ? 0 : .021+.088*rush,now,.11);
    air.frequency.setTargetAtTime(580+1250*rush+(playing ? tilt*310 : 0),now,.09);
    if (scene === 'over') return;
    if (next < now) next = now+.01; // never replay a backlog after a stalled frame
    while (next < now+.115) {
      const beat = 20 / (playing ? 101+speed*14+(lift ? 9 : 0) : 81);
      arrange(next,Math.floor(pulse/12)%16,pulse%12,beat,lift);
      pulse++;
      next += beat;
    }
  }
  function sync() {
    if (!ctx || disposed) return;
    const active = enabled && !document.hidden && scene !== 'pause';
    if (!active || scene === 'over') {
      clearInterval(timer);
      timer = null;
    }
    if (!active) {
      master.gain.value = 0;
      ctx.suspend().catch(()=>{});
      return;
    }
    master.gain.value = .77;
    ctx.resume().catch(()=>{});
    if (timer === null) {
      pump();
      if (scene !== 'over') timer = setInterval(pump, 40);
    }
  }
  function mode(s) {
    if (disposed || scene === s) return;
    const resume = scene === 'pause' && s === 'play';
    scene = s;
    if (!resume && s !== 'pause') {
      fever = pulse = speed = tilt = 0;
      if (ctx) {
        next = ctx.currentTime+.025;
        // Let the outgoing chord fade without cutting off a victory or launch cue.
        score.gain.setTargetAtTime(0,ctx.currentTime,.07);
        if (s !== 'over') score = gain(1,hall);
      }
    }
    sync();
  }
  function event(s,n=1) {
    if (!ctx || disposed || !enabled || document.hidden || scene==='pause') return;
    const t = ctx.currentTime+.005;
    if (s==='flap') {
      if (t-lastFlap < .065) return;
      lastFlap = t;
      brush(t,680,2500,.152,.155,fx,-.13,.017);
      brush(t+.048,2950,870,.09,.116,fx,.14,.009);
      tone(t,1210,'sine',.022,.065,fx,0,.002,0,1680);
    } else if (s==='ring' || s==='perfect') {
      const k = Math.max(0,Math.floor(n)-1)%bells.length;
      const side = k%2 ? .24 : -.24;
      pluck(t,bells[k],.175,side,fx);
      if (s==='perfect') {
        pluck(t+.057,bells[(k+2)%5]+12,.107,-side,fx);
        tone(t+.105,hz(bells[k]+12),'sine',.077,1.16,fx,0,.018);
      }
    } else if (s==='miss') {
      tone(t,hz(64),reed,.106,.38,fx,0,.011,0,hz(59));
      brush(t,1440,370,.144,.33,fx);
    } else if (s==='death') {
      fever = 0;
      brush(t,2300,135,.36,1.12,fx);
      tone(t,158,velvet,.216,1.43,fx,0,.014,0,47);
      [76,69,66,59].forEach((n,i)=>pluck(t+i*.103,n,.112-i*.012,.27-i*.18,fx));
    } else if (s==='fever' || s==='start' || s==='record') {
      const run = s==='start' ? [62,69,76,78] : s==='record' ? [74,78,81,76,81,86] : [62,66,69,74,76,78,81,86];
      if (s==='fever') brush(t,480,5100,.26,1.12,fx,0,.17);
      run.forEach((note,i)=>pluck(t+i*(s==='record' ? .118 : .063),note,.126,i/run.length-.45,fx));
    }
  }
  function enable(on) {
    if (disposed) return;
    enabled = !!on;
    if (enabled && !ctx) init();
    sync();
  }
  function step(v,vy,gatesLeft=0) { speed = v; tilt = vy; fever = gatesLeft; }
  function dispose() {
    if (disposed) return;
    disposed = true;
    document.removeEventListener('visibilitychange',sync);
    clearInterval(timer);
    if (ctx) {
      master.disconnect();
      ctx.close().catch(()=>{});
    }
  }
  document.addEventListener('visibilitychange',sync);
  return {enable,mode,event,step,dispose};
}
