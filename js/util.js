/* RoadPulse — shared utilities (classic script, no build step) */
(function () {
  'use strict';
  const RP = (window.RP = window.RP || {});
  const R = 6371000;
  const D2R = Math.PI / 180;

  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const uid = (p = 'id') => p + '_' + Date.now().toString(36) + Math.random().toString(36).slice(2, 7);
  const isNum = (v) => typeof v === 'number' && isFinite(v);

  const storage = {
    get(key, fallback) {
      try {
        const raw = localStorage.getItem('rp.' + key);
        return raw == null ? fallback : JSON.parse(raw);
      } catch (e) { return fallback; }
    },
    set(key, value) {
      try { localStorage.setItem('rp.' + key, JSON.stringify(value)); return true; }
      catch (e) { return false; }
    },
    del(key) {
      try { localStorage.removeItem('rp.' + key); } catch (e) { /* ignore */ }
    }
  };

  /* ---------- geo ---------- */
  function haversine(a, b) {
    if (!a || !b) return Infinity;
    const dLat = (b.lat - a.lat) * D2R;
    const dLng = (b.lng - a.lng) * D2R;
    const s = Math.sin(dLat / 2) ** 2 +
      Math.cos(a.lat * D2R) * Math.cos(b.lat * D2R) * Math.sin(dLng / 2) ** 2;
    return 2 * R * Math.asin(Math.min(1, Math.sqrt(s)));
  }

  function bearing(a, b) {
    const y = Math.sin((b.lng - a.lng) * D2R) * Math.cos(b.lat * D2R);
    const x = Math.cos(a.lat * D2R) * Math.sin(b.lat * D2R) -
      Math.sin(a.lat * D2R) * Math.cos(b.lat * D2R) * Math.cos((b.lng - a.lng) * D2R);
    return (Math.atan2(y, x) / D2R + 360) % 360;
  }

  function toLocal(p, ref) {
    return {
      x: (p.lng - ref.lng) * D2R * R * Math.cos(ref.lat * D2R),
      y: (p.lat - ref.lat) * D2R * R
    };
  }

  function fromLocal(xy, ref) {
    return {
      lat: ref.lat + xy.y / (R * D2R),
      lng: ref.lng + xy.x / (R * D2R * Math.cos(ref.lat * D2R))
    };
  }

  function projectOnSegment(p, a, b) {
    const A = toLocal(a, a);
    const P = toLocal(p, a);
    const B = toLocal(b, a);
    const dx = B.x - A.x, dy = B.y - A.y;
    const len2 = dx * dx + dy * dy;
    let t = len2 > 0 ? ((P.x - A.x) * dx + (P.y - A.y) * dy) / len2 : 0;
    t = clamp(t, 0, 1);
    const px = A.x + dx * t, py = A.y + dy * t;
    return {
      dist: Math.hypot(P.x - px, P.y - py),
      t,
      point: fromLocal({ x: px, y: py }, a),
      segLen: Math.sqrt(len2)
    };
  }

  function polylineCum(coords) {
    const cum = new Array(coords.length);
    cum[0] = 0;
    for (let i = 1; i < coords.length; i++) {
      cum[i] = cum[i - 1] + haversine(coords[i - 1], coords[i]);
    }
    return cum;
  }

  function nearestOnPath(coords, p) {
    if (!coords || !coords.length) return { dist: Infinity, along: 0, point: p, segIndex: 0, bearing: 0, total: 0 };
    if (coords.length === 1) return { dist: haversine(p, coords[0]), along: 0, point: coords[0], segIndex: 0, bearing: 0, total: 0 };
    let best = { dist: Infinity, along: 0, point: coords[0], segIndex: 0, bearing: 0 };
    let along = 0;
    for (let i = 0; i < coords.length - 1; i++) {
      const a = coords[i], b = coords[i + 1];
      const pr = projectOnSegment(p, a, b);
      if (pr.dist < best.dist) {
        best = {
          dist: pr.dist,
          along: along + pr.segLen * pr.t,
          point: pr.point,
          segIndex: i,
          bearing: bearing(a, b)
        };
      }
      along += pr.segLen;
    }
    best.total = along;
    return best;
  }

  function pointAtDistance(coords, cum, d) {
    if (!coords || !coords.length) return null;
    const total = cum[cum.length - 1];
    if (coords.length === 1) return { lat: coords[0].lat, lng: coords[0].lng, bearing: 0 };
    if (d <= 0) return { lat: coords[0].lat, lng: coords[0].lng, bearing: bearing(coords[0], coords[1]) };
    if (d >= total) {
      const n = coords.length;
      return { lat: coords[n - 1].lat, lng: coords[n - 1].lng, bearing: bearing(coords[n - 2], coords[n - 1]) };
    }
    let lo = 0, hi = cum.length - 1;
    while (lo < hi - 1) {
      const mid = (lo + hi) >> 1;
      if (cum[mid] <= d) lo = mid; else hi = mid;
    }
    const seg = cum[hi] - cum[lo] || 1;
    const t = (d - cum[lo]) / seg;
    const a = coords[lo], b = coords[hi];
    return {
      lat: lerp(a.lat, b.lat, t),
      lng: lerp(a.lng, b.lng, t),
      bearing: bearing(a, b)
    };
  }

  function makeBumps(coords, opts = {}) {
    if (!coords || coords.length < 2) return [];
    const cum = polylineCum(coords);
    const total = cum[cum.length - 1];
    const rnd = seededRandom(opts.seed || 20261124);
    const spacing = opts.spacing || 190;
    const bumps = [];
    let s = (opts.start || 70) + rnd() * 50;
    let guard = 0;
    while (s < total - 45 && guard++ < 400) {
      const type = rnd() < 0.63 ? 'pothole' : 'hump';
      const r = rnd();
      const severity = r < 0.55 ? 'low' : r < 0.87 ? 'medium' : 'high';
      const base = severity === 'high' ? 13.4 : severity === 'medium' ? 8.7 : 5.3;
      const p = pointAtDistance(coords, cum, s);
      bumps.push({
        s,
        lat: p.lat,
        lng: p.lng,
        type,
        severity,
        amp: base * (0.9 + rnd() * 0.32)
      });
      s += spacing * (0.72 + rnd() * 0.7);
    }
    return bumps;
  }

  /* ---------- formatting ---------- */
  const UNITS = { metric: { speed: 'km/h', dist: 'm' }, imperial: { speed: 'mph', dist: 'ft' } };
  const speedUnit = (units) => (units === 'imperial' ? 'mph' : 'km/h');
  const speedValue = (mps, units) => Math.max(0, Math.round((mps || 0) * (units === 'imperial' ? 2.23694 : 3.6)));

  function fmtDist(m, units = 'metric') {
    if (m == null || !isFinite(m)) return '—';
    if (units === 'imperial') {
      const ft = m * 3.28084;
      if (ft < 1000) return `${Math.round(ft / 10) * 10} ft`;
      const mi = ft / 5280;
      return `${mi < 10 ? mi.toFixed(1) : Math.round(mi)} mi`;
    }
    if (m < 1000) return `${Math.round(m / 10) * 10} m`;
    const km = m / 1000;
    return `${km < 10 ? km.toFixed(1) : Math.round(km)} km`;
  }

  function fmtDur(sec) {
    if (sec == null || !isFinite(sec) || sec < 0) return '—';
    if (sec < 60) return `${Math.max(1, Math.round(sec))} sec`;
    if (sec < 3600) return `${Math.round(sec / 60)} min`;
    const h = Math.floor(sec / 3600);
    const m = Math.round((sec % 3600) / 60);
    return `${h} h ${m} min`;
  }

  function timeAgo(ts) {
    const s = Math.max(0, (Date.now() - ts) / 1000);
    if (s < 45) return 'just now';
    if (s < 3600) return `${Math.round(s / 60)} min ago`;
    if (s < 86400) return `${Math.round(s / 3600)} h ago`;
    return new Date(ts).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });
  }

  function clockTime(secFromNow) {
    const d = new Date(Date.now() + (secFromNow || 0) * 1000);
    return d.toLocaleTimeString(undefined, { hour: 'numeric', minute: '2-digit' });
  }

  const compass = (deg) => {
    const dirs = ['north', 'north-east', 'east', 'south-east', 'south', 'south-west', 'west', 'north-west'];
    return dirs[Math.round(((deg % 360) + 360) % 360 / 45) % 8];
  };

  const titleCase = (s) => String(s || '').charAt(0).toUpperCase() + String(s || '').slice(1);

  const escapeHtml = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  function mdLite(s) {
    return escapeHtml(s)
      .replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>')
      .replace(/`([^`]+)`/g, '<code>$1</code>')
      .replace(/\n/g, '<br>');
  }

  /* ---------- misc ---------- */
  function seededRandom(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0; a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function debounce(fn, ms) {
    let t = 0;
    return function (...args) {
      clearTimeout(t);
      t = setTimeout(() => fn.apply(this, args), ms);
    };
  }

  function toast(message, type = 'info', ms = 3400) {
    const stack = document.getElementById('toastStack');
    if (!stack) return;
    while (stack.children.length >= 4) stack.removeChild(stack.firstElementChild);
    const node = document.createElement('div');
    node.className = 'toast ' + type;
    node.innerHTML = mdLite(message);
    stack.appendChild(node);
    setTimeout(() => {
      node.classList.add('out');
      setTimeout(() => node.remove(), 280);
    }, ms);
  }

  function download(filename, text, mime = 'application/json') {
    try {
      const blob = new Blob([text], { type: mime });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = filename;
      document.body.appendChild(a);
      a.click();
      setTimeout(() => { URL.revokeObjectURL(url); a.remove(); }, 1000);
      return true;
    } catch (e) { return false; }
  }

  RP.util = {
    $, $$, clamp, lerp, uid, isNum, storage,
    haversine, bearing, toLocal, fromLocal, projectOnSegment,
    polylineCum, nearestOnPath, pointAtDistance, makeBumps,
    fmtDist, fmtDur, fmtSpeed: speedValue, speedUnit, speedValue,
    timeAgo, clockTime, compass, titleCase,
    escapeHtml, mdLite, seededRandom, debounce, toast, download, UNITS
  };
})();
