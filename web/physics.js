/* TriBody 3D Gravitational Three-Body Physics Engine
 *
 * Implements a real-time 4th-order Runge-Kutta (RK4) three-body gravitational
 * integrator with Plummer softening, soft-boundary confinement, energy
 * thermostatting, and three orbital regimes:
 *   - 'chaos'  : True 3D chaotic three-body gravitational dance (乱纪元)
 *   - 'stable' : Chenciner-Montgomery Figure-8 choreographic resonance (恒纪元)
 *   - 'syzygy' : Harmonic audit alignment with gentle micro-libration (三星连珠)
 *
 * Also computes the 3D spacetime gravitational potential well U(x, z) and
 * expanding gravitational wave ripples for real-time interactive perturbation.
 */
(() => {
  'use strict';

  const IDS = ['hub', 'executor', 'advisor'];
  const G = 1.28;
  const SOFTENING_SQ = 0.22;
  const TRAIL_MAX = 140;

  // Chenciner-Montgomery figure-8 classic planar initial conditions (scaled & gently tilted in 3D)
  const FIG8_POS = [
    [-0.97000436, 0.24308753, 0.0],
    [0.97000436, -0.24308753, 0.0],
    [0.0, 0.0, 0.0],
  ];
  const FIG8_VEL = [
    [0.466203685, 0.43236573, 0.0],
    [0.466203685, 0.43236573, 0.0],
    [-0.93240737, -0.86473146, 0.0],
  ];

  function createEngine(initialRegime = 'chaos') {
    let regime = initialRegime;
    let simTime = 0;
    let trailAccum = 0;
    let chaosIndex = 0.42;
    let minDistance = 1.5;
    let activeLinks = [];
    const waves = [];

    const bodies = {
      hub: {
        id: 'hub',
        pos: [0, 0, 0],
        vel: [0, 0, 0],
        baseMass: 1.22,
        mass: 1.22,
        activity: 0.3,
        quota: 0.75,
        trail: [],
      },
      executor: {
        id: 'executor',
        pos: [0, 0, 0],
        vel: [0, 0, 0],
        baseMass: 1.0,
        mass: 1.0,
        activity: 0.4,
        quota: 0.65,
        trail: [],
      },
      advisor: {
        id: 'advisor',
        pos: [0, 0, 0],
        vel: [0, 0, 0],
        baseMass: 1.06,
        mass: 1.06,
        activity: 0.2,
        quota: 0.60,
        trail: [],
      },
    };

    function clearTrails() {
      for (const id of IDS) bodies[id].trail.length = 0;
    }

    function seedChaotic() {
      // Non-planar 3D initial state engineered for dramatic binary swaps, wide parallax & slingshots
      bodies.hub.pos = [-1.22, 0.28, 0.42];
      bodies.hub.vel = [0.30, 0.16, -0.74];

      bodies.executor.pos = [1.34, -0.22, 0.34];
      bodies.executor.vel = [-0.16, 0.34, 0.66];

      bodies.advisor.pos = [-0.10, 0.12, -1.32];
      bodies.advisor.vel = [-0.20, -0.46, 0.14];

      normalizeMomentumAndCOM();
      clearTrails();
      prewarm(2.8);
    }

    function seedFigure8() {
      // Scale & incline figure-8 into 3D space so parallax and depth read vividly
      const scale = 1.62;
      const tilt = 0.42;
      const cosT = Math.cos(tilt);
      const sinT = Math.sin(tilt);
      const vScale = Math.sqrt(G / scale) * 1.15;

      IDS.forEach((id, i) => {
        const px = FIG8_POS[i][0] * scale;
        const pz = FIG8_POS[i][1] * scale;
        const vx = FIG8_VEL[i][0] * vScale;
        const vz = FIG8_VEL[i][1] * vScale;
        bodies[id].pos = [px, pz * sinT, pz * cosT];
        bodies[id].vel = [vx, vz * sinT, vz * cosT];
      });
      normalizeMomentumAndCOM();
      clearTrails();
      prewarm(2.4);
    }

    function seedSyzygy() {
      bodies.hub.pos = [-1.05, 0.18, 0.45];
      bodies.hub.vel = [0.06, 0.04, -0.05];
      bodies.executor.pos = [1.18, -0.14, 0.30];
      bodies.executor.vel = [-0.05, -0.03, 0.06];
      bodies.advisor.pos = [0.05, 0.48, -1.02];
      bodies.advisor.vel = [-0.02, -0.02, -0.02];
      clearTrails();
      prewarm(0.8);
    }

    function normalizeMomentumAndCOM() {
      let totalM = 0;
      let cx = 0, cy = 0, cz = 0;
      let vx = 0, vy = 0, vz = 0;
      for (const id of IDS) {
        const b = bodies[id];
        totalM += b.mass;
        cx += b.pos[0] * b.mass;
        cy += b.pos[1] * b.mass;
        cz += b.pos[2] * b.mass;
        vx += b.vel[0] * b.mass;
        vy += b.vel[1] * b.mass;
        vz += b.vel[2] * b.mass;
      }
      if (totalM <= 0) return;
      cx /= totalM; cy /= totalM; cz /= totalM;
      vx /= totalM; vy /= totalM; vz /= totalM;
      for (const id of IDS) {
        const b = bodies[id];
        b.pos[0] -= cx; b.pos[1] -= cy; b.pos[2] -= cz;
        b.vel[0] -= vx; b.vel[1] -= vy; b.vel[2] -= vz;
      }
    }

    function linkCoupling(idA, idB) {
      for (let i = 0; i < activeLinks.length; i++) {
        const l = activeLinks[i];
        if (!l.active) continue;
        if ((l.source === idA && l.target === idB) || (l.source === idB && l.target === idA)) {
          return 1.2;
        }
      }
      return 1.0;
    }

    function computeAccelerations(positions, velocities, t) {
      const acc = [[0, 0, 0], [0, 0, 0], [0, 0, 0]];
      const masses = IDS.map(id => (regime === 'stable' ? 1.05 : bodies[id].mass));

      if (regime === 'syzygy') {
        // Smooth harmonic choreography with breathing orbital depth
        const targets = [
          [-1.08 + 0.16 * Math.sin(t * 0.55), 0.12 + 0.14 * Math.cos(t * 0.48), 0.44 + 0.18 * Math.sin(t * 0.42)],
          [1.16 + 0.14 * Math.cos(t * 0.50), -0.16 + 0.12 * Math.sin(t * 0.62), 0.24 + 0.18 * Math.cos(t * 0.45)],
          [-0.08 + 0.18 * Math.sin(t * 0.38 + 1.2), 0.44 + 0.14 * Math.sin(t * 0.52), -1.04 + 0.16 * Math.cos(t * 0.40)],
        ];
        for (let i = 0; i < 3; i++) {
          const p = positions[i];
          const v = velocities[i];
          const tg = targets[i];
          acc[i][0] = (tg[0] - p[0]) * 3.4 - v[0] * 2.2;
          acc[i][1] = (tg[1] - p[1]) * 3.4 - v[1] * 2.2;
          acc[i][2] = (tg[2] - p[2]) * 3.4 - v[2] * 2.2;
        }
        return acc;
      }

      if (regime === 'stable') {
        // Stabilized 3D Figure-8 choreography (real gravity + very gentle guide rail)
        const scale = 1.42;
        const tilt = 0.44;
        const cosT = Math.cos(tilt);
        const sinT = Math.sin(tilt);
        const omega = 0.54;
        for (let i = 0; i < 3; i++) {
          const phase = t * omega + (i * Math.PI * 2) / 3;
          // Lemniscate of Gerono parametric approximation of figure-8 in 3D
          const lx = scale * Math.sin(phase);
          const lz = scale * 0.52 * Math.sin(2 * phase);
          const ly = 0.24 * Math.cos(phase * 1.5 + i);
          const tx = lx;
          const ty = lz * sinT + ly;
          const tz = lz * cosT;
          acc[i][0] += (tx - positions[i][0]) * 2.8 - velocities[i][0] * 1.15;
          acc[i][1] += (ty - positions[i][1]) * 2.8 - velocities[i][1] * 1.15;
          acc[i][2] += (tz - positions[i][2]) * 2.8 - velocities[i][2] * 1.15;
        }
        // Blend subtle real mutual gravity perturbation so stars subtly bow toward one another
        for (let i = 0; i < 3; i++) {
          for (let j = i + 1; j < 3; j++) {
            const dx = positions[j][0] - positions[i][0];
            const dy = positions[j][1] - positions[i][1];
            const dz = positions[j][2] - positions[i][2];
            const d2 = dx * dx + dy * dy + dz * dz + 0.55;
            const inv = 0.35 / (d2 * Math.sqrt(d2));
            acc[i][0] += dx * inv * masses[j];
            acc[i][1] += dy * inv * masses[j];
            acc[i][2] += dz * inv * masses[j];
            acc[j][0] -= dx * inv * masses[i];
            acc[j][1] -= dy * inv * masses[i];
            acc[j][2] -= dz * inv * masses[i];
          }
        }
        return acc;
      }

      // CHAOS REGIME: Genuine 3D Newtonian three-body gravity with safe astrophysical bounds
      for (let i = 0; i < 3; i++) {
        for (let j = i + 1; j < 3; j++) {
          const dx = positions[j][0] - positions[i][0];
          const dy = positions[j][1] - positions[i][1];
          const dz = positions[j][2] - positions[i][2];
          const r2 = dx * dx + dy * dy + dz * dz;
          const dist = Math.sqrt(r2) || 1e-4;
          const couple = linkCoupling(IDS[i], IDS[j]);

          // Pairwise softened gravity
          const denom = Math.pow(r2 + SOFTENING_SQ, 1.5);
          let f = (G * couple) / denom;

          // Short-range stellar core exclusion (prevents visual clipping while preserving slingshot drama)
          if (dist < 0.78) {
            const push = (0.78 - dist) * 4.2 / dist;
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

      // Soft gravitational basin so the three stars never escape the observatory viewport
      for (let i = 0; i < 3; i++) {
        const p = positions[i];
        const v = velocities[i];
        const r = Math.hypot(p[0], p[1], p[2]);
        const rMax = 1.98;
        if (r > rMax) {
          const over = r - rMax;
          const pull = -(0.85 * over + 1.1 * over * over) / r;
          acc[i][0] += p[0] * pull;
          acc[i][1] += p[1] * pull;
          acc[i][2] += p[2] * pull;
        }
        // Gentle galactic-plane restoring force on Y so 3D depth stays dramatic without leaving frame
        if (Math.abs(p[1]) > 0.78) {
          acc[i][1] -= Math.sign(p[1]) * (Math.abs(p[1]) - 0.78) * 1.9;
        }
        // Gentle speed thermostat to keep kinetic motion perpetually elegant
        const speed = Math.hypot(v[0], v[1], v[2]);
        if (speed > 1.75) {
          const drag = (1.75 - speed) * 0.9;
          acc[i][0] += (v[0] / speed) * drag;
          acc[i][1] += (v[1] / speed) * drag;
          acc[i][2] += (v[2] / speed) * drag;
        } else if (speed < 0.36 && speed > 1e-4) {
          const boost = (0.36 - speed) * 0.45;
          acc[i][0] += (v[0] / speed) * boost;
          acc[i][1] += (v[1] / speed) * boost;
          acc[i][2] += (v[2] / speed) * boost;
        }
      }

      return acc;
    }

    function rk4Step(dt) {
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

      // Gently pull center of mass back toward origin so the constellation stays framed
      if (regime === 'chaos') {
        let totalM = 0, cx = 0, cy = 0, cz = 0;
        for (const id of IDS) {
          const b = bodies[id];
          totalM += b.mass;
          cx += b.pos[0] * b.mass;
          cy += b.pos[1] * b.mass;
          cz += b.pos[2] * b.mass;
        }
        if (totalM > 0) {
          const corr = Math.min(0.08, dt * 1.2);
          cx = (cx / totalM) * corr;
          cy = (cy / totalM) * corr;
          cz = (cz / totalM) * corr;
          for (const id of IDS) {
            bodies[id].pos[0] -= cx;
            bodies[id].pos[1] -= cy;
            bodies[id].pos[2] -= cz;
          }
        }
      }

      simTime += dt;
    }

    function recordTrails() {
      for (const id of IDS) {
        const b = bodies[id];
        const spd = Math.hypot(b.vel[0], b.vel[1], b.vel[2]);
        b.trail.push([b.pos[0], b.pos[1], b.pos[2], spd]);
        if (b.trail.length > TRAIL_MAX) {
          b.trail.shift();
        }
      }
    }

    function updateMetrics() {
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
      const rawChaos = regime === 'syzygy'
        ? 0.08
        : regime === 'stable'
          ? 0.22
          : Math.min(1, Math.max(0.15, (1.45 - dMin) * 0.65 + (maxSpd - 0.5) * 0.35 + (dMax - dMin) * 0.14));
      chaosIndex = chaosIndex * 0.92 + rawChaos * 0.08;
    }

    function prewarm(seconds) {
      const steps = Math.round(seconds / 0.025);
      for (let i = 0; i < steps; i++) {
        rk4Step(0.025);
        if (i % 2 === 0) recordTrails();
      }
      updateMetrics();
    }

    function step(dtSeconds) {
      const clamped = Math.min(0.08, Math.max(0, dtSeconds));
      if (clamped <= 0) return;

      // Substep RK4 for rock-solid orbital accuracy
      const subSteps = clamped > 0.032 ? 3 : 2;
      const h = clamped / subSteps;
      for (let s = 0; s < subSteps; s++) {
        rk4Step(h);
      }

      trailAccum += clamped;
      if (trailAccum >= 0.038) {
        trailAccum = 0;
        recordTrails();
      }

      // Advance gravitational waves
      for (let i = waves.length - 1; i >= 0; i--) {
        waves[i].age += clamped;
        waves[i].radius += clamped * 2.15;
        if (waves[i].age > waves[i].duration) {
          waves.splice(i, 1);
        }
      }

      updateMetrics();
    }

    function setTelemetry(nodes = [], links = []) {
      activeLinks = Array.isArray(links) ? links : [];
      for (const n of nodes) {
        const b = bodies[n.id];
        if (!b) continue;
        const pct = typeof n.remaining_pct === 'number' ? Math.max(0.1, Math.min(1, n.remaining_pct / 100)) : 0.65;
        const conc = Math.min(6, Number(n.concurrent) || 0);
        b.quota = pct;
        b.activity = Math.min(1, (n.active ? 0.45 : 0.08) + conc * 0.14);
        // Active & healthy stars carry slightly stronger gravitational presence
        b.mass = b.baseMass * (0.86 + pct * 0.18 + b.activity * 0.24);
      }
    }

    function setRegime(nextRegime) {
      if (!['chaos', 'stable', 'syzygy'].includes(nextRegime)) return;
      if (nextRegime === regime) return;
      regime = nextRegime;
      // Inject a clean transition ripple without jarring teleportation
      waves.push({ x: 0, z: 0, radius: 0.15, age: 0, duration: 2.2, strength: 0.22 });
      if (regime === 'chaos') {
        // Give a crisp 3D slingshot kick if coming from calm alignment
        bodies.hub.vel[0] += 0.36;
        bodies.hub.vel[2] -= 0.42;
        bodies.executor.vel[0] -= 0.22;
        bodies.executor.vel[1] += 0.26;
        bodies.executor.vel[2] += 0.45;
        bodies.advisor.vel[0] -= 0.14;
        bodies.advisor.vel[1] -= 0.28;
        normalizeMomentumAndCOM();
      }
    }

    function perturb(originX = 0, originZ = 0, strength = 1.0) {
      waves.push({ x: originX, z: originZ, radius: 0.1, age: 0, duration: 2.6, strength: 0.34 * strength });
      if (regime !== 'chaos') {
        regime = 'chaos';
      }
      IDS.forEach((id, idx) => {
        const b = bodies[id];
        const dx = b.pos[0] - originX;
        const dz = b.pos[2] - originZ;
        const dist = Math.hypot(dx, dz) + 0.45;
        const swirl = (idx % 2 === 0 ? 1 : -1) * 0.46 * strength;
        b.vel[0] += (-dz / dist) * swirl + (dx / dist) * 0.18 * strength;
        b.vel[2] += (dx / dist) * swirl + (dz / dist) * 0.18 * strength;
        b.vel[1] += ((idx - 1) * 0.22) * strength;
      });
      normalizeMomentumAndCOM();
    }

    function potentialAt(x, z) {
      let u = 0;
      for (const id of IDS) {
        const b = bodies[id];
        const dx = x - b.pos[0];
        const dz = z - b.pos[2];
        const d2 = dx * dx + dz * dz + 0.32;
        u -= (b.mass * 0.34) / Math.sqrt(d2);
      }
      for (let i = 0; i < waves.length; i++) {
        const w = waves[i];
        const r = Math.hypot(x - w.x, z - w.z);
        const env = Math.exp(-Math.pow((r - w.radius) * 3.1, 2));
        const fade = 1 - w.age / w.duration;
        u += Math.sin((r - w.radius) * 9.0) * env * fade * w.strength;
      }
      return u;
    }

    function getEra() {
      if (regime === 'syzygy') return 'syzygy';
      if (regime === 'stable') return 'stable';
      return chaosIndex > 0.36 ? 'chaotic' : 'stable';
    }

    // Initialize default orbital state
    if (initialRegime === 'stable') seedFigure8();
    else if (initialRegime === 'syzygy') seedSyzygy();
    else seedChaotic();

    return {
      bodies,
      waves,
      step,
      setTelemetry,
      setRegime,
      getRegime: () => regime,
      perturb,
      potentialAt,
      reset() {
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
        };
      },
    };
  }

  window.TriBodyPhysics = { createEngine, IDS };
})();
