/* TriBody 3D Gravitational Three-Body Physics Engine (v2 — Night Observatory)
 *
 * Implements a real-time adaptive-substep 4th-order Runge-Kutta (RK4) three-body
 * gravitational integrator with:
 *   - 'chaos'  : Genuine 3D chaotic three-body gravity with tight periastron
 *                slingshots and poetic close-encounter time dilation (乱纪元)
 *   - 'stable' : Authentic Chenciner-Montgomery Figure-8 Newtonian choreography
 *                with whisper-light secular drift stabilization (恒纪元)
 *   - 'syzygy' : Controlled alignment about a stationary advisor (三星连珠)
 *
 * Uses preallocated Float32Array ring buffers (720 samples/body) with adaptive
 * arc-length + time sampling for continuous, zero-bead calligraphic orbital trails.
 */
(() => {
  'use strict';

  const IDS = ['hub', 'executor', 'advisor'];
  const G_CHAOS = 1.18;
  const SOFTENING_SQ = 0.045;
  const CORE_EXCLUSION = 0.34;
  const CHAOS_TICK = 1 / 240;
  const TRAIL_MAX = 720;

  // Classical Chenciner-Montgomery Figure-8 planar initial conditions (m1 = m2 = m3 = 1, G = 1)
  const FIG8_POS = [
    [-0.97000436, 0.24308753],
    [0.97000436, -0.24308753],
    [0.0, 0.0],
  ];
  const FIG8_VEL = [
    [0.466203685, 0.43236573],
    [0.466203685, 0.43236573],
    [-0.93240737, -0.86473146],
  ];
  const FIG8_SCALE = 1.46;
  const FIG8_TILT = -1.10; // Present the orbit plane to the default camera.
  const FIG8_COS_T = Math.cos(FIG8_TILT);
  const FIG8_SIN_T = Math.sin(FIG8_TILT);
  const FIG8_PERIOD = 6.32591398 * Math.pow(FIG8_SCALE, 1.5);

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function makeBody(id, baseMass, activity, quota) {
    return {
      id,
      pos: [0, 0, 0],
      vel: [0, 0, 0],
      baseMass,
      mass: baseMass,
      activity,
      quota,
      // Zero-GC typed ring buffer for calligraphic trails
      trailX: new Float32Array(TRAIL_MAX),
      trailY: new Float32Array(TRAIL_MAX),
      trailZ: new Float32Array(TRAIL_MAX),
      trailSpd: new Float32Array(TRAIL_MAX),
      trailTime: new Float64Array(TRAIL_MAX),
      trailHead: 0,
      trailCount: 0,
      lastSamplePos: [0, 0, 0],
    };
  }

  function createEngine(initialRegime = 'chaos') {
    let regime = initialRegime;
    let simTime = 0;
    let trailTimeAccum = 0;
    let chaosIndex = 0.46;
    let minDistance = 1.4;
    let timeScale = 1.0;
    let capture = null;
    let figureTime = 0;
    let alignmentTime = 0;
    let transitionStart = -Infinity;
    let remainder = 0;
    let activeLinks = [];
    const waves = [];

    const bodies = {
      hub: makeBody('hub', 1.18, 0.3, 0.77),
      executor: makeBody('executor', 1.0, 0.4, 0.61),
      advisor: makeBody('advisor', 1.08, 0.2, 0.56),
    };

    // Independent equal-mass state for the Chenciner-Montgomery orbit
    const fig8RefPos = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
    const fig8RefVel = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];

    function initFig8Reference() {
      figureTime = 0;
      const vScale = 1.0 / Math.sqrt(FIG8_SCALE);
      for (let i = 0; i < 3; i++) {
        const px = FIG8_POS[i][0] * FIG8_SCALE;
        const pz = FIG8_POS[i][1] * FIG8_SCALE;
        const vx = FIG8_VEL[i][0] * vScale;
        const vz = FIG8_VEL[i][1] * vScale;
        fig8RefPos[i] = [px, pz * FIG8_SIN_T, pz * FIG8_COS_T];
        fig8RefVel[i] = [vx, vz * FIG8_SIN_T, vz * FIG8_COS_T];
      }
    }

    function stepFig8Reference(dt) {
      // Exact Newtonian RK4 on unit masses in the tilted plane
      const accOf = ps => {
        const a = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
        for (let i = 0; i < 3; i++) {
          for (let j = i + 1; j < 3; j++) {
            const dx = ps[j][0] - ps[i][0];
            const dy = ps[j][1] - ps[i][1];
            const dz = ps[j][2] - ps[i][2];
            const r2 = dx * dx + dy * dy + dz * dz;
            const inv = 1.0 / (r2 * Math.sqrt(r2));
            a[i][0] += dx * inv; a[i][1] += dy * inv; a[i][2] += dz * inv;
            a[j][0] -= dx * inv; a[j][1] -= dy * inv; a[j][2] -= dz * inv;
          }
        }
        return a;
      };
      const p0 = fig8RefPos.map(p => p.slice());
      const v0 = fig8RefVel.map(v => v.slice());
      const a1 = accOf(p0);
      const p2 = p0.map((p, i) => [p[0] + v0[i][0] * dt * 0.5, p[1] + v0[i][1] * dt * 0.5, p[2] + v0[i][2] * dt * 0.5]);
      const v2 = v0.map((v, i) => [v[0] + a1[i][0] * dt * 0.5, v[1] + a1[i][1] * dt * 0.5, v[2] + a1[i][2] * dt * 0.5]);
      const a2 = accOf(p2);
      const p3 = p0.map((p, i) => [p[0] + v2[i][0] * dt * 0.5, p[1] + v2[i][1] * dt * 0.5, p[2] + v2[i][2] * dt * 0.5]);
      const v3 = v0.map((v, i) => [v[0] + a2[i][0] * dt * 0.5, v[1] + a2[i][1] * dt * 0.5, v[2] + a2[i][2] * dt * 0.5]);
      const a3 = accOf(p3);
      const p4 = p0.map((p, i) => [p[0] + v3[i][0] * dt, p[1] + v3[i][1] * dt, p[2] + v3[i][2] * dt]);
      const v4 = v0.map((v, i) => [v[0] + a3[i][0] * dt, v[1] + a3[i][1] * dt, v[2] + a3[i][2] * dt]);
      const a4 = accOf(p4);
      for (let i = 0; i < 3; i++) {
        for (let k = 0; k < 3; k++) {
          fig8RefPos[i][k] = p0[i][k] + (dt / 6) * (v0[i][k] + 2 * v2[i][k] + 2 * v3[i][k] + v4[i][k]);
          fig8RefVel[i][k] = v0[i][k] + (dt / 6) * (a1[i][k] + 2 * a2[i][k] + 2 * a3[i][k] + a4[i][k]);
        }
      }
    }

    function clearTrails() {
      for (const id of IDS) {
        const b = bodies[id];
        b.trailHead = 0;
        b.trailCount = 0;
        b.lastSamplePos[0] = b.pos[0];
        b.lastSamplePos[1] = b.pos[1];
        b.lastSamplePos[2] = b.pos[2];
      }
    }

    function pushTrailSample(b) {
      const idx = b.trailHead;
      b.trailTime[idx] = simTime;
      b.trailX[idx] = b.pos[0];
      b.trailY[idx] = b.pos[1];
      b.trailZ[idx] = b.pos[2];
      b.trailSpd[idx] = Math.hypot(b.vel[0], b.vel[1], b.vel[2]);
      b.trailHead = (idx + 1) % TRAIL_MAX;
      if (b.trailCount < TRAIL_MAX) b.trailCount++;
      b.lastSamplePos[0] = b.pos[0];
      b.lastSamplePos[1] = b.pos[1];
      b.lastSamplePos[2] = b.pos[2];
    }

    function normalizeMomentumAndCOM(recenter = true) {
      let totalM = 0;
      let cx = 0, cy = 0, cz = 0;
      let vx = 0, vy = 0, vz = 0;
      for (const id of IDS) {
        const b = bodies[id];
        const m = regime === 'stable' ? 1.0 : b.mass;
        totalM += m;
        cx += b.pos[0] * m; cy += b.pos[1] * m; cz += b.pos[2] * m;
        vx += b.vel[0] * m; vy += b.vel[1] * m; vz += b.vel[2] * m;
      }
      if (totalM <= 0) return;
      cx /= totalM; cy /= totalM; cz /= totalM;
      vx /= totalM; vy /= totalM; vz /= totalM;
      for (const id of IDS) {
        const b = bodies[id];
        if (recenter) { b.pos[0] -= cx; b.pos[1] -= cy; b.pos[2] -= cz; }
        b.vel[0] -= vx; b.vel[1] -= vy; b.vel[2] -= vz;
      }
    }

    function seedChaotic() {
      // Non-planar 3D initial state tuned for sweeping outer arcs, tight binary pairs & dramatic slingshots
      bodies.hub.pos = [-1.26, 0.24, 0.44];
      bodies.hub.vel = [0.24, 0.14, -0.78];

      bodies.executor.pos = [1.34, -0.22, 0.36];
      bodies.executor.vel = [-0.22, 0.30, 0.68];

      bodies.advisor.pos = [-0.08, 0.10, -1.30];
      bodies.advisor.vel = [-0.06, -0.44, 0.16];

      timeScale = 1.0;
      capture = null;
      normalizeMomentumAndCOM();
      clearTrails();
      prewarm(6.6);
    }

    function seedFigure8() {
      initFig8Reference();
      IDS.forEach((id, i) => {
        bodies[id].pos = fig8RefPos[i].slice();
        bodies[id].vel = fig8RefVel[i].slice();
      });
      timeScale = 1.0;
      capture = null;
      normalizeMomentumAndCOM();
      clearTrails();
      prewarm(FIG8_PERIOD * 0.88);
    }

    // Controlled alignment, not a free gravitational equilibrium. Opposite
    // displacements stay collinear under rotation and perspective projection.
    function alignment(t) {
      const p = [1.34 + .16*Math.sin(.53*t), .29*Math.sin(.68*t), .44*Math.sin(.43*t)];
      const v = [.0848*Math.cos(.53*t), .1972*Math.cos(.68*t), .1892*Math.cos(.43*t)];
      return [-1,1,0].map(sign=>({
        pos:p.map(x=>sign ? sign*x : 0), vel:v.map(x=>sign ? sign*x : 0)
      }));
    }

    function seedSyzygy() {
      alignmentTime=0;
      capture=null;
      timeScale=1;
      const target=alignment(0);
      IDS.forEach((id,i)=>Object.assign(bodies[id],target[i]));
      clearTrails();
      prewarm(2.6);
    }

    function beginCapture(target) {
      capture=IDS.map((id,i)=>({
        pos:bodies[id].pos.map((x,k)=>x-target[i].pos[k]),
        vel:bodies[id].vel.map((x,k)=>x-target[i].vel[k])
      }));
    }

    // C1 transition into either prescribed orbit, with no permanent correction.
    function follow(target,t) {
      const duration=1.35, u=Math.min(1,t/duration);
      const a=(1+2*u)*(1-u)**2, b=duration*u*(1-u)**2;
      const da=6*u*(u-1)/duration, db=(1-u)*(1-3*u);
      for(let i=0;i<3;i++){
        const body=bodies[IDS[i]];
        for(let k=0;k<3;k++){
          const dp=capture?.[i].pos[k] ?? 0, dv=capture?.[i].vel[k] ?? 0;
          body.pos[k]=target[i].pos[k]+a*dp+b*dv;
          body.vel[k]=target[i].vel[k]+da*dp+db*dv;
        }
      }
      if(u===1) capture=null;
    }

    function linkCoupling(idA, idB) {
      for (let i = 0; i < activeLinks.length; i++) {
        const l = activeLinks[i];
        if (!l.active || l.previous) continue;
        if ((l.source === idA && l.target === idB) || (l.source === idB && l.target === idA)) {
          return 1.14;
        }
      }
      return 1.0;
    }

    function computeAccelerations(positions, velocities, t) {
      const acc = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];

      // CHAOS REGIME: Genuine 3D Newtonian three-body gravity with tight slingshot geometry
      const masses = IDS.map(id => bodies[id].mass);
      for (let i = 0; i < 3; i++) {
        for (let j = i + 1; j < 3; j++) {
          const dx = positions[j][0] - positions[i][0];
          const dy = positions[j][1] - positions[i][1];
          const dz = positions[j][2] - positions[i][2];
          const r2 = dx * dx + dy * dy + dz * dz;
          const dist = Math.sqrt(r2) || 1e-4;
          const couple = linkCoupling(IDS[i], IDS[j]);

          const denom = Math.pow(r2 + SOFTENING_SQ, 1.5);
          let f = (G_CHAOS * couple) / denom;

          // Ultra-tight core exclusion so stars whip dramatically without numerical blowup
          if (dist < CORE_EXCLUSION) {
            // Zero force and slope at the boundary. The former linear
            // correction was too weak even to counter the softened gravity.
            const push = 1250 * (CORE_EXCLUSION - dist) ** 2 / dist;
            f -= push;
          }

          acc[i][0] += dx * f * masses[j];
          acc[i][1] += dy * f * masses[j];
          acc[i][2] += dz * f * masses[j];

          acc[j][0] -= dx * f * masses[i];
          acc[j][1] -= dy * f * masses[i];
          acc[j][2] -= dz * f * masses[i];
        }
      }

      // Soft celestial containment basin + gentle speed band so chaos stays vast & perpetual
      for (let i = 0; i < 3; i++) {
        const p = positions[i];
        const v = velocities[i];
        const r = Math.hypot(p[0], p[1], p[2]);
        const rMax = 2.02;
        if (r > rMax) {
          const over = r - rMax;
          const pull = -(0.72 * over + 1.05 * over * over) / r;
          acc[i][0] += p[0] * pull;
          acc[i][1] += p[1] * pull;
          acc[i][2] += p[2] * pull;
        }
        if (Math.abs(p[1]) > 0.92) {
          acc[i][1] -= Math.sign(p[1]) * (Math.abs(p[1]) - 0.92) * 1.65;
        }
        const speed = Math.hypot(v[0], v[1], v[2]);
        if (speed > 2.35) {
          const drag = (2.35 - speed) * 1.1;
          acc[i][0] += (v[0] / speed) * drag;
          acc[i][1] += (v[1] / speed) * drag;
          acc[i][2] += (v[2] / speed) * drag;
        } else if (speed < 0.34 && speed > 1e-4) {
          const boost = (0.34 - speed) * 0.42;
          acc[i][0] += (v[0] / speed) * boost;
          acc[i][1] += (v[1] / speed) * boost;
          acc[i][2] += (v[2] / speed) * boost;
        }
      }

      return acc;
    }

    function rk4Step(dt) {
      if(regime==='syzygy'){
        simTime+=dt;
        alignmentTime+=dt;
        const entering=!!capture;
        follow(alignment(alignmentTime),alignmentTime);
        // The stationary center will never overwrite its incoming history.
        if(entering && !capture){
          bodies.advisor.trailCount=0;
          pushTrailSample(bodies.advisor);
        }
        return;
      }
      if (regime === 'stable') {
        // Only the equal-mass reference orbit is integrated. Applying unsoftened
        // gravity to arbitrary incoming positions can eject a close pair.
        // Re-anchor at the exact period, carrying fractional step time forward.
        simTime += dt;
        if (figureTime + dt >= FIG8_PERIOD) {
          dt = figureTime + dt - FIG8_PERIOD;
          initFig8Reference();
        }
        stepFig8Reference(dt);
        figureTime += dt;

        follow(IDS.map((id,i)=>({pos:fig8RefPos[i],vel:fig8RefVel[i]})),figureTime);
        return;
      }
      const p0 = IDS.map(id => bodies[id].pos.slice());
      const v0 = IDS.map(id => bodies[id].vel.slice());

      const a1 = computeAccelerations(p0, v0, simTime);

      const p2 = p0.map((p, i) => [p[0] + v0[i][0] * dt * 0.5, p[1] + v0[i][1] * dt * 0.5, p[2] + v0[i][2] * dt * 0.5]);
      const v2 = v0.map((v, i) => [v[0] + a1[i][0] * dt * 0.5, v[1] + a1[i][1] * dt * 0.5, v[2] + a1[i][2] * dt * 0.5]);
      const a2 = computeAccelerations(p2, v2, simTime + dt * 0.5);

      const p3 = p0.map((p, i) => [p[0] + v2[i][0] * dt * 0.5, p[1] + v2[i][1] * dt * 0.5, p[2] + v2[i][2] * dt * 0.5]);
      const v3 = v0.map((v, i) => [v[0] + a2[i][0] * dt * 0.5, v[1] + a2[i][1] * dt * 0.5, v[2] + a2[i][2] * dt * 0.5]);
      const a3 = computeAccelerations(p3, v3, simTime + dt * 0.5);

      const p4 = p0.map((p, i) => [p[0] + v3[i][0] * dt, p[1] + v3[i][1] * dt, p[2] + v3[i][2] * dt]);
      const v4 = v0.map((v, i) => [v[0] + a3[i][0] * dt, v[1] + a3[i][1] * dt, v[2] + a3[i][2] * dt]);
      const a4 = computeAccelerations(p4, v4, simTime + dt);

      IDS.forEach((id, i) => {
        const b = bodies[id];
        for (let k = 0; k < 3; k++) {
          b.pos[k] = p0[i][k] + (dt / 6) * (v0[i][k] + 2 * v2[i][k] + 2 * v3[i][k] + v4[i][k]);
          b.vel[k] = v0[i][k] + (dt / 6) * (a1[i][k] + 2 * a2[i][k] + 2 * a3[i][k] + a4[i][k]);
        }
      });

      // Keep exact barycenter gently anchored at world origin [0, 0, 0]
      let totalM = 0, cx = 0, cy = 0, cz = 0;
      for (const id of IDS) {
        const b = bodies[id];
        const m = regime === 'stable' ? 1.0 : b.mass;
        totalM += m;
        cx += b.pos[0] * m; cy += b.pos[1] * m; cz += b.pos[2] * m;
      }
      if (totalM > 0) {
        const corr = Math.min(0.14, dt * 2.2);
        cx = (cx / totalM) * corr;
        cy = (cy / totalM) * corr;
        cz = (cz / totalM) * corr;
        for (const id of IDS) {
          bodies[id].pos[0] -= cx;
          bodies[id].pos[1] -= cy;
          bodies[id].pos[2] -= cz;
        }
      }

      simTime += dt;
    }

    function recordAdaptiveTrails(dt) {
      trailTimeAccum += dt;
      const forceTick = trailTimeAccum >= 0.022;
      if (forceTick) trailTimeAccum = 0;

      for (const id of IDS) {
        const b = bodies[id];
        const dx = b.pos[0] - b.lastSamplePos[0];
        const dy = b.pos[1] - b.lastSamplePos[1];
        const dz = b.pos[2] - b.lastSamplePos[2];
        const movedSq = dx * dx + dy * dy + dz * dz;
        // Record by arc-length (0.017u) so tight slingshots stay razor-smooth, or periodic tick
        if (b.trailCount === 0 || movedSq >= 0.00029 || (forceTick && movedSq >= 0.000015)) {
          pushTrailSample(b);
        }
      }
    }

    function updateMetrics(wallDt, reducedMotion) {
      let dMin = Infinity;
      let dMax = 0;
      let maxSpd = 0;
      for (let i = 0; i < 3; i++) {
        const bi = bodies[IDS[i]];
        maxSpd = Math.max(maxSpd, Math.hypot(bi.vel[0], bi.vel[1], bi.vel[2]));
        for (let j = i + 1; j < 3; j++) {
          const bj = bodies[IDS[j]];
          const d = Math.hypot(bi.pos[0] - bj.pos[0], bi.pos[1] - bj.pos[1], bi.pos[2] - bj.pos[2]);
          if (d < dMin) dMin = d;
          if (d > dMax) dMax = d;
        }
      }
      minDistance = dMin;

      // Close-encounter time dilation (only in chaos regime & when motion is not reduced)
      if (reducedMotion || regime !== 'chaos') {
        timeScale = 1.0;
      } else {
        const thresh = 0.88;
        let targetScale = 1.0;
        if (dMin < thresh) {
          const tNorm = clamp((thresh - dMin) / 0.56, 0, 1);
          const smooth = tNorm * tNorm * (3 - 2 * tNorm);
          targetScale = 1.0 - smooth * 0.66; // down to ~0.34x at tight periastron
        }
        const rate = targetScale < timeScale ? 5.2 : 1.75; // crisp slow-in, graceful 1s release
        const alpha = 1 - Math.exp(-rate * Math.max(0.001, wallDt));
        timeScale += (targetScale - timeScale) * alpha;
      }

      const rawChaos = regime === 'syzygy'
        ? 0.08
        : regime === 'stable'
          ? 0.20
          : clamp((1.38 - dMin) * 0.62 + (maxSpd - 0.55) * 0.30 + (dMax - dMin) * 0.12, 0.14, 1.0);
      chaosIndex += (rawChaos-chaosIndex)*(1-Math.exp(-5*wallDt));
    }

    function prewarm(seconds) {
      const h = regime==='chaos' ? CHAOS_TICK : .008;
      const steps = Math.round(seconds / h);
      for (let i = 0; i < steps; i++) {
        rk4Step(h);
        recordAdaptiveTrails(h);
      }
      updateMetrics(0.016, false);
    }

    function step(dtSeconds, opts = {}) {
      const clamped = clamp(dtSeconds, 0, 0.08);
      if (clamped <= 0) return;

      const reducedMotion = !!opts.reducedMotion;
      // Integrate the encounter clock and forces on the same fixed time grid.
      // Identical input histories now produce identical flybys across refresh rates.
      if(regime==='chaos'){
        remainder+=clamped;
        while(remainder+1e-12>=CHAOS_TICK){
          remainder-=CHAOS_TICK;
          updateMetrics(CHAOS_TICK,reducedMotion);
          const h=CHAOS_TICK*(reducedMotion ? .25 : timeScale);
          rk4Step(h);
          recordAdaptiveTrails(h);
        }
      } else {
        const dt=clamped*(reducedMotion ? .25 : 1);
        const steps=Math.ceil(dt/.008);
        for(let i=0;i<steps;i++){
          rk4Step(dt/steps);
          recordAdaptiveTrails(dt/steps);
        }
        updateMetrics(clamped,reducedMotion);
      }

      // Advance subtle perturbation gravitational waves
      for (let i = waves.length - 1; i >= 0; i--) {
        waves[i].age += clamped;
        waves[i].radius += clamped * 1.95;
        if (waves[i].age > waves[i].duration) {
          waves.splice(i, 1);
        }
      }
    }

    function setTelemetry(nodes = [], links = []) {
      activeLinks = Array.isArray(links) ? links : [];
      for (const n of nodes) {
        const b = bodies[n.id];
        if (!b) continue;
        const pct = typeof n.remaining_pct === 'number' ? clamp(n.remaining_pct / 100, 0.1, 1) : 0.65;
        const conc = Math.min(6, Number(n.concurrent) || 0);
        b.quota = pct;
        b.activity = Math.min(1, (n.active ? 0.45 : 0.08) + conc * 0.14);
        b.mass = b.baseMass * (0.88 + pct * 0.16 + b.activity * 0.20);
      }
    }

    function setRegime(nextRegime) {
      if (!['chaos', 'stable', 'syzygy'].includes(nextRegime)) return;
      if (nextRegime === regime) return;
      regime = nextRegime;
      transitionStart=simTime;
      remainder=0;
      waves.push({ x: 0, z: 0, radius: 0.12, age: 0, duration: 2.0, strength: 0.18 });

      if (regime === 'stable') {
        initFig8Reference();
        beginCapture(IDS.map((id,i)=>({pos:fig8RefPos[i],vel:fig8RefVel[i]})));
      } else if (regime === 'syzygy') {
        alignmentTime=0;
        beginCapture(alignment(0));
      } else if (regime === 'chaos') {
        capture=null;
        // Give a crisp 3D slingshot kick when releasing from alignment or figure-8
        bodies.hub.vel[0] += 0.34;
        bodies.hub.vel[2] -= 0.44;
        bodies.executor.vel[0] -= 0.24;
        bodies.executor.vel[1] += 0.26;
        bodies.executor.vel[2] += 0.44;
        bodies.advisor.vel[0] -= 0.12;
        bodies.advisor.vel[1] -= 0.26;
        normalizeMomentumAndCOM(false);
      }
    }

    function perturb(originX = 0, originZ = 0, strength = 1.0) {
      waves.push({ x: originX, z: originZ, radius: 0.08, age: 0, duration: 2.4, strength: 0.28 * strength });
      if (regime !== 'chaos') {
        regime = 'chaos';
        capture=null;
        remainder=0;
        transitionStart=simTime-1.35;
      }
      IDS.forEach((id, idx) => {
        const b = bodies[id];
        const dx = b.pos[0] - originX;
        const dz = b.pos[2] - originZ;
        const dist = Math.hypot(dx, dz) + 0.45;
        const swirl = (idx % 2 === 0 ? 1 : -1) * 0.48 * strength;
        b.vel[0] += (-dz / dist) * swirl + (dx / dist) * 0.16 * strength;
        b.vel[2] += (dx / dist) * swirl + (dz / dist) * 0.16 * strength;
        b.vel[1] += ((idx - 1) * 0.22) * strength;
      });
      normalizeMomentumAndCOM(false);
    }

    function potentialAt(x, z) {
      let u = 0;
      for (const id of IDS) {
        const b = bodies[id];
        const dx = x - b.pos[0];
        const dz = z - b.pos[2];
        const d2 = dx * dx + dz * dz + 0.18;
        u -= (b.mass * 0.42) / Math.sqrt(d2);
      }
      for (let i = 0; i < waves.length; i++) {
        const w = waves[i];
        const r = Math.hypot(x - w.x, z - w.z);
        const env = Math.exp(-Math.pow((r - w.radius) * 3.4, 2));
        const fade = 1 - w.age / w.duration;
        u += Math.sin((r - w.radius) * 9.5) * env * fade * w.strength;
      }
      return u;
    }

    function getPairTensions() {
      const pairs = [];
      for (let i = 0; i < 3; i++) {
        for (let j = i + 1; j < 3; j++) {
          const a = bodies[IDS[i]];
          const b = bodies[IDS[j]];
          const dx = b.pos[0] - a.pos[0];
          const dy = b.pos[1] - a.pos[1];
          const dz = b.pos[2] - a.pos[2];
          const r2 = dx * dx + dy * dy + dz * dz;
          const dist = Math.sqrt(r2);
          // Normalized inverse-square tension (invisible when far, taut hairline on close pass)
          const raw = (a.mass * b.mass) / (r2 + 0.16);
          const tension = clamp((raw - 0.18) / 2.2, 0, 1);
          pairs.push({ a: IDS[i], b: IDS[j], dist, tension });
        }
      }
      return pairs;
    }

    function getBarycenter() {
      let totalM = 0, cx = 0, cy = 0, cz = 0;
      for (const id of IDS) {
        const b = bodies[id];
        const m = regime === 'stable' ? 1.0 : b.mass;
        totalM += m;
        cx += b.pos[0] * m; cy += b.pos[1] * m; cz += b.pos[2] * m;
      }
      return totalM > 0 ? [cx / totalM, cy / totalM, cz / totalM] : [0, 0, 0];
    }

    function getEra() {
      if (regime === 'syzygy') return 'syzygy';
      if (regime === 'stable') return 'stable';
      return 'chaotic';
    }

    initFig8Reference();
    if (initialRegime === 'stable') seedFigure8();
    else if (initialRegime === 'syzygy') seedSyzygy();
    else seedChaotic();

    return {
      bodies,
      waves,
      TRAIL_MAX,
      step,
      setTelemetry,
      setRegime,
      getRegime: () => regime,
      // Remove old arcs progressively during capture, including the approach
      // segment. Slow bodies should not need 720 new samples to lose a trail.
      trailCutoff() {
        if (!Number.isFinite(transitionStart)) return -Infinity;
        const age=simTime-transitionStart;
        return transitionStart+1.35-10*Math.max(0,1-age/2.05)**2;
      },
      perturb,
      potentialAt,
      getPairTensions,
      getBarycenter,
      reset() {
        simTime=0;
        transitionStart=-Infinity;
        remainder=0;
        trailTimeAccum=0;
        chaosIndex=.46;
        waves.length=0;
        if (regime === 'stable') seedFigure8();
        else if (regime === 'syzygy') seedSyzygy();
        else seedChaotic();
      },
      getMetrics() {
        return {
          regime,
          era: getEra(),
          chaosIndex,
          minDistance,
          simTime,
          timeScale,
        };
      },
    };
  }

  window.TriBodyPhysics = { createEngine, IDS, TRAIL_MAX, FIG8_PERIOD };
})();
