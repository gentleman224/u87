/* TriBody Celestial Observatory — 3D Three-Body Gravitational Visualizer
 *
 * Renders an authentic cosmic three-body gravitational system on HTML5 Canvas 2D:
 * - Real-time 3D RK4 N-body dynamics (TriBodyPhysics) with Chaotic Era,
 *   Figure-8 Stable Resonance, and Syzygy Mutual-Review Alignment regimes
 * - Real-time 3D curved spacetime gravitational well with dynamic ripples
 * - Multi-layer parallax starfield & painterly deep-space nebula backdrop
 * - Procedural luminous stellar photospheres, volumetric coronas, optical flares,
 *   and close-approach gravitational lensing shimmer
 * - Kinetic perspective-scaled 3D orbital ribbon trails
 * - Keplerian session satellite moons with luminous tails
 * - Dynamic Roche-lobe tidal plasma bridges between moving stars
 * - Full interactive 3D orbit camera, scroll zoom, star inspection & gravity perturbation
 */
(() => {
  'use strict';

  const DEFAULT_MODELS = {
    hub: {
      id: 'hub',
      name: 'Hub',
      provider: 'Gemini',
      role_en: 'Coordinate & Verify',
      role_zh: '中枢调度与验收',
      color: '#68A8FF',
      accent: '#B8DCFF',
      radius: 0.34,
    },
    executor: {
      id: 'executor',
      name: 'Executor',
      provider: 'Codex',
      role_en: 'Execute & Deliver',
      role_zh: '主力执行与交付',
      color: '#3AD6B4',
      accent: '#A5F7E3',
      radius: 0.28,
    },
    advisor: {
      id: 'advisor',
      name: 'Advisor',
      provider: 'Claude',
      role_en: 'Consult on Gates',
      role_zh: '关键关口顾问',
      color: '#E89558',
      accent: '#FAD4A6',
      radius: 0.30,
    },
  };

  // Normalize older default flat colors to richer celestial stellar spectra while respecting custom user colors
  const STELLAR_COLOR_UPGRADE = {
    '#3B82F6': { color: '#68A8FF', accent: '#B8DCFF' },
    '#10A37F': { color: '#3AD6B4', accent: '#A5F7E3' },
    '#D97757': { color: '#E89558', accent: '#FAD4A6' },
  };

  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function parseHex(hex) {
    const clean = String(hex || '#68A8FF').replace('#', '');
    const full = clean.length === 3 ? clean.split('').map(c => c + c).join('') : clean.padEnd(6, '8');
    return [
      parseInt(full.slice(0, 2), 16) || 104,
      parseInt(full.slice(2, 4), 16) || 168,
      parseInt(full.slice(4, 6), 16) || 255,
    ];
  }

  function rgba(rgb, a) {
    return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  }

  // Deterministic PRNG for starfield and photosphere granulation
  function mulberry32(seed) {
    let a = seed >>> 0;
    return () => {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function createStarfield() {
    const rand = mulberry32(421987);
    const spectral = [
      [196, 222, 255], // O/B blue-white
      [234, 240, 252], // A white
      [252, 246, 232], // F/G warm white
      [255, 226, 184], // K pale amber
      [246, 198, 152], // M soft copper
    ];
    const stars = [];
    for (let i = 0; i < 240; i++) {
      // Distribute across a celestial sphere
      const u = rand() * 2 - 1;
      const theta = rand() * Math.PI * 2;
      const r = 11 + rand() * 14;
      const s = Math.sqrt(Math.max(0, 1 - u * u));
      const col = spectral[Math.floor(rand() * spectral.length)];
      const mag = rand();
      stars.push({
        x: r * s * Math.cos(theta),
        y: r * u,
        z: r * s * Math.sin(theta),
        size: mag > 0.94 ? 1.85 : mag > 0.72 ? 1.15 : 0.72,
        alpha: 0.22 + mag * 0.65,
        twinkleSpeed: 0.6 + rand() * 2.2,
        twinklePhase: rand() * Math.PI * 2,
        color: col,
      });
    }
    return stars;
  }

  function bezier3(a, c, b, t) {
    const u = 1 - t;
    return [
      u * u * a[0] + 2 * u * t * c[0] + t * t * b[0],
      u * u * a[1] + 2 * u * t * c[1] + t * t * b[1],
      u * u * a[2] + 2 * u * t * c[2] + t * t * b[2],
    ];
  }

  window.TriBodyOrbit = {
    mount(root, options = {}) {
      const i18n = window.TriBodyI18n;
      const t = k => i18n.t(k);
      const models = structuredClone(DEFAULT_MODELS);
      const physics = window.TriBodyPhysics
        ? window.TriBodyPhysics.createEngine(options.regime || 'chaos')
        : null;
      const stars = createStarfield();

      root.classList.add('orbit-view');
      root.innerHTML = `
        <header class="orbit-header">
          <div class="orbit-header-left">
            <span class="orbit-wordmark" data-i18n="orbitTitle"></span>
            <span class="orbit-era-pill" data-era="chaotic">
              <i class="era-dot"></i>
              <span class="orbit-era-text"></span>
              <span class="orbit-era-metric"></span>
            </span>
          </div>
          <span class="orbit-sync" role="status"></span>
        </header>
        <div class="orbit-stage">
          <span class="orbit-demo-badge" hidden>DEMO</span>
          <canvas tabindex="0" aria-label="Three-Body Gravitational Observatory"></canvas>
          <div class="orbit-nodes"></div>
          <div class="orbit-route-labels" aria-hidden="true">
            <span data-route="dispatch" data-i18n="routeDispatch"></span>
            <span data-route="receipt" data-i18n="routeReceipt"></span>
            <span data-route="consult" data-i18n="routeConsult"></span>
          </div>
          <div class="orbit-toolbar">
            <div class="orbit-regime-group" role="group" aria-label="Orbital Regime">
              <button type="button" data-regime="chaos" aria-pressed="true" data-i18n="regimeChaos"></button>
              <button type="button" data-regime="stable" aria-pressed="false" data-i18n="regimeStable"></button>
              <button type="button" data-regime="syzygy" aria-pressed="false" data-i18n="regimeSyzygy"></button>
            </div>
            <p class="orbit-hint" data-i18n="orbitHint"></p>
            <div class="orbit-tools">
              <button type="button" data-action="well" aria-pressed="true" data-i18n="orbitWell"></button>
              <button type="button" data-action="perturb" data-i18n="orbitPerturb"></button>
              <button type="button" data-action="reset" data-i18n="orbitReset"></button>
              <button type="button" data-action="in" aria-label="Zoom in">+</button>
              <button type="button" data-action="out" aria-label="Zoom out">−</button>
              <button type="button" data-action="pause"></button>
            </div>
          </div>
        </div>
        <aside class="orbit-card" hidden>
          <button type="button" class="orbit-close" aria-label="Close">×</button>
          <div class="orbit-card-content" aria-live="polite"></div>
        </aside>
        <details class="orbit-events">
          <summary>
            <strong data-i18n="orbitActiveLog"></strong>
            <span data-i18n="orbitActiveNote"></span>
          </summary>
          <ol></ol>
        </details>
      `;

      const $ = s => root.querySelector(s);
      const canvas = $('canvas');
      const ctx = canvas.getContext('2d');
      const nodesLayer = $('.orbit-nodes');
      const card = $('.orbit-card');
      const syncEl = $('.orbit-sync');
      const eraPill = $('.orbit-era-pill');
      const eraText = $('.orbit-era-text');
      const eraMetric = $('.orbit-era-metric');
      const demoBadge = $('.orbit-demo-badge');
      const stage = $('.orbit-stage');
      const routeEls = {
        dispatch: $('[data-route="dispatch"]'),
        receipt: $('[data-route="receipt"]'),
        consult: $('[data-route="consult"]'),
      };

      let state = null;
      let selected = null;
      let hoveredId = null;
      let offline = false;
      let dirty = true;
      let showWell = true;
      let paused = matchMedia('(prefers-reduced-motion: reduce)').matches;

      // 3D Observatory camera state
      let yaw = -0.32;
      let pitch = 0.36;
      let zoom = 1.04;
      let panX = 0;
      let panY = 0;
      let velocity = 0;
      let tiltVelocity = 0;
      let clock = 0;
      let previous = 0;
      let frameId = 0;
      let timerId = 0;
      let drag = null;
      let suppressClick = false;
      let isInView = true;
      let windowFocused = typeof document.hasFocus === 'function' ? document.hasFocus() : true;

      let sinYaw = 0, cosYaw = 1, sinPitch = 0, cosPitch = 1, baseScale = 1;
      let projectedStars = [];

      // Caches
      const photosphereCache = new Map();
      const coronaCache = new Map();
      const backdropCache = { canvas: null, w: 0, h: 0, theme: '' };
      const nodeButtons = {};
      const nodeSizes = {};
      const lastNodePos = {};
      const lastButtonHtml = {};
      const lastRouteState = {};
      let lastActivePulses = null;
      let lastEraStamp = 0;

      for (const [id, m] of Object.entries(models)) {
        const b = document.createElement('button');
        b.type = 'button';
        b.dataset.node = id;
        b.style.transition = 'none';
        b.style.setProperty('--node-color', m.color);
        b.innerHTML = `<strong>${esc(m.name)}</strong><small>${esc(m.provider)}</small>`;
        b.onclick = () => choose(id);
        b.onmouseenter = () => { hoveredId = id; invalidate(); };
        b.onmouseleave = () => { if (hoveredId === id) hoveredId = null; invalidate(); };
        nodesLayer.append(b);
        nodeButtons[id] = b;
        nodeSizes[id] = { w: 112, h: 42 };
        lastNodePos[id] = { tx: NaN, ty: NaN, zi: '' };
      }

      function updateCamera(w, h) {
        sinYaw = Math.sin(yaw);
        cosYaw = Math.cos(yaw);
        sinPitch = Math.sin(pitch);
        cosPitch = Math.cos(pitch);
        baseScale = Math.min(w / 4.9, h / 3.45) * zoom * 8.6;
      }

      function project(v, w, h) {
        const vx = v[0];
        const vy = v[1];
        const vz = v[2];
        const cx = vx * cosYaw + vz * sinYaw;
        const z1 = -vx * sinYaw + vz * cosYaw;
        const cy = vy * cosPitch - z1 * sinPitch;
        const cz = vy * sinPitch + z1 * cosPitch;
        const persp = 8.6 + cz;
        const scale = persp > 0.8 ? baseScale / persp : baseScale / 0.8;
        return {
          x: w * 0.5 + panX + cx * scale,
          y: h * 0.49 + panY - cy * scale,
          z: cz,
          scale,
        };
      }

      function getBodyPos(id) {
        if (physics && physics.bodies[id]) return physics.bodies[id].pos;
        const fallback = { hub: [-0.9, 0.1, 0.3], executor: [1.0, -0.1, 0.2], advisor: [0.0, 0.4, -0.95] };
        return fallback[id] || [0, 0, 0];
      }

      function getBackdrop(w, h, isDark) {
        const theme = isDark ? 'dark' : 'light';
        if (backdropCache.canvas && backdropCache.w === w && backdropCache.h === h && backdropCache.theme === theme) {
          return backdropCache.canvas;
        }
        const off = document.createElement('canvas');
        off.width = Math.max(1, Math.round(w));
        off.height = Math.max(1, Math.round(h));
        const c = off.getContext('2d');

        if (isDark) {
          // Deep obsidian observatory void
          const bg = c.createRadialGradient(w * 0.5, h * 0.46, 0, w * 0.5, h * 0.5, Math.max(w, h) * 0.78);
          bg.addColorStop(0, '#0b101c');
          bg.addColorStop(0.45, '#070a12');
          bg.addColorStop(1, '#040509');
          c.fillStyle = bg;
          c.fillRect(0, 0, w, h);

          // Painterly ultra-subtle cosmic dust bands (warm bronze & cool deep-sky sapphire, never garish purple)
          const neb1 = c.createRadialGradient(w * 0.26, h * 0.34, 0, w * 0.26, h * 0.34, Math.max(w, h) * 0.48);
          neb1.addColorStop(0, 'rgba(52, 92, 148, 0.11)');
          neb1.addColorStop(0.55, 'rgba(30, 56, 94, 0.04)');
          neb1.addColorStop(1, 'rgba(0, 0, 0, 0)');
          c.fillStyle = neb1;
          c.fillRect(0, 0, w, h);

          const neb2 = c.createRadialGradient(w * 0.76, h * 0.62, 0, w * 0.76, h * 0.62, Math.max(w, h) * 0.44);
          neb2.addColorStop(0, 'rgba(176, 108, 62, 0.085)');
          neb2.addColorStop(0.5, 'rgba(112, 68, 42, 0.03)');
          neb2.addColorStop(1, 'rgba(0, 0, 0, 0)');
          c.fillStyle = neb2;
          c.fillRect(0, 0, w, h);

          const neb3 = c.createRadialGradient(w * 0.56, h * 0.22, 0, w * 0.56, h * 0.22, Math.max(w, h) * 0.36);
          neb3.addColorStop(0, 'rgba(38, 134, 118, 0.065)');
          neb3.addColorStop(1, 'rgba(0, 0, 0, 0)');
          c.fillStyle = neb3;
          c.fillRect(0, 0, w, h);
        } else {
          // Celestial Atlas archival parchment wash
          const bg = c.createRadialGradient(w * 0.5, h * 0.48, 0, w * 0.5, h * 0.5, Math.max(w, h) * 0.78);
          bg.addColorStop(0, '#f8f5ee');
          bg.addColorStop(0.6, '#f0ebe0');
          bg.addColorStop(1, '#e6dfd0');
          c.fillStyle = bg;
          c.fillRect(0, 0, w, h);

          // Subtle astrolabe compass circles in faint archival ink
          c.strokeStyle = 'rgba(30, 42, 60, 0.055)';
          c.lineWidth = 1;
          const rBase = Math.min(w, h) * 0.38;
          for (const mult of [0.55, 0.85, 1.15]) {
            c.beginPath();
            c.arc(w * 0.5, h * 0.49, rBase * mult, 0, Math.PI * 2);
            c.stroke();
          }
        }

        backdropCache.canvas = off;
        backdropCache.w = w;
        backdropCache.h = h;
        backdropCache.theme = theme;
        return off;
      }

      // Procedural turbulent stellar photosphere sprite with Eddington limb darkening
      function getPhotosphereSprite(color, accent, isDark) {
        const key = `${color}|${accent}|${isDark ? 1 : 0}`;
        if (photosphereCache.has(key)) return photosphereCache.get(key);

        const size = 192;
        const half = size / 2;
        const rad = size * 0.44;
        const tile = document.createElement('canvas');
        tile.width = tile.height = size;
        const c = tile.getContext('2d');
        const img = c.createImageData(size, size);
        const base = parseHex(color);
        const acc = parseHex(accent);

        for (let y = 0; y < size; y++) {
          for (let x = 0; x < size; x++) {
            const nx = (x - half) / rad;
            const ny = (y - half) / rad;
            const r2 = nx * nx + ny * ny;
            if (r2 > 1.04) continue;

            const rr = Math.sqrt(r2);
            const nz = Math.sqrt(Math.max(0, 1 - Math.min(1, r2)));

            // Smooth spherical granulation pattern (3 harmonic octaves)
            const u = Math.atan2(ny, nx);
            const v = Math.acos(nz);
            const g1 = Math.sin(nx * 7.2 + Math.cos(ny * 6.5)) * Math.cos(ny * 8.1 - Math.sin(nx * 5.8));
            const g2 = Math.sin((nx * 14.5 - ny * 11.2) + g1 * 1.6) * 0.5;
            const g3 = Math.cos(u * 5 + v * 9.5) * 0.35;
            const plasma = 0.5 + 0.24 * g1 + 0.16 * g2 + 0.10 * g3;

            // Hot incandescent center + rich chromospheric granulation (never white-washed)
            const coreHeat = Math.pow(nz, 2.1);
            const limb = Math.pow(1 - nz, 2.0);
            const gran = 0.28 + 0.92 * plasma;
            const idx = (y * size + x) * 4;

            for (let k = 0; k < 3; k++) {
              let val;
              if (isDark) {
                const hotCore = 255 * Math.pow(nz, 6.2) * 0.34;
                const bodyCol = base[k] * (0.54 + 0.56 * gran) + acc[k] * (0.28 * coreHeat);
                val = bodyCol * (0.42 + 0.62 * nz) + hotCore + base[k] * limb * 0.55;
              } else {
                const bodyCol = base[k] * (0.58 + 0.45 * plasma) + acc[k] * (0.28 * coreHeat);
                val = bodyCol * (0.45 + 0.58 * nz) + 255 * Math.pow(nz, 4.2) * 0.40;
              }
              img.data[idx + k] = Math.max(0, Math.min(255, val));
            }

            // Soft feathered chromospheric edge
            const edgeAlpha = rr <= 0.94 ? 1 : Math.max(0, 1 - (rr - 0.94) / 0.1);
            img.data[idx + 3] = Math.round(edgeAlpha * 255);
          }
        }
        c.putImageData(img, 0, 0);
        photosphereCache.set(key, tile);
        return tile;
      }

      // Volumetric stellar corona halo sprite
      function getCoronaSprite(color, accent, isDark) {
        const key = `${color}|${accent}|${isDark ? 1 : 0}`;
        if (coronaCache.has(key)) return coronaCache.get(key);

        const size = 256;
        const half = size / 2;
        const sprite = document.createElement('canvas');
        sprite.width = sprite.height = size;
        const c = sprite.getContext('2d');
        const base = parseHex(color);
        const acc = parseHex(accent);

        const g = c.createRadialGradient(half, half, size * 0.08, half, half, half);
        if (isDark) {
          g.addColorStop(0, rgba(acc, 0.54));
          g.addColorStop(0.24, rgba(base, 0.38));
          g.addColorStop(0.52, rgba(base, 0.14));
          g.addColorStop(0.80, rgba(base, 0.035));
          g.addColorStop(1, rgba(base, 0));
        } else {
          g.addColorStop(0, rgba(base, 0.40));
          g.addColorStop(0.32, rgba(base, 0.16));
          g.addColorStop(0.68, rgba(base, 0.045));
          g.addColorStop(1, rgba(base, 0));
        }
        c.fillStyle = g;
        c.fillRect(0, 0, size, size);

        coronaCache.set(key, sprite);
        return sprite;
      }

      function drawStarfield(w, h, isDark) {
        const tSec = clock * 0.001;
        for (let i = 0; i < stars.length; i++) {
          const s = stars[i];
          const cx = s.x * cosYaw + s.z * sinYaw;
          const z1 = -s.x * sinYaw + s.z * cosYaw;
          const cy = s.y * cosPitch - z1 * sinPitch;
          const cz = s.y * sinPitch + z1 * cosPitch;
          if (cz < -7.5) continue;
          const scale = (Math.min(w, h) * 0.92) / (11.5 + cz);
          const sx = w * 0.5 + cx * scale;
          const sy = h * 0.49 - cy * scale;
          if (sx < -4 || sx > w + 4 || sy < -4 || sy > h + 4) continue;

          const twinkle = 0.72 + 0.28 * Math.sin(tSec * s.twinkleSpeed + s.twinklePhase);
          const alpha = s.alpha * twinkle * (isDark ? 0.9 : 0.26);
          ctx.fillStyle = isDark ? rgba(s.color, alpha) : `rgba(38,52,74,${alpha.toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(sx, sy, s.size, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Real-time 3D curved spacetime gravitational well mesh beneath the three stars
      function drawSpacetimeWell(w, h, isDark) {
        if (!showWell || !physics) return;
        const gridN = 19;
        const extent = 2.75;
        const baseY = -0.88;
        const pts = new Array(gridN);

        for (let i = 0; i < gridN; i++) {
          pts[i] = new Array(gridN);
          const gx = -extent + (i / (gridN - 1)) * extent * 2;
          for (let j = 0; j < gridN; j++) {
            const gz = -extent + (j / (gridN - 1)) * extent * 2;
            const rNorm = Math.hypot(gx, gz) / (extent * 1.06);
            const pot = physics.potentialAt(gx, gz);
            const wy = baseY + pot * 0.86;
            const p = project([gx, wy, gz], w, h);
            pts[i][j] = { x: p.x, y: p.y, rNorm, pot };
          }
        }

        ctx.save();
        ctx.lineWidth = 0.82;
        const baseInk = isDark ? [154, 186, 228] : [56, 70, 92];

        // Draw curved geodesic lines in both X and Z directions, fading smoothly into circular horizon
        for (let pass = 0; pass < 2; pass++) {
          for (let i = 0; i < gridN; i++) {
            for (let j = 0; j < gridN - 1; j++) {
              const a = pass === 0 ? pts[i][j] : pts[j][i];
              const b = pass === 0 ? pts[i][j + 1] : pts[j + 1][i];
              const edgeFade = Math.max(0, 1 - Math.max(a.rNorm, b.rNorm));
              if (edgeFade <= 0.02) continue;
              const stress = Math.min(1, Math.abs(a.pot + b.pot) * 0.72);
              const alpha = edgeFade * ((isDark ? 0.14 : 0.13) + stress * (isDark ? 0.34 : 0.22));
              ctx.strokeStyle = rgba(baseInk, alpha);
              ctx.beginPath();
              ctx.moveTo(a.x, a.y);
              ctx.lineTo(b.x, b.y);
              ctx.stroke();
            }
          }
        }

        // Subtle expanding gravitational wave circles on the spacetime plane
        for (let k = 0; k < physics.waves.length; k++) {
          const wv = physics.waves[k];
          const fade = Math.max(0, 1 - wv.age / wv.duration);
          ctx.strokeStyle = isDark ? `rgba(186, 218, 255, ${(fade * 0.42).toFixed(3)})` : `rgba(38, 78, 134, ${(fade * 0.28).toFixed(3)})`;
          ctx.lineWidth = 1.3;
          ctx.beginPath();
          const steps = 40;
          for (let s = 0; s <= steps; s++) {
            const ang = (s / steps) * Math.PI * 2;
            const wx = wv.x + Math.cos(ang) * wv.radius;
            const wz = wv.z + Math.sin(ang) * wv.radius;
            const wy = baseY + physics.potentialAt(wx, wz) * 0.86;
            const p = project([wx, wy, wz], w, h);
            if (s === 0) ctx.moveTo(p.x, p.y);
            else ctx.lineTo(p.x, p.y);
          }
          ctx.stroke();
        }

        // Delicate vertical gravity plumb-lines anchoring each star's 3D altitude to its well depression
        for (const id of ['hub', 'executor', 'advisor']) {
          const pos = getBodyPos(id);
          const col = parseHex(models[id].color);
          const top = project(pos, w, h);
          const wellY = baseY + physics.potentialAt(pos[0], pos[2]) * 0.86;
          const foot = project([pos[0], wellY, pos[2]], w, h);
          ctx.save();
          ctx.setLineDash([2, 4]);
          ctx.strokeStyle = rgba(col, isDark ? 0.34 : 0.30);
          ctx.lineWidth = 0.9;
          ctx.beginPath();
          ctx.moveTo(top.x, top.y);
          ctx.lineTo(foot.x, foot.y);
          ctx.stroke();
          ctx.restore();

          // Concentric gravity well rings at the foot
          ctx.strokeStyle = rgba(col, isDark ? 0.36 : 0.28);
          ctx.lineWidth = 1.0;
          ctx.beginPath();
          ctx.ellipse(foot.x, foot.y, 13 * zoom, 5.5 * zoom, 0, 0, Math.PI * 2);
          ctx.stroke();
          ctx.strokeStyle = rgba(col, isDark ? 0.16 : 0.14);
          ctx.beginPath();
          ctx.ellipse(foot.x, foot.y, 24 * zoom, 10 * zoom, 0, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.restore();
      }

      // Kinetic 3D perspective-scaled orbital ribbon trails
      function drawOrbitalTrails(w, h, isDark) {
        if (!physics) return;
        ctx.save();
        ctx.lineCap = 'round';
        if (isDark) ctx.globalCompositeOperation = 'lighter';
        for (const id of ['hub', 'executor', 'advisor']) {
          const b = physics.bodies[id];
          const trail = b.trail;
          if (trail.length < 3) continue;
          const m = models[id];
          const col = parseHex(m.color);
          const acc = parseHex(m.accent);
          const isFocus = !selected && !hoveredId ? true : (selected === id || hoveredId === id);
          const focusMult = isFocus ? 1.0 : 0.38;

          let prev = project(trail[0], w, h);
          for (let i = 1; i < trail.length; i++) {
            const frac = i / trail.length;
            const cur = project(trail[i], w, h);
            const speedBoost = Math.min(1, (trail[i][3] || 0.6) * 0.55);
            const depthDim = cur.z > 0.6 ? 0.66 : 1.0;
            const alpha = Math.pow(frac, 1.55) * (isDark ? 0.72 : 0.52) * depthDim * focusMult;
            const width = (0.7 + Math.pow(frac, 1.4) * (2.2 + speedBoost * 1.2)) * Math.max(0.75, Math.min(1.45, cur.scale / 105));

            if (alpha > 0.015) {
              const rgb = frac > 0.80 ? acc : col;
              ctx.strokeStyle = rgba(rgb, alpha);
              ctx.lineWidth = width;
              ctx.beginPath();
              ctx.moveTo(prev.x, prev.y);
              ctx.lineTo(cur.x, cur.y);
              ctx.stroke();
            }
            prev = cur;
          }
        }
        ctx.restore();
      }

      function linkActive(src, tgt) {
        if (offline || !state?.links) return false;
        return state.links.some(l => l.source === src && l.target === tgt && l.active);
      }

      // Curved gravitational geodesic plasma bridge between moving stars
      function getBridgeControl(srcId, tgtId, lift = 0.38) {
        const a = getBodyPos(srcId);
        const b = getBodyPos(tgtId);
        const mx = (a[0] + b[0]) * 0.5;
        const my = (a[1] + b[1]) * 0.5;
        const mz = (a[2] + b[2]) * 0.5;
        // Bow perpendicular to the pair vector for dramatic gravitational arc
        const dx = b[0] - a[0];
        const dz = b[2] - a[2];
        const len = Math.hypot(dx, dz) || 1;
        return [
          mx + (-dz / len) * lift * 0.45,
          my + lift,
          mz + (dx / len) * lift * 0.45,
        ];
      }

      function drawPlasmaBridge(srcId, tgtId, color, lift, w, h, isDark, phaseOffset = 0) {
        const active = linkActive(srcId, tgtId);
        const a = getBodyPos(srcId);
        const b = getBodyPos(tgtId);
        const ctrl = getBridgeControl(srcId, tgtId, lift);

        const col = parseHex(color);
        const samples = 36;

        // Draw subtle baseline filament when hovered/selected or faint passive coupling
        const passiveAlpha = (hoveredId === srcId || hoveredId === tgtId || selected === srcId || selected === tgtId)
          ? (isDark ? 0.22 : 0.24)
          : (isDark ? 0.065 : 0.08);

        ctx.save();
        ctx.beginPath();
        for (let i = 0; i <= samples; i++) {
          const p = project(bezier3(a, ctrl, b, i / samples), w, h);
          if (i === 0) ctx.moveTo(p.x, p.y);
          else ctx.lineTo(p.x, p.y);
        }
        ctx.strokeStyle = rgba(col, active ? (isDark ? 0.22 : 0.26) : passiveAlpha);
        ctx.lineWidth = active ? 6.5 : 0.9;
        ctx.stroke();

        if (!active) {
          ctx.restore();
          return { active: false, mid: project(bezier3(a, ctrl, b, 0.5), w, h) };
        }

        // Crisp luminous inner geodesic stream
        ctx.strokeStyle = rgba(col, isDark ? 0.85 : 0.78);
        ctx.lineWidth = 1.65;
        ctx.stroke();

        // Streaming luminous plasma energy packets moving from source -> target
        if (isDark) ctx.globalCompositeOperation = 'lighter';
        const packetCount = 3;
        for (let k = 0; k < packetCount; k++) {
          const head = (clock / 2900 + phaseOffset + k / packetCount) % 1;
          for (let j = 9; j >= 0; j--) {
            const u = head - j * 0.014;
            if (u < 0.02 || u > 0.98) continue;
            const pt = project(bezier3(a, ctrl, b, u), w, h);
            const alpha = (1 - j / 10) * (isDark ? 0.9 : 0.75);
            const rad = j === 0 ? 3.2 : 1.7 * (1 - j / 11);
            ctx.fillStyle = j === 0 && isDark ? `rgba(255,255,255,${alpha.toFixed(3)})` : rgba(col, alpha);
            ctx.beginPath();
            ctx.arc(pt.x, pt.y, rad, 0, Math.PI * 2);
            ctx.fill();
          }
        }
        ctx.restore();

        return { active: true, mid: project(bezier3(a, ctrl, b, 0.5), w, h) };
      }

      // Keplerian session moons & independent working pulse rings around a star
      function drawStarOrbitals(p, nodeData, w, h, isDark, layer) {
        const m = models[p.id];
        const pos = getBodyPos(p.id);
        const col = parseHex(m.color);
        const acc = parseHex(m.accent);
        const sats = nodeData?.satellites || [];
        const isWorking = !!(nodeData?.active);

        // Independent expanding 3D pulse waves when a star is actively running (even with 0 active links)
        if (isWorking && layer === 'front') {
          ctx.save();
          if (isDark) ctx.globalCompositeOperation = 'lighter';
          for (let k = 0; k < 2; k++) {
            const phase = (clock / 2100 + k * 0.5) % 1;
            const ringR = p.r * (1.18 + phase * 1.15);
            const alpha = (1 - phase) * (isDark ? 0.58 : 0.45);
            ctx.strokeStyle = rgba(acc, alpha);
            ctx.lineWidth = 1.6;
            ctx.beginPath();
            ctx.ellipse(p.x, p.y, ringR, ringR * 0.44, p.id === 'hub' ? -0.25 : 0.28, 0, Math.PI * 2);
            ctx.stroke();
          }
          ctx.restore();
        }

        // Pressure / selection diagnostic astrolabe halo
        if (layer === 'front' && (selected === p.id || hoveredId === p.id || ['warning', 'critical'].includes(nodeData?.pressure))) {
          const ringCol = nodeData?.pressure === 'critical'
            ? [248, 113, 113]
            : nodeData?.pressure === 'warning'
              ? [245, 178, 76]
              : acc;
          ctx.save();
          ctx.strokeStyle = rgba(ringCol, isDark ? 0.72 : 0.65);
          ctx.lineWidth = 1.25;
          ctx.setLineDash(selected === p.id ? [] : [4, 4]);
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.r + 9, 0, Math.PI * 2);
          ctx.stroke();
          ctx.restore();
        }

        if (!sats.length) return;
        const count = Math.min(sats.length, 6);
        const orbitR = m.radius + 0.24;
        const tilt = p.id === 'hub' ? 0.52 : p.id === 'executor' ? -0.44 : 0.36;
        const turn = p.id === 'hub' ? -0.32 : p.id === 'executor' ? 0.42 : 0.22;
        const sinT = Math.sin(tilt), cosT = Math.cos(tilt);
        const sinR = Math.sin(turn), cosR = Math.cos(turn);

        const satPoint = angle => {
          const x = orbitR * Math.cos(angle);
          const z = orbitR * Math.sin(angle);
          const y = z * sinT;
          const zz = z * cosT;
          return [
            pos[0] + x * cosR - y * sinR,
            pos[1] + x * sinR + y * cosR,
            pos[2] + zz,
          ];
        };

        // Draw orbital track split cleanly by depth behind/in-front of star
        ctx.save();
        ctx.strokeStyle = rgba(acc, isDark ? 0.24 : 0.28);
        ctx.lineWidth = 0.85;
        const segs = 40;
        let prev = project(satPoint(0), w, h);
        for (let i = 1; i <= segs; i++) {
          const cur = project(satPoint((i / segs) * Math.PI * 2), w, h);
          const midZ = (prev.z + cur.z) * 0.5;
          const isBack = midZ > p.z;
          if ((layer === 'back' && isBack) || (layer === 'front' && !isBack)) {
            ctx.beginPath();
            ctx.moveTo(prev.x, prev.y);
            ctx.lineTo(cur.x, cur.y);
            ctx.stroke();
          }
          prev = cur;
        }

        // Draw orbiting session moons + glowing comet tails
        for (let i = 0; i < count; i++) {
          const angle = ((clock / (5800 + i * 750)) + i / count) * Math.PI * 2;
          const sp = project(satPoint(angle), w, h);
          const isBack = sp.z > p.z;
          if ((layer === 'back' && !isBack) || (layer === 'front' && isBack)) continue;

          // Comet tail
          ctx.beginPath();
          for (let tStep = 0; tStep < 6; tStep++) {
            const tp = project(satPoint(angle - tStep * 0.09), w, h);
            if (tStep === 0) ctx.moveTo(tp.x, tp.y);
            else ctx.lineTo(tp.x, tp.y);
          }
          ctx.strokeStyle = rgba(acc, isDark ? 0.5 : 0.42);
          ctx.lineWidth = 1.4;
          ctx.stroke();

          // Luminous probe dot
          if (isDark) ctx.globalCompositeOperation = 'lighter';
          ctx.fillStyle = rgba(col, isDark ? 0.55 : 0.35);
          ctx.beginPath();
          ctx.arc(sp.x, sp.y, 5.2, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = isDark ? '#ffffff' : rgba(col, 0.95);
          ctx.beginPath();
          ctx.arc(sp.x, sp.y, 2.3, 0, Math.PI * 2);
          ctx.fill();
          ctx.globalCompositeOperation = 'source-over';
        }
        ctx.restore();
      }

      // Draw a luminous celestial star with volumetric corona, rotating photosphere, and telescope diffraction glint
      function drawStar(p, nodeData, isDark) {
        const m = models[p.id];
        const quotaFrac = typeof nodeData?.remaining_pct === 'number' ? Math.max(0.15, Math.min(1, nodeData.remaining_pct / 100)) : 0.72;
        const isWorking = !!(nodeData?.active);
        const burn = Math.min(20, Number(nodeData?.burn_rate_pct_per_h) || 2);
        const pulseSpeed = 0.0014 + burn * 0.00018;
        const breath = 0.5 + 0.5 * Math.sin(clock * pulseSpeed + (p.id === 'executor' ? 1.7 : p.id === 'advisor' ? 3.1 : 0));

        // 1. Wide volumetric corona
        const corona = getCoronaSprite(m.color, m.accent, isDark);
        const coronaScale = p.r * (2.8 + quotaFrac * 0.95 + (isWorking ? 0.42 * breath : 0.12 * breath));
        ctx.save();
        if (isDark) ctx.globalCompositeOperation = 'lighter';
        ctx.globalAlpha = (isDark ? 0.78 : 0.65) * (0.62 + 0.38 * quotaFrac);
        ctx.drawImage(corona, p.x - coronaScale, p.y - coronaScale, coronaScale * 2, coronaScale * 2);
        ctx.restore();

        // 2. Subtle astronomical telescope cross-diffraction flare (in dark observatory mode)
        if (isDark) {
          const flareLen = p.r * (1.75 + quotaFrac * 1.15 + (isWorking ? 0.35 * breath : 0));
          const acc = parseHex(m.accent);
          ctx.save();
          ctx.globalCompositeOperation = 'lighter';
          ctx.translate(p.x, p.y);
          for (const ang of [0, Math.PI / 2]) {
            ctx.save();
            ctx.rotate(ang);
            const lg = ctx.createLinearGradient(-flareLen, 0, flareLen, 0);
            lg.addColorStop(0, rgba(acc, 0));
            lg.addColorStop(0.45, rgba(acc, 0.22 * quotaFrac));
            lg.addColorStop(0.5, rgba([255, 255, 255], 0.45 * quotaFrac));
            lg.addColorStop(0.55, rgba(acc, 0.22 * quotaFrac));
            lg.addColorStop(1, rgba(acc, 0));
            ctx.fillStyle = lg;
            ctx.fillRect(-flareLen, -0.85, flareLen * 2, 1.7);
            ctx.restore();
          }
          ctx.restore();
        }

        // 3. Rotating procedural turbulent photosphere
        const sprite = getPhotosphereSprite(m.color, m.accent, isDark);
        const spin = (clock * (0.00016 + burn * 0.000025)) * (p.id === 'executor' ? -1.2 : 1.0);
        const drawR = p.r * (1.135); // Compensate for sprite 0.44 radius margin
        ctx.save();
        ctx.translate(p.x, p.y);
        ctx.rotate(spin);
        ctx.drawImage(sprite, -drawR, -drawR, drawR * 2, drawR * 2);
        ctx.restore();

        // 4. Inner incandescent core highlight (subtle breathing luminosity preserving photosphere detail)
        if (isDark) {
          ctx.save();
          ctx.globalCompositeOperation = 'lighter';
          const coreR = p.r * (0.44 + 0.10 * breath);
          const cg = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, coreR);
          cg.addColorStop(0, `rgba(255, 255, 255, ${(0.18 + 0.12 * quotaFrac).toFixed(3)})`);
          cg.addColorStop(1, 'rgba(255, 255, 255, 0)');
          ctx.fillStyle = cg;
          ctx.beginPath();
          ctx.arc(p.x, p.y, coreR, 0, Math.PI * 2);
          ctx.fill();
          ctx.restore();
        }
      }

      // Gravitational lensing Einstein shimmer when one star passes visually near another in 3D depth
      function drawGravitationalLensing(points, isDark) {
        if (!isDark) return;
        for (let i = 0; i < points.length; i++) {
          for (let j = i + 1; j < points.length; j++) {
            const back = points[i]; // larger z = farther
            const front = points[j];
            const dist = Math.hypot(front.x - back.x, front.y - back.y);
            const thresh = (front.r + back.r) * 2.1;
            if (dist < thresh && dist > 1) {
              const strength = Math.pow(1 - dist / thresh, 2);
              const ang = Math.atan2(back.y - front.y, back.x - front.x);
              const col = parseHex(models[back.id].accent);
              ctx.save();
              ctx.globalCompositeOperation = 'lighter';
              ctx.strokeStyle = rgba(col, strength * 0.48);
              ctx.lineWidth = 1.6;
              ctx.beginPath();
              ctx.arc(front.x, front.y, front.r * 1.24, ang - 0.85, ang + 0.85);
              ctx.stroke();
              ctx.restore();
            }
          }
        }
      }

      function measureNodeSizes() {
        for (const [id, b] of Object.entries(nodeButtons)) {
          const w = b.offsetWidth;
          const h = b.offsetHeight;
          if (w > 0 && h > 0) nodeSizes[id] = { w, h };
        }
      }

      function updateEraBadge() {
        if (!physics) return;
        const m = physics.getMetrics();
        eraPill.dataset.era = m.era;
        const eraKey = m.era === 'syzygy' ? 'eraSyzygy' : m.era === 'stable' ? 'eraStable' : 'eraChaotic';
        eraText.textContent = t(eraKey);
        eraMetric.textContent = `${m.minDistance.toFixed(2)} AU · λ ${m.chaosIndex.toFixed(2)}`;
      }

      function draw() {
        const w = canvas.clientWidth;
        const h = canvas.clientHeight;
        const dpr = Math.min(devicePixelRatio || 1, 1.75);
        if (!w || !h) return;

        const targetW = Math.round(w * dpr);
        const targetH = Math.round(h * dpr);
        if (canvas.width !== targetW || canvas.height !== targetH) {
          canvas.width = targetW;
          canvas.height = targetH;
        }
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

        const isDark = document.documentElement.dataset.theme === 'dark';
        const backdrop = getBackdrop(w, h, isDark);
        ctx.drawImage(backdrop, 0, 0, w, h);

        updateCamera(w, h);
        drawStarfield(w, h, isDark);
        drawSpacetimeWell(w, h, isDark);
        drawOrbitalTrails(w, h, isDark);

        const nodesList = state?.nodes || [];
        projectedStars = ['hub', 'executor', 'advisor']
          .map(id => {
            const m = models[id];
            const nodeData = nodesList.find(n => n.id === id);
            const pos = getBodyPos(id);
            const pt = project(pos, w, h);
            const quotaScale = typeof nodeData?.remaining_pct === 'number'
              ? 0.88 + Math.min(1, Math.max(0, nodeData.remaining_pct / 100)) * 0.22
              : 1.0;
            const r = Math.max(12, pt.scale * m.radius * quotaScale);
            return { id, ...pt, r, r2: r * r, nodeData };
          })
          .sort((a, b) => b.z - a.z);

        // Tidal plasma bridges between moving stars
        const disp = drawPlasmaBridge('hub', 'executor', models.hub.color, 0.34, w, h, isDark, 0.0);
        const rec = drawPlasmaBridge('executor', 'hub', models.executor.color, -0.30, w, h, isDark, 0.35);
        const consH = drawPlasmaBridge('hub', 'advisor', models.advisor.color, 0.36, w, h, isDark, 0.62);
        const consBack = drawPlasmaBridge('advisor', 'hub', models.advisor.color, -0.26, w, h, isDark, 0.18);
        drawPlasmaBridge('executor', 'advisor', models.advisor.color, 0.30, w, h, isDark, 0.48);

        // Depth-sorted stars with back/front Keplerian session satellites
        for (let i = 0; i < projectedStars.length; i++) {
          const p = projectedStars[i];
          drawStarOrbitals(p, p.nodeData, w, h, isDark, 'back');
          drawStar(p, p.nodeData, isDark);
          drawStarOrbitals(p, p.nodeData, w, h, isDark, 'front');
        }

        drawGravitationalLensing(projectedStars, isDark);

        // Collision-free floating telemetry callouts for the 3 moving stars
        const placed = [];
        for (const id of ['hub', 'advisor', 'executor']) {
          const p = projectedStars.find(pt => pt.id === id);
          if (!p) continue;
          const b = nodeButtons[id];
          const { w: lw, h: lh } = nodeSizes[id];
          const left = p.x - p.r - lw - 16;
          const right = p.x + p.r + 16;
          const sideY = p.y - lh / 2;
          const centerX = p.x - lw / 2;
          const below = p.y + p.r + 12;
          const above = p.y - p.r - lh - 12;
          const preferLeft = p.x < w * 0.45;
          const candidates = [
            [preferLeft ? left : right, sideY],
            [preferLeft ? right : left, sideY],
            [centerX, below],
            [centerX, above],
          ];
          for (const box of placed) {
            candidates.push([centerX, box.y - lh - 6], [centerX, box.bottom + 6]);
          }
          let tx = 10, ty = 10, best = Infinity;
          for (const [cx, cy] of candidates) {
            const x = Math.round(Math.max(10, Math.min(w - lw - 10, cx)) * 2) / 2;
            const y = Math.round(Math.max(10, Math.min(h - lh - 58, cy)) * 2) / 2;
            const collision = placed.some(box => x < box.right + 6 && x + lw + 6 > box.x && y < box.bottom + 6 && y + lh + 6 > box.y);
            const covers = projectedStars.some(q => x < q.x + q.r + 4 && x + lw > q.x - q.r - 4 && y < q.y + q.r + 4 && y + lh > q.y - q.r - 4);
            const score = (collision ? 2 : 0) + (covers ? 1 : 0);
            if (score < best) { tx = x; ty = y; best = score; }
            if (!score) break;
          }
          placed.push({ x: tx, y: ty, right: tx + lw, bottom: ty + lh });
          const zi = String(Math.round(100 - p.z * 10));
          const prevPos = lastNodePos[id];
          if (tx !== prevPos.tx || ty !== prevPos.ty) {
            b.style.transform = `translate3d(${tx}px, ${ty}px, 0)`;
            prevPos.tx = tx;
            prevPos.ty = ty;
          }
          if (zi !== prevPos.zi) {
            b.style.zIndex = zi;
            prevPos.zi = zi;
          }
        }

        // Preserve exact data-active-pulses attribute contract
        const activeStr = nodesList.filter(n => n.active).map(n => n.id).join(',');
        if (activeStr !== lastActivePulses) {
          root.dataset.activePulses = activeStr;
          lastActivePulses = activeStr;
        }

        // Floating route badges at midpoints of active tidal bridges
        const labelSpecs = [
          ['dispatch', disp.mid, -14, disp.active],
          ['receipt', rec.mid, 14, rec.active],
          ['consult', consH.active ? consH.mid : consBack.mid, -14, consH.active || consBack.active],
        ];
        for (const [key, pt, dy, isLit] of labelSpecs) {
          const el = routeEls[key];
          if (!el) continue;
          const prev = lastRouteState[key] || { x: NaN, y: NaN, lit: null };
          if (isLit !== prev.lit) {
            el.classList.toggle('lit', isLit);
            prev.lit = isLit;
          }
          if (isLit || Number.isNaN(prev.x)) {
            const rx = Math.round(pt.x * 2) / 2;
            const ry = Math.round((pt.y + dy) * 2) / 2;
            if (rx !== prev.x || ry !== prev.y) {
              el.style.transform = `translate3d(${rx}px, ${ry}px, 0) translate(-50%, -50%)`;
              prev.x = rx;
              prev.y = ry;
            }
          }
          lastRouteState[key] = prev;
        }

        if (clock - lastEraStamp > 450) {
          lastEraStamp = clock;
          updateEraBadge();
        }
      }

      function choose(id) {
        selected = id;
        card.hidden = false;
        renderDetail();
        invalidate();
      }

      function renderDetail() {
        for (const [id, b] of Object.entries(nodeButtons)) {
          b.setAttribute('aria-pressed', String(id === selected));
        }
        const n = state?.nodes?.find(item => item.id === selected);
        const content = $('.orbit-card-content');
        if (!n) {
          content.textContent = t(offline ? 'orbitLost' : 'orbitWaiting');
          return;
        }
        const lang = i18n.getLang();
        const pct = typeof n.remaining_pct === 'number' ? `${n.remaining_pct.toFixed(1)}%` : t('unknown');
        const burn = typeof n.burn_rate_pct_per_h === 'number' ? `${n.burn_rate_pct_per_h.toFixed(1)}%/h` : '—';
        const eta = typeof n.eta_minutes === 'number' ? (n.eta_minutes >= 60 ? `${(n.eta_minutes / 60).toFixed(1)}h` : `${n.eta_minutes}m`) : '—';
        const pKey = { normal: 'pressureNormal', warning: 'pressureWarning', critical: 'pressureCritical' }[n.pressure] || 'pressureUnknown';
        const activity = i18n.activityLabel(n);
        const pool = i18n.quotaPool(n);
        const body = physics?.bodies?.[n.id];
        const speed = body ? Math.hypot(body.vel[0], body.vel[1], body.vel[2]).toFixed(2) : '—';
        const satsHtml = n.satellites?.length
          ? `<ul>${n.satellites.map(s => `<li><strong>${esc(s.id)}</strong> · ${esc(s.label)}</li>`).join('')}</ul>`
          : `<p class="empty-note">${t('orbitNoSat')}</p>`;

        content.innerHTML = `
          <div class="orbit-card-heading">
            <h2>${esc(n.name)}${n.provider ? ` · ${esc(n.provider)}` : ''}</h2>
            <span class="pressure-tag" data-pressure="${esc(n.pressure)}">${t(pKey)}</span>
            <small class="empty-note">${esc(lang === 'zh' ? n.role_zh : n.role_en)}</small>
          </div>
          <dl>
            <div><dt>${t('remaining')}</dt><dd>${pct}</dd></div>
            <div><dt>${t(activity ? 'agyActivity' : 'burnRate')}</dt><dd>${activity || burn}</dd></div>
            <div><dt>${t(activity ? 'agyWindow' : 'eta')}</dt><dd>${activity ? esc(i18n.quotaWindow(n)) : eta}</dd></div>
            <div><dt>${t('satellites')}</dt><dd>${i18n.sessionCount(n)} · v=${speed}</dd></div>
          </dl>
          ${pool ? `<p class="empty-note">agy · ${esc(pool)}</p>` : ''}
          <div class="orbit-sats">
            <h3>${t('orbitSatHeading')}</h3>
            ${satsHtml}
          </div>
          ${options.standalone ? '' : `
            <div class="orbit-actions">
              <button type="button" data-filter-role="${esc(n.id)}">${t('orbitFilterTasks')}</button>
              <button type="button" data-filter-role="">${t('orbitShowAll')}</button>
            </div>
          `}
        `;
      }

      function renderEvents() {
        const list = $('.orbit-events ol');
        const evs = state?.events || [];
        if (!evs.length) {
          list.innerHTML = `<li><span class="empty-note">${t('dispatchesEmpty')}</span></li>`;
          return;
        }
        list.innerHTML = evs.map(ev => {
          const sName = models[ev.source]?.name || ev.source;
          const tName = models[ev.target]?.name || ev.target;
          return `<li>
            <span class="route-tag">${esc(sName)} → ${esc(tName)}</span>
            <span>${esc(ev.summary || ev.kind)}</span>
            <small>${esc(ev.status)} · ${esc((ev.at || '').slice(11, 19))}</small>
          </li>`;
        }).join('');
      }

      function renderLabels() {
        const lang = i18n.getLang();
        root.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
        $('[data-action="pause"]').textContent = t(paused ? 'orbitResume' : 'orbitPause');
        $('[data-action="well"]').setAttribute('aria-pressed', String(showWell));
        const curRegime = physics ? physics.getRegime() : 'chaos';
        root.querySelectorAll('[data-regime]').forEach(btn => {
          btn.setAttribute('aria-pressed', String(btn.dataset.regime === curRegime));
        });

        demoBadge.hidden = !state?.is_demo;
        syncEl.textContent = offline
          ? t('statusOffline')
          : state?.server_time
            ? `${state.is_demo ? t('statusDemo') : t('statusLive')} · ${new Date(state.server_time).toLocaleTimeString(lang === 'zh' ? 'zh-CN' : 'en-GB')}`
            : t('statusConnecting');

        let labelsChanged = false;
        for (const [id, m] of Object.entries(models)) {
          const b = nodeButtons[id];
          b.style.setProperty('--node-color', m.color);
          const n = state?.nodes?.find(item => item.id === id);
          const activity = i18n.activityLabel(n);
          const satCount = n?.concurrent ? ` · ${n.concurrent}` : '';
          const pctStr = typeof n?.remaining_pct === 'number' ? ` ${Math.round(n.remaining_pct)}%` : '';
          const nextHtml = `<strong><i class="star-dot"></i>${esc(m.name)}${m.provider ? ` · ${esc(m.provider)}` : ''}<em class="star-pct">${pctStr}</em></strong><small>${esc(activity || (lang === 'zh' ? m.role_zh : m.role_en))}${satCount}</small>`;
          if (nextHtml !== lastButtonHtml[id]) {
            b.innerHTML = nextHtml;
            lastButtonHtml[id] = nextHtml;
            labelsChanged = true;
          }
        }
        if (labelsChanged) measureNodeSizes();
        updateEraBadge();
        renderDetail();
        renderEvents();
        invalidate();
      }

      $('.orbit-close').onclick = () => {
        selected = null;
        card.hidden = true;
        renderDetail();
        invalidate();
      };

      card.addEventListener('click', e => {
        const btn = e.target.closest('[data-filter-role]');
        if (btn) window.dispatchEvent(new CustomEvent('tribody-filter-role', { detail: btn.dataset.filterRole }));
      });

      function resetView() {
        yaw = -0.32;
        pitch = 0.36;
        zoom = 1.04;
        panX = 0;
        panY = 0;
        velocity = 0;
        tiltVelocity = 0;
        if (physics) physics.reset();
        invalidate();
      }

      $('.orbit-regime-group').onclick = e => {
        const btn = e.target.closest('[data-regime]');
        if (!btn || !physics) return;
        physics.setRegime(btn.dataset.regime);
        renderLabels();
      };

      $('.orbit-tools').onclick = e => {
        const act = e.target.closest('button')?.dataset.action;
        if (!act) return;
        if (act === 'reset') resetView();
        if (act === 'in') { zoom = Math.min(2.4, zoom + 0.14); invalidate(); }
        if (act === 'out') { zoom = Math.max(0.6, zoom - 0.14); invalidate(); }
        if (act === 'well') { showWell = !showWell; renderLabels(); }
        if (act === 'perturb' && physics) {
          physics.perturb((Math.random() - 0.5) * 0.6, (Math.random() - 0.5) * 0.6, 1.0);
          renderLabels();
        }
        if (act === 'pause') { paused = !paused; renderLabels(); }
      };

      // Interactive pointer orbit, direct star clicking, and Shift+Click gravitational perturbation
      stage.onpointerdown = e => {
        if (e.button !== 0 || e.target.closest('.orbit-tools') || e.target.closest('.orbit-regime-group') || e.target.closest('.orbit-nodes button')) return;
        velocity = 0;
        tiltVelocity = 0;
        suppressClick = false;
        drag = { id: e.pointerId, x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, t: e.timeStamp };
        stage.setPointerCapture(e.pointerId);
      };
      stage.onpointermove = e => {
        const rect = canvas.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;

        if (!drag) {
          let hit = null;
          for (let i = projectedStars.length - 1; i >= 0; i--) {
            const p = projectedStars[i];
            if (Math.hypot(mx - p.x, my - p.y) <= p.r + 10) {
              hit = p.id;
              break;
            }
          }
          if (hit !== hoveredId) {
            hoveredId = hit;
            canvas.style.cursor = hit ? 'pointer' : 'grab';
            invalidate();
          }
          return;
        }
        if (e.pointerId !== drag.id) return;
        const dx = e.clientX - drag.x;
        const dy = e.clientY - drag.y;
        if (Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) > 4) suppressClick = true;
        const dt = Math.max(8, e.timeStamp - drag.t);
        yaw -= dx / 185;
        pitch = Math.max(-0.92, Math.min(1.05, pitch - dy / 185));
        velocity = (-dx / 185) / dt;
        tiltVelocity = (-dy / 185) / dt;
        drag.x = e.clientX;
        drag.y = e.clientY;
        drag.t = e.timeStamp;
        invalidate();
      };
      const endDrag = e => {
        if (!drag || e.pointerId !== drag.id) return;
        if (stage.hasPointerCapture(drag.id)) stage.releasePointerCapture(drag.id);
        if (!suppressClick) {
          const rect = canvas.getBoundingClientRect();
          const mx = e.clientX - rect.left;
          const my = e.clientY - rect.top;
          let hit = null;
          for (let i = projectedStars.length - 1; i >= 0; i--) {
            const p = projectedStars[i];
            if (Math.hypot(mx - p.x, my - p.y) <= p.r + 12) {
              hit = p.id;
              break;
            }
          }
          if (hit) {
            choose(hit);
          } else if (e.shiftKey && physics) {
            const gx = ((mx / rect.width) - 0.5) * 3.0;
            const gz = ((my / rect.height) - 0.5) * 3.0;
            physics.perturb(gx, gz, 1.0);
            renderLabels();
          }
        }
        drag = null;
      };
      stage.onpointerup = endDrag;
      stage.onpointercancel = endDrag;

      stage.addEventListener('wheel', e => {
        e.preventDefault();
        zoom = Math.max(0.6, Math.min(2.4, zoom * Math.exp(-e.deltaY * 0.002)));
        invalidate();
      }, { passive: false });

      stage.addEventListener('dblclick', e => {
        if (!e.target.closest('.orbit-tools') && !e.target.closest('.orbit-regime-group')) resetView();
      });

      function isHiddenOrCollapsed() {
        return !root.isConnected || document.hidden || !isInView || stage.clientWidth === 0 || stage.clientHeight === 0;
      }

      function targetFrameMs() {
        if (drag || Math.abs(velocity) + Math.abs(tiltVelocity) > 0.00002) return 16;
        if (windowFocused) return 24;
        return 220;
      }

      function cancelScheduled() {
        if (frameId) { cancelAnimationFrame(frameId); frameId = 0; }
        if (timerId) { clearTimeout(timerId); timerId = 0; }
      }

      function scheduleNext(waitMs) {
        cancelScheduled();
        if (isHiddenOrCollapsed()) { previous = 0; return; }
        if (waitMs <= 26) {
          frameId = requestAnimationFrame(tick);
        } else {
          timerId = setTimeout(() => {
            timerId = 0;
            if (!isHiddenOrCollapsed()) frameId = requestAnimationFrame(tick);
            else previous = 0;
          }, waitMs);
        }
      }

      function invalidate() {
        dirty = true;
        if (isHiddenOrCollapsed()) { cancelScheduled(); return; }
        if (!frameId) {
          if (timerId) { clearTimeout(timerId); timerId = 0; }
          frameId = requestAnimationFrame(tick);
        }
      }

      function tick(now) {
        frameId = 0;
        if (isHiddenOrCollapsed()) { previous = 0; return; }
        const rawDt = previous ? Math.max(0, now - previous) : 16;
        const targetMs = targetFrameMs();
        if (!dirty && previous && rawDt < targetMs - 2) {
          scheduleNext(targetMs - rawDt);
          return;
        }
        previous = now;
        const inertiaDt = Math.min(rawDt, 40);
        const simDt = Math.min(rawDt, 80) * 0.001;

        if (!drag && (Math.abs(velocity) + Math.abs(tiltVelocity) > 0.00002)) {
          const decay = Math.exp(-inertiaDt / 180);
          yaw += velocity * inertiaDt * 0.7;
          pitch = Math.max(-0.92, Math.min(1.05, pitch + tiltVelocity * inertiaDt * 0.7));
          velocity *= decay;
          tiltVelocity *= decay;
          dirty = true;
        }

        if (!paused) {
          clock += Math.min(rawDt, 100);
          // Very gentle observatory camera drift when hands-off for subtle 3D parallax
          if (!drag && Math.abs(velocity) < 0.00002) {
            yaw += simDt * 0.045;
          }
          if (physics) physics.step(simDt * 0.72);
          dirty = true;
        }

        if (dirty) {
          draw();
          dirty = false;
        }
        if (!paused || drag || Math.abs(velocity) + Math.abs(tiltVelocity) > 0.00002) {
          scheduleNext(targetFrameMs());
        }
      }

      const ro = new ResizeObserver(() => {
        measureNodeSizes();
        if (isHiddenOrCollapsed()) cancelScheduled();
        else invalidate();
      });
      ro.observe(stage);

      if (typeof IntersectionObserver !== 'undefined') {
        const io = new IntersectionObserver(entries => {
          isInView = entries.some(e => e.isIntersecting);
          if (isInView) invalidate();
          else { cancelScheduled(); previous = 0; }
        }, { threshold: 0.01 });
        io.observe(stage);
      }

      const mo = new MutationObserver(() => {
        backdropCache.canvas = null;
        invalidate();
      });
      mo.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
      window.addEventListener('tribody-lang', renderLabels);

      window.addEventListener('focus', () => { windowFocused = true; invalidate(); });
      window.addEventListener('blur', () => { windowFocused = false; });
      document.addEventListener('visibilitychange', () => {
        if (document.hidden) { cancelScheduled(); previous = 0; }
        else invalidate();
      });

      renderLabels();
      measureNodeSizes();
      invalidate();

      return {
        update(orbitState) {
          if (!orbitState) return;
          state = orbitState;
          offline = false;
          for (const node of orbitState.nodes || []) {
            if (models[node.id]) {
              models[node.id].name = node.name || models[node.id].name;
              models[node.id].provider = node.provider ?? models[node.id].provider;
              models[node.id].role_en = node.role_en || models[node.id].role_en;
              models[node.id].role_zh = node.role_zh || models[node.id].role_zh;
              const upgraded = STELLAR_COLOR_UPGRADE[String(node.color || '').toUpperCase()];
              if (upgraded) {
                models[node.id].color = upgraded.color;
                models[node.id].accent = upgraded.accent;
              } else if (node.color) {
                models[node.id].color = node.color;
                models[node.id].accent = node.accent || models[node.id].accent;
              }
            }
          }
          if (physics) {
            physics.setTelemetry(orbitState.nodes || [], orbitState.links || []);
          }
          renderLabels();
        },
        focusStar(id) {
          if (models[id]) choose(id);
        },
        setRegime(next) {
          if (physics) {
            physics.setRegime(next);
            renderLabels();
          }
        },
        perturb() {
          if (physics) {
            physics.perturb(0, 0, 1.0);
            renderLabels();
          }
        },
        offline() {
          offline = true;
          renderLabels();
        },
      };
    },
  };
})();
