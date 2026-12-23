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
  assert(initial.some((v,i)=>Math.abs(v[0]-engine.bodies[IDS[i]].pos[0])>.1));
  console.log(mode,"motion and trails passed");
}

const positions = engine => IDS.map(id => engine.bodies[id].pos.slice());
function checkAlignment(engine) {
  const {hub, executor, advisor} = engine.bodies;
  assert.equal(engine.getMetrics().era, "syzygy");
  for (const key of ["pos","vel"]) {
    for (let k=0; k<3; k++) {
      assert.equal(Math.abs(advisor[key][k]), 0);
      assert.equal(hub[key][k]+executor[key][k], 0);
    }
  }
}
const engine = createEngine("syzygy");
checkAlignment(engine);
for (const mode of ["stable","chaos"]) {
  engine.setRegime(mode);
  for(let i=0;i<180;i++) engine.step(1/60);
  engine.setRegime("syzygy");
  for(let i=0;i<600;i++) {
    engine.step(1/60);
    if(i>=90) checkAlignment(engine);
  }
  engine.reset();
  checkAlignment(engine);
}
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
