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
  const bias=new Float32Array(count+1);
  const cohesion=new Float32Array(count+1);
  const turns=new Float32Array(count+1);
  const wakes=[];
  // Derive signed curvature from the projected path, including camera
  // rotation. The samples run backwards so reverse the cross product.
  function turnAt(i,n,stride,scale) {
    if(n<2) return 0;
    const reach=Math.min(Math.floor(n/2),Math.max(1,Math.round(18*scale/stride)));
    const mid=Math.min(n-reach,Math.max(reach,i));
    const ax=px[mid]-px[mid-reach], ay=py[mid]-py[mid-reach];
    const bx=px[mid+reach]-px[mid], by=py[mid+reach]-py[mid];
    const length=Math.max(.001,Math.hypot(ax,ay)*Math.hypot(bx,by));
    // A nearly antiparallel pair has no reliable left or right side.
    const agreement=clamp((1+(ax*bx+ay*by)/length)*.5);
    return agreement*agreement*Math.tanh((ay*bx-ax*by)/length*110*scale/(stride*reach));
  }

  function silk(xs,ys,first,last,head,color,id,speed,scale,time,opacity,tempo) {
    if(last-first<2)return;
    // Projected speed can fall to zero and rebound within a few frames.
    // Let the old wake decay over time rather than collapse at the apex.
    const prior=wakes[id];
    if(prior && time>prior.time && time-prior.time<250){
      const tau=speed<prior.speed ? 230 : 105;
      speed+=(prior.speed-speed)*Math.exp((prior.time-time)/tau);
    }
    wakes[id]={speed,time};
    const flow=clamp(speed*tempo**.28/295);
    const length=scale*(54+203*clamp(speed/278)**1.14*(.85+.15*tempo));
    const stride=length/count;
    let k=last,x=head.x,y=head.y,n=0,remaining=stride;
    px[0]=x;py[0]=y;
    while(k>=first && n<count){
      const dx=xs[k]-x,dy=ys[k]-y,d=Math.hypot(dx,dy);
      if(d<remaining){remaining-=d;x=xs[k];y=ys[k--];continue;}
      x+=dx*remaining/d;y+=dy*remaining/d;
      n++;px[n]=x;py[n]=y;remaining=stride;
    }
    if(n<2)return;
    // Keep both legs of a reversal. The ratio of chord to arc length
    // falls smoothly at the fold, so only that part of the fan narrows.
    const extent=n;
    for(let i=0;i<=n;i++){
      const a=Math.max(0,i-3),b=Math.min(n,i+3);
      const dx=px[b]-px[a],dy=py[b]-py[a];
      const arc=stride*(b-a), chord=Math.hypot(dx,dy);
      const u=clamp((chord/arc-.38)/.55);
      cohesion[i]=u*u*(3-2*u);
      const norm=Math.max(arc*.8,chord);
      nx[i]=-dy/norm;ny[i]=dx/norm;
      turns[i]=turnAt(i,n,stride,scale)*cohesion[i];
    }
    const t=time*.00083, phase=id*2.1;
    const size=scale*(.16+.84*Math.sqrt(flow))*Math.min(1,extent/30);
    // Each section retains its turn direction through the crossover.
    for(let i=0;i<=n;i++){
      const u=clamp(i/extent), lag=t-i*.035;
      const wave=Math.sin(3.9*lag+phase);
      const ripple=Math.sin(6.1*lag+phase*1.6);
      const local=Math.round(i*.68);
      let k=0;
      for(let j=-4;j<=4;j++){
        k+=turns[Math.max(0,Math.min(n,local+j))]*(5-Math.abs(j))/25;
      }
      const spread=Math.abs(k);
      widths[i]=cohesion[i]*size*(3.6+18*spread)*Math.sin(Math.PI*u)**1.12*(1-.27*u)*(1+.15*wave+.06*ripple);
      bias[i]=k*.65;
      folds[i]=(.39*wave+.16*ripple)*(.42+.58*spread);
    }
    ctx.save();
    ctx.globalCompositeOperation='lighter';
    ctx.lineJoin='round';
    ctx.lineCap='butt';
    const fade=ctx.createRadialGradient(head.x,head.y,0,head.x,head.y,Math.max(2,extent)*stride);
    fade.addColorStop(0,color+'00');fade.addColorStop(.12,color+'77');
    fade.addColorStop(.21,color+'c4');
    fade.addColorStop(.6,color+'9b');
    fade.addColorStop(.84,color+'4a');
    fade.addColorStop(1,color+'00');

    // A translucent ribbon with uneven selvedges. Each fine crease has
    // its own lifetime and a moving highlight travelling away from the tip.
    for(let j=0;j<9;j++){
      const lane=(j-4)/4;
      const span=extent*(.88+.08*Math.sin(j*4.3)+.04*Math.sin(t*1.9+j+phase));
      const lastPoint=Math.min(n,Math.ceil(span));
      const crest=((t*(.56+.055*(j%3))+j*.379+id*.31)%1)*1.36-.18;
      ctx.beginPath();
      for(let i=0;i<=lastPoint;i++){
        const u=clamp(i/span);
        const drift=Math.sin(4.7*(t-i*.04)+phase+j*.65);
        const edge=clamp((1-u)*4);
        const contour=lane*(1+.49*lane*bias[i])+bias[i]+folds[i]+.16*drift;
        const offset=widths[i]*contour*edge*edge*(3-2*edge);
        sx[i]=px[i]+nx[i]*offset;
        sy[i]=py[i]+ny[i]*offset;
        if(i===0)ctx.moveTo(sx[i],sy[i]);
        else ctx.lineTo(sx[i],sy[i]);
      }
      ctx.strokeStyle=fade;
      ctx.globalAlpha=opacity*(j%4===0 ? .39 : .19);
      ctx.lineWidth=(j%4===0 ? .81 : .59)*scale;
      ctx.stroke();
      ctx.globalAlpha=.069*opacity;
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

    // Both soft tips follow the same curve as the wake. Limit their
    // reach when a mode switch has only produced a short history.
    const turn=Math.abs(turns[0]);
    // A reversal can fold a long filled outline back over its own head.
    // Cross-fade the two sides of the fold using short arc segments.
    let fold=0;
    const tipSamples=Math.min(n,Math.ceil(42*scale/stride));
    for(let i=0;i<tipSamples;i++){
      fold=Math.max(fold,(1-cohesion[i])*(1-i/tipSamples));
    }
    const reach=Math.min(n*stride*.8,41*scale*(1-.2*turn)*(.57+.43*Math.sqrt(flow)));
    function sample(d){
      const z=Math.min(n-.00001,d/stride),i=Math.floor(z),f=z-i;
      const mix=b=>b[i]+(b[i+1]-b[i])*f;
      return [mix(px),mix(py),mix(nx),mix(ny)];
    }
    function ribbon(start,len,rad,split,alpha){
      const front=sample(start), back=sample(start+len);
      const fade=ctx.createLinearGradient(front[0],front[1],back[0],back[1]);
      fade.addColorStop(0,color+'ba');fade.addColorStop(.085,'#faffff');fade.addColorStop(.28,color);fade.addColorStop(.72,color+'73');fade.addColorStop(1,color+'00');
      ctx.globalAlpha=alpha*(1-fold);
      ctx.fillStyle=fade;
      ctx.beginPath();
      for(const sign of [1,-1])for(let j=0;j<=56;j++){
        const u=(sign===1?j:56-j)/56;
        const [x,y,xx,yy]=sample(start+u*len);
        const width=rad*Math.sqrt(1-Math.exp(-u*10))*(1-u)**1.48;
        const side=split*Math.sin(Math.PI*(u*.85+.08))*(1+.22*turn);
        const z=side+sign*width*(1+.11*turn);
        ctx.lineTo(x+xx*z,y+yy*z);
      }
      ctx.closePath();ctx.fill();
    }
    function haze(d,r,s,alpha){
      const [x,y,xx,yy]=sample(d);
      ctx.globalAlpha=alpha;
      light(ctx,x,y,r,s,[[0,color],[.36,color+'66'],[1,color+'00']],Math.atan2(-xx,yy));
    }
    if(fold>0){
      ctx.lineCap='butt';
      ctx.lineWidth=2.25*scale;
      for(let i=1;i<=tipSamples;i++){
        ctx.globalAlpha=fold*opacity*(1-(i-1)/tipSamples)**1.6;
        ctx.strokeStyle=i*stride<10*scale ? '#fff' : color;
        ctx.beginPath();
        ctx.moveTo(px[i-1],py[i-1]);
        ctx.lineTo(px[i],py[i]);
        ctx.stroke();
      }
    }
    const distance=scale*(2.85+.42*Math.sin(time*.003))*(.72+.32*turn);
    haze(reach*.22,14*scale,7*scale,.53);
    haze(reach*.60,22*scale,9*scale,.29);
    ribbon(0,reach,1.42*scale,-distance*.66,1);
    ribbon(Math.min(reach*.18,scale*(3+flow*4)),reach*1.06,1.24*scale,distance,.92);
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
