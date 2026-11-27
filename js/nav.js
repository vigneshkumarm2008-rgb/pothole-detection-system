/* RoadPulse — map, routing, turn-by-turn guidance, hazard proximity alerts, radar */
(function () {
  'use strict';
  const RP = window.RP;
  const U = RP.util;

  const DEMO_CENTER = { lat: 12.9716, lng: 77.5946 };
  const DEMO_ROUTE = [
    { lat: 12.97530, lng: 77.60110 },
    { lat: 12.97605, lng: 77.60430 },
    { lat: 12.97600, lng: 77.60780 },
    { lat: 12.97560, lng: 77.61120 },
    { lat: 12.97440, lng: 77.61440 },
    { lat: 12.97260, lng: 77.61720 },
    { lat: 12.97030, lng: 77.61920 },
    { lat: 12.96760, lng: 77.61900 },
    { lat: 12.96480, lng: 77.61720 },
    { lat: 12.96230, lng: 77.61450 },
    { lat: 12.96010, lng: 77.61140 },
    { lat: 12.95800, lng: 77.60760 },
    { lat: 12.95620, lng: 77.60360 },
    { lat: 12.95520, lng: 77.59920 },
    { lat: 12.95720, lng: 77.59520 },
    { lat: 12.96020, lng: 77.59240 },
    { lat: 12.96360, lng: 77.59110 },
    { lat: 12.96680, lng: 77.59250 },
    { lat: 12.96950, lng: 77.59500 },
    { lat: 12.97140, lng: 77.59760 },
    { lat: 12.97280, lng: 77.59460 },
    { lat: 12.97490, lng: 77.59280 },
    { lat: 12.97680, lng: 77.59450 },
    { lat: 12.97800, lng: 77.59720 },
    { lat: 12.97750, lng: 77.59960 },
    { lat: 12.97530, lng: 77.60110 }
  ];
  const DEMO_MANEUVER_DEFS = [
    { idx: 3, text: 'Turn right onto Trinity Circle', icon: 'arrow-right' },
    { idx: 6, text: 'Keep left onto Ulsoor Road', icon: 'arrow-up' },
    { idx: 10, text: 'Turn left onto Kensington Road', icon: 'arrow-left' },
    { idx: 13, text: 'Turn left onto Richmond Road', icon: 'arrow-left' },
    { idx: 16, text: 'Turn right onto Residency Road', icon: 'arrow-right' },
    { idx: 19, text: 'Turn left onto Brigade Road', icon: 'arrow-left' },
    { idx: 22, text: 'Turn right onto Kasturba Road', icon: 'arrow-right' },
    { idx: 24, text: 'Continue onto MG Road', icon: 'arrow-up' }
  ];

  let opts = {};
  let map = null, ready = false;
  let route = null, routeGroup = null, hazardLayer = null, carMarker = null;
  let hazardMarkers = new Map();
  let pose = null, lastPose = null;
  let follow = true;
  let radar = false, radarRaf = 0, lastRadarDraw = 0;
  let gpsWatch = null;
  let lastGuidanceAt = 0, lastCenterAt = 0;
  let guidanceState = null;
  let offRouteAt = 0;
  const maneuverStage = new Map();
  const hazardStage = new Map();
  let lastAnnounced = { text: '', at: 0 };

  /* ------------------------------------------------------------------ */
  function init(options) {
    opts = options || {};
    if (window.L) {
      map = L.map('map', {
        zoomControl: false,
        attributionControl: true,
        preferCanvas: true
      }).setView([DEMO_CENTER.lat, DEMO_CENTER.lng], 14);
      /* Esri's dark canvas needs no API key; CARTO now watermarks keyless tiles. */
      const esri = 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/';
      const base = L.tileLayer(esri + 'World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}', {
        maxNativeZoom: 16,
        maxZoom: 19,
        attribution: 'Tiles &copy; Esri &mdash; Esri, HERE, Garmin, &copy; OpenStreetMap contributors'
      }).addTo(map);
      const labels = L.tileLayer(esri + 'World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}', {
        maxNativeZoom: 16,
        maxZoom: 19
      }).addTo(map);

      /* If Esri is blocked, fall back to keyless OSM tiles darkened in CSS. */
      let tileErrors = 0;
      const osmFallback = () => {
        if (map.hasLayer(base)) {
          map.removeLayer(base);
          map.removeLayer(labels);
        }
        if (!map._osmFallback) {
          map._osmFallback = L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
            maxZoom: 19,
            attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          }).addTo(map);
          map.getContainer().classList.add('tiles-light');
        }
      };
      const onTileError = () => {
        if (map._osmFallback) return;
        tileErrors += 1;
        if (tileErrors >= 5) osmFallback();
      };
      base.on('tileerror', onTileError);
      labels.on('tileerror', onTileError);
      hazardLayer = L.layerGroup().addTo(map);
      map.on('dragstart', () => setFollow(false));
      map.on('moveend', U.debounce(refreshHazards, 240));
      map.on('popupopen', (e) => {
        const node = e.popup.getElement();
        const btn = node && node.querySelector('[data-del]');
        if (btn) {
          btn.addEventListener('click', () => {
            RP.Hazards.remove(btn.getAttribute('data-del'));
            map.closePopup();
            refreshHazards();
            opts.onHazardsChanged && opts.onHazardsChanged();
          });
        }
      });
      ready = true;
    } else {
      setRadar(true);
      if (opts.onStatus) opts.onStatus({ map: false });
    }
    const banner = document.getElementById('alertBanner');
    if (banner) {
      banner.addEventListener('click', () => {
        if (banner.dataset.hazardId) focusHazard(banner.dataset.hazardId);
      });
    }
    setFollow(true);
  }

  /* ------------------------------------------------------------------ */
  function setPose(p) {
    if (!p || !isFinite(p.lat) || !isFinite(p.lng)) return;
    const now = Date.now();
    const prev = pose;
    let heading = p.heading;
    if (heading == null || !isFinite(heading) || heading < 0) {
      heading = prev && U.haversine(prev, p) > 3 ? U.bearing(prev, p) : (prev ? prev.heading : 0);
    }
    let speed = p.speed;
    if (speed == null || !isFinite(speed)) {
      if (prev) {
        const d = U.haversine(prev, p);
        const dt = Math.max(0.25, (now - (prev.ts || now)) / 1000);
        speed = d / dt;
      } else {
        speed = 0;
      }
    }
    pose = {
      lat: +p.lat,
      lng: +p.lng,
      heading: ((heading % 360) + 360) % 360,
      speed: U.clamp(speed, 0, 90),
      accuracy: isFinite(p.accuracy) ? p.accuracy : null,
      gps: !!p.gps,
      sim: !!p.sim,
      ts: now
    };
    lastPose = prev;

    updateCar();

    if (ready && follow && now - lastCenterAt > 350) {
      lastCenterAt = now;
      const c = map.getCenter();
      if (c.distanceTo(L.latLng(pose.lat, pose.lng)) > 14) {
        map.panTo([pose.lat, pose.lng], { animate: false });
      }
    }

    if (route) guidanceTick();
    else liveHazardTick();
    if (radar) drawRadar();
    if (opts.onPose) opts.onPose(pose);
  }

  function updateCar() {
    if (!ready || !pose) return;
    if (!carMarker) {
      const icon = L.divIcon({
        className: 'car-wrap',
        html: '<div class="car-marker"><div class="car-halo"></div><div class="car-arrow"></div></div>',
        iconSize: [46, 46],
        iconAnchor: [23, 23]
      });
      carMarker = L.marker([pose.lat, pose.lng], {
        icon, interactive: false, keyboard: false, zIndexOffset: 1200
      }).addTo(map);
    } else {
      carMarker.setLatLng([pose.lat, pose.lng]);
    }
    const node = carMarker.getElement();
    if (node) {
      const inner = node.querySelector('.car-marker');
      if (inner) inner.style.setProperty('--h', pose.heading.toFixed(0) + 'deg');
    }
  }

  /* ------------------------------------------------------------------ */
  function buildRoute(coords, maneuvers, dest, source, distance, duration) {
    const cum = U.polylineCum(coords);
    const total = cum[cum.length - 1];
    const list = (maneuvers || []).slice().sort((a, b) => a.along - b.along);
    return {
      id: U.uid('rt'),
      coords, cum, total,
      distance: distance || total,
      duration: duration || total / 11,
      maneuvers: list,
      dest, source
    };
  }

  function setRoute(r) {
    if (!r || !r.coords || r.coords.length < 2) return;
    route = r;
    guidanceState = null;
    maneuverStage.clear();
    hazardStage.clear();
    offRouteAt = 0;
    lastGuidanceAt = 0;
    drawRoute();
    const hud = document.getElementById('hudNav');
    if (hud) hud.hidden = false;
    updateNavHud(null, 0, false);
    if (opts.onRoute) opts.onRoute(route);
    if (pose) guidanceTick(true);
    refreshHazards();
  }

  function drawRoute() {
    if (!ready || !route) return;
    if (routeGroup) map.removeLayer(routeGroup);
    const latlngs = route.coords.map((p) => [p.lat, p.lng]);
    if (route.source === 'demo') latlngs.push(latlngs[0]);
    routeGroup = L.layerGroup();
    L.polyline(latlngs, { color: '#22d3ee', weight: 11, opacity: .14, lineCap: 'round', interactive: false }).addTo(routeGroup);
    L.polyline(latlngs, { color: '#67e8f9', weight: 4.5, opacity: .95, lineCap: 'round', interactive: false }).addTo(routeGroup);
    L.polyline(latlngs, { color: '#03121a', weight: 1.4, opacity: .55, dashArray: '1 9', lineCap: 'round', interactive: false }).addTo(routeGroup);
    routeGroup.addTo(map);
    const bounds = L.latLngBounds(latlngs);
    map.fitBounds(bounds, {
      paddingTopLeft: [36, 96],
      paddingBottomRight: [78, 130],
      maxZoom: 16,
      animate: true
    });
    setTimeout(refreshHazards, 450);
  }

  function clearRoute() {
    route = null;
    guidanceState = null;
    maneuverStage.clear();
    hazardStage.clear();
    if (ready && routeGroup) { map.removeLayer(routeGroup); routeGroup = null; }
    const hud = document.getElementById('hudNav');
    if (hud) hud.hidden = true;
    hideAlert();
    if (opts.onRoute) opts.onRoute(null);
  }

  function nextManeuver(along) {
    if (!route) return null;
    for (const m of route.maneuvers) {
      if (m.along > along + 6) return m;
    }
    return route.maneuvers[route.maneuvers.length - 1] || null;
  }

  function guidanceTick(force) {
    if (!route || !pose) return;
    const now = performance.now();
    if (!force && now - lastGuidanceAt < 180) return;
    lastGuidanceAt = now;

    const near = U.nearestOnPath(route.coords, pose);
    pose.along = near.along;
    pose.offRoute = near.dist;

    if (near.dist > 55) {
      updateNavHud(null, 0, true);
      guidanceState = { offRoute: true, remaining: Math.max(0, route.distance - near.along) };
      if (!offRouteAt) {
        offRouteAt = Date.now();
        announce('You are off the route. Tap search to pick a destination again.', 'warn');
      }
      hideAlert();
      return;
    }
    offRouteAt = 0;

    const m = nextManeuver(near.along);
    const dist = m ? Math.max(0, m.along - near.along) : 0;
    const remaining = Math.max(0, route.distance - near.along);
    const etaSec = remaining / Math.max(4, pose.speed || 4);
    updateNavHud(m, dist, false);
    guidanceState = {
      offRoute: false,
      maneuver: m,
      distToManeuver: dist,
      remaining,
      etaSec,
      dest: route.dest
    };
    if (m) announceManeuver(m, dist);
    updateHazardAlert(near);
  }

  function updateNavHud(m, dist, off) {
    const distEl = document.getElementById('maneuverDist');
    const streetEl = document.getElementById('maneuverStreet');
    const metaEl = document.getElementById('maneuverMeta');
    const iconEl = document.getElementById('maneuverIcon');
    if (!distEl || !route) return;
    const units = opts.getUnits ? opts.getUnits() : 'metric';

    if (off) {
      distEl.textContent = 'Off route';
      streetEl.textContent = 'Return to the highlighted route';
      metaEl.textContent = 'Tap search to reroute';
      if (iconEl) iconEl.innerHTML = '<svg class="ic"><use href="#i-warn"/></svg>';
      return;
    }
    if (!pose) {
      distEl.textContent = U.fmtDist(route.distance, units);
      streetEl.textContent = route.dest ? route.dest.label : 'Route ready';
      metaEl.textContent = U.fmtDur(route.duration) + ' · route ready';
      if (iconEl) iconEl.innerHTML = '<svg class="ic"><use href="#i-flag"/></svg>';
      return;
    }
    if (!m) {
      distEl.textContent = 'Arriving';
      streetEl.textContent = route.dest ? route.dest.label : 'Destination';
      metaEl.textContent = 'You are almost there';
      if (iconEl) iconEl.innerHTML = '<svg class="ic"><use href="#i-flag"/></svg>';
      return;
    }
    const gs = guidanceState || {};
    distEl.textContent = m.type === 'arrive' ? 'Arrive' : U.fmtDist(dist, units);
    streetEl.textContent = m.text;
    const eta = gs.etaSec != null ? gs.etaSec : route.duration;
    metaEl.textContent = `${U.fmtDist(gs.remaining != null ? gs.remaining : route.distance, units)} left · ${U.fmtDur(eta)} · ${U.clockTime(eta)}`;
    if (iconEl) iconEl.innerHTML = `<svg class="ic"><use href="#i-${m.icon || 'arrow-up'}"/></svg>`;
  }

  function spokenDist(meters) {
    const units = opts.getUnits ? opts.getUnits() : 'metric';
    const v = meters > 200 ? Math.round(meters / 50) * 50 : meters > 60 ? Math.round(meters / 25) * 25 : Math.round(meters / 10) * 10;
    return U.fmtDist(Math.max(10, v), units);
  }

  function announceManeuver(m, dist) {
    if (!m) return;
    const key = m.along.toFixed(0) + '|' + m.text;
    let stage = maneuverStage.get(key) || 0;
    let nextStage = stage;
    if (m.type === 'arrive') {
      if (dist <= 80 && stage < 1) {
        announce(`Arriving at ${route.dest.label} in ${spokenDist(dist)}.`, 'nav');
        nextStage = 1;
      }
    } else if (dist <= 480 && dist > 170 && stage < 1) {
      announce(`In ${spokenDist(dist)}, ${lowerFirst(m.text)}.`, 'nav');
      nextStage = 1;
    } else if (dist <= 170 && dist > 45 && stage < 2) {
      announce(`In ${spokenDist(dist)}, ${lowerFirst(m.text)}.`, 'nav');
      nextStage = 2;
    } else if (dist <= 45 && stage < 3) {
      announce(`${m.text}, now.`, 'nav');
      nextStage = 3;
    }
    if (nextStage !== stage) maneuverStage.set(key, nextStage);
  }

  function lowerFirst(s) {
    if (!s) return '';
    if (/^[A-Z]{2,}/.test(s)) return s;
    return s.charAt(0).toLowerCase() + s.slice(1);
  }

  function announce(text, kind) {
    const now = Date.now();
    if (lastAnnounced.text === text && now - lastAnnounced.at < 4000) return;
    lastAnnounced = { text, at: now };
    if (opts.onAnnounce) opts.onAnnounce(text, kind || 'nav');
  }

  /* ------------------------------------------------------------------ */
  function updateHazardAlert(near) {
    const list = RP.Hazards.nearby(pose, 230);
    let best = null;
    for (const item of list) {
      const h = item.hazard;
      const pr = U.nearestOnPath(route.coords, h);
      if (pr.dist > 17) continue;
      const d = pr.along - near.along;
      if (d < 4 || d > 165) continue;
      if (!best || d < best.d) best = { h, d };
    }
    if (!best) { hideAlert(); return; }

    showAlert(best.h, best.d);

    const fresh = best.h.ts && Date.now() - best.h.ts < 3000;
    if (fresh) return;
    const stage = hazardStage.get(best.h.id) || 0;
    if (best.d <= 135 && stage < 1) {
      announce(`${U.titleCase(best.h.type)} ahead in ${spokenDist(best.d)}, ${best.h.severity} severity.`, 'hazard');
      hazardStage.set(best.h.id, 1);
    } else if (best.d <= 55 && stage < 2 && best.h.severity === 'high') {
      announce(`${U.titleCase(best.h.type)} ${spokenDist(best.d)} ahead. Slow down.`, 'hazard');
      hazardStage.set(best.h.id, 2);
    }
  }

  function showAlert(h, d) {
    const banner = document.getElementById('alertBanner');
    if (!banner) return;
    const units = opts.getUnits ? opts.getUnits() : 'metric';
    banner.hidden = false;
    banner.dataset.sev = h.severity;
    banner.dataset.hazardId = h.id;
    const title = document.getElementById('alertTitle');
    const sub = document.getElementById('alertSub');
    const dist = document.getElementById('alertDist');
    const icon = document.getElementById('alertIcon');
    if (title) title.textContent = U.titleCase(h.type) + ' ahead';
    if (sub) sub.textContent = `${U.titleCase(h.severity)} severity · ${sourceLabel(h.source)}`;
    if (dist) dist.textContent = d < 8 ? 'Here' : U.fmtDist(d, units);
    if (icon) icon.innerHTML = `<svg class="ic"><use href="#i-${h.type}"/></svg>`;
  }

  function hideAlert() {
    const banner = document.getElementById('alertBanner');
    if (banner) banner.hidden = true;
  }

  /* Live mode without a route: warn about logged hazards that are ahead in the
     direction of travel, using bearing rather than route projection. */
  let lastLiveHazardAt = 0;
  function liveHazardTick() {
    if (!pose) return;
    const now = performance.now();
    if (now - lastLiveHazardAt < 450) return;
    lastLiveHazardAt = now;
    if (!pose.speed || pose.speed < 1.4) { hideAlert(); return; }
    let best = null;
    for (const item of RP.Hazards.nearby(pose, 240)) {
      const h = item.hazard;
      const brg = U.bearing(pose, h);
      const diff = Math.abs(((brg - pose.heading + 540) % 360) - 180);
      if (diff > 62) continue;
      if (item.distance < 6) continue;
      if (!best || item.distance < best.d) best = { h, d: item.distance };
    }
    if (!best) { hideAlert(); return; }
    showAlert(best.h, best.d);
    const stage = hazardStage.get(best.h.id) || 0;
    if (best.d <= 140 && stage < 1) {
      announce(`${U.titleCase(best.h.type)} ahead in ${spokenDist(best.d)}, ${best.h.severity} severity.`, 'hazard');
      hazardStage.set(best.h.id, 1);
    } else if (best.d <= 55 && stage < 2 && best.h.severity === 'high') {
      announce(`${U.titleCase(best.h.type)} ${spokenDist(best.d)} ahead. Slow down.`, 'hazard');
      hazardStage.set(best.h.id, 2);
    }
  }

  function sourceLabel(src) {
    if (src === 'demo') return 'demo data';
    if (src === 'manual') return 'reported by you';
    if (src === 'camera') return 'vision';
    return 'detected on road';
  }

  function focusHazard(id) {
    const h = RP.Hazards.get(id);
    if (!h || !ready) return;
    map.flyTo([h.lat, h.lng], Math.max(16, map.getZoom()), { duration: .8 });
    const marker = hazardMarkers.get(id);
    if (marker) setTimeout(() => marker.openPopup(), 650);
  }

  /* ------------------------------------------------------------------ */
  function refreshHazards() {
    if (!ready || !hazardLayer) return;
    hazardLayer.clearLayers();
    hazardMarkers.clear();
    const list = RP.Hazards.all();
    if (!list.length) return;
    const bounds = map.getBounds().pad(0.35);
    let shown = 0;
    for (const h of list) {
      if (shown >= 400) break;
      if (!bounds.contains([h.lat, h.lng])) continue;
      const fresh = Date.now() - h.ts < 5000;
      const icon = L.divIcon({
        className: 'hz-wrap',
        html: `<div class="hz ${h.severity} ${h.type}${fresh ? ' fresh' : ''}"></div>`,
        iconSize: [22, 22],
        iconAnchor: [11, 11]
      });
      const marker = L.marker([h.lat, h.lng], { icon });
      marker.bindPopup(popupHtml(h), { className: 'rp-popup', maxWidth: 250, closeButton: true });
      marker.addTo(hazardLayer);
      hazardMarkers.set(h.id, marker);
      shown++;
    }
  }

  function popupHtml(h) {
    const conf = Math.round((h.confidence || 0) * 100);
    const peak = isFinite(h.peak) ? ` · ${(+h.peak).toFixed(1)} m/s²` : '';
    return `<div class="rp-popup">
      <b>${U.titleCase(h.type)} · ${U.titleCase(h.severity)}</b>
      <div class="pop-meta">${U.timeAgo(h.ts)} · ${h.hits || 1} detection${(h.hits || 1) > 1 ? 's' : ''} · ${conf}% confidence${peak}</div>
      <div class="pop-row"><span class="tag">${sourceLabel(h.source)}</span><button class="pop-del" data-del="${h.id}">Delete</button></div>
    </div>`;
  }

  /* ------------------------------------------------------------------ */
  function setFollow(v) {
    follow = !!v;
    const btn = document.getElementById('btnFollow');
    if (btn) btn.classList.toggle('active', follow);
    if (follow && pose && ready) map.panTo([pose.lat, pose.lng], { animate: true, duration: .4 });
  }

  function locate() {
    setFollow(true);
    if (!navigator.geolocation) {
      if (opts.onStatus) opts.onStatus({ gps: 'unsupported' });
      return;
    }
    if (!gpsWatch) startGeo();
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const p = {
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          speed: pos.coords.speed,
          heading: pos.coords.heading,
          accuracy: pos.coords.accuracy,
          gps: true
        };
        setPose(p);
        if (ready) map.flyTo([p.lat, p.lng], 16, { duration: .8 });
        if (opts.onStatus) opts.onStatus({ gps: 'on', accuracy: pos.coords.accuracy });
      },
      (err) => {
        if (opts.onStatus) opts.onStatus({ gps: 'error', message: err.message });
      },
      { enableHighAccuracy: true, timeout: 14000, maximumAge: 2000 }
    );
  }

  function startGeo() {
    if (!navigator.geolocation) {
      if (opts.onStatus) opts.onStatus({ gps: 'unsupported' });
      return false;
    }
    stopGeo();
    if (opts.onStatus) opts.onStatus({ gps: 'waiting' });
    gpsWatch = navigator.geolocation.watchPosition(
      (pos) => {
        setPose({
          lat: pos.coords.latitude,
          lng: pos.coords.longitude,
          speed: pos.coords.speed,
          heading: pos.coords.heading,
          accuracy: pos.coords.accuracy,
          gps: true
        });
        if (opts.onStatus) opts.onStatus({ gps: 'on', accuracy: pos.coords.accuracy });
      },
      (err) => {
        if (opts.onStatus) opts.onStatus({ gps: 'error', message: err.message });
      },
      { enableHighAccuracy: true, maximumAge: 1000, timeout: 20000 }
    );
    return true;
  }

  function stopGeo() {
    if (gpsWatch != null && navigator.geolocation) navigator.geolocation.clearWatch(gpsWatch);
    gpsWatch = null;
  }
  /* ------------------------------------------------------------------ */
  const geocodeCache = new Map();

  function fetchJson(url, ms = 13000, options = {}) {
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), ms);
    return fetch(url, Object.assign({}, options, { signal: ctrl.signal }))
      .then((r) => {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .finally(() => clearTimeout(timer));
  }

  async function searchPlaces(q) {
    const query = String(q || '').trim();
    if (query.length < 2) return [];
    const key = 's:' + query.toLowerCase();
    if (geocodeCache.has(key)) return geocodeCache.get(key);
    const url = 'https://nominatim.openstreetmap.org/search?format=jsonv2&limit=5&addressdetails=1&q=' + encodeURIComponent(query);
    try {
      const data = await fetchJson(url, 11000, { headers: { Accept: 'application/json' } });
      const out = (Array.isArray(data) ? data : []).map((d) => ({
        lat: +d.lat,
        lng: +d.lon,
        label: d.name || (d.display_name || '').split(',')[0] || query,
        sub: (d.display_name || '').split(',').slice(1, 4).join(',').trim()
      })).filter((d) => isFinite(d.lat) && isFinite(d.lng));
      geocodeCache.set(key, out);
      return out;
    } catch (err) {
      return [];
    }
  }

  async function geocode(q) {
    const query = String(q || '').trim();
    const m = query.match(/^(-?\d{1,2}(?:\.\d+)?)\s*,\s*(-?\d{1,3}(?:\.\d+)?)$/);
    if (m) {
      const a = +m[1], b = +m[2];
      if (Math.abs(a) <= 90 && Math.abs(b) <= 180) {
        return { lat: a, lng: b, label: a.toFixed(4) + ', ' + b.toFixed(4) };
      }
    }
    const list = await searchPlaces(query);
    if (!list.length) return null;
    return { lat: list[0].lat, lng: list[0].lng, label: list[0].label };
  }

  async function routeTo(query) {
    const preset = query && typeof query === 'object' && isFinite(query.lat) && isFinite(query.lng) ? query : null;
    const q = preset ? String(preset.label || 'destination').trim() : String(query || '').trim();
    if (!q) return null;
    if (opts.onStatus) opts.onStatus({ routing: true, message: 'Finding ' + q + '…' });
    const place = preset
      ? { lat: +preset.lat, lng: +preset.lng, label: preset.label || 'Destination' }
      : await geocode(q);
    if (!place) {
      if (opts.onStatus) opts.onStatus({ error: 'Could not find “' + q + '”. Check the spelling or your connection.' });
      return null;
    }
    const from = pose || DEMO_CENTER;
    const url = 'https://router.project-osrm.org/route/v1/driving/' +
      from.lng.toFixed(6) + ',' + from.lat.toFixed(6) + ';' +
      place.lng.toFixed(6) + ',' + place.lat.toFixed(6) +
      '?overview=full&geometries=geojson&steps=true&alternatives=false';
    try {
      const data = await fetchJson(url, 17000);
      if (!data || !data.routes || !data.routes.length) throw new Error('no route found');
      const r = data.routes[0];
      if (!r.geometry || !r.geometry.coordinates || r.geometry.coordinates.length < 2) throw new Error('bad geometry');
      const coords = r.geometry.coordinates.map(([lng, lat]) => ({ lat, lng }));
      const maneuvers = parseSteps((r.legs && r.legs[0] && r.legs[0].steps) || [], place.label);
      const built = buildRoute(coords, maneuvers, place, 'osrm', r.distance, r.duration);
      setRoute(built);
      if (opts.onStatus) opts.onStatus({ routing: false, routed: true });
      return built;
    } catch (err) {
      if (opts.onStatus) opts.onStatus({ routing: false, error: 'Routing failed — ' + (err.message || 'network error') });
      return null;
    }
  }

  function parseSteps(steps, destLabel) {
    const out = [];
    let along = 0;
    steps.forEach((s, i) => {
      const man = s.maneuver || {};
      const type = man.type || 'continue';
      const mod = man.modifier || '';
      const name = s.name || '';
      const loc = man.location;
      const last = i === steps.length - 1;
      out.push({
        along,
        text: maneuverText(type, mod, name, man.exit, destLabel, last),
        icon: maneuverIcon(type, mod),
        type,
        lat: loc ? loc[1] : null,
        lng: loc ? loc[0] : null,
        distance: s.distance || 0
      });
      along += s.distance || 0;
    });
    return out;
  }

  function turnWord(mod) {
    if (!mod) return 'Turn';
    if (mod.indexOf('slight') >= 0) return 'Bear';
    if (mod.indexOf('sharp') >= 0) return 'Turn sharply';
    return 'Turn';
  }

  function dirWord(mod) {
    if (!mod) return 'ahead';
    if (mod.indexOf('left') >= 0) return 'left';
    if (mod.indexOf('right') >= 0) return 'right';
    return 'ahead';
  }

  function maneuverText(type, mod, name, exit, destLabel) {
    const on = name ? ' onto ' + name : '';
    switch (type) {
      case 'depart':
        return name ? 'Head ' + (mod || 'ahead') + ' on ' + name : 'Start your route';
      case 'arrive':
        return 'Arrive at ' + destLabel;
      case 'turn':
        if (mod === 'uturn') return 'Make a U-turn';
        if (!mod) return 'Continue' + on;
        return turnWord(mod) + ' ' + dirWord(mod) + on;
      case 'roundabout':
      case 'rotary':
        return 'At the roundabout, take exit ' + (exit || 1) + on;
      case 'merge':
        return 'Merge ' + dirWord(mod) + on;
      case 'fork':
        return 'Keep ' + dirWord(mod) + on;
      case 'end of road':
        return 'Turn ' + dirWord(mod) + on;
      case 'new name':
        return 'Continue' + on;
      case 'continue':
        return 'Continue' + on;
      case 'ramp':
        return 'Take the ramp' + on;
      case 'exit':
        return 'Take exit ' + (exit || '') + on;
      default:
        return 'Continue' + on;
    }
  }

  function maneuverIcon(type, mod) {
    if (type === 'arrive') return 'flag';
    if (type === 'roundabout' || type === 'rotary') return 'roundabout';
    if (mod === 'uturn') return 'arrow-left';
    if (mod && mod.indexOf('left') >= 0) return 'arrow-left';
    if (mod && mod.indexOf('right') >= 0) return 'arrow-right';
    return 'arrow-up';
  }

  /* ------------------------------------------------------------------ */
  /* Demo geometry is scaled toward its own centroid so the loop is ~5 km. */
  function demoCoords() {
    const n = DEMO_ROUTE.length || 1;
    const c = DEMO_ROUTE.reduce((a, p) => ({ lat: a.lat + p.lat / n, lng: a.lng + p.lng / n }), { lat: 0, lng: 0 });
    const k = 0.53;
    return DEMO_ROUTE.map((p) => ({
      lat: c.lat + (p.lat - c.lat) * k,
      lng: c.lng + (p.lng - c.lng) * k
    }));
  }

  function startDemo() {
    const coords = demoCoords();
    const cum = U.polylineCum(coords);
    const total = cum[cum.length - 1];
    const maneuvers = [{
      along: 0, text: 'Continue on MG Road', icon: 'arrow-up', type: 'depart',
      lat: coords[0].lat, lng: coords[0].lng
    }];
    DEMO_MANEUVER_DEFS.forEach((d) => {
      const p = coords[d.idx];
      maneuvers.push({
        along: cum[d.idx], text: d.text, icon: d.icon, type: 'turn',
        lat: p.lat, lng: p.lng
      });
    });
    maneuvers.push({
      along: Math.max(0, total - 15), text: 'Continue onto MG Road', icon: 'arrow-up', type: 'turn',
      lat: coords[0].lat, lng: coords[0].lng
    });
    const r = buildRoute(coords, maneuvers, {
      lat: coords[0].lat, lng: coords[0].lng, label: 'MG Road loop, Bengaluru'
    }, 'demo', total, total / 11);
    setRoute(r);
    return r;
  }

  /* ------------------------------------------------------------------ */
  function radarProjector() {
    const ref = pose || DEMO_CENTER;
    const heading = pose ? pose.heading * Math.PI / 180 : 0;
    const cos = Math.cos(heading), sin = Math.sin(heading);
    return { ref, cos, sin, heading };
  }

  function drawRadar() {
    const canvas = document.getElementById('radar');
    if (!canvas || !radar) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 20 || rect.height < 20) return;
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const W = Math.round(rect.width * dpr), H = Math.round(rect.height * dpr);
    if (canvas.width !== W || canvas.height !== H) {
      canvas.width = W;
      canvas.height = H;
    }
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = rect.width, h = rect.height;
    ctx.clearRect(0, 0, w, h);

    const bg = ctx.createRadialGradient(w / 2, h * 0.55, 0, w / 2, h * 0.55, Math.max(w, h) * 0.8);
    bg.addColorStop(0, '#0c1a29');
    bg.addColorStop(.55, '#071019');
    bg.addColorStop(1, '#04080e');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    const cx = w / 2, cy = h * 0.55;
    const R = Math.max(40, Math.min(w * 0.42, h * 0.42));
    const range = 500;
    const TAU = Math.PI * 2;

    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, R, 0, TAU);
    ctx.clip();

    ctx.strokeStyle = 'rgba(34,211,238,.14)';
    ctx.lineWidth = 1;
    for (let i = 1; i <= 4; i++) {
      ctx.beginPath();
      ctx.arc(cx, cy, R * i / 4, 0, TAU);
      ctx.stroke();
    }
    ctx.strokeStyle = 'rgba(34,211,238,.06)';
    for (let i = 0; i < 12; i++) {
      const a = i * Math.PI / 6;
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(a) * R * 0.14, cy + Math.sin(a) * R * 0.14);
      ctx.lineTo(cx + Math.cos(a) * R, cy + Math.sin(a) * R);
      ctx.stroke();
    }

    const sweep = (performance.now() / 1000 % 4) / 4 * TAU;
    if (typeof ctx.createConicGradient === 'function') {
      const grad = ctx.createConicGradient(sweep, cx, cy);
      grad.addColorStop(0, 'rgba(34,211,238,.2)');
      grad.addColorStop(.09, 'rgba(34,211,238,.015)');
      grad.addColorStop(1, 'rgba(34,211,238,0)');
      ctx.fillStyle = grad;
      ctx.beginPath();
      ctx.arc(cx, cy, R, 0, TAU);
      ctx.fill();
    }

    const pr = radarProjector();
    const project = (lat, lng) => {
      const dx = (lng - pr.ref.lng) * 111320 * Math.cos(pr.ref.lat * Math.PI / 180);
      const dy = (lat - pr.ref.lat) * 110540;
      return {
        x: cx + (dx * pr.cos - dy * pr.sin) / range * R,
        y: cy - (dx * pr.sin + dy * pr.cos) / range * R,
        d: Math.hypot(dx, dy)
      };
    };

    if (route && route.coords.length > 1) {
      ctx.beginPath();
      route.coords.forEach((p, i) => {
        const q = project(p.lat, p.lng);
        if (i === 0) ctx.moveTo(q.x, q.y); else ctx.lineTo(q.x, q.y);
      });
      if (route.source === 'demo') {
        const q = project(route.coords[0].lat, route.coords[0].lng);
        ctx.lineTo(q.x, q.y);
      }
      ctx.strokeStyle = 'rgba(103,232,249,.55)';
      ctx.lineWidth = 2.4;
      ctx.lineJoin = 'round';
      ctx.stroke();
    }

    const hazards = RP.Hazards.nearby(pr.ref, 650);
    const pulse = (Math.sin(performance.now() / 380) + 1) / 2;
    for (const item of hazards) {
      const h = item.hazard;
      const q = project(h.lat, h.lng);
      if (q.d > range * 1.28) continue;
      const col = h.severity === 'high' ? '#fb7185' : h.severity === 'medium' ? '#fbbf24' : '#a3e635';
      ctx.beginPath();
      ctx.arc(q.x, q.y, 3.4, 0, TAU);
      ctx.fillStyle = col;
      ctx.shadowColor = col;
      ctx.shadowBlur = 8;
      ctx.fill();
      ctx.shadowBlur = 0;
      if (h.severity === 'high') {
        ctx.beginPath();
        ctx.arc(q.x, q.y, 6 + pulse * 5, 0, TAU);
        ctx.strokeStyle = 'rgba(251,113,133,' + (0.5 - pulse * 0.3).toFixed(2) + ')';
        ctx.lineWidth = 1.2;
        ctx.stroke();
      }
    }

    ctx.restore();

    ctx.fillStyle = 'rgba(232,238,251,.45)';
    ctx.font = '600 9px Inter, sans-serif';
    ctx.textAlign = 'center';
    ctx.fillText('AHEAD', cx, cy - R - 8);
    for (let i = 1; i <= 4; i++) {
      ctx.fillStyle = 'rgba(139,155,181,.55)';
      ctx.textAlign = 'left';
      ctx.fillText(Math.round(range * i / 4) + ' m', cx + 7, cy - R * i / 4 + 10);
    }

    ctx.beginPath();
    ctx.moveTo(cx, cy - 9);
    ctx.lineTo(cx + 6.5, cy + 7);
    ctx.lineTo(cx, cy + 3);
    ctx.lineTo(cx - 6.5, cy + 7);
    ctx.closePath();
    ctx.fillStyle = '#67e8f9';
    ctx.shadowColor = '#22d3ee';
    ctx.shadowBlur = 14;
    ctx.fill();
    ctx.shadowBlur = 0;

    ctx.fillStyle = 'rgba(139,155,181,.8)';
    ctx.font = '600 10px Inter, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText(pose ? 'HDG ' + Math.round(pose.heading) + '°' : 'NO GPS FIX', 14, 22);
    ctx.textAlign = 'right';
    ctx.fillText('RADAR · ' + (pose ? Math.round(pose.speed * 3.6) + ' km/h' : 'demo centre'), w - 14, 22);

    if (!pose) {
      ctx.fillStyle = 'rgba(232,238,251,.85)';
      ctx.font = '600 13px Inter, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('Waiting for a position fix…', cx, cy + R + 26);
    }
  }

  function radarLoop(now) {
    if (!radar) { radarRaf = 0; return; }
    if (now - lastRadarDraw > 33) {
      lastRadarDraw = now;
      drawRadar();
    }
    radarRaf = requestAnimationFrame(radarLoop);
  }

  function setRadar(force) {
    radar = force == null ? !radar : !!force;
    const shell = document.getElementById('mapShell');
    const btn = document.getElementById('btnRadar');
    if (shell) shell.classList.toggle('radar-on', radar);
    if (btn) btn.classList.toggle('active', radar);
    if (radar) {
      drawRadar();
      if (!radarRaf) radarRaf = requestAnimationFrame(radarLoop);
    } else {
      if (radarRaf) cancelAnimationFrame(radarRaf);
      radarRaf = 0;
      if (ready) setTimeout(() => map.invalidateSize(), 60);
    }
  }

  function invalidate() {
    if (ready && map) setTimeout(() => map.invalidateSize(), 80);
  }

  function getGuidance() {
    return guidanceState ? Object.assign({}, guidanceState) : null;
  }

  function getRouteSummary() {
    if (!route) return null;
    const gs = guidanceState || {};
    return {
      dest: route.dest ? route.dest.label : 'Destination',
      distance: route.distance,
      remaining: gs.remaining != null ? gs.remaining : route.distance,
      etaSec: gs.etaSec != null ? gs.etaSec : route.duration,
      next: gs.maneuver ? gs.maneuver.text : null,
      nextIn: gs.distToManeuver != null ? gs.distToManeuver : null,
      offRoute: !!gs.offRoute,
      source: route.source
    };
  }

  function getNearby(radius) {
    return pose ? RP.Hazards.nearby(pose, radius) : [];
  }

  function mapCenter() {
    if (ready && map) { const c = map.getCenter(); return { lat: c.lat, lng: c.lng }; }
    return pose || DEMO_CENTER;
  }

  RP.Nav = {
    init,
    setPose,
    getPose: () => pose,
    routeTo,
    searchPlaces,
    startDemo,
    clearRoute,
    getRoute: () => route,
    getGuidance,
    getRouteSummary,
    getNearby,
    startGeo,
    stopGeo,
    locate,
    setFollow,
    isFollowing: () => follow,
    setRadar,
    isRadar: () => radar,
    refreshHazards,
    focusHazard,
    invalidate,
    mapCenter,
    DEMO_CENTER,
    DEMO_ROUTE
  };
})();
