/* RoadPulse — application glue, HUD, trip stats, settings, onboarding */
(function () {
  'use strict';
  const RP = window.RP;
  const U = RP.util;
  const $ = U.$;
  const $$ = U.$$;

  const DEFAULT_AI = {
    enabled: false,
    baseUrl: 'https://api.openai.com/v1',
    model: 'gpt-4o-mini',
    key: ''
  };

  let settings = loadSettings();
  let detector = null;
  let searchToken = 0;
  let lastHudAt = 0;
  let lastSignalAt = 0;
  let shockTimer = 0;

  const state = {
    mode: 'idle',
    tab: 'copilot',
    filter: 'all',
    gps: 'off',
    muted: !!settings.muted,
    lastHazard: null,
    tele: null,
    motion: { state: 'idle', rate: 0 },
    trip: newTrip(),
    camStream: null,
    visionTimer: 0,
    busy: false
  };

  function newTrip() {
    return {
      distance: 0,
      startedAt: 0,
      endedAt: 0,
      simSeconds: 0,
      sim: false,
      maxSpeed: 0,
      detected: 0,
      sev: { low: 0, medium: 0, high: 0 },
      lastPose: null
    };
  }

  function tripSeconds(t) {
    if (t.sim) return Math.max(0, t.simSeconds || 0);
    return t.startedAt ? Math.max(0, ((t.endedAt || Date.now()) - t.startedAt) / 1000) : 0;
  }

  function loadSettings() {
    const s = U.storage.get('settings.v1', {}) || {};
    const ai = s.ai || {};
    return {
      units: s.units === 'imperial' ? 'imperial' : 'metric',
      voice: s.voice !== false,
      tts: s.tts !== false,
      sensitivity: U.clamp(+s.sensitivity || 1, 0.5, 2),
      muted: !!s.muted,
      onboarded: !!s.onboarded,
      ai: {
        enabled: !!ai.enabled,
        baseUrl: ai.baseUrl || DEFAULT_AI.baseUrl,
        model: ai.model || DEFAULT_AI.model,
        key: ai.key || ''
      }
    };
  }

  function persistSettings() {
    U.storage.set('settings.v1', settings);
  }

  /* ------------------------------------------------------------------ */
  function onDetected(ev) {
    const pose = RP.Nav.getPose();
    if (!pose) return;
    const h = addHazard({
      type: ev.type,
      severity: ev.severity,
      confidence: ev.confidence,
      peak: ev.peak,
      speed: ev.speed,
      lat: pose.lat,
      lng: pose.lng,
      source: ev.source === 'sim' ? 'demo' : 'sensor'
    });
    if (!h) return;

    state.trip.detected++;
    state.trip.sev[ev.severity] = (state.trip.sev[ev.severity] || 0) + 1;
    state.lastHazard = {
      type: ev.type,
      severity: ev.severity,
      peak: ev.peak,
      confidence: ev.confidence,
      speedKmh: U.speedValue(ev.speed, settings.units),
      ts: Date.now()
    };

    RP.Assistant.alert(
      '**' + U.titleCase(ev.type) + ' detected** · ' + ev.severity + ' · ' +
      (+ev.peak).toFixed(1) + ' m/s² at ' + U.speedValue(ev.speed, settings.units) + ' ' + U.speedUnit(settings.units) + '.',
      ev.severity
    );
    flashShock();
    updateTrip();
    if (state.tab === 'trip') drawSignal();
  }

  function higherSeverity(a, b) {
    const rank = { low: 1, medium: 2, high: 3 };
    return (rank[b] || 0) > (rank[a] || 0) ? b : a;
  }

  function addHazard(data) {
    const lat = +data.lat, lng = +data.lng;
    if (!isFinite(lat) || !isFinite(lng)) return null;
    const near = RP.Hazards.nearest({ lat, lng }, 24, data.type);
    if (near) {
      const h = near.hazard;
      return RP.Hazards.update(h.id, {
        hits: (h.hits || 1) + 1,
        lastSeen: Date.now(),
        ts: Date.now(),
        severity: higherSeverity(h.severity, data.severity || 'low'),
        confidence: Math.max(h.confidence || 0, data.confidence || 0),
        peak: Math.max(h.peak || 0, data.peak || 0)
      });
    }
    return RP.Hazards.add(data);
  }

  /* ------------------------------------------------------------------ */
  function onPose(p) {
    const now = performance.now();
    if (now - lastHudAt > 90) {
      lastHudAt = now;
      const kmh = U.speedValue(p.speed, settings.units);
      const speedEl = $('#speedVal');
      if (speedEl) speedEl.textContent = kmh;
      const bar = $('#speedBar');
      if (bar) bar.style.width = U.clamp(kmh / 120 * 100, 2, 100) + '%';
      const tripEl = $('#tripDist');
      if (tripEl) tripEl.textContent = U.fmtDist(state.trip.distance, settings.units);
      const modeEl = $('#speedMode');
      if (modeEl) modeEl.textContent = state.mode === 'demo' ? 'DEMO ×2.2' : state.mode === 'live' ? 'LIVE' : 'IDLE';
    }

    if (state.trip.lastPose) {
      const d = U.haversine(state.trip.lastPose, p);
      if (d > 1 && d < 250) {
        state.trip.distance += d;
        if (p.sim && p.speed > 2) state.trip.simSeconds += d / p.speed;
      }
    }
    state.trip.lastPose = { lat: p.lat, lng: p.lng, ts: Date.now() };
    const kmh = U.speedValue(p.speed, settings.units);
    if (kmh > state.trip.maxSpeed) state.trip.maxSpeed = kmh;
    if (state.mode !== 'idle') {
      if (!state.trip.startedAt) state.trip.startedAt = Date.now();
      state.trip.endedAt = 0;
    }
    state.gps = p.gps ? 'on' : p.sim ? 'sim' : 'off';
    updatePills();
    if (state.tab === 'trip' && now - lastSignalAt > 400) {
      lastSignalAt = now;
      drawSignal();
    }
  }

  /* ------------------------------------------------------------------ */
  function onTelemetry(t) {
    state.tele = t;
    state.motion.rate = t.rate;
    const now = performance.now();
    if (now - lastHudAt > 90) {
      lastHudAt = now;
      const vert = $('#vertG');
      if (vert) vert.textContent = (t.vert / 9.81).toFixed(2);
      const road = $('#roadState');
      if (road) {
        const ratio = Math.abs(t.vert) / Math.max(1, t.thr);
        if (ratio > 1) { road.textContent = 'bump'; road.className = 'bad'; }
        else if (ratio > 0.45) { road.textContent = 'rough'; road.className = 'warn'; }
        else { road.textContent = 'smooth'; road.className = 'good'; }
      }
      const peak = $('#signalPeak');
      if (peak) peak.textContent = 'peak ' + t.peak.toFixed(1) + ' m/s²';
      const tag = $('#signalTag');
      if (tag) {
        tag.textContent = t.rate ? t.rate + ' Hz' : (state.mode === 'demo' ? 'demo' : 'idle');
        tag.className = 'tag ' + (state.mode === 'demo' ? 'sim' : state.mode === 'live' ? 'on' : '');
      }
    }
    if (state.tab === 'trip') drawSignal();
  }

  function drawSignal() {
    if (state.tab !== 'trip' || !detector) return;
    const canvas = $('#signalCanvas');
    if (!canvas) return;
    const rect = canvas.getBoundingClientRect();
    if (rect.width < 30 || rect.height < 30) return;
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

    const sig = detector.getSignal();
    const samples = sig.samples || [];
    const mid = h / 2;
    const maxAbs = Math.max(8, (sig.peak || 0) * 1.25, (sig.thr || 2.5) * 2.2);
    const scale = (h * 0.42) / maxAbs;

    ctx.strokeStyle = 'rgba(148,163,184,.12)';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(0, mid); ctx.lineTo(w, mid); ctx.stroke();

    const thrY = (sig.thr || 2.5) * scale;
    ctx.setLineDash([3, 4]);
    ctx.strokeStyle = 'rgba(251,191,36,.3)';
    ctx.beginPath(); ctx.moveTo(0, mid - thrY); ctx.lineTo(w, mid - thrY); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(0, mid + thrY); ctx.lineTo(w, mid + thrY); ctx.stroke();
    ctx.setLineDash([]);

    if (samples.length > 1) {
      const stepX = w / (samples.length - 1);
      ctx.beginPath();
      for (let i = 0; i < samples.length; i++) {
        const y = U.clamp(mid - samples[i] * scale, 2, h - 2);
        if (i === 0) ctx.moveTo(0, y); else ctx.lineTo(i * stepX, y);
      }
      ctx.strokeStyle = '#67e8f9';
      ctx.lineWidth = 1.6;
      ctx.shadowColor = 'rgba(34,211,238,.65)';
      ctx.shadowBlur = 7;
      ctx.stroke();
      ctx.shadowBlur = 0;

      ctx.lineTo(w, mid);
      ctx.lineTo(0, mid);
      ctx.closePath();
      const fill = ctx.createLinearGradient(0, 0, 0, h);
      fill.addColorStop(0, 'rgba(34,211,238,.20)');
      fill.addColorStop(.5, 'rgba(34,211,238,.05)');
      fill.addColorStop(1, 'rgba(34,211,238,0)');
      ctx.fillStyle = fill;
      ctx.fill();
    } else {
      ctx.fillStyle = 'rgba(139,155,181,.55)';
      ctx.font = '10px Inter, sans-serif';
      ctx.textAlign = 'center';
      ctx.fillText('waiting for samples…', w / 2, mid - 8);
    }

    ctx.fillStyle = 'rgba(139,155,181,.5)';
    ctx.font = '8.5px Inter, sans-serif';
    ctx.textAlign = 'left';
    ctx.fillText('+' + maxAbs.toFixed(0) + ' m/s²', 6, 11);
    ctx.textAlign = 'right';
    ctx.fillText('±' + (sig.thr || 2.5).toFixed(1) + ' threshold', w - 6, 11);
  }

  /* ------------------------------------------------------------------ */
  async function navigateTo(place, resolved) {
    const q = String(place || '').trim();
    if (!q) return;
    U.toast('Routing to ' + q + '…', 'info', 2400);
    const r = await RP.Nav.routeTo(resolved && resolved.lat != null ? resolved : q);
    if (!r) return;

    if (state.mode === 'demo') {
      const bumps = U.makeBumps(r.coords, { seed: Math.round(r.distance) || 77, spacing: 210 });
      detector.startSim(r.coords, bumps, (p) => RP.Nav.setPose(p), { timeScale: 2.4 });
      RP.Nav.setFollow(true);
    } else if (state.mode === 'idle') {
      U.toast('Route preview only. Start live or the demo drive to follow it.', 'info', 4200);
    }

    RP.Assistant.say(
      'Route ready to **' + r.dest.label + '** — ' + U.fmtDist(r.distance, settings.units) +
      ', about ' + U.fmtDur(r.duration) + '.' +
      (state.mode === 'demo' ? ' The demo car is following it now.' : state.mode === 'idle' ? ' Start live or demo to follow it.' : ''),
      { speak: true }
    );
    updateModeUi();
  }

  function onRoute(route) {
    const hud = $('#hudNav');
    if (hud) hud.hidden = !route;
    if (!route) hideAlert();
  }

  function stopRoute() {
    RP.Nav.clearRoute();
    U.toast('Route ended.', 'info');
  }

  /* ------------------------------------------------------------------ */
  function startDemo() {
    hideOnboarding(true);
    stopAll(true, true);
    state.mode = 'demo';
    state.trip = newTrip();
    state.trip.sim = true;
    state.trip.startedAt = Date.now();
    state.lastHazard = null;
    updateTrip();

    const route = RP.Nav.startDemo();
    if (!route) {
      state.mode = 'idle';
      updateModeUi();
      U.toast('Could not start the demo drive.', 'error');
      return;
    }
    const bumps = U.makeBumps(route.coords, { seed: 20261124, spacing: 195 });
    const added = seedDemoHazards(bumps);
    detector.startSim(route.coords, bumps, (p) => RP.Nav.setPose(p), { timeScale: 2.2 });
    RP.Nav.setFollow(true);
    updateModeUi();
    updatePills();
    RP.Assistant.say(
      'Demo drive running around MG Road — a ' + U.fmtDist(route.distance, settings.units) +
      ' loop with ' + bumps.length + ' simulated road features.' +
      (added ? ' Loaded ' + added + ' demo hazards on the map.' : ''),
      { speak: true }
    );
  }

  function seedDemoHazards(bumps) {
    let added = 0;
    const base = Date.now() - 5 * 3600 * 1000;
    bumps.forEach((b, i) => {
      if (RP.Hazards.nearest({ lat: b.lat, lng: b.lng }, 20, b.type)) return;
      RP.Hazards.add({
        type: b.type,
        lat: b.lat,
        lng: b.lng,
        severity: b.severity,
        confidence: 0.82,
        peak: +b.amp.toFixed(1),
        source: 'demo',
        ts: base + i * 60000
      });
      added++;
    });
    return added;
  }

  async function startLive() {
    hideOnboarding(true);
    if (!window.isSecureContext) {
      U.toast('Live sensors need HTTPS or localhost. The demo drive works everywhere.', 'warn', 6000);
    }
    stopAll(true, false);
    state.mode = 'live';
    state.trip = newTrip();
    state.trip.startedAt = Date.now();
    updateTrip();

    RP.Nav.startGeo();
    const ok = await detector.startMotion();
    if (!ok) {
      state.mode = 'idle';
      updateModeUi();
      updatePills();
      U.toast('Motion sensor unavailable. Try the demo drive.', 'warn', 5200);
      RP.Assistant.say('I could not access the motion sensor. Use the demo drive to see detection in action.', { speak: false });
      return;
    }
    updateModeUi();
    updatePills();
    RP.Assistant.say(
      'Live mode on. Mount the phone firmly, allow location, and drive. I will log potholes and humps, then warn you about known ones ahead.',
      { speak: true }
    );
  }

  function stopAll(silent, keepRoute) {
    if (detector) detector.stopAll(true);
    RP.Nav.stopGeo();
    stopCam();
    if (!keepRoute) RP.Nav.clearRoute();
    state.mode = 'idle';
    state.motion.state = 'idle';
    state.motion.rate = 0;
    if (state.trip.startedAt && !state.trip.endedAt) state.trip.endedAt = Date.now();
    onDetectorStatus({ state: 'idle' });
    updateModeUi();
    updatePills();
    updateTrip();
    if (!silent) U.toast('Session stopped.', 'info');
  }

  /* ------------------------------------------------------------------ */
  function reportAt(type, source) {
    const pose = RP.Nav.getPose() || RP.Nav.mapCenter();
    if (!pose) return null;
    const h = addHazard({
      type,
      lat: pose.lat,
      lng: pose.lng,
      severity: 'medium',
      confidence: source === 'manual' ? 0.62 : 0.72,
      source: source || 'manual'
    });
    if (h) {
      U.toast(U.titleCase(type) + ' logged at this spot.', 'good');
      updateCount();
    }
    return h;
  }

  function exportHazards() {
    const geo = RP.Hazards.toGeoJSON();
    if (!geo.features.length) {
      U.toast('No hazards to export yet.', 'warn');
      return;
    }
    const d = new Date();
    const stamp = d.getFullYear() + String(d.getMonth() + 1).padStart(2, '0') + String(d.getDate()).padStart(2, '0');
    U.download('roadpulse-hazards-' + stamp + '.geojson', JSON.stringify(geo, null, 2));
    U.toast('Exported ' + geo.features.length + ' hazards as GeoJSON.', 'good');
  }

  function clearHazards(scope) {
    if (scope === 'demo') {
      const n = RP.Hazards.clearSource('demo');
      U.toast('Removed ' + n + ' demo hazards.', 'info');
      return n;
    }
    const n = RP.Hazards.all().length;
    RP.Hazards.clearAll();
    state.trip.sev = { low: 0, medium: 0, high: 0 };
    updateTrip();
    U.toast('All hazards deleted.', 'info');
    return n;
  }

  function setSensitivity(delta) {
    const v = U.clamp(Math.round((settings.sensitivity + delta) * 10) / 10, 0.5, 2);
    settings.sensitivity = v;
    persistSettings();
    applySettings();
    return v;
  }

  function setMuted(m) {
    state.muted = !!m;
    settings.muted = state.muted;
    persistSettings();
    RP.Assistant.setMuted(state.muted);
    updateMuteButton();
    if (state.muted) U.toast('Voice muted.', 'info', 1800);
  }

  function updateMuteButton() {
    const btn = $('#btnMute');
    if (!btn) return;
    btn.innerHTML = '<svg class="ic"><use href="#i-' + (state.muted ? 'mute' : 'volume') + '"/></svg>';
    btn.setAttribute('aria-pressed', state.muted ? 'true' : 'false');
    btn.title = state.muted ? 'Unmute voice' : 'Mute voice';
  }

  /* ------------------------------------------------------------------ */
  async function toggleDashcam() {
    if (state.camStream) { stopCam(); return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      U.toast('Camera is not available in this browser.', 'warn');
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: 'environment' } },
        audio: false
      });
      state.camStream = stream;
      const video = $('#cam');
      const box = $('#dashcam');
      if (video) {
        video.srcObject = stream;
        try { await video.play(); } catch (e) { /* autoplay may be blocked */ }
      }
      if (box) box.hidden = false;
      clearInterval(state.visionTimer);
      state.visionTimer = setInterval(analyzeFrame, 500);
    } catch (err) {
      U.toast('Camera unavailable: ' + (err.message || 'permission denied'), 'warn', 4800);
    }
  }

  function stopCam() {
    clearInterval(state.visionTimer);
    state.visionTimer = 0;
    if (state.camStream) {
      try { state.camStream.getTracks().forEach((t) => t.stop()); } catch (e) { /* ignore */ }
    }
    state.camStream = null;
    const box = $('#dashcam');
    if (box) box.hidden = true;
    const video = $('#cam');
    if (video) video.srcObject = null;
  }

  function analyzeFrame() {
    const video = $('#cam');
    if (!video || !video.videoWidth) return;
    const w = 80, h = 60;
    const c = document.createElement('canvas');
    c.width = w; c.height = h;
    const ctx = c.getContext('2d', { willReadFrequently: true });
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, w, h);
    let data;
    try { data = ctx.getImageData(0, 0, w, h).data; } catch (e) { return; }
    const lum = new Float32Array(w * h);
    for (let i = 0; i < lum.length; i++) {
      lum[i] = data[i * 4] * 0.299 + data[i * 4 + 1] * 0.587 + data[i * 4 + 2] * 0.114;
    }
    let sum = 0, n = 0;
    for (let y = 1; y < h - 1; y++) {
      for (let x = 1; x < w - 1; x++) {
        const i = y * w + x;
        const gx = lum[i + 1] - lum[i - 1];
        const gy = lum[i + w] - lum[i - w];
        sum += Math.hypot(gx, gy);
        n++;
      }
    }
    const rough = U.clamp((sum / Math.max(1, n)) * 2.2, 0, 100);
    const val = $('#roughVal');
    const bar = $('#roughBar');
    if (val) val.textContent = Math.round(rough);
    if (bar) bar.style.width = rough.toFixed(0) + '%';
  }

  function flashShock() {
    const shell = $('#mapShell');
    if (!shell) return;
    shell.classList.remove('shock');
    void shell.offsetWidth;
    shell.classList.add('shock');
    clearTimeout(shockTimer);
    shockTimer = setTimeout(() => shell.classList.remove('shock'), 520);
  }

  /* ------------------------------------------------------------------ */
  function bigDistance(m) {
    if (settings.units === 'imperial') {
      const ft = m * 3.28084;
      if (ft < 1000) return { v: String(Math.round(ft / 10) * 10), u: 'ft' };
      const mi = m / 1609.344;
      return { v: mi.toFixed(2), u: 'mi' };
    }
    const km = m / 1000;
    return { v: km < 0.01 ? '0.0' : km.toFixed(2), u: 'km' };
  }

  function setHtml(sel, html) {
    const el = $(sel);
    if (el) el.innerHTML = html;
  }

  function updateTrip() {
    const t = state.trip;
    const elapsed = tripSeconds(t);
    const avg = elapsed > 2 ? t.distance / elapsed : 0;
    const dist = bigDistance(t.distance);
    setHtml('#statDist', dist.v + '<small>' + dist.u + '</small>');
    if (elapsed < 60) {
      setHtml('#statTime', Math.round(elapsed) + '<small>sec</small>');
    } else if (elapsed >= 3600) {
      setHtml('#statTime', Math.floor(elapsed / 3600) + '<small>h</small> ' + Math.round((elapsed % 3600) / 60) + '<small>m</small>');
    } else {
      setHtml('#statTime', Math.round(elapsed / 60) + '<small>min</small>');
    }
    setHtml('#statAvg', U.speedValue(avg, settings.units) + '<small>' + U.speedUnit(settings.units) + '</small>');
    setHtml('#statMax', Math.round(t.maxSpeed) + '<small>' + U.speedUnit(settings.units) + '</small>');
    const haz = $('#statHaz');
    if (haz) haz.textContent = t.detected;
    const score = Math.max(20, Math.round(100 - (t.sev.high * 6 + t.sev.medium * 3 + t.sev.low * 1.5)));
    const sc = $('#statScore');
    if (sc) {
      sc.textContent = score;
      sc.className = 'score' + (score < 55 ? ' bad' : score < 80 ? ' warn' : '');
    }
    const tripEl = $('#tripDist');
    if (tripEl) tripEl.textContent = U.fmtDist(t.distance, settings.units);
  }

  function updatePills() {
    const gps = $('#pillGps');
    if (gps) {
      gps.classList.toggle('on', state.gps === 'on' || state.gps === 'sim');
      gps.classList.toggle('warn', state.gps === 'waiting' || state.gps === 'error');
      gps.title = 'GPS: ' + state.gps;
    }
    const sen = $('#pillSensors');
    if (sen) {
      const on = state.motion.state === 'motion' || state.motion.state === 'sim';
      sen.classList.toggle('on', on);
      sen.classList.toggle('warn', ['nosignal', 'denied', 'unsupported', 'linear'].indexOf(state.motion.state) >= 0);
      sen.title = 'Sensors: ' + state.motion.state;
    }
    const ai = $('#pillAi');
    if (ai) {
      const on = !!(settings.ai.enabled && settings.ai.baseUrl);
      ai.classList.toggle('on', on);
      ai.title = on ? 'Saarthi: local + cloud model' : 'Saarthi: local commands only';
    }
  }

  function updateModeUi() {
    const modeEl = $('#speedMode');
    if (modeEl) modeEl.textContent = state.mode === 'demo' ? 'DEMO ×2.2' : state.mode === 'live' ? 'LIVE' : 'IDLE';
    const badge = $('#mapBadge');
    if (badge) badge.textContent = state.mode === 'demo' ? 'DEMO MAP · BENGALURU' : state.mode === 'live' ? 'LIVE MAP' : 'ROADPULSE MAP';
    const startBtn = $('#btnStartLive');
    if (startBtn) startBtn.classList.toggle('active', state.mode === 'live');
    const stopBtn = $('#btnStopLive');
    if (stopBtn) stopBtn.classList.toggle('active', state.mode === 'idle');
  }

  function onDetectorStatus(s) {
    state.motion.state = s.state;
    if (s.rate) state.motion.rate = s.rate;
    updatePills();

    const labels = {
      motion: 'live', sim: 'simulated', idle: 'off', denied: 'denied',
      unsupported: 'unsupported', nosignal: 'no signal', linear: 'linear'
    };
    const tag = $('#motionStatus');
    if (tag) {
      tag.textContent = labels[s.state] || s.state;
      tag.className = 'tag ' + (s.state === 'motion' ? 'on' : s.state === 'sim' ? 'sim' : (s.state === 'denied' || s.state === 'unsupported') ? 'bad' : 'warn');
    }
    const hint = $('#motionHint');
    if (hint) {
      if (s.state === 'motion') hint.textContent = 'Sensors streaming' + (s.rate ? ' at ' + s.rate + ' Hz' : '') + '. Mount the phone firmly and keep it still.';
      else if (s.state === 'sim') hint.textContent = 'Demo simulator is driving the detector — live mode uses your phone accelerometer.';
      else if (s.state === 'denied') hint.textContent = 'Motion permission was denied. Allow it in browser settings, or use the demo drive.';
      else if (s.state === 'unsupported') hint.textContent = 'This device does not expose motion data. Use the demo drive instead.';
      else if (s.state === 'nosignal') hint.textContent = 'No motion events arriving. On a desktop, use the demo drive.';
      else if (s.state === 'linear') hint.textContent = 'Using linear acceleration. Keep the phone flat for best results.';
      else hint.textContent = 'Mount the phone firmly and keep it still. Detection reads vertical acceleration spikes and classifies potholes vs humps.';
    }
    if (s.state === 'denied') U.toast('Motion permission denied. Demo mode still works.', 'warn', 5200);
    if (s.state === 'nosignal') U.toast('No motion data from this device. Try the demo drive.', 'warn', 5200);
    if (s.state === 'unsupported') U.toast('Motion sensors are not available here. Try the demo drive.', 'warn', 5200);
  }

  function onNavStatus(s) {
    if (s.gps) {
      state.gps = s.gps;
      updatePills();
      if (s.gps === 'error') U.toast('Location unavailable: ' + (s.message || 'permission denied'), 'warn', 5200);
      if (s.gps === 'unsupported') U.toast('Geolocation is not supported in this browser.', 'warn');
    }
    if (s.routing && s.message) U.toast(s.message, 'info', 2200);
    if (s.error) {
      U.toast(s.error, 'error', 5200);
      RP.Assistant.say('I could not finish that route. ' + s.error, { speak: false });
    }
    if (s.map === false) U.toast('Map tiles unavailable — radar view is on.', 'warn', 5200);
  }

  /* ------------------------------------------------------------------ */
  function bindUI() {
    $$('.tab').forEach((btn) => {
      btn.addEventListener('click', () => setTab(btn.getAttribute('data-tab')));
    });

    const demoBtns = ['#btnDemo', '#btnDemo2', '#btnOnboardDemo'];
    demoBtns.forEach((sel) => {
      const b = $(sel);
      if (b) b.addEventListener('click', startDemo);
    });
    const liveBtns = ['#btnOnboardLive', '#btnStartLive'];
    liveBtns.forEach((sel) => {
      const b = $(sel);
      if (b) b.addEventListener('click', startLive);
    });

    const stopLive = $('#btnStopLive');
    if (stopLive) stopLive.addEventListener('click', () => stopAll(false, false));
    const stopRouteBtn = $('#btnStopRoute');
    if (stopRouteBtn) stopRouteBtn.addEventListener('click', stopRoute);
    const skip = $('#btnOnboardSkip');
    if (skip) skip.addEventListener('click', () => hideOnboarding(true));

    const locate = $('#btnLocate');
    if (locate) locate.addEventListener('click', () => RP.Nav.locate());
    const followBtn = $('#btnFollow');
    if (followBtn) followBtn.addEventListener('click', () => RP.Nav.setFollow(!RP.Nav.isFollowing()));
    const radarBtn = $('#btnRadar');
    if (radarBtn) radarBtn.addEventListener('click', () => RP.Nav.setRadar());
    const expand = $('#btnExpand');
    if (expand) {
      expand.addEventListener('click', () => {
        const ws = $('.workspace');
        if (!ws) return;
        ws.classList.toggle('map-focus');
        expand.classList.toggle('active', ws.classList.contains('map-focus'));
        RP.Nav.invalidate();
      });
    }

    const reportBtn = $('#btnReportHere');
    if (reportBtn) {
      reportBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const menu = $('#reportMenu');
        if (menu) menu.hidden = !menu.hidden;
      });
    }
    $$('#reportMenu [data-report]').forEach((b) => {
      b.addEventListener('click', (e) => {
        e.stopPropagation();
        reportAt(b.getAttribute('data-report'), 'manual');
        hideReportMenu();
      });
    });

    const mute = $('#btnMute');
    if (mute) mute.addEventListener('click', () => setMuted(!state.muted));
    const settingsBtn = $('#btnSettings');
    if (settingsBtn) settingsBtn.addEventListener('click', () => openSettings());
    $$('[data-close-settings]').forEach((b) => b.addEventListener('click', closeSettings));
    const saveSettings = $('#btnSaveSettings');
    if (saveSettings) saveSettings.addEventListener('click', closeSettings);

    const camBtn = $('#btnCamToggle');
    if (camBtn) camBtn.addEventListener('click', toggleDashcam);
    const camClose = $('#btnCamClose');
    if (camClose) camClose.addEventListener('click', stopCam);

    const exp1 = $('#btnExport');
    if (exp1) exp1.addEventListener('click', exportHazards);
    const exp2 = $('#btnExport2');
    if (exp2) exp2.addEventListener('click', exportHazards);
    const clearDemo = $('#btnClearDemo');
    if (clearDemo) clearDemo.addEventListener('click', () => clearHazards('demo'));
    const clearAll = $('#btnClearAll');
    if (clearAll) clearAll.addEventListener('click', () => {
      if (!RP.Hazards.all().length) { U.toast('No hazards to delete.', 'info'); return; }
      clearHazards('all');
    });
    const resetTripBtn = $('#btnResetTrip');
    if (resetTripBtn) resetTripBtn.addEventListener('click', () => resetTrip(true));

    $$('#logFilter [data-filter]').forEach((b) => {
      b.addEventListener('click', () => {
        state.filter = b.getAttribute('data-filter');
        $$('#logFilter [data-filter]').forEach((x) => x.classList.toggle('active', x === b));
        renderLog();
      });
    });

    const sens = $('#sensRange');
    if (sens) {
      sens.addEventListener('input', () => {
        settings.sensitivity = U.clamp(+sens.value || 1, 0.5, 2);
        persistSettings();
        applySettings();
      });
    }
    const setSens = $('#setSens');
    if (setSens) {
      setSens.addEventListener('input', () => {
        settings.sensitivity = U.clamp(+setSens.value || 1, 0.5, 2);
        persistSettings();
        applySettings();
      });
    }

    const units = $('#setUnits');
    if (units) units.addEventListener('change', readSettingsForm);
    const voice = $('#setVoice');
    if (voice) voice.addEventListener('change', readSettingsForm);
    const tts = $('#setTts');
    if (tts) tts.addEventListener('change', readSettingsForm);
    const aiEnabled = $('#setAiEnabled');
    if (aiEnabled) aiEnabled.addEventListener('change', readSettingsForm);
    ['#aiBase', '#aiModel', '#aiKey'].forEach((sel) => {
      const el = $(sel);
      if (el) el.addEventListener('change', readSettingsForm);
    });
    const aiTest = $('#btnAiTest');
    if (aiTest) aiTest.addEventListener('click', testAi);

    const searchForm = $('#searchForm');
    if (searchForm) {
      searchForm.addEventListener('submit', (e) => {
        e.preventDefault();
        const q = ($('#searchInput') && $('#searchInput').value.trim()) || '';
        if (!q) return;
        hideSuggest();
        navigateTo(q);
      });
    }
    const searchInput = $('#searchInput');
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        const q = searchInput.value.trim();
        if (q.length < 3) { hideSuggest(); return; }
        queueSearch(q);
      });
      searchInput.addEventListener('focus', () => {
        const q = searchInput.value.trim();
        if (q.length >= 3) queueSearch(q);
      });
    }

    document.addEventListener('click', (e) => {
      if (searchForm && !searchForm.contains(e.target)) hideSuggest();
      if (reportBtn && !reportBtn.contains(e.target) && !($('#reportMenu') && $('#reportMenu').contains(e.target))) hideReportMenu();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        closeSettings();
        hideSuggest();
        hideReportMenu();
      }
      if (e.key === '/' && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement ? document.activeElement.tagName : '')) {
        e.preventDefault();
        setTab('copilot');
        RP.Assistant.focusInput();
      }
    });

    window.addEventListener('resize', U.debounce(() => {
      drawSignal();
      RP.Nav.invalidate();
    }, 200));
  }

  function hideReportMenu() {
    const menu = $('#reportMenu');
    if (menu) menu.hidden = true;
  }

  function hideAlert() {
    const banner = $('#alertBanner');
    if (banner) banner.hidden = true;
  }

  function hideSuggest() {
    const box = $('#searchSuggest');
    if (box) box.hidden = true;
  }

  const queueSearch = U.debounce(async (q) => {
    const token = ++searchToken;
    const list = await RP.Nav.searchPlaces(q);
    if (token !== searchToken) return;
    renderSuggest(list);
  }, 420);

  function renderSuggest(list) {
    const box = $('#searchSuggest');
    if (!box) return;
    if (!list || !list.length) { box.hidden = true; return; }
    box.innerHTML = '';
    list.forEach((p) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.innerHTML = '<svg class="ic"><use href="#i-locate"/></svg><span>' +
        U.escapeHtml(p.label) +
        (p.sub ? '<small>' + U.escapeHtml(p.sub) + '</small>' : '') + '</span>';
      b.addEventListener('click', () => {
        const input = $('#searchInput');
        if (input) input.value = p.label;
        box.hidden = true;
        navigateTo(p.label, p);
      });
      box.appendChild(b);
    });
    box.hidden = false;
  }

  /* ------------------------------------------------------------------ */
  function setTab(tab) {
    state.tab = tab;
    $$('.tab').forEach((b) => {
      const on = b.getAttribute('data-tab') === tab;
      b.classList.toggle('active', on);
      b.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    $$('.tabpane').forEach((p) => {
      const on = p.getAttribute('data-pane') === tab;
      p.classList.toggle('active', on);
      p.hidden = !on;
    });
    if (tab === 'log') renderLog();
    if (tab === 'trip') { updateTrip(); drawSignal(); }
    if (tab === 'copilot') {
      setTimeout(() => {
        const c = $('#chat');
        if (c) c.scrollTop = c.scrollHeight;
      }, 60);
    }
  }

  function openSettings(section) {
    populateSettings();
    const modal = $('#settingsModal');
    if (modal) modal.hidden = false;
    if (section === 'ai') {
      setTimeout(() => {
        const target = $('#setAiEnabled');
        if (target && target.closest('.set-section')) {
          target.closest('.set-section').scrollIntoView({ block: 'start', behavior: 'smooth' });
        }
      }, 100);
    }
  }

  function closeSettings() {
    const modal = $('#settingsModal');
    if (modal) modal.hidden = true;
  }

  function populateSettings() {
    const units = $('#setUnits');
    if (units) units.value = settings.units;
    const voice = $('#setVoice');
    if (voice) voice.checked = settings.voice;
    const tts = $('#setTts');
    if (tts) tts.checked = settings.tts;
    const sens = $('#setSens');
    if (sens) sens.value = settings.sensitivity;
    const sensVal = $('#setSensVal');
    if (sensVal) sensVal.textContent = settings.sensitivity.toFixed(1) + '×';
    const aiEnabled = $('#setAiEnabled');
    if (aiEnabled) aiEnabled.checked = settings.ai.enabled;
    const base = $('#aiBase');
    if (base) base.value = settings.ai.baseUrl;
    const model = $('#aiModel');
    if (model) model.value = settings.ai.model;
    const key = $('#aiKey');
    if (key) key.value = settings.ai.key;
  }

  function readSettingsForm() {
    const units = $('#setUnits');
    if (units) settings.units = units.value === 'imperial' ? 'imperial' : 'metric';
    const voice = $('#setVoice');
    if (voice) settings.voice = voice.checked;
    const tts = $('#setTts');
    if (tts) settings.tts = tts.checked;
    const sens = $('#setSens');
    if (sens) settings.sensitivity = U.clamp(+sens.value || 1, 0.5, 2);
    const aiEnabled = $('#setAiEnabled');
    if (aiEnabled) settings.ai.enabled = aiEnabled.checked;
    const base = $('#aiBase');
    if (base) settings.ai.baseUrl = base.value.trim() || DEFAULT_AI.baseUrl;
    const model = $('#aiModel');
    if (model) settings.ai.model = model.value.trim() || DEFAULT_AI.model;
    const key = $('#aiKey');
    if (key) settings.ai.key = key.value.trim();
    persistSettings();
    applySettings();
  }

  async function testAi() {
    const out = $('#aiTestResult');
    const baseEl = $('#aiBase');
    const keyEl = $('#aiKey');
    const base = baseEl ? baseEl.value.trim().replace(/\/+$/, '') : '';
    const key = keyEl ? keyEl.value.trim() : '';
    if (!base) {
      if (out) { out.textContent = 'Add a base URL first.'; out.style.color = 'var(--amber)'; }
      return;
    }
    if (out) { out.textContent = 'Testing…'; out.style.color = 'var(--dim)'; }
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 10000);
    try {
      const res = await fetch(base + '/models', {
        headers: key ? { Authorization: 'Bearer ' + key } : {},
        signal: ctrl.signal
      });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json().catch(() => ({}));
      const n = Array.isArray(data.data) ? data.data.length : 0;
      if (out) {
        out.textContent = n ? 'Connected · ' + n + ' models visible' : 'Endpoint reachable';
        out.style.color = 'var(--lime)';
      }
    } catch (err) {
      if (out) {
        out.textContent = 'Failed: ' + (err.name === 'AbortError' ? 'timeout' : (err.message || 'network'));
        out.style.color = 'var(--rose)';
      }
    } finally {
      clearTimeout(timer);
    }
  }

  function updateAiStatus() {
    const on = !!(settings.ai.enabled && settings.ai.baseUrl);
    const tag = $('#aiStatus');
    if (tag) {
      tag.textContent = on ? 'cloud ready' : 'local only';
      tag.className = 'tag' + (on ? ' sim' : '');
    }
    updatePills();
  }

  function hideOnboarding(mark) {
    const ob = $('#onboarding');
    if (ob) ob.hidden = true;
    if (mark !== false) {
      settings.onboarded = true;
      persistSettings();
    }
  }

  function resetTrip(start) {
    state.trip = newTrip();
    state.trip.sim = state.mode === 'demo';
    if (start !== false) state.trip.startedAt = Date.now();
    state.lastHazard = null;
    updateTrip();
    U.toast('Trip reset.', 'info');
  }

  /* ------------------------------------------------------------------ */
  function sourceText(src) {
    if (src === 'demo') return 'demo data';
    if (src === 'manual') return 'reported by you';
    if (src === 'camera') return 'vision';
    return 'detected';
  }

  function renderLog() {
    const list = $('#logList');
    const empty = $('#logEmpty');
    if (!list) return;
    const all = RP.Hazards.all().sort((a, b) => (b.ts || 0) - (a.ts || 0));
    const items = state.filter === 'all' ? all : all.filter((h) => h.type === state.filter);
    list.innerHTML = '';
    if (!items.length) {
      if (empty) empty.hidden = false;
      return;
    }
    if (empty) empty.hidden = true;

    const frag = document.createDocumentFragment();
    items.slice(0, 250).forEach((h) => {
      const el = document.createElement('div');
      el.className = 'log-item';
      el.setAttribute('role', 'button');
      el.tabIndex = 0;
      el.setAttribute('aria-label', U.titleCase(h.type) + ', ' + h.severity + ' severity');
      el.innerHTML =
        '<div class="li-icon ' + h.type + ' ' + h.severity + '">' +
          '<svg class="ic"><use href="#i-' + h.type + '"/></svg></div>' +
        '<div class="li-main">' +
          '<div class="li-name">' + U.titleCase(h.type) +
            '<span class="sev ' + h.severity + '">' + h.severity + '</span></div>' +
          '<div class="li-meta">' + U.timeAgo(h.ts) + ' · ' + sourceText(h.source) +
            (h.hits > 1 ? ' · ' + h.hits + ' hits' : '') + '</div>' +
        '</div>' +
        '<button class="li-del" aria-label="Delete"><svg class="ic"><use href="#i-trash"/></svg></button>';

      const open = () => {
        RP.Nav.focusHazard(h.id);
        hideDashcamFocus();
      };
      el.addEventListener('click', open);
      el.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); open(); }
      });
      const del = el.querySelector('.li-del');
      if (del) {
        del.addEventListener('click', (e) => {
          e.stopPropagation();
          RP.Hazards.remove(h.id);
          U.toast('Hazard deleted.', 'info', 1800);
        });
      }
      frag.appendChild(el);
    });
    list.appendChild(frag);
  }

  function hideDashcamFocus() {
    const ws = $('.workspace');
    if (ws && ws.classList.contains('map-focus')) {
      ws.classList.remove('map-focus');
      const btn = $('#btnExpand');
      if (btn) btn.classList.remove('active');
      RP.Nav.invalidate();
    }
  }

  function updateCount() {
    const s = RP.Hazards.stats();
    const badge = $('#logCount');
    if (badge) badge.textContent = s.total > 999 ? '999+' : String(s.total);
    const badge2 = $('#hazBadge');
    if (badge2) badge2.textContent = s.total + ' logged';
  }

  /* ------------------------------------------------------------------ */
  function applySettings() {
    if (detector) detector.setSensitivity(settings.sensitivity);
    if (RP.Assistant) {
      RP.Assistant.setMuted(state.muted);
      RP.Assistant.setTts(settings.tts);
      if (RP.Assistant.setGuidance) RP.Assistant.setGuidance(settings.voice);
    }

    const unitEl = $('#speedUnit');
    if (unitEl) unitEl.textContent = U.speedUnit(settings.units);
    const sens = $('#sensRange');
    if (sens && +sens.value !== settings.sensitivity) sens.value = settings.sensitivity;
    const sensVal = $('#sensVal');
    if (sensVal) sensVal.textContent = settings.sensitivity.toFixed(1) + '×';
    const setSens = $('#setSens');
    if (setSens && +setSens.value !== settings.sensitivity) setSens.value = settings.sensitivity;
    const setSensVal = $('#setSensVal');
    if (setSensVal) setSensVal.textContent = settings.sensitivity.toFixed(1) + '×';

    updateAiStatus();
    updateTrip();
  }

  /* ------------------------------------------------------------------ */
  function getContext() {
    const pose = RP.Nav.getPose();
    const stats = RP.Hazards.stats();
    const route = RP.Nav.getRouteSummary();
    const navRoute = RP.Nav.getRoute();

    const nearby = pose
      ? RP.Hazards.nearby(pose, 320).slice(0, 6).map((it) => ({
          type: it.hazard.type,
          severity: it.hazard.severity,
          distance: Math.round(it.distance),
          source: it.hazard.source
        }))
      : [];

    let ahead = null;
    if (pose && navRoute) {
      const me = U.nearestOnPath(navRoute.coords, pose);
      let best = null;
      for (const it of RP.Hazards.nearby(pose, 420)) {
        const pr = U.nearestOnPath(navRoute.coords, it.hazard);
        if (pr.dist > 24) continue;
        const d = pr.along - me.along;
        if (d < -12 || d > 320) continue;
        if (!best || d < best.distance) {
          best = {
            type: it.hazard.type,
            severity: it.hazard.severity,
            distance: Math.round(d),
            confidence: it.hazard.confidence,
            source: it.hazard.source
          };
        }
      }
      if (best) ahead = best;
    }
    if (!ahead && nearby.length) ahead = nearby[0];

    const elapsed = tripSeconds(state.trip);

    return {
      mode: state.mode === 'demo' ? 'sim' : state.mode === 'live' ? 'live' : 'idle',
      speedKmh: pose ? U.speedValue(pose.speed, settings.units) : 0,
      units: settings.units,
      route,
      hazards: {
        total: stats.total,
        pothole: stats.pothole,
        hump: stats.hump,
        today: stats.today,
        low: stats.low,
        medium: stats.medium,
        high: stats.high,
        nearby,
        ahead
      },
      trip: {
        distance: Math.round(state.trip.distance),
        duration: Math.round(elapsed),
        detected: state.trip.detected,
        maxSpeed: Math.round(state.trip.maxSpeed)
      },
      detection: {
        state: state.motion.state,
        rate: state.motion.rate,
        sensitivity: settings.sensitivity,
        threshold: state.tele ? state.tele.thr : null
      },
      lastHazard: state.lastHazard
    };
  }

  /* ------------------------------------------------------------------ */
  function boot() {
    try {
      bootInner();
    } catch (err) {
      console.error(err);
      U.toast('RoadPulse hit an error while starting. Reload the page.', 'error', 7000);
    }
  }

  function bootInner() {
    settings = loadSettings();
    state.muted = settings.muted;

    if (typeof RP.createDetector !== 'function') {
      U.toast('Detection engine failed to load.', 'error', 6000);
      return;
    }

    detector = RP.createDetector({
      onEvent: onDetected,
      onTelemetry: onTelemetry,
      onStatus: onDetectorStatus,
      getSpeed() {
        const p = RP.Nav.getPose();
        return p ? p.speed : 0;
      }
    });
    detector.setSensitivity(settings.sensitivity);

    RP.Nav.init({
      getUnits: () => settings.units,
      onPose,
      onStatus: onNavStatus,
      onAnnounce: (text, kind) => RP.Assistant.announce(text, kind),
      onRoute,
      onHazardsChanged: () => { renderLog(); updateCount(); }
    });

    RP.Assistant.init({
      getSettings: () => settings,
      getContext,
      navigate: navigateTo,
      startDemo,
      startLive,
      stopAll: () => stopAll(false, false),
      stopRoute,
      report: (type) => reportAt(type, 'manual'),
      clearHazards,
      setSensitivity,
      setMuted,
      openSettings,
      exportHazards
    });

    RP.Hazards.onChange(() => {
      renderLog();
      updateCount();
      RP.Nav.refreshHazards();
    });

    bindUI();
    populateSettings();
    applySettings();
    renderLog();
    updateCount();
    updateTrip();
    updatePills();
    updateModeUi();
    updateMuteButton();

    if (settings.onboarded) {
      hideOnboarding(false);
    } else {
      const ob = $('#onboarding');
      if (ob) ob.hidden = false;
    }

    setInterval(updateTrip, 1000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }

  RP.App = {
    getContext,
    getState: () => state,
    startDemo,
    startLive,
    stopAll,
    reportAt,
    exportHazards,
    setTab,
    openSettings
  };
})();
