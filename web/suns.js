// Cached photospheres and a periodic, presentation-only orbit for the dashboard.
window.ThreeSunScene = function(ctx) {
  'use strict';
  function makeSun(ctx) {
    const cache = new Map();
    const h2 = (x, y) => { const n = Math.sin(x * 127.1 + y * 311.7) * 43758.5453; return n - Math.floor(n); };
    const vn = (x, y) => {
      const ix = Math.floor(x), iy = Math.floor(y), fx = x - ix, fy = y - iy;
      const ux = fx * fx * (3 - 2 * fx), uy = fy * fy * (3 - 2 * fy);
      const a = h2(ix, iy), b = h2(ix + 1, iy), c = h2(ix, iy + 1), d = h2(ix + 1, iy + 1);
      return a + (b - a) * ux + (c - a) * uy + (a - b - c + d) * ux * uy;
    };
    const fbm = (x, y) => vn(x, y) * 0.52 + vn(x * 2.07 + 13.1, y * 2.07 + 7.4) * 0.27 + vn(x * 4.19 + 5.7, y * 4.19 + 19.3) * 0.14 + vn(x * 8.3 + 2.3, y * 8.3 + 11.9) * 0.07;
    const cell = (x, y) => {
      const ix = Math.floor(x), iy = Math.floor(y);
      let f1 = 9, f2 = 9;
      for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
        const gx = ix + dx, gy = iy + dy;
        const px = gx + 0.15 + 0.7 * h2(gx * 1.13, gy * 1.71), py = gy + 0.15 + 0.7 * h2(gx * 2.31 + 9, gy * 1.37 + 4);
        const dd = (px - x) * (px - x) + (py - y) * (py - y);
        if (dd < f1) { f2 = f1; f1 = dd; } else if (dd < f2) f2 = dd;
      }
      const e = Math.sqrt(f2) - Math.sqrt(f1);
      return Math.min(1, Math.pow(e * 2.25, 0.72));
    };
    const parseHex = (h) => {
      let s = String(h || "#48d8ff").trim().replace(/^#/, "");
      if (s.length === 3) s = s[0] + s[0] + s[1] + s[1] + s[2] + s[2];
      const n = parseInt(s, 16);
      if (isNaN(n)) return [0.28, 0.85, 1];
      const r = (n >> 16 & 255) / 255, g = (n >> 8 & 255) / 255, b = (n & 255) / 255;
      const m = Math.max(r, g, b, 0.01);
      return [r * 0.48 + r / m * 0.52, g * 0.48 + g / m * 0.52, b * 0.48 + b / m * 0.52];
    };
    const chVal = (ch, v) => {
      const d = ch * ch, mid = d + (ch - d) * Math.min(1, v * 1.35), lum = Math.min(1, v * 1.24);
      const w = v > 0.62 ? Math.min(1, (v - 0.62) / 0.56) : 0, ww = w * w * (3 - 2 * w);
      return Math.min(255, Math.max(0, Math.round((mid * lum * (1 - ww) + ww) * 255)));
    };
    const putCol = (d, i, v, c, a) => {
      d[i] = chVal(c[0], v); d[i + 1] = chVal(c[1], v); d[i + 2] = chVal(c[2], v);
      d[i + 3] = Math.min(255, Math.max(0, Math.round(a * 255)));
    };
    const mkCan = (s) => { const cv = document.createElement("canvas"); cv.width = cv.height = s; return [cv, cv.getContext("2d")]; };
    const build = (key, hex) => {
      const c = parseHex(hex);
      const [disc, dc] = mkCan(144), di = dc.createImageData(144, 144), dd = di.data;
      for (let y = 0; y < 144; y++) for (let x = 0; x < 144; x++) {
        const nx = (x - 71.5) / 64, ny = (y - 71.5) / 64, r = Math.hypot(nx, ny);
        if (r > 1.09) continue;
        const ang = Math.atan2(ny, nx), ca = Math.cos(ang), sa = Math.sin(ang);
        const jag = (fbm(ca * 3.8 + 4.2, sa * 3.8 + 4.2) - 0.5) * 0.036 + (vn(ca * 13 + 1.5, sa * 13 + 1.5) - 0.5) * 0.024;
        const rim = 1 + jag;
        if (r > rim + 0.035) continue;
        const rn = Math.min(1, r / rim), mu = Math.sqrt(Math.max(0, 1 - rn * rn));
        const pf = rn > 1e-4 ? Math.asin(Math.min(0.996, rn)) / rn : 1;
        const sx = nx * pf, sy = ny * pf;
        const wx = fbm(sx * 2.1 + 3.1, sy * 2.1 + 7.4), wy = fbm(sx * 2.1 + 9.2, sy * 2.1 + 1.8);
        const g1 = cell(sx * 4.8 + wx * 0.75, sy * 4.8 + wy * 0.75);
        const g2 = fbm(sx * 3.2 - wy * 0.6 + 11.4, sy * 3.2 + wx * 0.6 + 4.1);
        const fac = Math.pow(Math.max(0, fbm(sx * 2.6 + 17, sy * 2.6 + 23) - 0.52) * 2.1, 1.8);
        const ld = 0.21 + 0.79 * Math.pow(mu, 0.54);
        const edgeGlow = Math.exp(-Math.pow((r - rim * 0.99) / 0.032, 2)) * (0.22 + 0.42 * vn(ca * 18 + 6, sa * 18 + 6));
        const v = ld * (0.64 + 0.52 * (g1 * 0.6 + g2 * 0.4) + 0.34 * fac) + 0.24 * mu * mu + edgeGlow;
        const a = Math.min(1, Math.max(0, (rim + 0.025 - r) / 0.036));
        putCol(dd, (y * 144 + x) * 4, v, c, a);
      }
      dc.putImageData(di, 0, 0);
      const [conv, cc] = mkCan(128), ci = cc.createImageData(128, 128), cd = ci.data;
      for (let y = 0; y < 128; y++) for (let x = 0; x < 128; x++) {
        const nx = (x - 63.5) / 58, ny = (y - 63.5) / 58, r = Math.hypot(nx, ny);
        if (r >= 0.98) continue;
        const mu = Math.sqrt(1 - r * r), pf = r > 1e-4 ? Math.asin(Math.min(0.99, r)) / r : 1;
        const sx = nx * pf, sy = ny * pf;
        const w = fbm(sx * 2.4 + 31, sy * 2.4 + 47);
        const g = cell(sx * 5.6 + w * 0.8 + 14, sy * 5.6 - w * 0.8 + 29);
        const hot = Math.pow(g, 1.9) * Math.pow(mu, 0.78);
        putCol(cd, (y * 128 + x) * 4, 0.45 + hot * 0.95, c, hot * 0.9);
      }
      cc.putImageData(ci, 0, 0);
      const [crown, kc] = mkCan(192), ki = kc.createImageData(192, 192), kd = ki.data;
      for (let y = 0; y < 192; y++) for (let x = 0; x < 192; x++) {
        const nx = (x - 95.5) / 54, ny = (y - 95.5) / 54, r = Math.hypot(nx, ny);
        if (r < 0.92 || r > 1.52) continue;
        const ang = Math.atan2(ny, nx), sw = ang + (r - 0.96) * 0.42;
        const ca = Math.cos(sw), sa = Math.sin(sw);
        const n1 = fbm(ca * 3.4 + 8.1, sa * 3.4 + 2.7), n2 = vn(ca * 10.5 + 3.2, sa * 10.5 + 9.4), n3 = vn(ca * 22 + 1.1, sa * 22 + 5.8);
        const ridge = Math.pow(Math.max(0, n1 * 0.55 + n2 * 0.32 + n3 * 0.13 - 0.28) * 1.45, 1.75);
        const h = 0.055 + 0.36 * ridge;
        if (r > 0.98 + h) continue;
        const t = Math.max(0, (r - 0.96) / (h + 0.02));
        const inFade = Math.min(1, (r - 0.92) / 0.055);
        const fib = 0.55 + 0.45 * vn(ca * 28 + r * 4, sa * 28 - r * 4);
        const inten = (1 - t) * (1 - t) * inFade * fib;
        putCol(kd, (y * 192 + x) * 4, 0.32 + (1 - t) * 0.82, c, inten * 0.95);
      }
      kc.putImageData(ki, 0, 0);
      const [halo, hc] = mkCan(192), hi = hc.createImageData(192, 192), hd = hi.data;
      for (let y = 0; y < 192; y++) for (let x = 0; x < 192; x++) {
        const nx = (x - 95.5) / 96, ny = (y - 95.5) / 96, u = Math.hypot(nx, ny);
        if (u >= 1) continue;
        const ang = Math.atan2(ny, nx), str = 0.91 + 0.09 * fbm(Math.cos(ang) * 2.4 + 6, Math.sin(ang) * 2.4 + 2);
        const fall = (1 - u * u) * (1 - u * u);
        const hv = (1.18 * Math.exp(-u * u * 11.2) + 0.88 / Math.pow(1 + u * 3.7, 2.25)) * fall * str;
        putCol(hd, (y * 192 + x) * 4, hv * 1.22, c, Math.min(1, hv * 1.12));
      }
      hc.putImageData(hi, 0, 0);
      const rgb = (v) => `rgb(${chVal(c[0], v)},${chVal(c[1], v)},${chVal(c[2], v)})`;
      const pack = { disc, conv, crown, halo, fOut: rgb(0.56), fMid: rgb(0.84), fHot: rgb(1.16) };
      if (cache.size > 24) cache.delete(cache.keys().next().value);
      cache.set(key, pack);
      return pack;
    };
    const fils = Array.from({ length: 9 }, (_, i) => ({
      a: i * 2.39996 + 0.35, arch: i % 2 === 0,
      span: 0.22 + h2(i, 3.1) * 0.28, ht: 0.18 + h2(i, 7.7) * 0.26,
      lean: (h2(i, 11.3) - 0.5) * 0.44, ph: h2(i, 17.9) * 6.28, sp: 0.55 + h2(i, 23.1) * 0.65
    }));
    const subBez = (x0, y0, x1, y1, x2, y2, x3, y3, u) => {
      const ax = x0 + (x1 - x0) * u, ay = y0 + (y1 - y0) * u, bx = x1 + (x2 - x1) * u, by = y1 + (y2 - y1) * u;
      const cx = x2 + (x3 - x2) * u, cy = y2 + (y3 - y2) * u, dx = ax + (bx - ax) * u, dy = ay + (by - ay) * u;
      const ex = bx + (cx - bx) * u, ey = by + (cy - by) * u;
      ctx.beginPath(); ctx.moveTo(x0, y0);
      ctx.bezierCurveTo(ax, ay, dx, dy, dx + (ex - dx) * u, dy + (ey - dy) * u);
      ctx.stroke();
    };
    return function paint(x, y, r, hex, time, busy, focus, reduced) {
      if (!(r > 0)) return;
      const key = String(hex || "#48d8ff").trim().toLowerCase();
      const s = cache.get(key) || build(key, key);
      const act = busy === true ? 1 : Math.max(0, Math.min(1.5, +busy || 0));
      const foc = focus === true ? 1 : Math.max(0, Math.min(1.5, +focus || 0));
      const t = reduced ? 2.4 : (+time || 0) * 0.001;
      const spd = reduced ? 0 : 1 + act * 1.45;
      const breath = reduced ? 1 : 1 + (0.048 + 0.032 * act) * Math.sin(t * (0.95 + act * 0.5)) + 0.022 * Math.sin(t * 2.17 + 1.3);
      const gain = breath * (1 + 0.28 * foc);
      const pa = ctx.globalAlpha, pc = ctx.globalCompositeOperation, ps = ctx.strokeStyle, pw = ctx.lineWidth, pl = ctx.lineCap;
      const m = ctx.getTransform ? ctx.getTransform() : null;
      const draw = (img, sz, ang, a, comp) => {
        ctx.globalCompositeOperation = comp; ctx.globalAlpha = Math.min(1, a);
        if (m) {
          const ca = Math.cos(ang), sa = Math.sin(ang);
          ctx.setTransform(m.a * ca + m.c * sa, m.b * ca + m.d * sa, m.c * ca - m.a * sa, m.d * ca - m.b * sa, m.a * x + m.c * y + m.e, m.b * x + m.d * y + m.f);
          ctx.drawImage(img, -sz, -sz, sz * 2, sz * 2);
        } else {
          ctx.translate(x, y); ctx.rotate(ang); ctx.drawImage(img, -sz, -sz, sz * 2, sz * 2); ctx.rotate(-ang); ctx.translate(-x, -y);
        }
      };
      const hr = r * (3.35 + 0.24 * foc + 0.14 * act) * (0.97 + 0.03 * breath);
      draw(s.halo, hr, t * 0.02 * spd, (0.78 + 0.18 * foc + 0.08 * act) * breath, "lighter");
      const cr = r * 1.778 * (1 + 0.045 * act + (reduced ? 0 : 0.018 * Math.sin(t * 1.4)));
      draw(s.crown, cr, t * 0.045 * spd, (0.58 + 0.2 * act + 0.14 * foc) * breath, "lighter");
      draw(s.disc, r * 1.125, t * 0.014 * spd, 1, "source-over");
      draw(s.conv, r * 1.07, t * 0.055 * spd, 0.22 + 0.14 * act + 0.1 * foc, "lighter");
      draw(s.conv, r * 1.04, -t * 0.038 * spd + 2.1, 0.17 + 0.12 * act + 0.08 * foc, "lighter");
      draw(s.halo, r * (1.28 + 0.14 * foc), -t * 0.03 * spd, (0.28 + 0.22 * foc + 0.06 * act) * breath, "lighter");
      draw(s.crown, cr * (1.02 + (reduced ? 0 : 0.022 * Math.sin(t * 1.9 + 1.1))), -t * 0.036 * spd + 2.35, (0.44 + 0.18 * act + 0.12 * foc) * breath, "lighter");
      if (m) ctx.setTransform(m);
      ctx.globalCompositeOperation = "lighter"; ctx.lineCap = "round";
      for (let i = 0; i < fils.length; i++) {
        const f = fils[i], ph = f.ph + t * f.sp * (reduced ? 0 : 0.85 + act * 1.15);
        const wv = 0.5 + 0.5 * Math.sin(ph), vis = Math.pow(wv, 1.35) * (0.68 + 0.32 * act) + 0.16 * act;
        if (vis < 0.12) continue;
        const a0 = f.a + t * 0.022 * spd, sway = Math.sin(ph * 1.6 + i) * 0.12;
        const h = r * (f.ht * (0.68 + 0.55 * wv) * (1 + 0.34 * act + 0.1 * foc));
        const x0 = x + Math.cos(a0) * r * 0.96, y0 = y + Math.sin(a0) * r * 0.96;
        const a1 = a0 + (f.arch ? f.span * 0.32 : f.lean * 0.45) + sway * 0.5;
        const a2 = a0 + (f.arch ? f.span * 0.76 : f.lean * 1.25) + sway;
        const a3 = a0 + (f.arch ? f.span : f.lean * 1.75 + sway * 1.4);
        const r1 = r + h * (f.arch ? 0.92 : 0.62), r2 = r + h * (f.arch ? 0.98 : 1.05), r3 = f.arch ? r * 0.96 : r + h * 1.18;
        const x1 = x + Math.cos(a1) * r1, y1 = y + Math.sin(a1) * r1;
        const x2 = x + Math.cos(a2) * r2, y2 = y + Math.sin(a2) * r2;
        const x3 = x + Math.cos(a3) * r3, y3 = y + Math.sin(a3) * r3;
        const al = Math.min(1, vis * gain);
        ctx.strokeStyle = s.fOut; ctx.lineWidth = Math.max(1.1, r * 0.078); ctx.globalAlpha = 0.16 * al;
        subBez(x0, y0, x1, y1, x2, y2, x3, y3, 1);
        ctx.strokeStyle = s.fMid; ctx.lineWidth = Math.max(0.68, r * 0.032); ctx.globalAlpha = 0.42 * al;
        subBez(x0, y0, x1, y1, x2, y2, x3, y3, f.arch ? 1 : 0.88);
        ctx.strokeStyle = s.fHot; ctx.lineWidth = Math.max(0.45, r * 0.015); ctx.globalAlpha = 0.66 * al;
        subBez(x0, y0, x1, y1, x2, y2, x3, y3, f.arch ? 1 : 0.6);
      }
      ctx.globalAlpha = pa; ctx.globalCompositeOperation = pc; ctx.strokeStyle = ps; ctx.lineWidth = pw; ctx.lineCap = pl;
    };
  }

  function choreography(ctx) {
    const TAU = Math.PI * 2, PERIOD = 81000, BASE = 2.32, WAKE = 1.16, SEG = 52;
    const CT = Math.cos(-0.09), ST = Math.sin(-0.09);
    const COLORS = ['120,185,255', '118,238,198', '255,164,104'];
    const dust = Array.from({ length: 20 }, (_, k) => ({
      x: 0.36 + ((k * 0.6180339887) % 1) * 0.59,
      y: 0.09 + ((k * 0.3819660113 + 0.17) % 1) * 0.66,
      s: 0.5 + (k % 4) * 0.22,
      p: k * 1.73,
      v: 0.0008 + (k % 5) * 0.00032,
      c: k % 4 === 0 ? COLORS[(k >> 2) % 3] : '228,220,255'
    }));
    let lastClock = null, simMs = 0;

    function sample(u, w, h) {
      const lx = (Math.sin(u) + 0.085 * Math.sin(3 * u)) / 0.915;
      const ly = (Math.sin(2 * u) + 0.07 * Math.sin(4 * u)) / 1.07;
      const d = 0.5 + 0.5 * Math.cos(u - 0.45);
      return {
        x: 0.645 * w + (lx * CT - ly * ST) * 0.265 * w,
        y: 0.436 * h + (lx * ST + ly * CT) * 0.205 * h,
        r: 16 + 13 * d,
        d
      };
    }

    return function frame(w, h, clock, reduced, focus) {
      const dt = lastClock === null ? 0 : Math.max(0, clock - lastClock);
      lastClock = clock;
      if (!reduced && !focus) simMs += Math.min(dt, 120);
      const phase = BASE + 0.19 * Math.sin(simMs / PERIOD * TAU);
      const suns = [];

      ctx.save();
      ctx.globalCompositeOperation = 'lighter';
      ctx.lineCap = 'round';
      for (let k = 0; k < dust.length; k++) {
        const m = dust[k], tw = Math.pow(0.5 + 0.5 * Math.sin(simMs * m.v + m.p), 2);
        ctx.fillStyle = `rgba(${m.c},${(0.04 + 0.28 * tw).toFixed(3)})`;
        ctx.beginPath();
        ctx.arc(m.x * w, m.y * h, m.s * (0.85 + 0.3 * tw), 0, TAU);
        ctx.fill();
      }
      // A continuous figure eight behind the directional handoff arrows.
      ctx.beginPath();
      for (let j = 0; j <= 240; j++) {
        const p = sample(TAU * j / 240, w, h);
        ctx.lineTo(p.x, p.y);
      }
      ctx.strokeStyle = 'rgba(153,191,255,.13)';
      ctx.lineWidth = 1;
      ctx.stroke();
      for (let i = 0; i < 3; i++) {
        const u = phase + (i * TAU) / 3, col = COLORS[i];
        let prev = sample(u - WAKE, w, h);
        for (let s = 1; s <= SEG; s++) {
          const t = s / SEG, curr = sample(u - WAKE * (1 - t), w, h);
          ctx.strokeStyle = `rgba(${col},${(t * t * (0.32 + 0.29 * curr.d)).toFixed(3)})`;
          ctx.lineWidth = (0.35 + 0.9 * t) * (0.65 + 0.45 * curr.d);
          ctx.beginPath();
          ctx.moveTo(prev.x, prev.y);
          ctx.lineTo(curr.x, curr.y);
          ctx.stroke();
          prev = curr;
        }
        for (let m = 1; m <= 4; m++) {
          const frac = m / 4.6, p = sample(u - frac * WAKE, w, h);
          const tw = Math.pow(0.5 + 0.5 * Math.sin(simMs * (0.002 + m * 0.0004) + i * 2.1 + m * 1.9), 2);
          const ox = Math.sin(m * 2.7 + i * 1.9) * (3 + m * 2.2);
          const oy = Math.cos(m * 3.1 + i * 1.3) * (3 + m * 2.2);
          ctx.fillStyle = `rgba(${col},${((0.06 + 0.34 * tw) * (1 - frac * 0.65) * (0.55 + 0.45 * p.d)).toFixed(3)})`;
          ctx.beginPath();
          ctx.arc(p.x + ox, p.y + oy, 0.55 + 0.65 * tw * p.d, 0, TAU);
          ctx.fill();
        }
        suns.push({ x: prev.x, y: prev.y, r: prev.r });
      }
      ctx.restore();
      return suns;
    };
  }

  return {frame: choreography(ctx), paint: makeSun(ctx)};
};
