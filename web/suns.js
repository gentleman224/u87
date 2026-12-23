// A static, seeded sky and arc-length sampled light filaments. Only light and trails
// evolve here. Positions, velocities and camera orientation belong to orbit.js.
window.ThreeSunScene = function(ctx) {
  'use strict';
  const tau = Math.PI*2;
  const clamp = x => Math.max(0,Math.min(1,x));
  const canvas = (w,h=w)=>{
    const c=document.createElement('canvas');
    c.width=w; c.height=h;
    return c;
  };
  function rng(seed) {
    return ()=>((seed=Math.imul(1664525,seed)+1013904223>>>0)/4294967296);
  }
  function light(g,x,y,rx,ry,stops,angle=0) {
    g.save();
    g.translate(x,y); g.rotate(angle); g.scale(rx,ry);
    const ramp=g.createRadialGradient(0,0,0,0,0,1);
    for(const [at,color] of stops) ramp.addColorStop(at,color);
    g.fillStyle=ramp;
    g.fillRect(-1,-1,2,2);
    g.restore();
  }
  let skyCache;
  function sky(w,h) {
    const d=Math.min(1.65,ctx.getTransform().a);
    const W=Math.ceil(w*d), H=Math.ceil(h*d);
    if(!skyCache || skyCache.width!==W || skyCache.height!==H) {
      const rnd=rng(85031);
      skyCache=canvas(W,H);
      const g=skyCache.getContext('2d');
      g.scale(d,d);
      g.fillStyle='#060a14'; g.fillRect(0,0,w,h);
      const cx=w*.64;
      light(g,cx,h*.4,w*.68,h*1.02,[[0,'#141e32'],[.6,'#0c1324'],[1,'#0a102000']]);
      light(g,w*.86,h*.24,w*.4,h*.59,[[0,'#30253c36'],[1,'#291e4800']]);
      light(g,w*.43,h*.65,w*.33,h*.43,[[0,'#1a385829'],[1,'#10556900']],-.27);
      // A broad, low-contrast dust lane. Positions never change between frames.
      for(let i=0;i<Math.ceil(w*h/460);i++) {
        const x=rnd()*w, y=rnd()*h;
        const a=clamp((x/w-.13)*3.8)*clamp((.86-y/h)*6);
        if(!a) continue;
        const bright=rnd()**6;
        g.globalAlpha=a*(.14+.64*bright);
        g.fillStyle=['#a8c7ff','#c3d6ed','#fff0d2','#acc3fa'][i%4];
        g.beginPath(); g.arc(x,y,.27+rnd()*.39+bright*.33,0,tau);g.fill();
        if(bright>.96) light(g,x,y,3.5,3.5,[[0,'#b1cdff66'],[1,'#bedaff00']]);
      }
      g.globalAlpha=1;
      // A shallow limb, eclipsing the stars behind the lower controls.
      const edge=.809;
      const rim=g.createLinearGradient(0,0,w,0);
      for(const [t,a] of [[0,'00'],[.25,'0b'],[.49,'67'],[.65,'c0'],[.77,'60'],[1,'03']])
        rim.addColorStop(t,'#9bc8ff'+a);
      light(g,cx,h*edge,w*.42,h*.14,[[0,'#7cbaff41'],[.26,'#5588d224'],[1,'#20457900']]);
      g.beginPath();
      const radius=w*2.1;
      g.ellipse(cx,h*edge+radius,radius,radius,0,Math.PI,tau);
      g.closePath();
      const shade=g.createLinearGradient(0,h*edge,0,h);
      shade.addColorStop(0,'#0b1629');shade.addColorStop(.36,'#080e1b');shade.addColorStop(1,'#060910');
      g.fillStyle=shade;g.fill();
      g.strokeStyle=rim; g.lineWidth=.9;g.stroke();
      light(g,cx,h*edge,w*.24,3,[[0,'#b3dbff69'],[1,'#74b9ff00']]);
    }
    ctx.drawImage(skyCache,0,0,w,h);
  }
  // Sample the actual projected history at equal arc lengths. This keeps
  // folds attached to the trajectory through camera moves and changes of fps.
  const count=46;
  const px=new Float32Array(count+1), py=new Float32Array(count+1);
  const nx=new Float32Array(count+1), ny=new Float32Array(count+1);
  const sx=new Float32Array(count+1), sy=new Float32Array(count+1);
  const folds=new Float32Array(count+1), widths=new Float32Array(count+1);
  function silk(xs,ys,first,last,head,color,id,speed,scale,time,opacity,ahead) {
    if(last-first<2)return;
    const length=scale*(141+Math.min(1.65,speed)*84);
    const stride=length/count;
    let k=last,x=head.x,y=head.y,n=0,remaining=stride;
    px[0]=x;py[0]=y;
    while(k>=first && n<count){
      const dx=xs[k]-x,dy=ys[k]-y,d=Math.hypot(dx,dy);
      if(d<remaining){remaining-=d;x=xs[k];y=ys[k--];continue;}
      x+=dx*remaining/d;y+=dy*remaining/d;
      n++;px[n]=x;py[n]=y;remaining=stride;
    }
    // Ease the visible length down as the path turns. A hard angle cutoff
    // used to collapse the entire fan in one frame at a close pass.
    let bend=0, extent=1;
    for(let i=2;i<=n;i++){
      const ax=px[i-1]-px[i-2],ay=py[i-1]-py[i-2];
      const bx=px[i]-px[i-1],by=py[i]-py[i-1];
      bend+=Math.abs(Math.atan2(ax*by-ay*bx,ax*bx+ay*by));
      const u=clamp((bend-.75)/1.45);
      extent+=1-u*u*(3-2*u);
      if(u===1) break;
    }
    if(n<2)return;
    n=Math.min(n,Math.max(2,Math.ceil(extent)));
    for(let i=0;i<=n;i++){
      const a=Math.max(0,i-2),b=Math.min(n,i+2);
      const dx=px[b]-px[a],dy=py[b]-py[a];
      const norm=Math.max(stride*(b-a)*.8,Math.hypot(dx,dy));
      nx[i]=-dy/norm;ny[i]=dx/norm;
    }
    const t=time*.001, phase=id*2.1;
    const width=Math.min(1,extent/27)*scale*(11+6*Math.min(speed,1.55));
    // A disturbance at the head reaches successive samples 40 ms apart.
    // Sample the delayed phase in arc length, independent of playback fps.
    for(let i=0;i<=n;i++){
      const u=clamp(i/extent), lag=t-i*.04;
      const wave=Math.sin(3.9*lag+phase);
      const ripple=Math.sin(6.1*lag+phase*1.6);
      widths[i]=width*Math.sin(Math.PI*u)**1.34*(1-.36*u)*(1+.26*wave+.12*ripple);
      folds[i]=.55*wave+.27*ripple;
    }
    ctx.save();
    ctx.globalCompositeOperation='lighter';
    ctx.lineJoin='round';
    ctx.lineCap='butt';
    const fade=ctx.createRadialGradient(head.x,head.y,0,head.x,head.y,Math.max(2,extent)*stride);
    fade.addColorStop(0,color+'a0');
    fade.addColorStop(.21,color+'c4');
    fade.addColorStop(.6,color+'72');
    fade.addColorStop(1,color+'00');

    // A translucent ribbon with uneven selvedges. Each fine crease has
    // its own lifetime and a moving highlight travelling away from the tip.
    for(let j=0;j<9;j++){
      const lane=(j-4)/4;
      const span=extent*(.82+.12*Math.sin(j*4.3)+.06*Math.sin(t*1.9+j+phase));
      const lastPoint=Math.min(n,Math.ceil(span));
      const crest=((t*(.56+.055*(j%3))+j*.379+id*.31)%1)*1.36-.18;
      ctx.beginPath();
      for(let i=0;i<=lastPoint;i++){
        const u=clamp(i/span);
        const drift=Math.sin(4.7*(t-i*.04)+phase+j*.65);
        const edge=clamp((1-u)*4);
        const offset=widths[i]*(lane+folds[i]+.29*drift)*edge*edge*(3-2*edge);
        sx[i]=px[i]+nx[i]*offset;
        sy[i]=py[i]+ny[i]*offset;
        if(i===0)ctx.moveTo(sx[i],sy[i]);
        else ctx.lineTo(sx[i],sy[i]);
      }
      ctx.strokeStyle=fade;
      ctx.globalAlpha=opacity*(j%4===0 ? .39 : .19);
      ctx.lineWidth=(j%4===0 ? .81 : .59)*scale;
      ctx.stroke();
      ctx.globalAlpha=.054*opacity;
      ctx.lineWidth=(3+j%3)*scale;
      ctx.stroke();
      const lo=Math.max(1,Math.floor((crest-.17)*span));
      const hi=Math.min(lastPoint,Math.ceil((crest+.17)*span));
      if(hi<=lo)continue;
      const sheen=ctx.createLinearGradient(sx[lo],sy[lo],sx[hi],sy[hi]);
      sheen.addColorStop(0,color+'00');
      sheen.addColorStop(.5,color);
      sheen.addColorStop(1,color+'00');
      ctx.strokeStyle=sheen;
      ctx.globalAlpha=opacity*.68*Math.sin(Math.PI*clamp(crest))**.8;
      ctx.lineWidth=1.14*scale;
      ctx.beginPath();
      for(let i=lo;i<=hi;i++)ctx.lineTo(sx[i],sy[i]);
      ctx.stroke();
    }

    // Keep the glow behind the leading edge. A curved spine thins into
    // the trail while a single sharp point extends along the velocity.
    const dx=ahead.x-head.x,dy=ahead.y-head.y;
    const tangent=Math.atan2(head.y-py[1],head.x-px[1]);
    const angle=Math.hypot(dx,dy)>.015 ? Math.atan2(dy,dx) : tangent;
    const behind=Math.min(n,4);
    const incoming=Math.atan2(head.y-py[behind],head.x-px[behind]);
    const turn=clamp((1-Math.cos(angle-incoming))*3);
    const tip=scale*(18-5.4*turn)*Math.min(1,extent/5,Math.hypot(dx,dy)/.14);
    const end=Math.min(n,Math.max(2,Math.round(46*scale/stride)));
    const tint=ctx.createRadialGradient(head.x,head.y,0,head.x,head.y,end*stride);
    tint.addColorStop(0,'#ffffff');
    tint.addColorStop(.42,color+'bf');
    tint.addColorStop(1,color+'00');
    ctx.globalAlpha=Math.min(1,opacity);
    ctx.fillStyle=tint;
    ctx.beginPath();
    for(const side of [1,-1]){
      for(let k=0;k<=end;k++){
        const i=side===1?k:end-k;
        const r=side*scale*1.55*(1-i/end)**1.6;
        ctx.lineTo(px[i]+nx[i]*r,py[i]+ny[i]*r);
      }
    }
    ctx.fill();
    for(let j=1;j<=3;j++){
      const i=Math.floor(end*j/4);
      light(ctx,px[i],py[i],17*scale,10*scale,[[0,color+'73'],[.38,color+'30'],[1,color+'00']],
        Math.atan2(py[i+1]-py[i],px[i+1]-px[i]));
    }
    ctx.translate(head.x,head.y);
    ctx.rotate(angle);
    const needle=ctx.createLinearGradient(0,0,tip,0);
    needle.addColorStop(0,'#fff');
    needle.addColorStop(.53,'#edfaff');
    needle.addColorStop(1,color);
    ctx.fillStyle=needle;
    ctx.beginPath();
    ctx.moveTo(-scale*4,0);
    ctx.lineTo(0,-1.55*scale);
    ctx.lineTo(tip,0);
    ctx.lineTo(0,1.55*scale);
    ctx.fill();
    ctx.restore();
    return true;
  }

  // No separate disc at the leading edge. A body without a drawable
  // path still needs a visible mark, especially the fixed syzygy midpoint.
  function glint(x,y,color,scale,opacity) {
    ctx.save();
    ctx.translate(x,y);
    ctx.scale(scale,scale);
    ctx.globalAlpha=Math.min(1,opacity);
    ctx.globalCompositeOperation='lighter';
    light(ctx,0,0,18,5,[[0,color+'99'],[1,color+'00']]);
    ctx.beginPath();
    ctx.moveTo(-10,0);
    for(const [a,b,c,d] of [[0,0,0,-4],[0,0,10,0],[0,0,0,4],[0,0,-10,0]])
      ctx.quadraticCurveTo(a,b,c,d);
    ctx.fillStyle='#fff';
    ctx.fill();
    ctx.restore();
  }
  function legend(x,y,r,color) {
    ctx.save();
    ctx.globalCompositeOperation='lighter';
    ctx.globalAlpha=.78;
    light(ctx,x,y,r*3.7,r*3.7,[[0,color+'82'],[.32,color+'25'],[1,color+'00']]);
    light(ctx,x,y,r*1.55,r*1.55,[[0,'#ffffff'],[.16,color+'ee'],[.56,color+'30'],[1,color+'00']]);
    light(ctx,x,y,r*.48,r*.48,[[0,'#ffffff'],[.26,'#fffcf6'],[1,color+'00']]);
    ctx.restore();
  }
  return {sky,silk,glint,legend};
};
