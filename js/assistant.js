/* RoadPulse — Saarthi, the AI co-pilot (local intents + optional OpenAI-compatible model) */
(function () {
  'use strict';
  const RP = window.RP;
  const U = RP.util;

  let actions = {};
  let chatEl = null, inputEl = null, micBtn = null, formEl = null;
  let history = [];
  let muted = false;
  let ttsOn = true;
  let guidanceOn = true;
  let speakingQueue = 0;
  let voices = [];
  let recog = null;
  let listening = false;
  let pendingConfirm = null;
  let busy = false;
  let typingNode = null;
  const LANG = 'en-IN';

  /* ------------------------------------------------------------------ */
  function init(options) {
    actions = options || {};
    chatEl = document.getElementById('chat');
    inputEl = document.getElementById('chatInput');
    micBtn = document.getElementById('btnMic');
    formEl = document.getElementById('chatForm');

    if (formEl) {
      formEl.addEventListener('submit', (e) => {
        e.preventDefault();
        submit(inputEl ? inputEl.value : '');
      });
    }
    if (micBtn) micBtn.addEventListener('click', toggleMic);
    document.querySelectorAll('#chips [data-chip]').forEach((b) => {
      b.addEventListener('click', () => submit(b.getAttribute('data-chip')));
    });
    const aiLink = document.getElementById('btnOpenAi');
    if (aiLink) aiLink.addEventListener('click', () => actions.openSettings && actions.openSettings('ai'));

    if ('speechSynthesis' in window) {
      const load = () => { voices = window.speechSynthesis.getVoices() || []; };
      load();
      window.speechSynthesis.onvoiceschanged = load;
    }

    say('Saarthi online. I can route you, report a pothole, and warn you about what is ahead. Try **start demo drive**.', { speak: false });
  }

  /* ------------------------------------------------------------------ */
  function pushMessage(role, text, kind) {
    if (!chatEl) return null;
    const wrap = document.createElement('div');
    wrap.className = 'msg ' + (role === 'user' ? 'user' : role === 'alert' ? 'alert ' + (kind || '') : 'ai');
    if (role !== 'user') {
      const av = document.createElement('div');
      av.className = 'avatar';
      av.innerHTML = '<svg class="ic"><use href="#i-' + (role === 'alert' ? 'warn' : 'spark') + '"/></svg>';
      wrap.appendChild(av);
    }
    const body = document.createElement('div');
    body.className = 'msg-body';
    body.innerHTML = U.mdLite(text);
    wrap.appendChild(body);
    chatEl.appendChild(wrap);
    chatEl.scrollTop = chatEl.scrollHeight;
    if (role === 'user' || role === 'ai') {
      history.push({ role: role === 'ai' ? 'assistant' : 'user', text: String(text) });
      if (history.length > 14) history = history.slice(-14);
    }
    return wrap;
  }

  function say(text, options) {
    options = options || {};
    pushMessage('ai', text);
    if (options.speak !== false) speak(text);
  }

  function alert(text, severity) {
    pushMessage('alert', text, severity || '');
    speak(text, { guidance: true });
  }

  function announce(text, kind) {
    if (kind === 'hazard') {
      alert(text, 'hazard');
    } else {
      speak(text, { guidance: true });
    }
  }

  /* ------------------------------------------------------------------ */
  function pickVoice() {
    if (!voices.length) return null;
    const prefs = ['en-IN', 'en-GB', 'en-AU', 'en-US', 'en'];
    for (const p of prefs) {
      const v = voices.find((x) => (x.lang || '').toLowerCase().startsWith(p.toLowerCase()));
      if (v) return v;
    }
    return voices[0];
  }

  function speak(text, options) {
    options = options || {};
    if (muted) return;
    if (!(options.guidance ? guidanceOn : ttsOn)) return;
    if (!('speechSynthesis' in window) || !text) return;
    try {
      if (options.interrupt) {
        window.speechSynthesis.cancel();
        speakingQueue = 0;
      }
      if (speakingQueue > 2) {
        window.speechSynthesis.cancel();
        speakingQueue = 0;
      }
      const u = new SpeechSynthesisUtterance(String(text).replace(/[*`#]/g, ''));
      u.lang = LANG;
      u.rate = 1.02;
      u.pitch = 1;
      const v = pickVoice();
      if (v) u.voice = v;
      speakingQueue++;
      u.onend = () => { speakingQueue = Math.max(0, speakingQueue - 1); };
      u.onerror = () => { speakingQueue = Math.max(0, speakingQueue - 1); };
      window.speechSynthesis.speak(u);
    } catch (e) { /* speech is best-effort */ }
  }

  function stopSpeaking() {
    try { window.speechSynthesis.cancel(); } catch (e) { /* ignore */ }
    speakingQueue = 0;
  }

  function setMuted(m) {
    muted = !!m;
    if (muted) stopSpeaking();
  }

  function isMuted() { return muted; }
  function setTts(on) { ttsOn = !!on; if (!ttsOn) stopSpeaking(); }
  function setGuidance(on) { guidanceOn = !!on; }

  /* ------------------------------------------------------------------ */
  function toggleMic() {
    if (listening) {
      try { recog && recog.stop(); } catch (e) { /* ignore */ }
      stopListening();
      return;
    }
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      U.toast('Voice input is not supported in this browser. Type instead.', 'warn');
      return;
    }
    if (!recog) {
      recog = new SR();
      recog.lang = LANG;
      recog.interimResults = false;
      recog.maxAlternatives = 1;
      recog.continuous = false;
      recog.onresult = (e) => {
        const text = e.results && e.results[0] && e.results[0][0] ? e.results[0][0].transcript : '';
        stopListening();
        if (text) submit(text);
      };
      recog.onerror = (e) => {
        stopListening();
        if (e.error === 'not-allowed' || e.error === 'service-not-allowed') {
          U.toast('Microphone permission was denied.', 'warn');
        } else if (e.error !== 'no-speech' && e.error !== 'aborted') {
          U.toast('Voice input error: ' + e.error, 'warn');
        }
      };
      recog.onend = () => stopListening();
    }
    try {
      recog.start();
      listening = true;
      if (micBtn) micBtn.classList.add('listening');
      U.toast('Listening…', 'info', 1600);
    } catch (e) {
      stopListening();
      U.toast('Could not start the microphone.', 'warn');
    }
  }

  function stopListening() {
    listening = false;
    if (micBtn) micBtn.classList.remove('listening');
  }

  /* ------------------------------------------------------------------ */
  function submit(text) {
    const t = String(text == null ? '' : text).trim();
    if (!t) return;
    if (inputEl) inputEl.value = '';
    pushMessage('user', t);
    handle(t);
  }

  async function handle(text) {
    if (localIntent(text)) return;
    if (busy) {
      say('One moment — still working on the last question.', { speak: false });
      return;
    }
    busy = true;
    try {
      const cfg = actions.getSettings ? actions.getSettings().ai : null;
      if (cfg && cfg.enabled && cfg.baseUrl) {
        await cloudAnswer(text);
      } else {
        say('I can handle routes, hazard reports, and trip questions offline. For open-ended questions, connect a cloud model in **Settings → Cloud AI**.');
      }
    } finally {
      busy = false;
    }
  }

  function showTyping() {
    if (!chatEl || typingNode) return;
    typingNode = document.createElement('div');
    typingNode.className = 'msg ai typing';
    typingNode.innerHTML = '<div class="avatar"><svg class="ic"><use href="#i-spark"/></svg></div><div class="msg-body"><i></i><i></i><i></i></div>';
    chatEl.appendChild(typingNode);
    chatEl.scrollTop = chatEl.scrollHeight;
  }

  function hideTyping() {
    if (typingNode) { typingNode.remove(); typingNode = null; }
  }

  /* ------------------------------------------------------------------ */
  function ctx() {
    try { return actions.getContext ? actions.getContext() : {}; } catch (e) { return {}; }
  }

  function modeText() {
    const c = ctx();
    if (c.mode === 'sim') return 'in the demo drive';
    if (c.mode === 'live') return 'in live mode';
    return 'idle';
  }

  function nearbyLine() {
    const c = ctx();
    const list = (c.hazards && c.hazards.nearby) || [];
    if (!list.length) return 'No logged hazards within 300 m.';
    const h = list[0];
    return 'Nearest hazard: **' + U.titleCase(h.type) + '**, ' + h.severity + ' severity, ' + U.fmtDist(h.distance, c.units) + ' away.';
  }

  /* ------------------------------------------------------------------ */
  function localIntent(text) {
    const raw = String(text || '').trim();
    const t = raw.toLowerCase().replace(/\s+/g, ' ');

    if (pendingConfirm) {
      if (/^(confirm|yes)\b.*(clear|delete)|^(yes|confirm|do it|delete them|clear them|okay|ok)[.!]?$/.test(t)) {
        const scope = pendingConfirm;
        pendingConfirm = null;
        const n = actions.clearHazards ? actions.clearHazards(scope) : 0;
        say('Done — removed **' + n + '** hazard' + (n === 1 ? '' : 's') + '.', { speak: false });
        return true;
      }
      if (/^(no|cancel|stop|never ?mind|forget it)[.!]?$/.test(t)) {
        pendingConfirm = null;
        say('Okay, nothing was deleted.', { speak: false });
        return true;
      }
    }

    if (/^(hi|hey|hello|namaste|yo|good (morning|afternoon|evening))\b/.test(t)) {
      say('Hey — Saarthi here. ' + nearbyLine() + ' Ask me what is ahead, or say **start demo drive**.');
      return true;
    }

    if (/\bhelp\b|what can you|commands|capabilit/.test(t)) {
      say('Here is what I can do:\n• **Navigate** — “navigate to Cubbon Park”\n• **Report** — “report a pothole”\n• **Ahead** — “what is ahead?”\n• **Status** — “how fast am I going?”\n• **Count** — “how many humps?”\n• **Demo** — “start demo drive”\n• **Voice** — “mute” or “unmute”\n• **Explain** — “explain the last hazard”');
      return true;
    }

    if (/(stop|cancel|end|clear)\s+(the\s+)?(navigation|route|trip)/.test(t)) {
      if (actions.stopRoute) actions.stopRoute();
      say('Route ended. Detection is still ready when you are.');
      return true;
    }

    const navMatch = t.match(/^(?:navigate|drive|take me|give me directions|directions|route|go)\s+(?:to|towards|for)\s+(.+)$/) ||
      t.match(/^(?:navigate|route|directions?)\s+(.+)$/);
    if (navMatch) {
      const rawMatch = raw.match(/^(?:navigate|drive|take me|give me directions|directions|route|go)\s+(?:to|towards|for)\s+(.+)$/i) ||
        raw.match(/^(?:navigate|route|directions?)\s+(.+)$/i);
      let place = (rawMatch ? rawMatch[1] : navMatch[1]).replace(/\b(please|now|thanks)\b[.!]*$/gi, '').replace(/[.!?]+$/, '').trim();
      if (!place) {
        say('Where would you like to go?');
        return true;
      }
      if (/^(demo|the demo|loop|demo loop|simulation)$/.test(place)) {
        if (actions.startDemo) actions.startDemo();
        say('Starting the demo drive around MG Road.', { speak: false });
        return true;
      }
      say('Finding a route to **' + place + '**…', { speak: false });
      if (actions.navigate) actions.navigate(place);
      return true;
    }

    const rep = t.match(/(?:report|log|mark|add|record)\s+(?:a\s+|an\s+)?(pothole|hump|speed ?breaker|bump)/);
    if (rep) {
      const type = /hump|breaker|bump/.test(rep[1]) ? 'hump' : 'pothole';
      const res = actions.report ? actions.report(type) : null;
      if (res) {
        say('Logged a **' + type + '** at your current position. It will warn the next driver through here.');
      } else {
        say('I need a position fix before I can log that. Start live mode or the demo drive first.');
      }
      return true;
    }

    if (/(what'?s|what is|anything)\s+(ahead|coming|near|up)|hazards? ahead|road ahead|potholes? ahead|humps? ahead/.test(t)) {
      const c = ctx();
      const hz = (c.hazards && (c.hazards.ahead || (c.hazards.nearby && c.hazards.nearby[0]))) || null;
      let msg = '';
      if (hz) {
        msg += '**' + U.titleCase(hz.type) + ' ahead** in ' + U.fmtDist(hz.distance, c.units) + ' — ' + hz.severity + ' severity. ';
        if (hz.severity === 'high') msg += 'Slow down for this one. ';
      } else {
        msg += 'No logged hazards on the next stretch. ';
      }
      if (c.route) {
        if (c.route.offRoute || !c.route.next) {
          msg += 'Route to ' + c.route.dest + ' is active — rejoin the highlighted line. ' +
            U.fmtDist(c.route.remaining, c.units) + ' left.';
        } else {
          msg += 'Next turn: ' + c.route.next + ' in ' + U.fmtDist(c.route.nextIn, c.units) + '. ' +
            U.fmtDist(c.route.remaining, c.units) + ' to ' + c.route.dest + '.';
        }
      } else {
        msg += 'No active route — search a destination for turn-by-turn guidance.';
      }
      say(msg);
      return true;
    }

    if (/how many\s+(potholes?|humps?|hazards?|speed ?breakers?)|pothole count|hazard count/.test(t)) {
      const c = ctx();
      const s = c.hazards || {};
      say('I have **' + (s.pothole || 0) + ' potholes** and **' + (s.hump || 0) + ' humps** logged — ' +
        (s.total || 0) + ' total' + (s.today ? ', ' + s.today + ' today' : '') + '. ' + nearbyLine());
      return true;
    }

    if (/\b(status|how fast|speed|where am i|eta|how far|remaining|trip summary|progress)\b/.test(t)) {
      const c = ctx();
      const bits = [];
      const sp = U.speedUnit(c.units);
      bits.push('You are ' + (c.mode === 'idle' ? 'idle' : c.mode === 'sim' ? 'on the demo drive' : 'driving live') +
        ' at **' + (c.speedKmh || 0) + ' ' + sp + '**.');
      if (c.route) {
        if (c.route.offRoute || !c.route.next) {
          bits.push('To **' + c.route.dest + '**: ' + U.fmtDist(c.route.remaining, c.units) + ' left, ' +
            U.fmtDur(c.route.etaSec) + '. Rejoin the highlighted route.');
        } else {
          bits.push('To **' + c.route.dest + '**: ' + U.fmtDist(c.route.remaining, c.units) + ' left, ' +
            U.fmtDur(c.route.etaSec) + '. Next: ' + c.route.next + ' in ' + U.fmtDist(c.route.nextIn, c.units) + '.');
        }
      }
      const trip = c.trip || {};
      bits.push('Trip: ' + U.fmtDist(trip.distance || 0, c.units) + ', ' + (trip.detected || 0) + ' hazard' +
        ((trip.detected || 0) === 1 ? '' : 's') + ' detected.');
      bits.push(nearbyLine());
      say(bits.join(' '));
      return true;
    }

    if (/(unmute|voice on|turn on (the )?voice|speak up|sound on)/.test(t)) {
      if (actions.setMuted) actions.setMuted(false);
      say('Voice is back on.');
      return true;
    }
    if (/\b(mute|silence|quiet|stop talking)\b/.test(t)) {
      if (actions.setMuted) actions.setMuted(true);
      say('Voice muted. I will keep the text coming.', { speak: false });
      return true;
    }

    if (/(more|increase|raise|higher).*(sensitive|sensitivity)/.test(t)) {
      const v = actions.setSensitivity ? actions.setSensitivity(0.2) : null;
      say('Sensitivity raised' + (v ? ' to ' + v.toFixed(1) + '×' : '') + '. Expect more detections on rough roads.');
      return true;
    }
    if (/(less|decrease|lower|reduce).*(sensitive|sensitivity)/.test(t)) {
      const v = actions.setSensitivity ? actions.setSensitivity(-0.2) : null;
      say('Sensitivity lowered' + (v ? ' to ' + v.toFixed(1) + '×' : '') + '. Fewer false alarms.');
      return true;
    }

    if (/(stop|end|exit).*(demo|simulation)/.test(t)) {
      if (actions.stopAll) actions.stopAll();
      say('Demo stopped.');
      return true;
    }
    if (/(start|run|play|begin).*(demo|simulation)|demo (drive|mode)/.test(t)) {
      if (actions.startDemo) actions.startDemo();
      say('Demo drive starting around MG Road. I will call out hazards as the car reaches them.', { speak: false });
      return true;
    }

    if (/(start|begin|enable).*(live|detection|sensors?|driving)/.test(t)) {
      if (actions.startLive) actions.startLive();
      return true;
    }
    if (/(stop|end|disable).*(live|detection|sensors?|driving)/.test(t)) {
      if (actions.stopAll) actions.stopAll();
      say('Detection stopped.');
      return true;
    }

    if (/(why|explain|last hazard|that hazard|what was that)/.test(t)) {
      const h = ctx().lastHazard;
      const units = ctx().units;
      if (!h) {
        say('No hazard has been detected in this session yet. I log one when a vertical acceleration spike clears the adaptive threshold.');
      } else {
        say('That was a **' + h.type + '** at ' + h.speedKmh + ' ' + U.speedUnit(units) + ' with a ' + h.peak + ' m/s² vertical spike — **' +
          h.severity + '** severity, ' + Math.round(h.confidence * 100) + '% confidence. ' +
          (h.type === 'pothole' ? 'Downward spike: the wheel dropped into a hole.' : 'Upward spike: the wheel climbed a hump.'));
      }
      return true;
    }

    if (/how (does|do|did) (it|you|detection|the detection) work|how it works|algorithm/.test(t)) {
      say('I read the phone accelerometer at about 60 Hz, project it onto gravity to isolate vertical motion, then subtract a slow baseline. A spike above an adaptive noise threshold becomes an event. Downward spikes are potholes, upward spikes are humps. Peak size sets severity, and GPS pins it to the map.');
      return true;
    }

    if (/difference|pothole vs|what is a (pothole|hump)|hump vs/.test(t)) {
      say('A **pothole** is a downward drop — the wheel falls, then rebounds. A **hump** is a raised bump — the wheel climbs, then drops. I use the sign of the dominant vertical spike to tell them apart.');
      return true;
    }

    if (/(settings|configure|api key|cloud ai|connect.*(ai|model))/.test(t)) {
      if (actions.openSettings) actions.openSettings('ai');
      say('Opening Settings → Cloud AI. Add an OpenAI-compatible base URL, model, and key to unlock free-form answers.', { speak: false });
      return true;
    }

    if (/(clear|delete|remove).*(demo)/.test(t)) {
      const total = (ctx().hazards || {}).total || 0;
      pendingConfirm = 'demo';
      say('This deletes only demo hazards. Say **confirm clear** to proceed, or **cancel**.', { speak: false });
      return true;
    }
    if (/(clear|delete|remove|reset).*(hazards?|data|log)/.test(t)) {
      const total = (ctx().hazards || {}).total || 0;
      if (!total) { say('There is nothing to clear.'); return true; }
      pendingConfirm = 'all';
      say('This deletes **' + total + ' hazards** from this browser. Say **confirm clear** to proceed, or **cancel**.', { speak: false });
      return true;
    }

    if (/(export|download|save).*(hazards?|data|log|geojson)/.test(t)) {
      if (actions.exportHazards) actions.exportHazards();
      say('Exported your hazard log as GeoJSON.', { speak: false });
      return true;
    }

    if (/^(thanks|thank you|thx|cheers)/.test(t)) {
      say('Anytime. Eyes up, drive safe.');
      return true;
    }
    if (/^(bye|goodbye|see you|good night)/.test(t)) {
      say('Drive safe. Saarthi out.');
      return true;
    }

    if (/(what should i do|advice|any tips|stay safe)/.test(t)) {
      const c = ctx();
      const hz = c.hazards && c.hazards.ahead;
      if (hz && hz.distance < 120) say('Ease off the throttle — ' + hz.type + ' in ' + U.fmtDist(hz.distance, c.units) + '. Keep both hands on the wheel.');
      else say('Keep a two-second gap, scan 12 seconds ahead, and let me handle the hazard calls. ' + nearbyLine());
      return true;
    }

    return false;
  }

  /* ------------------------------------------------------------------ */
  function systemPrompt() {
    const c = ctx();
    const compact = {
      mode: c.mode,
      speedKmh: c.speedKmh,
      units: c.units,
      route: c.route,
      hazards: c.hazards ? {
        total: c.hazards.total,
        potholes: c.hazards.pothole,
        humps: c.hazards.hump,
        ahead: c.hazards.ahead,
        nearby: (c.hazards.nearby || []).slice(0, 4)
      } : null,
      trip: c.trip,
      detection: c.detection,
      lastHazard: c.lastHazard
    };
    return 'You are Saarthi, the in-car AI co-pilot inside RoadPulse, a pothole and hump detection + navigation app. ' +
      'Help the driver understand sensor detections, hazards, routing, and road safety. Be concise (70 words max), practical, and safety-first. ' +
      'You cannot see the road or camera; rely only on the live context and general knowledge. Never invent a hazard. ' +
      'Use plain text, no tables. Live context JSON: ' + JSON.stringify(compact);
  }

  async function cloudAnswer(text) {
    const cfg = actions.getSettings ? actions.getSettings().ai : null;
    const base = cfg && cfg.baseUrl ? cfg.baseUrl.replace(/\/+$/, '') : '';
    if (!base) {
      say('Cloud AI is enabled but no base URL is set. Open **Settings → Cloud AI**.');
      return;
    }
    showTyping();
    const ctrl = new AbortController();
    const timer = setTimeout(() => ctrl.abort(), 26000);
    try {
      const messages = [{ role: 'system', content: systemPrompt() }].concat(
        history.slice(-10).map((m) => ({ role: m.role, content: m.text }))
      );
      const res = await fetch(base + '/chat/completions', {
        method: 'POST',
        headers: Object.assign(
          { 'Content-Type': 'application/json' },
          cfg.key ? { Authorization: 'Bearer ' + cfg.key } : {}
        ),
        body: JSON.stringify({
          model: cfg.model || 'gpt-4o-mini',
          messages,
          temperature: 0.4,
          max_tokens: 340
        }),
        signal: ctrl.signal
      });
      if (!res.ok) {
        let detail = '';
        try {
          const j = await res.json();
          detail = (j.error && j.error.message) || '';
        } catch (e) { /* ignore */ }
        if (res.status === 401 || res.status === 403) throw new Error('API key rejected');
        if (res.status === 429) throw new Error('rate limited by the provider');
        throw new Error(detail || ('HTTP ' + res.status));
      }
      const data = await res.json();
      const answer = data && data.choices && data.choices[0] && data.choices[0].message && data.choices[0].message.content;
      hideTyping();
      if (!answer) throw new Error('empty response');
      say(String(answer).trim());
    } catch (err) {
      hideTyping();
      const msg = err && err.name === 'AbortError' ? 'the model took too long to answer' : (err.message || 'cloud model failed');
      say('**Cloud AI unavailable** — ' + msg + '. Local commands still work.');
    } finally {
      clearTimeout(timer);
    }
  }

  RP.Assistant = {
    init,
    say,
    alert,
    announce,
    speak,
    submit,
    ask: submit,
    setMuted,
    isMuted,
    setTts,
    setGuidance,
    stopSpeaking,
    focusInput() { if (inputEl) inputEl.focus(); }
  };
})();
