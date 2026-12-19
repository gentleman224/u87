/* TriBody Night Observatory — 3D Three-Body Gravitational Visualizer (v2)
 *
 * "夜观 · Night Observatory" — Color is mass; emptiness is tension.
 * Renders an authentic three-body gravitational system on HTML5 Canvas 2D:
 * - Always-night deep observatory aperture (#04060A zenith → #0A0F1A horizon)
 * - 3-layer low-contrast parallax starfield & faint offscreen galactic dust band
 * - Incandescent 4–9px stellar cores with hue living solely in volumetric halos & trails
 * - 720-pt adaptive ring-buffer calligraphic trails (batched polyline bands, zero beads)
 *   with clamped speed-modulated slingshot flare
 * - Quiet 7px barycenter ⊕ and neutral 1/r² pairwise gravitational tension filaments
 * - Optional dotted Roche equipotential contours (OFF by default)
 * - Single-photon agent handoffs with target arrival ripples (zero canvas text chips)
 * - Invisible-orbit tiny session moons with silk wakes
 * - Canvas-drawn 45° hairline leader lines paired with transparent `.orbit-nodes` labels
 * - Full 3D orbit camera with gentle 6-min auto-drift (8s idle resume) & smooth zoom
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
      core: '#EEF3FF',
      color: '#7EA4FF',
      accent: '#B9D1FF',
      radius: 0.34,
    },
    executor: {
      id: 'executor',
      name: 'Executor',
      provider: 'Codex',
      role_en: 'Execute & Deliver',
      role_zh: '主力执行与交付',
      core: '#ECFFF8',
      color: '#5ED6B2',
      accent: '#A9F0DA',
      radius: 0.28,
    },
    advisor: {
      id: 'advisor',
      name: 'Advisor',
      provider: 'Claude',
      role_en: 'Consult on Gates',
      role_zh: '关键关口顾问',
      core: '#FFF4E8',
      color: '#FFA45E',
      accent: '#FFD3AC',
      radius: 0.30,
    },
  };

  // Map legacy default palette colors to v2 Night Observatory spectra while preserving custom user colors
  const STELLAR_COLOR_UPGRADE = {
    '#3B82F6': { core: '#EEF3FF', color: '#7EA4FF', accent: '#B9D1FF' },
    '#68A8FF': { core: '#EEF3FF', color: '#7EA4FF', accent: '#B9D1FF' },
    '#10A37F': { core: '#ECFFF8', color: '#5ED6B2', accent: '#A9F0DA' },
    '#3AD6B4': { core: '#ECFFF8', color: '#5ED6B2', accent: '#A9F0DA' },
    '#D97757': { core: '#FFF4E8', color: '#FFA45E', accent: '#FFD3AC' },
    '#E89558': { core: '#FFF4E8', color: '#FFA45E', accent: '#FFD3AC' },
  };

  const BODY_IDS = ['hub', 'executor', 'advisor'];
  const esc = v => String(v ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

  function parseHex(hex) {
    const clean = String(hex || '#7EA4FF').replace('#', '');
    const full = clean.length === 3 ? clean.split('').map(c => c + c).join('') : clean.padEnd(6, '8');
    return [
      parseInt(full.slice(0, 2), 16) || 126,
      parseInt(full.slice(2, 4), 16) || 164,
      parseInt(full.slice(4, 6), 16) || 255,
    ];
  }

  function mixRgb(a, b, t) {
    return [
      Math.round(a[0] + (b[0] - a[0]) * t),
      Math.round(a[1] + (b[1] - a[1]) * t),
      Math.round(a[2] + (b[2] - a[2]) * t),
    ];
  }

  function rgba(rgb, a) {
    return `rgba(${rgb[0]},${rgb[1]},${rgb[2]},${Math.max(0, Math.min(1, a)).toFixed(3)})`;
  }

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
    const rand = mulberry32(918273);
    const tints = [
      [218, 228, 246], // cool white
      [234, 236, 240], // neutral starlight
      [242, 236, 226], // warm white
      [238, 222, 202], // faint K-amber
      [204, 220, 245], // faint B-blue
    ];
    const stars = [];
    // 3 parallax shells (near, mid, deep)
    const layers = [
      { count: 120, rMin: 22, rMax: 32, sizeMax: 0.72, alphaMax: 0.24 },
      { count: 95, rMin: 15, rMax: 22, sizeMax: 0.92, alphaMax: 0.36 },
      { count: 45, rMin: 10.5, rMax: 15, sizeMax: 1.15, alphaMax: 0.48 },
    ];
    for (let l = 0; l < layers.length; l++) {
      const cfg = layers[l];
      for (let i = 0; i < cfg.count; i++) {
        const u = rand() * 2 - 1;
        const theta = rand() * Math.PI * 2;
        const r = cfg.rMin + rand() * (cfg.rMax - cfg.rMin);
        const s = Math.sqrt(Math.max(0, 1 - u * u));
        const mag = rand();
        const col = tints[Math.floor(rand() * tints.length)];
        stars.push({
          x: r * s * Math.cos(theta),
          y: r * u,
          z: r * s * Math.sin(theta),
          size: 0.45 + Math.pow(mag, 2.2) * (cfg.sizeMax - 0.45),
          alpha: 0.08 + Math.pow(mag, 1.5) * (cfg.alphaMax - 0.08),
          twinkleSpeed: 0.4 + rand() * 1.4,
          twinklePhase: rand() * Math.PI * 2,
          color: col,
        });
      }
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
      const TRAIL_CAP = physics?.TRAIL_MAX || 720;

      // Preallocated projection scratch buffers for zero-GC trail drawing
      const projX = new Float32Array(TRAIL_CAP);
      const projY = new Float32Array(TRAIL_CAP);
      const projZ = new Float32Array(TRAIL_CAP);
      const projSpd = new Float32Array(TRAIL_CAP);

      const expandMarkup = options.standalone
        ? ''
        : `<a class="orbit-expand" href="/orbit" target="_blank" rel="noopener" aria-label="Fullscreen" title="Fullscreen">⤢</a>`;
      const nodesMarkup = options.standalone ? '<div class="orbit-nodes"></div>' : '';
      const hintMarkup = options.standalone ? '<p class="orbit-hint" data-i18n="orbitHint"></p>' : '';

      root.classList.add('orbit-view');
      root.innerHTML = `
        <header class="orbit-header">
          <div class="orbit-header-left">
            <span class="orbit-era-pill" data-era="chaotic">
              <i class="era-dot" aria-hidden="true"></i>
              <span class="orbit-era-text"></span>
              <span class="orbit-era-metric"></span>
            </span>
            <span class="orbit-sync" role="status"></span>
          </div>
        </header>
        <div class="orbit-stage">
          <span class="orbit-demo-badge" hidden>DEMO · synthetic</span>
          ${expandMarkup}
          <canvas tabindex="0" aria-label="Three-Body Gravitational Observatory"></canvas>
          ${nodesMarkup}
          <div class="orbit-toolbar">
            <div class="orbit-regime-group" role="group" aria-label="Orbital Regime">
              <button type="button" data-regime="chaos" aria-pressed="true" data-i18n="regimeChaos"></button>
              <button type="button" data-regime="stable" aria-pressed="false" data-i18n="regimeStable"></button>
              <button type="button" data-regime="syzygy" aria-pressed="false" data-i18n="regimeSyzygy"></button>
            </div>
            ${hintMarkup}
            <div class="orbit-tools">
              <button type="button" data-action="well" data-icon="contours" aria-pressed="false" aria-label="Contours" title="Contours"><span data-i18n="orbitWell"></span></button>
              <button type="button" data-action="perturb" data-icon="perturb" aria-label="Perturb" title="Perturb"><span data-i18n="orbitPerturb"></span></button>
              <button type="button" data-action="reset" data-icon="reset" aria-label="Reset" title="Reset"><span data-i18n="orbitReset"></span></button>
              <button type="button" data-action="in" data-icon="in" aria-label="Zoom in" title="Zoom in"><span>+</span></button>
              <button type="button" data-action="out" data-icon="out" aria-label="Zoom out" title="Zoom out"><span>−</span></button>
              <button type="button" data-action="pause" data-icon="pause" aria-pressed="false" aria-label="Pause" title="Pause"><span></span></button>
            </div>
          </div>
        </div>
        <aside class="orbit-card" hidden>
          <button type="button" class="orbit-close" aria-label="Close">×</button>
          <div class="orbit-card-content" aria-live="polite"></div>
        </aside>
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
      const expandEl = $('.orbit-expand');
      const hintEl = $('.orbit-hint');
      if (options.standalone && hintEl) setTimeout(() => { hintEl.dataset.dismissed = '1'; }, 6500);
      const stage = $('.orbit-stage');
      if (!options.standalone) {
        $('.orbit-toolbar').hidden = true;
        eraPill.innerHTML = '<strong id="skyTitle"></strong><span id="skyCount"></span>';
        const key = document.createElement('div');
        key.id = 'skyKey';
        stage.append(key);
        for (const id of BODY_IDS) {
          const pin = document.createElement('button');
          pin.type = 'button';
          pin.id = 'sky-' + id;
          pin.className = 'sky-label';
          pin.innerHTML = '<b></b><span></span>';
          pin.onclick = () => choose(id);
          pin.onmouseenter = () => { externalHighlightId=id; dirty=true; };
          pin.onmouseleave = () => { externalHighlightId=null; dirty=true; };
          stage.append(pin);
        }
      }

      const reducedMotionQuery = matchMedia('(prefers-reduced-motion: reduce)');
      let reducedMotion = reducedMotionQuery.matches;
      let state = null;
      let selected = null;
      let hoveredId = null;
      let externalHighlightId = null;
      let offline = false;
      let dirty = true;
      let showWell = false; // Dotted equipotentials OFF by default
      let paused = false;

      // 3D Observatory camera state
      let yaw = -0.34;
      let pitch = 0.34;
      let zoom = 1.0;
      let targetZoom = 1.0;
      let panX = 0;
      let fieldWidth = 0;
      let framing = 1;
      let panY = 0;
      let velocity = 0;
      let tiltVelocity = 0;
      let lastUserInteract = -1e9;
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

      // Single-photon handoff & arrival ripple state
      const LINK_DEFS = [
        { key: 'hub->executor', src: 'hub', tgt: 'executor', lift: 0.32, offset: 0.00 },
        { key: 'executor->hub', src: 'executor', tgt: 'hub', lift: -0.28, offset: 0.34 },
        { key: 'hub->advisor', src: 'hub', tgt: 'advisor', lift: 0.36, offset: 0.58 },
        { key: 'advisor->executor', src: 'advisor', tgt: 'executor', lift: -0.28, offset: 0.64 },
        { key: 'advisor->hub', src: 'advisor', tgt: 'hub', lift: -0.24, offset: 0.16 },
        { key: 'executor->advisor', src: 'executor', tgt: 'advisor', lift: 0.28, offset: 0.74 },
      ];
      const photonCycleLast = {};
      const arrivalRipples = [];

      // Caches
      const haloCache = new Map();
      const backdropCache = { canvas: null, w: 0, h: 0 };
      const nodeButtons = {};
      const nodeSizes = {};
      const lastNodePos = {};
      const lastButtonHtml = {};
      let lastActivePulses = null;
      let lastEraStamp = 0;

      if (nodesLayer) {
        for (const id of BODY_IDS) {
          const m = models[id];
          const b = document.createElement('button');
          b.type = 'button';
          b.dataset.node = id;
          b.dataset.side = 'right';
          b.style.transition = 'none';
          b.style.setProperty('--node-color', m.color);
          b.innerHTML = `<strong><i class="star-dot"></i>${esc(m.name)}</strong><small>${esc(m.provider)}</small>`;
          b.onclick = () => choose(id);
          b.onmouseenter = () => { hoveredId = id; invalidate(); };
          b.onmouseleave = () => { if (hoveredId === id) hoveredId = null; invalidate(); };
          b.onfocus = () => { if (b.matches(':focus-visible')) { hoveredId = id; invalidate(); } };
          b.onblur = b.onmouseleave;
          nodesLayer.append(b);
          nodeButtons[id] = b;
          nodeSizes[id] = { w: 120, h: 32 };
          lastNodePos[id] = { tx: NaN, ty: NaN, zi: '', side: '' };
        }
      }

      function activeFocusId() {
        return externalHighlightId || hoveredId || selected || null;
      }

      function syncFocusAttr() {
        const focus = activeFocusId() || '';
        if (root.dataset.focus !== focus) root.dataset.focus = focus;
      }

      function updateCamera(w, h) {
        sinYaw = Math.sin(yaw);
        cosYaw = Math.cos(yaw);
        sinPitch = Math.sin(pitch);
        cosPitch = Math.cos(pitch);
        // Scale orbits to fill ~65% of sky height, leaving vast breathing room around the edges
        // Keep the projected system and its labels clear of the standalone telemetry rail.
        fieldWidth = options.standalone && innerWidth > 760 && innerHeight > 520 ? w - 250 : w;
        const wide = !options.standalone && physics?.getRegime() === 'stable';
        baseScale = Math.min(fieldWidth / 4.25, h / (wide ? 2.45 : 3.9)) * 9.0;
        // Ease back after close passes. Compute the fit before applying manual zoom.
        let fit = 1;
        for (const id of BODY_IDS) {
          const p = project(getBodyPos(id), w, h);
          const dx = Math.abs(p.x - fieldWidth / 2 - panX);
          const dy = Math.abs(p.y - h * .49 - panY);
          fit = Math.min(fit, fieldWidth * .43 / Math.max(1, dx), h * .38 / Math.max(1, dy));
        }
        framing += (fit - framing) * (fit < framing ? .28 : .015);
        baseScale *= framing * zoom;
      }

      function project(v, w, h) {
        const vx = v[0], vy = v[1], vz = v[2];
        const cx = vx * cosYaw + vz * sinYaw;
        const z1 = -vx * sinYaw + vz * cosYaw;
        const cy = vy * cosPitch - z1 * sinPitch;
        const cz = vy * sinPitch + z1 * cosPitch;
        const persp = 9.0 + cz;
        const scale = persp > 0.8 ? baseScale / persp : baseScale / 0.8;
        return {
          x: fieldWidth * 0.5 + panX + cx * scale,
          y: h * 0.49 + panY - cy * scale,
          z: cz,
          scale,
        };
      }

      function projectInto(vx, vy, vz, w, h, idx) {
        const cx = vx * cosYaw + vz * sinYaw;
        const z1 = -vx * sinYaw + vz * cosYaw;
        const cy = vy * cosPitch - z1 * sinPitch;
        const cz = vy * sinPitch + z1 * cosPitch;
        const persp = 9.0 + cz;
        const scale = persp > 0.8 ? baseScale / persp : baseScale / 0.8;
        projX[idx] = fieldWidth * 0.5 + panX + cx * scale;
        projY[idx] = h * 0.49 + panY - cy * scale;
        projZ[idx] = cz;
      }

      function getBodyPos(id) {
        if (physics && physics.bodies[id]) return physics.bodies[id].pos;
        const fallback = { hub: [-0.9, 0.1, 0.3], executor: [1.0, -0.1, 0.2], advisor: [0.0, 0.4, -0.95] };
        return fallback[id] || [0, 0, 0];
      }

      // Always-night deep observatory aperture (ignores light theme; CSS frames aperture in light mode)
      function getBackdrop(w, h) {
        if (backdropCache.canvas && backdropCache.w === w && backdropCache.h === h) {
          return backdropCache.canvas;
        }
        const off = document.createElement('canvas');
        off.width = Math.max(1, Math.round(w));
        off.height = Math.max(1, Math.round(h));
        const c = off.getContext('2d');

        // Vertical zenith (#04060A) to horizon lift (#0A0F1A)
        const sky = c.createLinearGradient(0, 0, 0, h);
        sky.addColorStop(0, '#04060A');
        sky.addColorStop(0.62, '#060911');
        sky.addColorStop(1, '#0A0F1A');
        c.fillStyle = sky;
        c.fillRect(0, 0, w, h);

        // One whisper-faint diagonal galactic dust band (neutral/cool astronomical mist, zero purple)
        c.save();
        c.translate(w * 0.52, h * 0.48);
        c.rotate(-0.38);
        const band = c.createLinearGradient(0, -h * 0.38, 0, h * 0.38);
        band.addColorStop(0, 'rgba(180, 198, 224, 0)');
        band.addColorStop(0.38, 'rgba(176, 196, 224, 0.014)');
        band.addColorStop(0.50, 'rgba(196, 208, 226, 0.024)');
        band.addColorStop(0.64, 'rgba(184, 194, 212, 0.012)');
        band.addColorStop(1, 'rgba(180, 198, 224, 0)');
        c.fillStyle = band;
        c.fillRect(-w, -h * 0.4, w * 2, h * 0.8);
        c.restore();

        // Fine, fixed photographic grain behind the moving parallax layers.
        // Sample only when the cached sky is resized, never in the animation loop.
        const random = mulberry32(8701);
        c.save();
        c.fillStyle = '#e1e7ef';
        for (let i = 0; i < w * h / 1700; i++) {
          const radius = 0.35 + random() ** 3 * 0.58;
          c.globalAlpha = 0.1 + random() ** 2 * 0.35;
          c.beginPath();
          c.arc(random() * w, random() * h, radius, 0, Math.PI * 2);
          c.fill();
        }
        c.restore();

        // Subtle optical vignette around the observatory rim
        const vig = c.createRadialGradient(w * 0.5, h * 0.48, Math.min(w, h) * 0.28, w * 0.5, h * 0.5, Math.max(w, h) * 0.74);
        vig.addColorStop(0, 'rgba(0, 0, 0, 0)');
        vig.addColorStop(0.75, 'rgba(2, 4, 8, 0.14)');
        vig.addColorStop(1, 'rgba(2, 3, 6, 0.46)');
        c.fillStyle = vig;
        c.fillRect(0, 0, w, h);

        // A distant planetary limb and a solitary receiving station, cached with the sky.
        c.save();
        c.translate(w * 0.79, h * 0.84);
        const limb = w * 4.8;
        const air = c.createRadialGradient(0, limb, limb, 0, limb, limb + h * 0.24);
        air.addColorStop(0, 'rgba(208,220,238,0.42)');
        air.addColorStop(0.012, 'rgba(178,201,226,0.19)');
        air.addColorStop(0.25, 'rgba(160,185,214,0.055)');
        air.addColorStop(1, 'rgba(160,185,214,0)');
        c.fillStyle = air;
        c.fillRect(-w, -h * 0.25, w * 2, h * 0.5);
        c.fillStyle = '#05070b';
        c.beginPath();
        c.arc(0, limb, limb, Math.PI, 2 * Math.PI);
        c.fill();
        const dishScale = Math.min(1.4, h / 600);
        c.scale(dishScale, dishScale);
        c.fill(new Path2D('M-9 2 L-3 -12 H3 L9 2 Z'));
        c.translate(0, -19);
        c.rotate(-0.52);
        c.strokeStyle = '#04060a';
        c.lineWidth = 1;
        c.stroke(new Path2D('M-15 0 L0 -14 L15 0 M0 -14 V0'));
        c.fill(new Path2D('M-19 -4 Q0 23 19 -4 Q0 1 -19 -4 M-2 -15 h4 v3 h-4 Z'));
        c.restore();

        backdropCache.canvas = off;
        backdropCache.w = w;
        backdropCache.h = h;
        return off;
      }

      // Cached wide atmospheric halo sprite (~14x core); hue lives here, never in the core
      function getHaloSprite(color) {
        if (haloCache.has(color)) return haloCache.get(color);
        const size = 256;
        const half = size / 2;
        const sprite = document.createElement('canvas');
        sprite.width = sprite.height = size;
        const c = sprite.getContext('2d');
        const col = parseHex(color);

        const g = c.createRadialGradient(half, half, 0, half, half, half);
        g.addColorStop(0.00, rgba(col, 0.46));
        g.addColorStop(0.14, rgba(col, 0.28));
        g.addColorStop(0.32, rgba(col, 0.12));
        g.addColorStop(0.58, rgba(col, 0.036));
        g.addColorStop(0.84, rgba(col, 0.009));
        g.addColorStop(1.00, rgba(col, 0));
        c.fillStyle = g;
        c.fillRect(0, 0, size, size);

        haloCache.set(color, sprite);
        return sprite;
      }

      function drawStarfield(w, h) {
        const tSec = clock * 0.001;
        for (let i = 0; i < stars.length; i++) {
          const s = stars[i];
          const cx = s.x * cosYaw + s.z * sinYaw;
          const z1 = -s.x * sinYaw + s.z * cosYaw;
          const cy = s.y * cosPitch - z1 * sinPitch;
          const cz = s.y * sinPitch + z1 * cosPitch;
          if (cz < -8.5) continue;
          const scale = (Math.min(w, h) * 0.92) / (12.0 + cz);
          const sx = w * 0.5 + cx * scale;
          const sy = h * 0.49 - cy * scale;
          if (sx < -3 || sx > w + 3 || sy < -3 || sy > h + 3) continue;

          const twinkle = 0.78 + 0.22 * Math.sin(tSec * s.twinkleSpeed + s.twinklePhase);
          ctx.fillStyle = rgba(s.color, s.alpha * twinkle);
          ctx.beginPath();
          ctx.arc(sx, sy, s.size, 0, Math.PI * 2);
          ctx.fill();
        }
      }

      // Optional dotted Roche equipotential contours (OFF by default) + transient perturbation ripple
      function drawEquipotentialsAndWaves(w, h) {
        if (!physics) return;

        // Subtle expanding silver gravitational wave on perturbation (even when contours are OFF)
        if (physics.waves.length) {
          ctx.save();
          ctx.lineWidth = 0.9;
          for (let k = 0; k < physics.waves.length; k++) {
            const wv = physics.waves[k];
            const fade = Math.max(0, 1 - wv.age / wv.duration);
            ctx.strokeStyle = `rgba(226, 232, 242, ${(fade * fade * 0.26).toFixed(3)})`;
            ctx.beginPath();
            const steps = 44;
            for (let s = 0; s <= steps; s++) {
              const ang = (s / steps) * Math.PI * 2;
              const wx = wv.x + Math.cos(ang) * wv.radius;
              const wz = wv.z + Math.sin(ang) * wv.radius;
              const p = project([wx, 0, wz], w, h);
              if (s === 0) ctx.moveTo(p.x, p.y);
              else ctx.lineTo(p.x, p.y);
            }
            ctx.stroke();
          }
          ctx.restore();
        }

        if (!showWell) return;

        // Dotted marching-squares equipotential contour lines on the orbital plane (y = 0)
        const N = 26;
        const extent = 2.55;
        const step = (extent * 2) / (N - 1);
        const pot = new Float32Array(N * N);

        for (let i = 0; i < N; i++) {
          const gx = -extent + i * step;
          for (let j = 0; j < N; j++) {
            const gz = -extent + j * step;
            pot[i * N + j] = physics.potentialAt(gx, gz);
          }
        }

        const levels = [-1.05, -1.45, -2.05, -2.95];
        ctx.save();
        ctx.setLineDash([1.5, 4.5]);
        ctx.lineCap = 'round';
        ctx.lineWidth = 0.85;

        for (let lvIdx = 0; lvIdx < levels.length; lvIdx++) {
          const iso = levels[lvIdx];
          const alpha = 0.11 + lvIdx * 0.04;
          ctx.strokeStyle = `rgba(222, 228, 238, ${alpha.toFixed(3)})`;
          ctx.beginPath();

          for (let i = 0; i < N - 1; i++) {
            const x0 = -extent + i * step;
            const x1 = x0 + step;
            for (let j = 0; j < N - 1; j++) {
              const z0 = -extent + j * step;
              const z1 = z0 + step;
              // Fade contours cleanly at outer horizon circle
              if (x0 * x0 + z0 * z0 > extent * extent * 0.94) continue;

              const v00 = pot[i * N + j];
              const v10 = pot[(i + 1) * N + j];
              const v11 = pot[(i + 1) * N + (j + 1)];
              const v01 = pot[i * N + (j + 1)];

              const b0 = v00 < iso ? 1 : 0;
              const b1 = v10 < iso ? 2 : 0;
              const b2 = v11 < iso ? 4 : 0;
              const b3 = v01 < iso ? 8 : 0;
              const code = b0 | b1 | b2 | b3;
              if (code === 0 || code === 15) continue;

              const pts = [];
              const interp = (a, b) => Math.max(0, Math.min(1, (iso - a) / ((b - a) || 1e-6)));
              if ((b0 > 0) !== (b1 > 0)) pts.push([x0 + interp(v00, v10) * step, z0]);
              if ((b1 > 0) !== (b2 > 0)) pts.push([x1, z0 + interp(v10, v11) * step]);
              if ((b2 > 0) !== (b3 > 0)) pts.push([x1 - interp(v11, v01) * step, z1]);
              if ((b3 > 0) !== (b0 > 0)) pts.push([x0, z1 - interp(v01, v00) * step]);

              if (pts.length >= 2) {
                const pA = project([pts[0][0], 0, pts[0][1]], w, h);
                const pB = project([pts[1][0], 0, pts[1][1]], w, h);
                ctx.moveTo(pA.x, pA.y);
                ctx.lineTo(pB.x, pB.y);
              }
            }
          }
          ctx.stroke();
        }
        ctx.restore();
      }

      // Quiet 7px barycenter ⊕ (never animates, zero glow) & neutral 1/r² tension filaments
      function drawGravityGeometry(w, h) {
        if (!physics) return;
        const focus = activeFocusId();

        // 1. Pairwise inverse-square tension filaments (max 0.28 alpha, 0.75px neutral warm-white)
        const pairs = physics.getPairTensions();
        ctx.save();
        ctx.lineWidth = 0.75;
        for (let i = 0; i < pairs.length; i++) {
          const pair = pairs[i];
          if (pair.tension <= 0.015) continue;
          const focusMult = !focus || focus === pair.a || focus === pair.b ? 1.0 : 0.35;
          const alpha = Math.min(0.28, pair.tension * 0.28) * focusMult * (options.standalone || focus ? 1 : .26);
          if (alpha <= 0.008) continue;
          const pA = project(getBodyPos(pair.a), w, h);
          const pB = project(getBodyPos(pair.b), w, h);
          ctx.strokeStyle = `rgba(232, 228, 220, ${alpha.toFixed(3)})`;
          ctx.beginPath();
          ctx.moveTo(pA.x, pA.y);
          ctx.lineTo(pB.x, pB.y);
          ctx.stroke();
        }

        // 2. Barycenter ⊕: 7px arms (3.5px radius), 1px, ink at 18% alpha, no glow, never animates
        const bc = project(physics.getBarycenter(), w, h);
        const bx = Math.round(bc.x) + 0.5;
        const by = Math.round(bc.y) + 0.5;
        ctx.strokeStyle = 'rgba(232, 228, 220, 0.18)';
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.moveTo(bx - 3.5, by);
        ctx.lineTo(bx + 3.5, by);
        ctx.moveTo(bx, by - 3.5);
        ctx.lineTo(bx, by + 3.5);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(bx, by, 2.8, 0, Math.PI * 2);
        ctx.stroke();
        ctx.restore();
      }

      // Batched calligraphic speed-modulated orbital trails (720 pts, 10 alpha bands, zero beads)
      function drawOrbitalTrails(w, h) {
        if (!physics) return;
        const focus = activeFocusId();
        const BANDS = 10;

        ctx.save();
        ctx.lineJoin = 'round';
        ctx.lineCap = 'butt';
        ctx.globalCompositeOperation = 'lighter';

        for (let bIdx = 0; bIdx < BODY_IDS.length; bIdx++) {
          const id = BODY_IDS[bIdx];
          const b = physics.bodies[id];
          // Limit the visible path in screen space, independent of sampling speed.
          const count = options.standalone ? b.trailCount : Math.min(230, b.trailCount);
          if (count < 3) continue;

          const m = models[id];
          const col = parseHex(m.color);
          const coreCol = parseHex(m.core);
          const isFocused = !focus || focus === id;
          const focusMult = isFocused ? (focus === id ? 1.12 : 1.0) : 0.30;

          // Project ring buffer oldest -> newest into scratch typed arrays
          const start = (b.trailHead - count + TRAIL_CAP) % TRAIL_CAP;
          for (let i = 0; i < count; i++) {
            const ringIdx = (start + i) % TRAIL_CAP;
            projectInto(b.trailX[ringIdx], b.trailY[ringIdx], b.trailZ[ringIdx], w, h, i);
            projSpd[i] = b.trailSpd[ringIdx];
          }

          let first = 0;
          if (!options.standalone) {
            const stable = physics.getRegime() === 'stable';
            const budget = Math.min(fieldWidth * .34, h * (stable ? .91 : .62));
            let used = 0;
            for (let i = count - 1; i > 0; i--) {
              const dx = projX[i] - projX[i - 1], dy = projY[i] - projY[i - 1];
              const distance = Math.hypot(dx, dy);
              // A tight turn consumes more of the budget than a smooth sweep.
              let bend = 0;
              if (i + 1 < count) {
                const ax = projX[i + 1] - projX[i], ay = projY[i + 1] - projY[i];
                bend = Math.abs(Math.atan2(dx * ay - dy * ax, dx * ax + dy * ay));
              }
              used += distance + bend * h * (stable ? .04 : .13);
              if (used > budget) { first = i; break; }
            }
          }
          const span = count - 1 - first;
          // Pass 1: 10 batched contiguous polyline bands (0.3px -> 1.6px, smooth alpha ramp)
          for (let band = 0; band < BANDS; band++) {
            const i0 = first + Math.floor((band / BANDS) * span);
            const i1 = first + Math.floor(((band + 1) / BANDS) * span);
            if (i1 <= i0) continue;

            const frac = (band + 0.65) / BANDS;
            const midIdx = (i0 + i1) >> 1;
            const zDim = projZ[midIdx] > 0.5 ? Math.max(0.62, 1 - (projZ[midIdx] - 0.5) * 0.16) : 1.0;
            const alpha = Math.min(0.88, Math.pow(frac, 1.85) * 0.76 * zDim * focusMult);
            if (alpha < 0.012) continue;

            const width = 0.32 + Math.pow(frac, 1.35) * 1.30; // 0.32 -> 1.62px
            const bandRgb = frac > 0.86 ? mixRgb(col, coreCol, 0.32) : col;
            ctx.strokeStyle = rgba(bandRgb, alpha);
            ctx.lineWidth = width;
            ctx.beginPath();
            ctx.moveTo(projX[i0], projY[i0]);
            for (let i = i0 + 1; i <= i1; i++) {
              ctx.lineTo(projX[i], projY[i]);
            }
            ctx.stroke();
          }

          // Pass 2: Clamped speed-modulated slingshot flare (alpha <= 0.55, width <= 2.4px)
          const flareStart = first + Math.floor((count - first) * 0.32);
          let runStart = -1;
          let runMaxSpd = 0;
          const flushFlare = endIdx => {
            if (runStart < 0 || endIdx <= runStart) return;
            const ageFrac = ((endIdx - first) / (count - first));
            const spdNorm = Math.min(1, Math.max(0, (runMaxSpd - 1.05) / 1.05));
            const flareAlpha = Math.min(0.52, spdNorm * ageFrac * 0.48 * focusMult);
            const flareWidth = Math.min(2.35, 1.15 + spdNorm * 1.15);
            if (flareAlpha > 0.02) {
              ctx.strokeStyle = rgba(mixRgb(col, coreCol, 0.55), flareAlpha);
              ctx.lineWidth = flareWidth;
              ctx.beginPath();
              ctx.moveTo(projX[runStart], projY[runStart]);
              for (let k = runStart + 1; k <= endIdx; k++) {
                ctx.lineTo(projX[k], projY[k]);
              }
              ctx.stroke();
            }
            runStart = -1;
            runMaxSpd = 0;
          };

          for (let i = flareStart; i < count; i++) {
            if (projSpd[i] > 1.08) {
              if (runStart < 0) runStart = Math.max(flareStart, i - 1);
              if (projSpd[i] > runMaxSpd) runMaxSpd = projSpd[i];
            } else if (runStart >= 0) {
              flushFlare(i);
            }
          }
          if (runStart >= 0) flushFlare(count - 1);
        }

        ctx.restore();
      }

      function linkActive(src, tgt) {
        if (offline || !state?.links) return false;
        return state.links.some(l => l.source === src && l.target === tgt && l.active);
      }

      function getArcControl(srcId, tgtId, lift) {
        const a = getBodyPos(srcId);
        const b = getBodyPos(tgtId);
        const mx = (a[0] + b[0]) * 0.5;
        const my = (a[1] + b[1]) * 0.5;
        const mz = (a[2] + b[2]) * 0.5;
        const dx = b[0] - a[0];
        const dz = b[2] - a[2];
        const len = Math.hypot(dx, dz) || 1;
        return [
          mx + (-dz / len) * lift * 0.4,
          my + lift,
          mz + (dx / len) * lift * 0.4,
        ];
      }

      // Single-photon handoffs on gentle 3D arcs + soft arrival ripple on target star
      function drawPhotonHandoffs(w, h) {
        const cycleMs = 2600;
        const travelFrac = 0.50; // ~1.3s flight, ~1.3s quiet pause between photons

        ctx.save();
        ctx.globalCompositeOperation = 'lighter';

        for (let d = 0; d < LINK_DEFS.length; d++) {
          const def = LINK_DEFS[d];
          if (!linkActive(def.src, def.tgt)) continue;

          const phaseRaw = clock / cycleMs + def.offset;
          const cycleNum = Math.floor(phaseRaw);
          const fracInCycle = phaseRaw - cycleNum;
          const prevCycle = photonCycleLast[def.key];

          // Trigger arrival ripple once when photon completes flight
          if (prevCycle !== undefined && fracInCycle >= travelFrac && prevCycle < cycleNum + 0.5) {
            photonCycleLast[def.key] = cycleNum + 0.5;
            arrivalRipples.push({
              targetId: def.tgt,
              color: models[def.src].color,
              born: clock,
              duration: 900,
            });
          } else if (prevCycle === undefined || cycleNum > Math.floor(prevCycle)) {
            photonCycleLast[def.key] = cycleNum;
          }

          if (fracInCycle >= travelFrac) continue;
          const u = fracInCycle / travelFrac;
          // Smooth ease-in-out flight along arc
          const eased = u < 0.5 ? 2 * u * u : 1 - Math.pow(-2 * u + 2, 2) / 2;

          const a = getBodyPos(def.src);
          const b = getBodyPos(def.tgt);
          const ctrl = getArcControl(def.src, def.tgt, def.lift);
          const srcCol = parseHex(models[def.src].color);
          const srcCore = parseHex(models[def.src].core);

          // Short delicate wake in source hue
          const wakeSteps = 10;
          ctx.lineCap = 'round';
          for (let j = wakeSteps; j >= 1; j--) {
            const u0 = Math.max(0, eased - j * 0.013);
            const u1 = Math.max(0, eased - (j - 1) * 0.013);
            if (u1 <= 0.01 || u0 >= 0.99) continue;
            const p0 = project(bezier3(a, ctrl, b, u0), w, h);
            const p1 = project(bezier3(a, ctrl, b, u1), w, h);
            const fade = (1 - j / (wakeSteps + 1));
            ctx.strokeStyle = rgba(srcCol, fade * 0.62);
            ctx.lineWidth = 0.6 + fade * 1.1;
            ctx.beginPath();
            ctx.moveTo(p0.x, p0.y);
            ctx.lineTo(p1.x, p1.y);
            ctx.stroke();
          }

          // Single bright photon head
          const head = project(bezier3(a, ctrl, b, eased), w, h);
          const halo = ctx.createRadialGradient(head.x, head.y, 0, head.x, head.y, 9);
          halo.addColorStop(0, rgba(srcCore, 0.92));
          halo.addColorStop(0.35, rgba(srcCol, 0.45));
          halo.addColorStop(1, rgba(srcCol, 0));
          ctx.fillStyle = halo;
          ctx.beginPath();
          ctx.arc(head.x, head.y, 9, 0, Math.PI * 2);
          ctx.fill();

          ctx.fillStyle = rgba(srcCore, 0.96);
          ctx.beginPath();
          ctx.arc(head.x, head.y, 1.9, 0, Math.PI * 2);
          ctx.fill();
        }

        // Draw & expire target arrival ripples
        for (let i = arrivalRipples.length - 1; i >= 0; i--) {
          const rip = arrivalRipples[i];
          const age = clock - rip.born;
          if (age >= rip.duration) {
            arrivalRipples.splice(i, 1);
            continue;
          }
          const star = projectedStars.find(s => s.id === rip.targetId);
          if (!star) continue;
          const p = age / rip.duration;
          const easeOut = 1 - Math.pow(1 - p, 2.2);
          const r = star.coreR + 4 + easeOut * 26;
          const alpha = (1 - p) * 0.48;
          ctx.strokeStyle = rgba(parseHex(rip.color), alpha);
          ctx.lineWidth = 1.0;
          ctx.beginPath();
          ctx.arc(star.x, star.y, r, 0, Math.PI * 2);
          ctx.stroke();
        }

        ctx.restore();
      }

      // Tiny invisible-orbit session moons (1.5px dots + 12-pt silk wake, zero ellipses)
      function drawSessionMoons(star, nodeData, w, h, layer, focusMult) {
        const sats = nodeData?.satellites || [];
        if (!sats.length) return;
        const count = Math.min(sats.length, 3);
        const m = models[star.id];
        const pos = getBodyPos(star.id);
        const col = parseHex(m.color);
        const coreCol = parseHex(m.core);

        const orbitR = 0.24 + (star.id === 'hub' ? 0.04 : 0);
        const tilt = star.id === 'hub' ? 0.55 : star.id === 'executor' ? -0.48 : 0.38;
        const turn = star.id === 'hub' ? -0.34 : star.id === 'executor' ? 0.44 : 0.22;
        const sinT = Math.sin(tilt), cosT = Math.cos(tilt);
        const sinR = Math.sin(turn), cosR = Math.cos(turn);

        const moonPoint = (angle, radiusScale) => {
          const r = orbitR * radiusScale;
          const x = r * Math.cos(angle);
          const z = r * Math.sin(angle);
          const y = z * sinT;
          const zz = z * cosT;
          return [
            pos[0] + x * cosR - y * sinR,
            pos[1] + x * sinR + y * cosR,
            pos[2] + zz,
          ];
        };

        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        for (let i = 0; i < count; i++) {
          const rScale = 1 + i * 0.24;
          const period = 5200 + i * 1150;
          const angle = ((clock / period) + i / count) * Math.PI * 2;
          const mp = project(moonPoint(angle, rScale), w, h);
          const isBack = mp.z > star.z;
          if ((layer === 'back' && !isBack) || (layer === 'front' && isBack)) continue;

          // Short 12-pt silk wake (no full ellipse!)
          ctx.beginPath();
          for (let s = 0; s < 12; s++) {
            const tp = project(moonPoint(angle - s * 0.075, rScale), w, h);
            if (s === 0) ctx.moveTo(tp.x, tp.y);
            else ctx.lineTo(tp.x, tp.y);
          }
          ctx.strokeStyle = rgba(col, 0.34 * focusMult);
          ctx.lineWidth = 0.75;
          ctx.stroke();

          // Tiny 1.5px luminous dot
          ctx.fillStyle = rgba(coreCol, 0.88 * focusMult);
          ctx.beginPath();
          ctx.arc(mp.x, mp.y, 1.5, 0, Math.PI * 2);
          ctx.fill();
        }
        ctx.restore();
      }

      // Incandescent 4–9px star core + tight 3x bloom + wide 14x cached halo
      function drawStar(p, nodeData) {
        const m = models[p.id];
        const focus = activeFocusId();
        const isFocused = !focus || focus === p.id;
        const focusMult = isFocused ? 1.0 : 0.35;

        const quotaFrac = typeof nodeData?.remaining_pct === 'number'
          ? Math.max(0.18, Math.min(1, nodeData.remaining_pct / 100))
          : 0.75;
        const isWorking = !!(nodeData?.active);
        const depthDim = p.z > 0.4 ? Math.max(0.65, 1 - (p.z - 0.4) * 0.14) : 1.0;

        // Breathing corona for active bodies (~0.6Hz, 0.9 <-> 1.1 scale + subtle luminance lift)
        const breathPhase = clock * 0.00377 + (p.id === 'executor' ? 1.8 : p.id === 'advisor' ? 3.2 : 0);
        const breathWave = Math.sin(breathPhase); // -1..1
        const haloBreathScale = isWorking ? (1.0 + 0.12 * breathWave) : (1.0 + 0.025 * breathWave);
        const lumLift = isWorking ? (0.10 + 0.08 * (0.5 + 0.5 * breathWave)) : 0;

        const col = parseHex(m.color);
        const coreCol = parseHex(m.core);

        // 1. Wide faint halo (~14x core, cached sprite)
        const halo = getHaloSprite(m.color);
        const haloR = p.coreR * 13.5 * haloBreathScale * (0.82 + 0.22 * quotaFrac);
        ctx.save();
        ctx.globalCompositeOperation = 'lighter';
        ctx.globalAlpha = Math.min(1, (0.68 + lumLift) * depthDim * focusMult);
        ctx.drawImage(halo, p.x - haloR, p.y - haloR, haloR * 2, haloR * 2);

        // 2. Tight bloom (~3.2x core) bridging halo hue into incandescent core
        const bloomR = p.coreR * 3.2 * (isWorking ? (1.0 + 0.08 * breathWave) : 1.0);
        const bg = ctx.createRadialGradient(p.x, p.y, p.coreR * 0.35, p.x, p.y, bloomR);
        bg.addColorStop(0, rgba(coreCol, (0.78 + lumLift) * depthDim * focusMult));
        bg.addColorStop(0.45, rgba(col, (0.38 + lumLift * 0.6) * depthDim * focusMult));
        bg.addColorStop(1, rgba(col, 0));
        ctx.fillStyle = bg;
        ctx.beginPath();
        ctx.arc(p.x, p.y, bloomR, 0, Math.PI * 2);
        ctx.fill();

        // 3. Active expanding breathing hairline ring (subtle, guarantees crisp motion even with 0 links)
        if (isWorking) {
          const pCycle = (clock / 2200 + (p.id === 'executor' ? 0.35 : 0)) % 1;
          const ringR = p.coreR * (1.8 + pCycle * 4.4);
          const ringAlpha = (1 - pCycle) * (1 - pCycle) * 0.42 * focusMult;
          ctx.strokeStyle = rgba(col, ringAlpha);
          ctx.lineWidth = 0.9;
          ctx.beginPath();
          ctx.arc(p.x, p.y, ringR, 0, Math.PI * 2);
          ctx.stroke();
        }
        ctx.restore();

        // 4. Crisp near-white core (4–9px CSS at zoom 1; hue < 15% chroma)
        const cg = ctx.createRadialGradient(p.x, p.y, 0, p.x, p.y, p.coreR);
        cg.addColorStop(0, rgba([255, 255, 255], 0.98 * depthDim * focusMult));
        cg.addColorStop(0.62, rgba(coreCol, 0.96 * depthDim * focusMult));
        cg.addColorStop(0.88, rgba(mixRgb(coreCol, col, 0.45), 0.72 * depthDim * focusMult));
        cg.addColorStop(1, rgba(col, 0));
        ctx.fillStyle = cg;
        ctx.beginPath();
        ctx.arc(p.x, p.y, p.coreR, 0, Math.PI * 2);
        ctx.fill();

        // 5. Diagnostic ring ONLY when pressure is warning/critical or star is actively selected
        if (selected === p.id || ['warning', 'critical'].includes(nodeData?.pressure)) {
          const ringCol = nodeData?.pressure === 'critical'
            ? [255, 107, 94] // --signal #FF6B5E
            : nodeData?.pressure === 'warning'
              ? [255, 164, 94]
              : [232, 228, 220];
          ctx.save();
          ctx.strokeStyle = rgba(ringCol, selected === p.id ? 0.55 : 0.65);
          ctx.lineWidth = 1;
          ctx.setLineDash(selected === p.id ? [] : [2.5, 3.5]);
          ctx.beginPath();
          ctx.arc(p.x, p.y, p.coreR + 6.5, 0, Math.PI * 2);
          ctx.stroke();
          ctx.restore();
        }
      }

      // Faint Einstein lensing arc ONLY on the nearer star during very close visual passes
      function drawCloseEncounterLensing(points) {
        for (let i = 0; i < points.length; i++) {
          for (let j = i + 1; j < points.length; j++) {
            const back = points[i];
            const front = points[j];
            const dist = Math.hypot(front.x - back.x, front.y - back.y);
            const thresh = (front.coreR + back.coreR) * 4.2;
            if (dist < thresh && dist > 1) {
              const strength = Math.pow(1 - dist / thresh, 2);
              const ang = Math.atan2(back.y - front.y, back.x - front.x);
              const col = parseHex(models[back.id].color);
              ctx.save();
              ctx.globalCompositeOperation = 'lighter';
              ctx.strokeStyle = rgba(col, Math.min(0.36, strength * 0.36));
              ctx.lineWidth = 1.0;
              ctx.beginPath();
              ctx.arc(front.x, front.y, front.coreR * 2.1, ang - 0.72, ang + 0.72);
              ctx.stroke();
              ctx.restore();
            }
          }
        }
      }

      // Position transparent `.orbit-nodes button` labels and draw crisp 18px 45° hairline leaders on Canvas
      function positionNodesAndDrawLeaders(w, h) {
        const focus = activeFocusId();
        const placed = [];
        const ARM = 18;
        const DIAG = Math.round(ARM * 0.7071); // ~13px
        const topSafe = w <= 760 ? 76 : 62;
        const bottomSafe = w <= 550 ? 94 : 66;

        ctx.save();
        for (const id of ['hub', 'advisor', 'executor']) {
          const p = projectedStars.find(pt => pt.id === id);
          if (!p) continue;
          const b = nodeButtons[id];
          const { w: lw, h: lh } = nodeSizes[id];
          const isFocused = !focus || focus === id;

          // Candidate 45° placements: upper-right, upper-left, lower-right, lower-left
          // Point labels away from the crowded barycenter. Keep a dead band
          // to prevent repeated flips while a star hovers near the meridian.
          const preferLeft = p.x < fieldWidth * (lastNodePos[id].side === 'left' ? .53 : .47);
          const rStart = p.coreR + 5;
          const candidates = [
            { side: 'right', dx: 1, dy: -1, x: p.x + rStart + DIAG + 6, y: p.y - rStart - DIAG - lh * 0.5 },
            { side: 'left', dx: -1, dy: -1, x: p.x - rStart - DIAG - 6 - lw, y: p.y - rStart - DIAG - lh * 0.5 },
            { side: 'right', dx: 1, dy: 1, x: p.x + rStart + DIAG + 6, y: p.y + rStart + DIAG - lh * 0.5 },
            { side: 'left', dx: -1, dy: 1, x: p.x - rStart - DIAG - 6 - lw, y: p.y + rStart + DIAG - lh * 0.5 },
          ];
          if (p.y > h * .55) {
            [candidates[0], candidates[2]] = [candidates[2], candidates[0]];
            [candidates[1], candidates[3]] = [candidates[3], candidates[1]];
          }
          if (preferLeft) {
            [candidates[0], candidates[1]] = [candidates[1], candidates[0]];
            [candidates[2], candidates[3]] = [candidates[3], candidates[2]];
          }

          let chosen = candidates[0];
          let tx = 14, ty = topSafe, bestScore = Infinity;

          for (const c of candidates) {
            const x = Math.round(Math.max(14, Math.min(fieldWidth - lw - 14, c.x)) * 2) / 2;
            const y = Math.round(Math.max(topSafe, Math.min(h - lh - bottomSafe, c.y)) * 2) / 2;
            const hitsLabel = placed.some(box => x < box.right + 10 && x + lw + 10 > box.x && y < box.bottom + 8 && y + lh + 8 > box.y);
            const hitsStar = projectedStars.some(q => x < q.x + q.coreR + 14 && x + lw > q.x - q.coreR - 14 && y < q.y + q.coreR + 14 && y + lh > q.y - q.coreR - 14);
            const clampPenalty = (Math.abs(x - c.x) + Math.abs(y - c.y)) > 24 ? 0.5 : 0;
            const score = (hitsLabel ? 3 : 0) + (hitsStar ? 2 : 0) + clampPenalty;
            if (score < bestScore) {
              bestScore = score;
              tx = x;
              ty = y;
              chosen = c;
            }
            if (score === 0) break;
          }

          // If still colliding with another label, nudge vertically cleanly
          for (const box of placed) {
            if (tx < box.right + 8 && tx + lw + 8 > box.x && ty < box.bottom + 6 && ty + lh + 6 > box.y) {
              const altUp = box.y - lh - 8;
              const altDown = box.bottom + 8;
              ty = altUp >= topSafe ? altUp : Math.min(h - lh - bottomSafe, altDown);
            }
          }

          placed.push({ x: tx, y: ty, right: tx + lw, bottom: ty + lh });

          // Draw crisp hairline 45° leader line directly on canvas
          const anchorX = chosen.side === 'right' ? tx - 4 : tx + lw + 4;
          const anchorY = ty + lh * 0.42;
          const elbowX = anchorX - (chosen.side === 'right' ? 8 : -8);
          const vx = elbowX - p.x;
          const vy = anchorY - p.y;
          const dist = Math.hypot(vx, vy) || 1;
          if (dist > p.coreR + 6 && dist < 240) {
            const sx = p.x + (vx / dist) * (p.coreR + 5);
            const sy = p.y + (vy / dist) * (p.coreR + 5);
            const leaderAlpha = focus === id ? 0.54 : isFocused ? 0.22 : 0.08;
            ctx.strokeStyle = `rgba(232, 228, 220, ${leaderAlpha.toFixed(3)})`;
            ctx.lineWidth = 0.85;
            ctx.beginPath();
            ctx.moveTo(sx, sy);
            ctx.lineTo(elbowX, anchorY);
            ctx.lineTo(anchorX, anchorY);
            ctx.stroke();

            ctx.fillStyle = rgba(parseHex(models[id].color), focus === id ? 0.85 : isFocused ? 0.48 : 0.18);
            ctx.beginPath();
            ctx.arc(anchorX, anchorY, 1.4, 0, Math.PI * 2);
            ctx.fill();
          }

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
          if (chosen.side !== prevPos.side) {
            b.dataset.side = chosen.side;
            prevPos.side = chosen.side;
          }
          b.dataset.dim = String(!!focus && focus !== id);
        }
        ctx.restore();
      }

      function measureNodeSizes() {
        if (!options.standalone) return;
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
        eraMetric.textContent = `· ${m.minDistance.toFixed(2)} AU · λ ${m.chaosIndex.toFixed(2)}`;
      }

      // Home uses a choreographed figure eight. Standalone retains the physics simulation.
      const scene = options.standalone ? null : window.ThreeSunScene(ctx);

      // Stable pair geometry. Packet identity and colour come from the sender.
      const pairs = [[1,0,-1],[0,2,-1],[1,2,1]];
      const relay = [[1,2],[2,0],[0,1]];
      let pending=[], visibleLinks=new Map(), pulse=null, previewStart=null;
      const launch=180, flight=1140, afterglow=460;
      const visibleMs=launch+flight+afterglow;
      const leg=visibleMs+420, demoLeg=2400;
      let resumeAt=0, interruptAt=Infinity;

      function updateTransfers(snapshot) {
        const next=new Map();
        for (const l of snapshot.links || []) {
          if (!l.active || l.previous) continue;
          const from=BODY_IDS.indexOf(l.source), to=BODY_IDS.indexOf(l.target);
          if (from<0 || to<0 || from===to) continue;
          const key=JSON.stringify([l.task_id,l.round,l.kind,from,to]);
          next.set(key,[from,to]);
        }
        // Polling an unchanged state must not replay a message. Coalesce bursts by direction.
        const routes=[...next.values()];
        pending=pending.filter(([a,b])=>routes.some(([i,j])=>a===i && b===j));
        for (const [key,[a,b]] of next) {
          if (visibleLinks.has(key)) continue;
          if (!pending.some(([i,j])=>a===i && b===j)) pending.push([a,b]);
          if (previewStart!==null && !snapshot.is_demo) {
            const index=Math.floor((clock-previewStart)/demoLeg);
            interruptAt=Math.min(interruptAt,previewStart+index*demoLeg+leg);
          }
        }
        visibleLinks=next;
      }

      function relayLabel() {
        const cn=i18n.getLang()==='zh', playing=previewStart!==null;
        const text=playing ? (cn?'停止演示':'Stop preview') : (cn?'演示接力':'Play relay');
        if (previewButton.textContent===text) return;
        previewButton.textContent=text;
        previewButton.setAttribute('aria-pressed',String(playing));
      }
      const previewButton=document.createElement('button');
      if (!options.standalone) {
        previewButton.type='button';
        previewButton.id='relayPreview';
        previewButton.onclick=()=>{
          if (previewStart===null) {
            // Leave already displayed transfers out of the synthetic replay.
            pending=[];
            pulse=null;
            previewStart=clock;
            interruptAt=Infinity;
            relayLabel();
          } else finishPreview(420);
          invalidate();
        };
        stage.append(previewButton);
        relayLabel();
      }

      function finishPreview(delay) {
        previewStart=null;
        resumeAt=clock+delay;
        relayLabel();
      }

      function transmission() {
        if (previewStart!==null) {
          const elapsed=clock-previewStart;
          const route=relay[Math.floor(elapsed/demoLeg)];
          if (clock>=interruptAt || !route) finishPreview(0);
          else return elapsed%demoLeg<visibleMs ? {route,age:elapsed%demoLeg} : null;
        }
        if (offline || clock<resumeAt) return null;
        if (pulse && clock-pulse.start>=leg) pulse=null;
        if (!pulse && pending.length) pulse={route:pending.shift(),start:clock};
        if (!pulse || clock-pulse.start>=visibleMs) return null;
        return {route:pulse.route,age:clock-pulse.start};
      }

      function glow(x,y,r,color,strength) {
        const light=ctx.createRadialGradient(x,y,0,x,y,r);
        light.addColorStop(0,color);
        light.addColorStop(.26,color+'92');
        light.addColorStop(1,color+'00');
        ctx.save();
        ctx.globalAlpha*=strength;
        ctx.fillStyle=light;
        ctx.fillRect(x-r,y-r,r*2,r*2);
        ctx.restore();
      }

      function drawChannel([i,j,side],positions,signal,focus) {
        const a=positions[i], b=positions[j];
        const dx=b.x-a.x, dy=b.y-a.y, length=Math.hypot(dx,dy);
        const bend=side*Math.min(83,length*.19);
        const yAt=t=>2*bend*t*(1-t);
        const [from,to]=signal?.route || [];
        const carrying=(from===i && to===j)||(from===j && to===i);
        ctx.save();
        ctx.translate(a.x,a.y);
        ctx.rotate(Math.atan2(dy,dx));
        if (!carrying && focus && focus!==BODY_IDS[i] && focus!==BODY_IDS[j]) ctx.globalAlpha=.48;
        ctx.lineWidth=1;
        const track=ctx.createLinearGradient(0,0,length,0);
        const alpha=carrying ? '86' : '58';
        track.addColorStop(0,models[BODY_IDS[i]].color+alpha);
        track.addColorStop(1,models[BODY_IDS[j]].color+alpha);
        ctx.strokeStyle=offline ? '#b6c3d328' : track;
        ctx.beginPath();
        ctx.moveTo(0,0);
        ctx.quadraticCurveTo(length/2,bend,length,0);
        ctx.stroke();

        if (carrying) {
          const tint=models[BODY_IDS[from]].color;
          const back=from===j;
          const at=t=>back ? 1-t : t;
          const start=positions[from].r/length, end=1-positions[to].r/length;
          const q=Math.max(0,Math.min(1,(signal.age-launch)/flight));
          // A quick launch, sustained cruise and a short capture into the corona.
          const travel=q-.068*Math.sin(2*Math.PI*q);
          const head=at(start+(end-start)*travel);
          const x=length*head, y=yAt(head);
          ctx.globalCompositeOperation='lighter';
          if (signal.age<launch) {
            glow(x,y,34,tint,(signal.age/launch)**2);
          } else if (q<1) {
            const tail=Math.min(travel*.95,.26,132/length,2.8*(1-travel));
            const base=at(start+(end-start)*(travel-tail));
            const grad=ctx.createLinearGradient(length*base,yAt(base),x,y);
            grad.addColorStop(0,tint+'00');
            grad.addColorStop(.62,tint+'88');
            grad.addColorStop(1,tint);
            ctx.strokeStyle=grad;
            ctx.beginPath();
            for(let n=0;n<=24;n++){
              const p=base+(head-base)*n/24;
              ctx.lineTo(length*p,yAt(p));
            }
            for(const [width,alpha] of [[11,.09],[5,.23],[2.2,1]]){
              ctx.lineWidth=width;
              ctx.globalAlpha=alpha;
              ctx.stroke();
            }
            ctx.globalAlpha=1;
            glow(x,y,25,tint,.95);
            ctx.globalCompositeOperation='source-over';
            ctx.fillStyle=tint;
            ctx.beginPath();
            ctx.arc(x,y,6,0,Math.PI*2);
            ctx.fill();
            ctx.fillStyle='#fff';
            ctx.beginPath();
            ctx.arc(x,y,1.85,0,Math.PI*2);
            ctx.fill();
          } else {
            const fade=(signal.age-launch-flight)/afterglow;
            const target=models[BODY_IDS[to]].color;
            glow(x,y,44+28*fade,target,(1-fade)**2);
            ctx.strokeStyle=target;
            ctx.globalAlpha=.8*(1-fade)**2;
            ctx.lineWidth=2;
            const angle=Math.atan2(y,x-(back?0:length));
            ctx.beginPath();
            ctx.arc(back?0:length,0,positions[to].r*(1.12+fade*.65),angle-.86,angle+.86);
            ctx.stroke();
          }
        }
        ctx.restore();
      }
      function drawChart(w, h) {
        ctx.clearRect(0,0,w,h);
        const focus = activeFocusId();
        const positions = scene.frame(w,h,clock,reducedMotion,focus);
        const signal=transmission();
        for (const [i,id] of BODY_IDS.entries()) {
          if (!offline && state?.nodes?.find(n=>n.id===id)?.active) positions[i].r*=1.12;
        }
        for (const pair of pairs) drawChannel(pair,positions,signal,focus);
        projectedStars=BODY_IDS.map((id,i)=>{
          const {x,y,r}=positions[i];
          const n=state?.nodes?.find(n=>n.id===id);
          const busy=!offline && !!n?.active;
          const color=offline ? '#8894a6' : models[id].color;
          const radius=r;
          ctx.save();
          ctx.translate(x,y);
          ctx.globalCompositeOperation='lighter';
          const aura=ctx.createRadialGradient(0,0,0,0,0,radius*8);
          aura.addColorStop(0,color+'72');
          aura.addColorStop(.25,color+'29');
          aura.addColorStop(.55,color+'0d');
          aura.addColorStop(1,color+'00');
          ctx.fillStyle=aura;
          ctx.fillRect(-radius*8,-radius*8,radius*16,radius*16);
          if(focus===id){
            ctx.strokeStyle=color+'bb';
            ctx.beginPath();
            ctx.arc(0,0,radius+11,0,Math.PI*2);
            ctx.stroke();
          }
          ctx.restore();
          scene.paint(x,y,radius,color,clock+i*1560,busy,focus===id,reducedMotion);
          if (w >= 900) {
            ctx.save();
            ctx.font = '500 14px system-ui';
            ctx.textAlign = i===0 ? 'center' : i===1 ? 'right' : 'left';
            ctx.fillStyle = '#fff';
            ctx.shadowColor = '#000';
            ctx.shadowBlur = 5;
            const labelX=i===0 ? x : x+(i===1?-1:1)*(radius+19);
            ctx.fillText(models[id].provider || models[id].name,labelX,i===0 ? y+radius+27 : y+4,86);
            ctx.restore();
          }
          return {id,x,y,r:Math.max(34,radius+8),coreR:radius,z:0,nodeData:n};
        });
        syncFocusAttr();
        root.dataset.activePulses=offline?'':projectedStars.filter(p=>p.nodeData?.active).map(p=>p.id).join(',');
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

        if (!options.standalone) {
          drawChart(w, h);
          return;
        }
        ctx.drawImage(getBackdrop(w, h), 0, 0, w, h);

        updateCamera(w, h);
        drawStarfield(w, h);
        drawEquipotentialsAndWaves(w, h);
        drawGravityGeometry(w, h);
        drawOrbitalTrails(w, h);

        const nodesList = state?.nodes || [];
        projectedStars = BODY_IDS
          .map(id => {
            const m = models[id];
            const nodeData = nodesList.find(n => n.id === id);
            const body = physics?.bodies?.[id];
            const pos = getBodyPos(id);
            const pt = project(pos, w, h);
            const mass = body ? body.mass : 1.0;
            const depthScale = Math.max(0.76, Math.min(1.16, 9.0 / (9.0 + pt.z)));
            const zoomScale = Math.max(0.75, Math.min(1.35, Math.sqrt(zoom)));
            // Core strictly 4–9px CSS at zoom 1 (gentle sqrt mass scale)
            const baseCore = Math.min(8.6, Math.max(4.4, 3.8 + Math.sqrt(mass) * 2.4));
            const coreR = baseCore * depthScale * zoomScale;
            return { id, ...pt, coreR, r: Math.max(14, coreR * 2.4), nodeData };
          })
          .sort((a, b) => b.z - a.z);

        // Single-photon directed agent handoffs & arrival ripples
        drawPhotonHandoffs(w, h);

        // Depth-sorted stars with invisible-orbit tiny moons
        const focus = activeFocusId();
        for (let i = 0; i < projectedStars.length; i++) {
          const p = projectedStars[i];
          const fMult = !focus || focus === p.id ? 1.0 : 0.35;
          drawSessionMoons(p, p.nodeData, w, h, 'back', fMult);
          drawStar(p, p.nodeData);
          drawSessionMoons(p, p.nodeData, w, h, 'front', fMult);
        }

        drawCloseEncounterLensing(projectedStars);
        if (options.standalone) {
          positionNodesAndDrawLeaders(w, h);
        }
        syncFocusAttr();

        // Preserve exact data-active-pulses attribute contract for E2E verification
        const activeStr = nodesList.filter(n => n.active).map(n => n.id).join(',');
        if (activeStr !== lastActivePulses) {
          root.dataset.activePulses = activeStr;
          lastActivePulses = activeStr;
        }

        if (clock - lastEraStamp > 420) {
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
        const showPressure = n.pressure && n.pressure !== 'normal';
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
            ${showPressure ? `<span class="pressure-tag" data-pressure="${esc(n.pressure)}">${t(pKey)}</span>` : ''}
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

      function syncToolButtonLabels() {
        const map = {
          well: t('orbitWell'),
          perturb: t('orbitPerturb'),
          reset: t('orbitReset'),
          pause: t(paused ? 'orbitResume' : 'orbitPause'),
        };
        for (const [act, label] of Object.entries(map)) {
          const btn = $(`[data-action="${act}"]`);
          if (!btn) continue;
          btn.setAttribute('aria-label', label);
          btn.setAttribute('title', label);
          const sp = btn.querySelector('span');
          if (sp) sp.textContent = label;
        }
        $('[data-action="well"]')?.setAttribute('aria-pressed', String(showWell));
        $('[data-action="pause"]')?.setAttribute('aria-pressed', String(paused));
        if (expandEl) {
          const expLabel = t('orbitExpand') !== 'orbitExpand' ? t('orbitExpand') : t('btnOrbitFull');
          expandEl.setAttribute('aria-label', expLabel);
          expandEl.setAttribute('title', expLabel);
        }
      }

      function renderLabels() {
        const lang = i18n.getLang();
        root.querySelectorAll('[data-i18n]').forEach(el => { el.textContent = t(el.dataset.i18n); });
        syncToolButtonLabels();

        const curRegime = physics ? physics.getRegime() : 'chaos';
        root.querySelectorAll('[data-regime]').forEach(btn => {
          btn.setAttribute('aria-pressed', String(btn.dataset.regime === curRegime));
        });

        if (!options.standalone) relayLabel();
        demoBadge.hidden = !state?.is_demo;
        const demoTxt = t('orbitDemoTag');
        demoBadge.textContent = demoTxt !== 'orbitDemoTag' ? demoTxt : 'DEMO · synthetic';

        syncEl.textContent = offline
          ? t('statusOffline')
          : state?.server_time
            ? `${!options.standalone ? (lang === 'zh' ? '快照时间 ' : 'Snapshot ') : ''}${new Date(state.server_time).toLocaleTimeString(lang === 'zh' ? 'zh-CN' : 'en-GB', { hour: '2-digit', minute: '2-digit', second: '2-digit' })}`
            : t('statusConnecting');

        if (nodesLayer) {
          let labelsChanged = false;
          for (const id of BODY_IDS) {
            const m = models[id];
            const b = nodeButtons[id];
            b.style.setProperty('--node-color', m.color);
            const n = state?.nodes?.find(item => item.id === id);
            const activity = i18n.activityLabel(n);
            const satCount = n?.concurrent ? ` · ${n.concurrent}` : '';
            const pctStr = typeof n?.remaining_pct === 'number' ? `${Math.round(n.remaining_pct)}%` : '';
            const subText = activity || (lang === 'zh' ? m.role_zh : m.role_en);
            const nextHtml = `<strong><i class="star-dot"></i>${esc(m.name)}${m.provider ? ` · ${esc(m.provider)}` : ''}<em class="star-pct">${pctStr}</em></strong><small>${esc(subText)}${satCount}</small>`;
            if (nextHtml !== lastButtonHtml[id]) {
              b.innerHTML = nextHtml;
              lastButtonHtml[id] = nextHtml;
              labelsChanged = true;
            }
          }
          if (labelsChanged) measureNodeSizes();
        }
        updateEraBadge();
        renderDetail();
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
        yaw = -0.34;
        pitch = 0.34;
        zoom = 1.0;
        targetZoom = 1.0;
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
        lastUserInteract = performance.now();
        if (act === 'reset') resetView();
        if (act === 'in') { targetZoom = Math.min(2.3, targetZoom * 1.18); invalidate(); }
        if (act === 'out') { targetZoom = Math.max(0.62, targetZoom / 1.18); invalidate(); }
        if (act === 'well') { showWell = !showWell; renderLabels(); }
        if (act === 'perturb' && physics) {
          physics.perturb((Math.random() - 0.5) * 0.5, (Math.random() - 0.5) * 0.5, 1.0);
          renderLabels();
        }
        if (act === 'pause') { paused = !paused; renderLabels(); }
      };

      // Interactive pointer orbit, direct star clicking, and Shift+Click gravitational perturbation
      stage.onpointerdown = e => {
        if (!options.standalone && e.target !== canvas) return;
        if (e.button !== 0 || e.target.closest('.orbit-tools') || e.target.closest('.orbit-regime-group') || e.target.closest('.orbit-nodes button') || e.target.closest('.orbit-expand')) return;
        lastUserInteract = performance.now();
        if (hintEl) hintEl.dataset.dismissed = '1';
        velocity = 0;
        tiltVelocity = 0;
        suppressClick = false;
        drag = { id: e.pointerId, x: e.clientX, y: e.clientY, sx: e.clientX, sy: e.clientY, t: e.timeStamp };
        stage.setPointerCapture(e.pointerId);
      };
      stage.onpointerleave = () => {
        if (!drag && hoveredId) { hoveredId = null; invalidate(); }
      };
      stage.onpointermove = e => {
        if (!drag && e.target.closest('.orbit-nodes button')) return;
        const rect = canvas.getBoundingClientRect();
        const mx = e.clientX - rect.left;
        const my = e.clientY - rect.top;

        if (!drag) {
          let hit = null;
          for (let i = projectedStars.length - 1; i >= 0; i--) {
            const p = projectedStars[i];
            if (Math.hypot(mx - p.x, my - p.y) <= Math.max(18, p.coreR * 2.8)) {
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
        lastUserInteract = performance.now();
        const dx = e.clientX - drag.x;
        const dy = e.clientY - drag.y;
        if (Math.hypot(e.clientX - drag.sx, e.clientY - drag.sy) > 4) suppressClick = true;
        const dt = Math.max(8, e.timeStamp - drag.t);
        yaw -= dx / 190;
        pitch = Math.max(-0.92, Math.min(1.05, pitch - dy / 190));
        velocity = (-dx / 190) / dt;
        tiltVelocity = (-dy / 190) / dt;
        drag.x = e.clientX;
        drag.y = e.clientY;
        drag.t = e.timeStamp;
        invalidate();
      };
      const endDrag = e => {
        if (!drag || e.pointerId !== drag.id) return;
        if (stage.hasPointerCapture(drag.id)) stage.releasePointerCapture(drag.id);
        lastUserInteract = performance.now();
        if (!suppressClick) {
          const rect = canvas.getBoundingClientRect();
          const mx = e.clientX - rect.left;
          const my = e.clientY - rect.top;
          let hit = null;
          for (let i = projectedStars.length - 1; i >= 0; i--) {
            const p = projectedStars[i];
            if (Math.hypot(mx - p.x, my - p.y) <= Math.max(18, p.coreR * 2.8)) {
              hit = p.id;
              break;
            }
          }
          if (hit) {
            choose(hit);
          } else if (e.shiftKey && physics) {
            const gx = ((mx / fieldWidth) - 0.5) * 3.0;
            const gz = ((my / rect.height) - 0.5) * 3.0;
            physics.perturb(gx, gz, 1.0);
            renderLabels();
          } else if (selected) {
            selected = null;
            card.hidden = true;
            renderDetail();
            invalidate();
          }
        }
        drag = null;
      };
      stage.onpointerup = endDrag;
      stage.onpointercancel = endDrag;

      stage.addEventListener('wheel', e => {
        if (!options.standalone) return;
        e.preventDefault();
        lastUserInteract = performance.now();
        targetZoom = Math.max(0.62, Math.min(2.3, targetZoom * Math.exp(-e.deltaY * 0.0018)));
        invalidate();
      }, { passive: false });

      stage.addEventListener('dblclick', e => {
        if (!e.target.closest('.orbit-tools') && !e.target.closest('.orbit-regime-group') && !e.target.closest('.orbit-expand')) resetView();
      });

      function isHiddenOrCollapsed() {
        return !root.isConnected || document.hidden || !isInView || stage.clientWidth === 0 || stage.clientHeight === 0;
      }

      function targetFrameMs() {
        if (!options.standalone && reducedMotion && previewStart===null && !pulse && !pending.length) return 1000;
        if (!options.standalone) return windowFocused ? 16 : 50;
        if (drag || Math.abs(velocity) + Math.abs(tiltVelocity) > 0.00002 || Math.abs(targetZoom - zoom) > 0.002) return 16;
        if (windowFocused) return 22;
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
        syncFocusAttr();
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
          const decay = Math.exp(-inertiaDt / 190);
          yaw += velocity * inertiaDt * 0.72;
          pitch = Math.max(-0.92, Math.min(1.05, pitch + tiltVelocity * inertiaDt * 0.72));
          velocity *= decay;
          tiltVelocity *= decay;
          dirty = true;
        }

        if (Math.abs(targetZoom - zoom) > 0.001) {
          zoom += (targetZoom - zoom) * (1 - Math.exp(-simDt * 11));
          dirty = true;
        } else {
          zoom = targetZoom;
        }

        if (!paused) {
          clock += Math.min(rawDt, options.standalone ? 100 : 250);
          // Very slow observatory azimuth auto-drift (~1 rev / 6 min); resumes 8s after user interaction
          const idleMs = now - lastUserInteract;
          if (options.standalone && !reducedMotion && !drag && Math.abs(velocity) < 0.00002 && idleMs > 8000) {
            yaw += simDt * 0.0175;
          }
          if (physics && options.standalone) physics.step(simDt * .82, { reducedMotion });
          dirty = true;
        }

        if (dirty) {
          draw();
          dirty = false;
        }
        if (!paused || drag || Math.abs(velocity) + Math.abs(tiltVelocity) > 0.00002 || Math.abs(targetZoom - zoom) > 0.001) {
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

      if (typeof reducedMotionQuery.addEventListener === 'function') {
        reducedMotionQuery.addEventListener('change', e => { reducedMotion = e.matches; });
      }
      document.fonts?.ready.then(measureNodeSizes);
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
          if (!options.standalone) updateTransfers(orbitState);
          state = orbitState;
          root.removeAttribute("data-offline");
          offline = false;
          for (const node of orbitState.nodes || []) {
            if (models[node.id]) {
              models[node.id].name = node.name || models[node.id].name;
              models[node.id].provider = node.provider ?? models[node.id].provider;
              models[node.id].role_en = node.role_en || models[node.id].role_en;
              models[node.id].role_zh = node.role_zh || models[node.id].role_zh;
              const upgraded = STELLAR_COLOR_UPGRADE[String(node.color || '').toUpperCase()];
              if (upgraded) {
                models[node.id].core = upgraded.core;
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
        highlightStar(id) {
          const next = id && models[id] ? id : null;
          if (next !== externalHighlightId) {
            externalHighlightId = next;
            invalidate();
          }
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
          pending=[];
          pulse=null;
          offline = true;
          root.dataset.offline = "true";
          renderLabels();
        },
      };
    },
  };
})();
