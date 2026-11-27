/* RoadPulse — hazard store (localStorage) */
(function () {
  'use strict';
  const RP = window.RP;
  const U = RP.util;
  const KEY = 'hazards.v1';
  const MAX = 1200;
  const TYPES = { pothole: 1, hump: 1 };
  const SEVS = { low: 1, medium: 1, high: 1 };

  let items = [];
  const subs = new Set();

  function valid(h) {
    return h && typeof h === 'object' &&
      TYPES[h.type] && isFinite(h.lat) && isFinite(h.lng);
  }

  function normalize(h) {
    return {
      id: h.id || U.uid('hz'),
      type: h.type,
      lat: +h.lat,
      lng: +h.lng,
      severity: SEVS[h.severity] ? h.severity : 'medium',
      confidence: isFinite(h.confidence) ? U.clamp(h.confidence, 0.05, 1) : 0.7,
      peak: isFinite(h.peak) ? h.peak : null,
      speed: isFinite(h.speed) ? h.speed : null,
      source: h.source || 'sensor',
      ts: isFinite(h.ts) ? h.ts : Date.now(),
      lastSeen: isFinite(h.lastSeen) ? h.lastSeen : (isFinite(h.ts) ? h.ts : Date.now()),
      hits: isFinite(h.hits) ? h.hits : 1,
      note: typeof h.note === 'string' ? h.note.slice(0, 240) : ''
    };
  }

  function load() {
    const raw = U.storage.get(KEY, []);
    items = Array.isArray(raw) ? raw.filter(valid).map(normalize).slice(-MAX) : [];
  }

  function save() {
    U.storage.set(KEY, items.slice(-MAX));
  }

  function emit() {
    subs.forEach((fn) => { try { fn(items); } catch (e) { console.warn(e); } });
  }

  function add(data) {
    if (!valid(data)) return null;
    const h = normalize({ ...data, id: data.id || U.uid('hz'), ts: data.ts || Date.now() });
    items.push(h);
    if (items.length > MAX) items = items.slice(-MAX);
    save(); emit();
    return h;
  }

  function update(id, patch) {
    const h = items.find((x) => x.id === id);
    if (!h) return null;
    Object.assign(h, patch);
    save(); emit();
    return h;
  }

  function remove(id) {
    const i = items.findIndex((h) => h.id === id);
    if (i < 0) return false;
    items.splice(i, 1);
    save(); emit();
    return true;
  }

  function clearAll() {
    items = [];
    save(); emit();
  }

  function clearSource(source) {
    const before = items.length;
    items = items.filter((h) => h.source !== source);
    save(); emit();
    return before - items.length;
  }

  function all() { return items.slice(); }
  function get(id) { return items.find((h) => h.id === id) || null; }

  function nearest(p, radius = Infinity, type = null) {
    if (!p) return null;
    let best = null, bestD = Infinity;
    for (const h of items) {
      if (type && h.type !== type) continue;
      const d = U.haversine(p, h);
      if (d <= radius && d < bestD) { bestD = d; best = h; }
    }
    return best ? { hazard: best, distance: bestD } : null;
  }

  function nearby(p, radius = 400, type = null) {
    if (!p) return [];
    const out = [];
    for (const h of items) {
      if (type && h.type !== type) continue;
      const d = U.haversine(p, h);
      if (d <= radius) out.push({ hazard: h, distance: d });
    }
    out.sort((a, b) => a.distance - b.distance);
    return out;
  }

  function stats() {
    const start = new Date();
    start.setHours(0, 0, 0, 0);
    const s = { total: items.length, pothole: 0, hump: 0, low: 0, medium: 0, high: 0, today: 0 };
    for (const h of items) {
      s[h.type]++;
      s[h.severity]++;
      if (h.ts >= start.getTime()) s.today++;
    }
    return s;
  }

  function toGeoJSON() {
    return {
      type: 'FeatureCollection',
      properties: {
        generator: 'RoadPulse',
        generated: new Date().toISOString(),
        count: items.length
      },
      features: items.map((h) => ({
        type: 'Feature',
        geometry: { type: 'Point', coordinates: [+h.lng.toFixed(6), +h.lat.toFixed(6)] },
        properties: {
          id: h.id,
          type: h.type,
          severity: h.severity,
          confidence: h.confidence,
          peak: h.peak,
          speed: h.speed,
          source: h.source,
          detected_at: new Date(h.ts).toISOString(),
          hits: h.hits
        }
      }))
    };
  }

  function onChange(fn) {
    subs.add(fn);
    return () => subs.delete(fn);
  }

  load();

  RP.Hazards = {
    load, save, add, update, remove, clearAll, clearSource, all, get,
    nearest, nearby, stats, toGeoJSON, onChange
  };
})();
