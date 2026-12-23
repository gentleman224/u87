const assert = require("node:assert/strict");
global.window = {};
require("../web/physics.js");
const {createEngine, IDS} = window.TriBodyPhysics;
for (const mode of ["chaos","stable","syzygy"]) {
  const engine=createEngine(mode);
  const range=IDS.map(()=>[Infinity,-Infinity]);
  const initial=IDS.map(id=>engine.bodies[id].pos.slice());
  for (let i=0;i<3600;i++){
    engine.step(.68/60);
    IDS.forEach((id,index)=>{
      const b=engine.bodies[id];
      assert(b.pos.every(Number.isFinite));
      assert(b.trailCount>0 && b.trailCount<=engine.TRAIL_MAX);
      const j=(b.trailHead+engine.TRAIL_MAX-1)%engine.TRAIL_MAX;
      assert(Math.hypot(b.pos[0]-b.trailX[j],b.pos[1]-b.trailY[j],b.pos[2]-b.trailZ[j])<.025);
      range[index][0]=Math.min(range[index][0],b.pos[0]);
      range[index][1]=Math.max(range[index][1],b.pos[0]);
    });
  }
  if(mode==="stable") for (const [lo,hi] of range) assert(lo< -1 && hi>1);
  if(mode==="chaos") for (const [lo,hi] of range) assert(hi-lo>1);
  assert(initial.some((v,i)=>Math.hypot(...v.map((x,k)=>x-engine.bodies[IDS[i]].pos[k]))>.1));
  console.log(mode,"motion and trails passed");
}

const positions = engine => IDS.map(id => engine.bodies[id].pos.slice());
function nearest(engine,center) {
  const distance=id=>Math.hypot(...engine.bodies[id].pos.map((x,k)=>x-center[k]));
  return IDS.slice().sort((a,b)=>distance(a)-distance(b))[0];
}
function checkAlignment(engine,middle,center) {
  assert.equal(engine.getMetrics().era,"syzygy");
  const mid=engine.bodies[middle];
  const [a,b]=IDS.filter(id=>id!==middle).map(id=>engine.bodies[id]);
  for(let k=0;k<3;k++){
    assert(Math.abs(mid.pos[k]-center[k])<1e-10);
    assert.equal(Math.abs(mid.vel[k]),0);
    assert(Math.abs(a.pos[k]+b.pos[k]-2*center[k])<1e-10);
    assert.equal(a.vel[k]+b.vel[k],0);
  }
}
const engine=createEngine("chaos");
const centers=new Set();
for(const mode of ["stable","chaos"]){
  for(let trial=0;trial<12;trial++){
    engine.setRegime(mode);
    for(let i=0;i<100+trial*37;i++) engine.step(1/60);
    const origin=engine.getBarycenter(), middle=nearest(engine,origin);
    centers.add(middle);
    const before=positions(engine);
    engine.setRegime("syzygy");
    assert.deepEqual(positions(engine),before);
    for(let i=0;i<180;i++){
      engine.step(1/60);
      if(i>=90) checkAlignment(engine,middle,origin);
    }
    engine.reset();
    checkAlignment(engine,middle,origin);
  }
}
assert.equal(centers.size,3);
const aligned = positions(engine);
engine.perturb();
assert.deepEqual(positions(engine), aligned);
assert.equal(engine.getRegime(), "chaos");
console.log("fixed midpoint and continuous release passed");

function runChaos(fps) {
  const e=createEngine("chaos");
  const seed=positions(e);
  for(let i=0;i<60*fps;i++) {
    e.step(1/fps);
    assert.equal(e.getMetrics().era,"chaotic");
    assert(e.getMetrics().minDistance>.1);
  }
  const result=positions(e);
  e.reset();
  assert.deepEqual(positions(e),seed);
  return result;
}
const reference=runChaos(60);
for(const fps of [30,120]) assert.deepEqual(runChaos(fps), reference);
console.log("chaos replay at 30/60/120 fps passed");

const stable=createEngine("stable");
const start=positions(stable);
const period=6.32591398 * 1.46**1.5;
for(let cycle=0;cycle<10;cycle++) {
  for(let i=0;i<600;i++) stable.step(period/600);
  positions(stable).forEach((v,i)=>v.forEach((x,k)=>assert(Math.abs(x-start[i][k])<1e-6)));
}
console.log("ten figure-eight periods passed");

for (const offset of [0, 40, 170, 310]) {
  const e=createEngine("chaos");
  for(let i=0;i<offset;i++) e.step(.025);
  e.perturb(.2,-.4);
  const entry=positions(e);
  e.setRegime("stable");
  assert.deepEqual(positions(e),entry);
  for(let i=0;i<100;i++) e.step(.02);
  const joined=positions(e);
  for(let cycle=0;cycle<3;cycle++) {
    for(let i=0;i<600;i++) e.step(period/600);
    positions(e).forEach((v,i)=>v.forEach((x,k)=>assert(Math.abs(x-joined[i][k])<1e-6)));
  }
}
console.log("phase-matched figure-eight joins after perturbations passed");

// A projected reversal used to truncate the entire wake to two samples.
require("../web/suns.js");
function reversalExtent(sign) {
  const fade={addColorStop(){}};
  let farthest=0;
  const noop=()=>{};
  const ctx={
    save:noop,restore:noop,translate:noop,rotate:noop,scale:noop,
    beginPath:noop,moveTo:noop,stroke:noop,fill:noop,closePath:noop,fillRect:noop,
    createLinearGradient:()=>fade,createRadialGradient:()=>fade,
    lineTo(x,y) {
      assert(Number.isFinite(x) && Number.isFinite(y));
      farthest=Math.max(farthest,Math.abs(x));
    }
  };
  const xs=[],ys=[];
  for(let i=-180;i<=10;i++){
    xs.push(sign*(Math.abs(i)-10));
    ys.push(0);
  }
  const scene=window.ThreeSunScene(ctx);
  assert(scene.silk(xs,ys,0,xs.length-1,{x:0,y:0},"#73edd6",1,80,1,1200,1,.6));
  return farthest;
}
for(const sign of [-1,1]) assert(reversalExtent(sign)>40);
console.log("both projected 180-degree reversals preserve the incoming wake");
