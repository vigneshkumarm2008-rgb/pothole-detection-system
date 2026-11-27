/* RoadPulse — pothole / hump detection engine
   - DeviceMotion vertical-acceleration pipeline (gravity projection + baseline removal)
   - Adaptive noise threshold, hysteresis event detection, pothole vs hump classification
   - A deterministic drive simulator that feeds the exact same pipeline
*/
(function () {
  'use strict';
  const RP = window.RP;
  const U = RP.util;

  RP.createDetector = function createDetector(handlers) {
    handlers = handlers || {};
    const RING = 320;
    const ring = new Float32Array(RING);
    let ringI = 0, ringN = 0;

    let mode = 'idle';          // idle | motion | sim
    let sens = 1;
    let gravity = null;
    let linearMode = false;
    let baseline = 0;
    let noise = 0.12;
    let event = null;
    let lastEmit = 0;
    let lastTs = 0;
    let sampleCount = 0;
    let rate = 0;
    let rateT = 0;
    let rateN = 0;
    let lastTelemetry = 0;
    let lastPeak = 0;
    let lastThr = 2.5;
    let motionFn = null;
    let watchdog = 0;
    let sim = null;
    let raf = 0;

    function status(state, extra) {
      if (handlers.onStatus) {
        handlers.onStatus(Object.assign({ mode, state: state || mode }, extra || {}));
      }
    }

    function resetSignal() {
      gravity = null;
      baseline = 0;
      noise = 0.12;
      event = null;
      lastEmit = 0;
      lastTs = 0;
      sampleCount = 0;
      rate = 0;
      rateT = 0;
      rateN = 0;
      lastPeak = 0;
      lastThr = 2.5;
      lastTelemetry = 0;
      ringI = 0;
      ringN = 0;
      ring.fill(0);
    }

    function severityFor(peak, type) {
      const med = type === 'hump' ? 4.6 : 5.0;
      const high = type === 'hump' ? 9.0 : 9.8;
      if (peak >= high) return 'high';
      if (peak >= med) return 'medium';
      return 'low';
    }

    function pushSample(x, y, z, ts, speed, source) {
      if (!isFinite(x) || !isFinite(y) || !isFinite(z)) return;
      if (!isFinite(ts)) ts = performance.now();
      if (!lastTs) lastTs = ts - 16;
      let dt = (ts - lastTs) / 1000;
      if (!isFinite(dt) || dt <= 0) dt = 1 / 60;
      dt = U.clamp(dt, 0.002, 0.1);
      lastTs = ts;

      if (!gravity) gravity = { x, y, z };
      if (linearMode) {
        gravity.x = 0; gravity.y = 0; gravity.z = 9.81;
      } else {
        const ga = Math.exp(-dt / 0.9);
        gravity.x = ga * gravity.x + (1 - ga) * x;
        gravity.y = ga * gravity.y + (1 - ga) * y;
        gravity.z = ga * gravity.z + (1 - ga) * z;
      }
      const gm = Math.hypot(gravity.x, gravity.y, gravity.z) || 9.81;
      const ux = gravity.x / gm, uy = gravity.y / gm, uz = gravity.z / gm;
      const along = x * ux + y * uy + z * uz;
      const vert = along - gm;

      const ba = Math.exp(-dt / 1.5);
      baseline = ba * baseline + (1 - ba) * vert;
      const hp = vert - baseline;
      const a = Math.abs(hp);

      if (!event) {
        const na = Math.exp(-dt / 2.6);
        noise = noise * na + a * (1 - na);
      }
      noise = U.clamp(noise, 0.03, 6);
      const thr = Math.max(2.2, noise * 6.5) / sens;
      lastThr = thr;

      ring[ringI] = hp;
      ringI = (ringI + 1) % RING;
      if (ringN < RING) ringN++;
      sampleCount++;
      rateN++;
      if (!rateT) rateT = ts;
      if (ts - rateT >= 1000) {
        rate = Math.round(rateN * 1000 / Math.max(1, ts - rateT));
        rateT = ts;
        rateN = 0;
      }

      const moving = !(source === 'motion' && isFinite(speed) && speed >= 0 && speed < 1.2);

      if (!event && a > thr && moving) {
        event = { t0: ts, peak: hp, quiet: 0, dur: 0 };
      }

      if (event) {
        event.dur = (ts - event.t0) / 1000;
        if (a > Math.abs(event.peak)) event.peak = hp;
        if (a < thr * 0.55) event.quiet += dt; else event.quiet = 0;

        if ((event.quiet > 0.1 && event.dur > 0.05) || event.dur > 1.0) {
          const peak = event.peak;
          const dur = event.dur;
          if (Math.abs(peak) > thr && ts - lastEmit > 650) {
            lastEmit = ts;
            lastPeak = Math.abs(peak);
            const type = peak < 0 ? 'pothole' : 'hump';
            const conf = U.clamp(0.5 + (Math.abs(peak) - thr) / (thr * 4.5), 0.45, 0.98);
            if (handlers.onEvent) {
              handlers.onEvent({
                type,
                peak: +Math.abs(peak).toFixed(2),
                signedPeak: +peak.toFixed(2),
                severity: severityFor(Math.abs(peak), type),
                confidence: +conf.toFixed(2),
                threshold: +thr.toFixed(2),
                speed: isFinite(speed) ? speed : 0,
                source: source || 'sensor',
                ts: Date.now(),
                duration: +dur.toFixed(3)
              });
            }
          }
          event = null;
        }
      }

      if (ts - lastTelemetry > 80) {
        lastTelemetry = ts;
        if (handlers.onTelemetry) {
          handlers.onTelemetry({
            vert: +hp.toFixed(2),
            peak: +lastPeak.toFixed(2),
            noise: +noise.toFixed(2),
            thr: +thr.toFixed(2),
            rate,
            mode,
            speed: isFinite(speed) ? speed : 0,
            source: source || 'sensor'
          });
        }
      }
    }

    function handleMotion(e) {
      if (mode !== 'motion') return;
      const a = e.accelerationIncludingGravity;
      const lin = e.acceleration;
      let x, y, z;
      let src = 'motion';
      if (a && isFinite(a.x) && isFinite(a.y) && isFinite(a.z)) {
        x = a.x; y = a.y; z = a.z;
      } else if (lin && isFinite(lin.x) && isFinite(lin.y) && isFinite(lin.z)) {
        x = lin.x; y = lin.y; z = lin.z;
        src = 'linear';
        if (!linearMode) {
          linearMode = true;
          status('linear');
        }
      } else {
        return;
      }
      let speed = 0;
      if (handlers.getSpeed) { try { speed = handlers.getSpeed() || 0; } catch (err) { speed = 0; } }
      pushSample(x, y, z, performance.now(), speed, src);
    }

    async function startMotion() {
      if (mode === 'motion') return true;
      stopAll(true);
      if (typeof window.DeviceMotionEvent === 'undefined') {
        mode = 'idle';
        status('unsupported');
        return false;
      }
      if (typeof window.DeviceMotionEvent.requestPermission === 'function') {
        try {
          const res = await window.DeviceMotionEvent.requestPermission();
          if (res !== 'granted') {
            mode = 'idle';
            status('denied');
            return false;
          }
        } catch (err) {
          mode = 'idle';
          status('denied');
          return false;
        }
      }
      resetSignal();
      linearMode = false;
      mode = 'motion';
      sampleCount = 0;
      motionFn = handleMotion;
      window.addEventListener('devicemotion', motionFn, { passive: true });
      status('motion');
      clearTimeout(watchdog);
      watchdog = setTimeout(() => {
        if (mode === 'motion' && sampleCount < 5) status('nosignal');
      }, 2800);
      return true;
    }

    function stopMotion(silent) {
      if (motionFn) window.removeEventListener('devicemotion', motionFn);
      motionFn = null;
      clearTimeout(watchdog);
      watchdog = 0;
      if (mode === 'motion') mode = 'idle';
      if (!silent) status('idle');
    }

    function simTick(now) {
      if (!sim) return;
      const raw = (now - sim.last) / 1000;
      if (!(raw > 0.004)) return;
      const dt = U.clamp(raw, 0.004, 0.06);
      sim.last = now;
      sim.t += dt;
      sim.speed = 12 + Math.sin(sim.t / 6.5) * 1.6;
      sim.s += sim.speed * dt * sim.timeScale;

      if (sim.s >= sim.total) {
        sim.s -= sim.total;
        sim.laps++;
        sim.active = [];
        for (const b of sim.bumps) b._crossed = false;
      }
      for (const b of sim.bumps) {
        if (!b._crossed && b.s <= sim.s) {
          b._crossed = true;
          sim.active.push({ b, t0: sim.t });
        }
      }

      sim.acc += dt;
      let guard = 0;
      const step = 1 / 60;
      while (sim.acc >= step && guard++ < 10) {
        sim.acc -= step;
        let v = 0;
        sim.active = sim.active.filter((a) => sim.t - a.t0 < 0.85);
        for (const a of sim.active) {
          const d = sim.t - a.t0;
          const sign = a.b.type === 'hump' ? 1 : -1;
          const pulse = Math.exp(-((d / 0.08) ** 2));
          const rebound = -0.52 * Math.exp(-(((d - 0.19) / 0.11) ** 2));
          v += sign * a.b.amp * (pulse + rebound);
        }
        v += Math.sin(sim.t * 47) * 0.3 + Math.sin(sim.t * 13.7) * 0.24 + (Math.random() - 0.5) * 0.65;
        sim.ts += step * 1000;
        pushSample(0.25, 9.81 + v, -0.15, sim.ts, sim.speed, 'sim');
      }

      if (now - sim.lastPoseAt > 66) {
        sim.lastPoseAt = now;
        const p = U.pointAtDistance(sim.coords, sim.cum, sim.s);
        if (p && sim.onPose) {
          sim.onPose({
            lat: p.lat,
            lng: p.lng,
            heading: p.bearing,
            speed: sim.speed,
            along: sim.s,
            progress: sim.s / sim.total,
            sim: true,
            gps: false,
            accuracy: 4
          });
        }
      }
    }

    /* rAF keeps it smooth on screen; the timer keeps it honest if the browser
       throttles animation frames (background tabs, occluded windows, battery saver). */
    function simFrame(now) {
      simTick(now);
      raf = sim ? requestAnimationFrame(simFrame) : 0;
    }

    function startSim(coords, bumps, onPose, options) {
      options = options || {};
      if (!coords || coords.length < 2) return false;
      stopAll(true);
      const cum = U.polylineCum(coords);
      sim = {
        coords,
        cum,
        total: cum[cum.length - 1],
        s: U.clamp(options.startS || 0, 0, cum[cum.length - 1]),
        speed: options.speed || 12.5,
        timeScale: options.timeScale || 2.2,
        bumps: (bumps || []).map((b) => ({ ...b, _crossed: false })),
        active: [],
        t: 0,
        ts: performance.now(),
        last: performance.now(),
        lastPoseAt: 0,
        acc: 0,
        laps: 0,
        timer: 0,
        onPose
      };
      resetSignal();
      mode = 'sim';
      sim.ts = performance.now();
      status('sim');
      raf = requestAnimationFrame(simFrame);
      sim.timer = setInterval(() => { if (sim) simTick(performance.now()); }, 33);
      return true;
    }

    function stopSim(silent) {
      if (sim && sim.timer) clearInterval(sim.timer);
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      sim = null;
      if (mode === 'sim') mode = 'idle';
      if (!silent) status('idle');
    }

    function stopAll(silent) {
      stopMotion(true);
      stopSim(true);
      mode = 'idle';
      if (!silent) status('idle');
    }

    function getSignal() {
      const out = new Array(ringN);
      for (let i = 0; i < ringN; i++) {
        out[i] = ring[(ringI - ringN + i + RING) % RING];
      }
      return { samples: out, thr: lastThr, noise, peak: lastPeak };
    }

    return {
      startMotion,
      startSim,
      stopAll,
      stopMotion,
      stopSim,
      setSensitivity(v) { sens = U.clamp(+v || 1, 0.4, 2.5); },
      getSensitivity() { return sens; },
      getSignal,
      getMode() { return mode; },
      getRate() { return rate; },
      getSim() { return sim; },
      pushSample
    };
  };
})();
