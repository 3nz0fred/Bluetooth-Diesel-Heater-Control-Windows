'use strict';
/* Bluetooth Diesel Heater Control UI. Shows only what the heater reports; requested changes
   are marked "pending" until the heater confirms them. */

const $ = (id) => document.getElementById(id);
const PHASE_ORDER = ['standby', 'self_test', 'ignition', 'running', 'cooldown'];
const MODE_ICONS = { temperature: 'i-thermo', level: 'i-bars', ventilation: 'i-fan', boost: 'i-bolt' };
const MODE_NAMES = { temperature: 'Thermostat', level: 'Fixed level', ventilation: 'Fan only', boost: 'Boost' };
const MODE_HELP = {
  temperature: 'Adjusts its output to hold the room at the target.',
  level: 'Runs at a constant heat output.',
  ventilation: 'Moves air without burning fuel.',
  boost: 'Maximum output.',
};
const PENDING_TIMEOUT_MS = 9000;

const S = {
  seq: 0, snap: null, history: [], log: [], deviceKey: null,
  view: 'dashboard', cfg: null, pending: {}, range: 15, hoverX: null,
  lastError: null, colors: null, ramp: null, dialSig: '', settingsSig: '', logRendered: 0,
  targetDraft: null, targetTimer: null, drag: null,
};

/* ---------------- bridge: pywebview in the app, HTTP in --dev ---------------- */
const bridge = (() => {
  let mode = null;
  const ready = new Promise((resolve) => {
    const done = (m) => { if (!mode) { mode = m; resolve(m); } };
    if (window.pywebview && window.pywebview.api) return done('pywebview');
    window.addEventListener('pywebviewready', () => done('pywebview'));
    // Only the --dev server answers POST /api/*. Inside the app we keep waiting
    // for pywebview however slow a cold start is, rather than falling back.
    setTimeout(async () => {
      if (mode || window.pywebview) return;
      try {
        const r = await fetch('/api/app_info', {
          method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"args":[]}',
        });
        if (r.ok && (r.headers.get('content-type') || '').includes('application/json')) done('http');
      } catch (e) { /* not the dev server */ }
    }, 400);
  });
  async function call(name, ...args) {
    await ready;
    if (mode === 'pywebview') return window.pywebview.api[name](...args);
    const r = await fetch('/api/' + name, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ args }),
    });
    return r.json();
  }
  return { call };
})();

/* ---------------- units & colour ---------------- */
const st = () => (S.snap && S.snap.state) || null;
const caps = () => (S.snap && S.snap.caps) || null;
const isF = () => (st() && st().temp_unit === 'F');
const unit = () => (isF() ? '°F' : '°C');
const toDisp = (c) => (c == null ? null : (isF() ? c * 9 / 5 + 32 : c));
const fromDisp = (v) => (isF() ? (v - 32) * 5 / 9 : v);
function fmtTemp(c) {
  const v = toDisp(c);
  if (v == null) return '--';
  const r = Math.round(v * 10) / 10;
  return Number.isInteger(r) ? String(r) : r.toFixed(1);
}
const hasReading = () => !!st() && S.snap.status_age != null;
// targets are whole numbers in the heater's own unit
const fmtTarget = (c) => (c == null ? '--' : String(Math.round(toDisp(c))));
const live = () => S.snap && S.snap.link === 'connected' && hasReading() && S.snap.fresh;
const controllable = () => live() && !(S.snap && S.snap.controls_locked);
const OFF_PHASES = ['cooldown', 'standby', 'off', 'priming', 'shutting_down'];
// Heating (or starting) as far as the user is concerned: a heater in cool-down is "off".
const isOn = (s) => !!s && !!s.power_on && !OFF_PHASES.includes(s.phase);

function hexToRgb(h) {
  h = h.trim().replace('#', '');
  if (h.length === 3) h = h.split('').map((c) => c + c).join('');
  const n = parseInt(h, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function readColors() {
  const cs = getComputedStyle(document.documentElement);
  const g = (k) => cs.getPropertyValue(k).trim();
  S.colors = {
    line: g('--line-soft'), grid: g('--line'), faint: g('--faint'), muted: g('--muted'), text: g('--text'),
    track: g('--track'), amber: g('--amber'), ember: g('--ember'), steel: g('--steel'), frost: g('--frost'),
    surface: g('--surface'),
  };
  S.ramp = [[8, g('--frost')], [16, g('--steel')], [23, g('--amber')], [30, g('--ember')], [36, g('--hot')]]
    .map(([t, c]) => [t, hexToRgb(c)]);
}
function heatColor(c, alpha = 1) {
  const r = S.ramp;
  if (c == null) return S.colors.track;
  if (c <= r[0][0]) return `rgba(${r[0][1]},${alpha})`;
  for (let i = 1; i < r.length; i++) {
    if (c <= r[i][0]) {
      const k = (c - r[i - 1][0]) / (r[i][0] - r[i - 1][0]);
      const m = r[i - 1][1].map((v, j) => Math.round(v + (r[i][1][j] - v) * k));
      return `rgba(${m},${alpha})`;
    }
  }
  return `rgba(${r[r.length - 1][1]},${alpha})`;
}
const levelTemp = (i) => 8 + (i - 1) * (28 / 9);

/* ---------------- theme ---------------- */
const darkQuery = window.matchMedia('(prefers-color-scheme: dark)');
function applyTheme() {
  const choice = (S.cfg && S.cfg.theme) || 'system';
  const resolved = choice === 'system' ? (darkQuery.matches ? 'dark' : 'light') : choice;
  document.documentElement.dataset.theme = resolved;
  document.documentElement.dataset.style = (S.cfg && S.cfg.style) || 'simple';
  $('themeLabel').textContent = resolved === 'dark' ? 'Dark' : 'Light';
  document.querySelectorAll('[data-theme-choice]').forEach((b) =>
    b.setAttribute('aria-checked', String(b.dataset.themeChoice === choice)));
  readColors();
  S.dialSig = '';
  bridge.call('set_dark_titlebar', resolved === 'dark').catch(() => {});
  safeRender();
}
darkQuery.addEventListener('change', applyTheme);
$('themeToggle').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
  saveConfig({ theme: next });
});
document.querySelectorAll('[data-theme-choice]').forEach((b) =>
  b.addEventListener('click', () => saveConfig({ theme: b.dataset.themeChoice })));

/* ---------------- toasts ---------------- */
function toast(msg, kind = 'info') {
  const el = document.createElement('div');
  el.className = 'toast' + (kind === 'error' ? ' is-error' : '');
  const text = document.createElement('span');
  text.textContent = msg;
  const close = document.createElement('button');
  close.setAttribute('aria-label', 'Dismiss');
  close.innerHTML = '<svg class="ico"><use href="#i-x"/></svg>';
  close.onclick = () => el.remove();
  el.append(text, close);
  $('toasts').append(el);
  setTimeout(() => el.remove(), kind === 'error' ? 9000 : 5000);
}

/* ---------------- commands with honest pending state ---------------- */
function safeRender() {
  try { render(); } catch (e) { console.error('render failed', e); }
}
async function cmd(method, args, pendKey, pendValue, label) {
  if (pendKey) S.pending[pendKey] = { value: pendValue, at: Date.now(), label };
  safeRender(); // a drawing bug must never stop a command being sent
  let res;
  try { res = await bridge.call(method, ...args); } catch (e) { res = { ok: false, error: String(e) }; }
  if (!res || !res.ok) {
    if (pendKey) delete S.pending[pendKey];
    toast(`Couldn't ${label}: ${(res && res.error) || 'no response'}`, 'error');
  }
  safeRender();
}
function confirmed(key, p, s) {
  if (key === 'power') return isOn(s) === p.value;
  if (key === 'prime') return (s.phase === 'priming') === p.value;
  if (key === 'mode') return s.mode === p.value;
  if (key === 'temp') return s.set_temp != null && Math.abs(s.set_temp - p.value) < 0.6;
  if (key === 'level') return s.set_level === p.value;
  if (key.startsWith('set:')) return s.settings && s.settings[key.slice(4)] === p.value;
  return false;
}
function settlePending() {
  const s = st();
  if (!s) return;
  for (const [key, p] of Object.entries(S.pending)) {
    if (p.value === undefined) continue;
    if (confirmed(key, p, s)) {
      delete S.pending[key];
      if (key === 'power') S.powerHoldUntil = Date.now() + 1500; // swallow the 2nd click of a double-click
    }
    else if (Date.now() - p.at > PENDING_TIMEOUT_MS) {
      delete S.pending[key];
      toast(`The heater didn't confirm the change to ${p.label}. It may not support it.`, 'error');
    }
  }
}

/* ---------------- navigation ---------------- */
function showView(v) {
  S.view = v;
  document.querySelectorAll('.nav-item').forEach((b) => {
    if (b.dataset.view === v) b.setAttribute('aria-current', 'page'); else b.removeAttribute('aria-current');
  });
  document.querySelectorAll('.view').forEach((sec) => { sec.hidden = sec.id !== 'view-' + v; });
  if (v === 'diagnostics') rebuildLog();
  safeRender();
}
document.querySelectorAll('.nav-item').forEach((b) => b.addEventListener('click', () => showView(b.dataset.view)));

/* ---------------- connection actions ---------------- */
function startScan() {
  bridge.call('clear_error');
  showView('dashboard');
  bridge.call('scan');
  S.snap = Object.assign({}, S.snap, { scanning: true });
  safeRender();
}
$('scanBtn').addEventListener('click', startScan);
$('demoBtn').addEventListener('click', () => { bridge.call('clear_error'); bridge.call('start_demo'); });
$('linkAction').addEventListener('click', () => {
  const link = S.snap ? S.snap.link : 'idle';
  if (link === 'idle') startScan();
  else bridge.call('disconnect');
});

/* ---------------- dial ---------------- */
const DIAL = { cx: 200, cy: 205, a0: -135, a1: 135 };
function dialRange() {
  const r = (caps() && caps().temp_range) || [8, 36];
  return [r[0], r[1]];
}
function angleFor(t) {
  const [lo, hi] = dialRange();
  return DIAL.a0 + (Math.min(hi, Math.max(lo, t)) - lo) / (hi - lo) * (DIAL.a1 - DIAL.a0);
}
function polar(a, r) {
  const rad = a * Math.PI / 180;
  return [DIAL.cx + r * Math.sin(rad), DIAL.cy - r * Math.cos(rad)];
}
function buildDial() {
  const [lo, hi] = dialRange();
  const g = $('ticks');
  g.innerHTML = '';
  for (let t = lo; t <= hi + 1e-9; t += 0.5) {
    const major = Math.abs(t - Math.round(t / 2) * 2) < 1e-9;
    const a = angleFor(t);
    const [x1, y1] = polar(a, major ? 143 : 150);
    const [x2, y2] = polar(a, 170);
    const line = document.createElementNS('http://www.w3.org/2000/svg', 'line');
    line.setAttribute('x1', x1.toFixed(1)); line.setAttribute('y1', y1.toFixed(1));
    line.setAttribute('x2', x2.toFixed(1)); line.setAttribute('y2', y2.toFixed(1));
    line.setAttribute('stroke-width', major ? 4 : 3);
    line.setAttribute('class', 'tick');
    line.dataset.t = t;
    g.append(line);
  }
  const [sx, sy] = polar(DIAL.a0, 186);
  const [ex, ey] = polar(DIAL.a1, 186);
  $('scaleMin').setAttribute('x', sx.toFixed(0)); $('scaleMin').setAttribute('y', (sy + 18).toFixed(0));
  $('scaleMax').setAttribute('x', ex.toFixed(0)); $('scaleMax').setAttribute('y', (ey + 18).toFixed(0));
}
function renderDial(s) {
  const [lo, hi] = dialRange();
  const sig = `${lo}-${hi}-${document.documentElement.dataset.theme}`;
  if (sig !== S.dialSig) { buildDial(); S.dialSig = sig; }
  $('scaleMin').textContent = Math.round(toDisp(lo)) + '°';
  $('scaleMax').textContent = Math.round(toDisp(hi)) + '°';
  const room = s ? s.cabin_temp : null;
  $('ticks').querySelectorAll('.tick').forEach((ln) => {
    const t = +ln.dataset.t;
    ln.setAttribute('stroke', room != null && t <= room + 0.01 ? heatColor(t) : S.colors.track);
  });
  $('roomTemp').textContent = fmtTemp(room);
  $('roomUnit').textContent = unit();

  // target notch (thermostat mode only)
  const mark = $('targetMark');
  const thermo = s && s.mode === 'temperature';
  const target = S.drag ? S.drag.value : (S.targetDraft != null ? S.targetDraft
    : (S.pending.temp ? S.pending.temp.value : (s ? s.set_temp : null)));
  mark.classList.toggle('is-hidden', !(thermo && target != null && controllable()));
  if (thermo && target != null) {
    const a = angleFor(target);
    const [x, y] = polar(a, 188);
    mark.setAttribute('transform', `translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${a + 180})`);
  }

  // ember glow follows real heat output
  let glow = 0;
  if (s) {
    const gear = s.gear || s.set_level || 5;
    glow = { running: 0.35 + 0.065 * gear, ignition: 0.3, self_test: 0.12, cooldown: 0.18, ventilation: 0 }[s.phase] || 0;
  }
  const ember = $('ember');
  const themeK = document.documentElement.dataset.theme === 'light' ? 0.55 : 1;
  ember.style.opacity = (glow * themeK).toFixed(2);
  ember.classList.toggle('is-live', !!s && s.phase === 'running');
  const anim = !s ? null : ({ running: 'flame', ignition: 'plug', self_test: 'plug', cooldown: 'fan', ventilation: 'fan' })[s.phase];
  if (anim) $('dialAnim').dataset.anim = anim; else delete $('dialAnim').dataset.anim;
  document.querySelector('.app').classList.toggle('is-warm', glow > 0.25);

  let sub = '';
  if (s) {
    if (thermo && target != null) {
      sub = `Target ${fmtTarget(target)}°`;
      if (s.power_on && s.gear) sub += `, running at level ${s.gear}`;
    } else if (s.mode === 'level' && s.set_level != null) {
      sub = `Fixed level ${s.set_level}`;
    } else if (s.mode) {
      sub = MODE_NAMES[s.mode] || '';
    }
  }
  $('dialSub').textContent = sub || ' ';
}
function dialPointerTemp(ev) {
  const svg = $('dial');
  const pt = svg.createSVGPoint();
  pt.x = ev.clientX; pt.y = ev.clientY;
  const p = pt.matrixTransform(svg.getScreenCTM().inverse());
  let a = Math.atan2(p.x - DIAL.cx, DIAL.cy - p.y) * 180 / Math.PI;
  a = Math.max(DIAL.a0, Math.min(DIAL.a1, a));
  const [lo, hi] = dialRange();
  return Math.round(lo + (a - DIAL.a0) / (DIAL.a1 - DIAL.a0) * (hi - lo));
}
$('targetMark').addEventListener('pointerdown', (ev) => {
  if (!controllable()) return;
  ev.preventDefault();
  $('targetMark').setPointerCapture(ev.pointerId);
  $('targetMark').classList.add('is-dragging');
  S.drag = { value: dialPointerTemp(ev) };
  safeRender();
});
$('targetMark').addEventListener('pointermove', (ev) => {
  if (!S.drag) return;
  S.drag.value = dialPointerTemp(ev);
  safeRender();
});
$('targetMark').addEventListener('pointerup', () => {
  if (!S.drag) return;
  const v = S.drag.value;
  S.drag = null;
  $('targetMark').classList.remove('is-dragging');
  sendTarget(v);
});

/* ---------------- controls ---------------- */
$('powerBtn').addEventListener('click', () => {
  const s = st();
  if (!s || S.pending.power || Date.now() < (S.powerHoldUntil || 0)) return;
  S.powerHoldUntil = Date.now() + 1500;
  if (!isOn(s)) { cmd('power', [true], 'power', true, 'start the heater'); return; }
  // Stop runs the shutdown sequence; with burn-off first the heater stays lit for a while,
  // so the programme card (not the pending marker) shows progress.
  if (S.cfg && S.cfg.burn_off_on_stop && s.phase === 'running') runAction('stop_heater', [false], 'stop the heater');
  else cmd('stop_heater', [false], 'power', false, 'stop the heater');
});
async function runAction(method, args, label) {
  let res;
  try { res = await bridge.call(method, ...args); } catch (e) { res = { ok: false, error: String(e) }; }
  if (!res || !res.ok) toast(`Couldn't ${label}: ${(res && res.error) || 'no response'}`, 'error');
  safeRender();
  return res;
}
$('estopBtn').addEventListener('click', async () => {
  const res = await runAction('emergency_stop', [], 'send the emergency stop');
  if (res && res.ok) {
    toast(res.queued
      ? 'Emergency stop armed. It will be sent the moment the heater reconnects.'
      : 'Emergency stop sent. Fuel is off; the fan keeps running to cool the heater.', 'error');
  }
});
const prog = () => (S.snap && S.snap.program) || {};
const holdQuick = () => { S.quickHoldUntil = Date.now() + 1500; safeRender(); };
$('turboBtn').addEventListener('click', () => {
  if (Date.now() < (S.quickHoldUntil || 0)) return;
  holdQuick();
  if (prog().program === 'turbo') runAction('cancel_program', [], 'end turbo');
  else runAction('turbo', [null], 'start turbo');
});
$('burnBtn').addEventListener('click', () => {
  if (Date.now() < (S.quickHoldUntil || 0)) return;
  holdQuick();
  if (prog().program === 'burn_off') runAction('cancel_program', [], 'end the burn-off');
  else runAction('burn_off_now', [null], 'start the burn-off');
});
$('primeBtn').addEventListener('click', () => {
  if (Date.now() < (S.quickHoldUntil || 0)) return;
  holdQuick();
  const s = st();
  const priming = s && s.phase === 'priming';
  cmd('prime_pump', [!priming], 'prime', !priming, priming ? 'stop priming' : 'prime the fuel pump');
});
$('programCard').querySelector('#programCancel').addEventListener('click', () => {
  runAction('cancel_program', [], prog().program === 'shutdown' ? 'stop now' : 'cancel');
});
function sendTarget(c) {
  const [lo, hi] = dialRange();
  // whole steps in the unit the user sees, so every °F value is reachable
  c = isF() ? fromDisp(Math.round(toDisp(c))) : Math.round(c);
  c = Math.max(lo, Math.min(hi, c));
  S.targetDraft = null;
  cmd('set_temp', [c], 'temp', c, `the target temperature`);
}
function nudgeTarget(dir) {
  const s = st();
  if (!s) return;
  const base = S.targetDraft != null ? S.targetDraft
    : (S.pending.temp ? S.pending.temp.value : (s.set_temp != null ? s.set_temp : 20));
  // step one display unit
  const next = fromDisp(Math.round(toDisp(base)) + dir);
  const [lo, hi] = dialRange();
  S.targetDraft = Math.max(lo, Math.min(hi, isF() ? next : Math.round(next)));
  clearTimeout(S.targetTimer);
  S.targetTimer = setTimeout(() => sendTarget(S.targetDraft), 600);
  safeRender();
}
$('tMinus').addEventListener('click', () => nudgeTarget(-1));
$('tPlus').addEventListener('click', () => nudgeTarget(1));

function renderModes(s, c) {
  const seg = $('modeSeg');
  const modes = c ? c.modes : ['temperature', 'level'];
  const order = ['temperature', 'level', 'ventilation', 'boost'].filter((m) => modes.includes(m));
  const sig = order.join(',');
  if (seg.dataset.sig !== sig) {
    seg.innerHTML = '';
    for (const m of order) {
      const b = document.createElement('button');
      b.setAttribute('role', 'radio');
      b.dataset.mode = m;
      b.innerHTML = `<svg class="ico"><use href="#${MODE_ICONS[m] || 'i-bars'}"/></svg>`;
      b.append(MODE_NAMES[m] || m);
      b.addEventListener('click', () => {
        const cur = st();
        if (!cur || cur.mode === m) return;
        clearTimeout(S.targetTimer);   // a queued target must not land after the mode changed
        S.targetDraft = null;
        cmd('set_mode', [m], 'mode', m, `the mode to ${(MODE_NAMES[m] || m).toLowerCase()}`);
      });
      seg.append(b);
    }
    seg.dataset.sig = sig;
  }
  const shown = S.pending.mode ? S.pending.mode.value : (s && s.mode);
  seg.querySelectorAll('button').forEach((b) => {
    b.setAttribute('aria-checked', String(b.dataset.mode === shown));
    b.disabled = !controllable();
  });
  $('modeHelp').textContent = MODE_HELP[shown] || '';
}

function renderLevels(s, c) {
  const box = $('levels');
  const [lo, hi] = (c && c.level_range) || [1, 10];
  const sig = `${lo}-${hi}`;
  if (box.dataset.sig !== sig) {
    box.innerHTML = '';
    box.style.gridTemplateColumns = `repeat(${hi - lo + 1}, 1fr)`;
    for (let i = lo; i <= hi; i++) {
      const b = document.createElement('button');
      b.className = 'lv';
      b.setAttribute('role', 'radio');
      b.setAttribute('aria-label', `Level ${i}`);
      b.style.height = `${28 + 72 * (i - lo) / Math.max(1, hi - lo)}%`;
      b.dataset.level = i;
      b.addEventListener('click', () => cmd('set_level', [i], 'level', i, `the heat output to level ${i}`));
      box.append(b);
    }
    box.dataset.sig = sig;
  }
  const level = S.pending.level ? S.pending.level.value : (s ? s.set_level : null);
  box.querySelectorAll('.lv').forEach((b) => {
    const i = +b.dataset.level;
    b.style.background = level != null && i <= level ? heatColor(levelTemp(i)) : '';
    b.setAttribute('aria-checked', String(i === level));
    b.disabled = !controllable();
  });
  $('levelVal').textContent = level != null ? `Level ${level}` : 'Level --';
  const pend = $('levelPending');
  pend.hidden = !S.pending.level;
  if (S.pending.level) pend.textContent = `Setting level ${S.pending.level.value}`;
}

function statusText(s) {
  if (!s) return '';
  switch (s.phase) {
    case 'self_test': return 'Running its self-test';
    case 'ignition': return 'Igniting. The glow plug is heating up.';
    case 'running':
      if (s.mode === 'temperature' && s.set_temp != null) return `Heating to ${fmtTarget(s.set_temp)}°`;
      return s.set_level ? `Heating at level ${s.set_level}` : 'Heating';
    case 'cooldown': return 'Cooling down. The fan runs until the heat exchanger is cool.';
    case 'shutting_down': return 'Shutting down';
    case 'priming': return s.priming_remaining_s > 0 ? `Priming fuel pump (${s.priming_remaining_s}s)` : 'Priming fuel pump';
    case 'ventilation': return 'Fan only, no fuel burning';
    case 'off': case 'standby': return 'Standby';
    default: return s.power_on ? 'Running' : 'Standby';
  }
}

function renderPhases(s) {
  let phase = s ? s.phase : null;
  if (phase === 'off') phase = 'standby';
  if (phase === 'shutting_down') phase = 'cooldown';
  const vent = phase === 'ventilation';
  const priming = phase === 'priming';
  const idx = vent ? 3 : priming ? 0 : PHASE_ORDER.indexOf(phase);
  const colors = [S.colors.frost, S.colors.steel, S.colors.amber, S.colors.ember, S.colors.steel];
  document.querySelectorAll('#phases li').forEach((li, i) => {
    li.classList.toggle('is-now', i === idx);
    li.classList.toggle('is-done', idx > 0 && i < idx && i > 0);
    li.style.setProperty('--ph-color', vent && i === 3 ? S.colors.frost : colors[i]);
    if (i === 0) li.lastChild.textContent = priming ? 'Priming' : 'Standby';
    if (i === 3) li.lastChild.textContent = vent ? 'Fan only' : 'Heating';
  });
}

const fmtDur = (s) => {
  if (s == null) return '--';
  s = Math.max(0, Math.round(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${String(m).padStart(2, '0')}:${String(sec).padStart(2, '0')}` : `${m}:${String(sec).padStart(2, '0')}`;
};
const fmtHours = (h) => {
  if (h == null) return '--';
  const m = Math.round(h * 60);
  return m >= 60 ? `${Math.floor(m / 60)} h ${String(m % 60).padStart(2, '0')} m` : `${m} min`;
};

function renderReadings(s) {
  // [label, value, unit, icon, chip colour, extra class, extra html]
  const items = [];
  const u = S.snap && S.snap.usage;
  if (s) {
    items.push(['Heat exchanger', s.case_temp != null ? fmtTemp(s.case_temp) : '--', unit(), 'i-waves', 'var(--ember)']);
    const vWarn = s.voltage != null && (s.voltage < 11.5 || s.voltage > 15.5);
    items.push(['Supply voltage', s.voltage != null ? s.voltage.toFixed(1) : '--', 'V', 'i-battery', 'var(--teal)', vWarn ? 'is-warn' : '']);
    if (u) {
      items.push(['Heating time', fmtDur(u.session_run_s), '', 'i-clock', 'var(--violet)']);
      items.push(['Fuel left (est.)', u.fuel_left_l.toFixed(1), `L (${Math.round(u.fuel_pct)} %)`, 'i-drop', 'var(--teal)',
        u.low ? 'is-low' : '', `<div class="fuel-meter"><i style="width:${u.fuel_pct}%"></i></div>`]);
      items.push(['Time left (est.)', isOn(s) ? fmtHours(u.hours_left) : '--', '', 'i-hourglass', 'var(--amber)']);
    }
    if (s.altitude != null) items.push(['Altitude', String(s.altitude), s.altitude_unit === 'ft' ? 'ft' : 'm', 'i-mountain', 'var(--steel)']);
    if (s.co_ppm != null) items.push(['CO level', String(Math.round(s.co_ppm)), 'ppm', 'i-cloud', 'var(--hot)', s.co_ppm >= 50 ? 'is-warn' : '']);
    if (s.remaining_min != null) {
      items.push(['Run time left', `${Math.floor(s.remaining_min / 60)}:${String(s.remaining_min % 60).padStart(2, '0')}`, 'h', 'i-hourglass', 'var(--amber)']);
    }
    if (s.info && s.info['Heater clock']) items.push(['Heater clock', s.info['Heater clock'], '', 'i-clock', 'var(--steel)']);
  }
  $('readings').innerHTML = items.map(([label, value, un, ico, chip, cls, extra]) =>
    `<div class="reading ${cls || ''}"><div class="reading-label"><svg class="ico r-ico" style="--chip:${chip}"><use href="#${ico}"/></svg>${label}</div>` +
    `<div class="reading-value">${value}<span class="reading-unit">${un}</span></div>${extra || ''}</div>`).join('');
}

/* ---------------- programmes, emergency, cool-down ---------------- */
const PROGRAM_COPY = {
  turbo: { title: 'Turbo', ico: 'i-bolt', colour: 'var(--amber)' },
  burn_off: { title: 'Burning off soot', ico: 'i-burn', colour: 'var(--ember)' },
  shutdown: { title: 'Shutting down', ico: 'i-burn', colour: 'var(--ember)' },
};
function restoreText(s) {
  return s && s.mode === 'temperature' ? 'your thermostat setting' : 'your previous level';
}
function setRing(frac) {
  const c = 2 * Math.PI * 22;
  $('ringFill').style.strokeDasharray = c.toFixed(1);
  $('ringFill').style.strokeDashoffset = (c * (1 - Math.max(0, Math.min(1, frac)))).toFixed(1);
}
function renderProgram(s) {
  const card = $('programCard');
  const p = prog();
  const seq = $('programSeq');
  const setSeq = (now) => {
    seq.hidden = false;
    const order = ['burn', 'fuel', 'cool', 'done'];
    seq.querySelectorAll('li').forEach((li) => {
      const i = order.indexOf(li.dataset.step), n = order.indexOf(now);
      li.classList.toggle('is-done', i < n);
      li.classList.toggle('is-now', i === n);
    });
  };
  card.classList.remove('is-emergency');
  $('programIco').classList.remove('spin');
  seq.hidden = true;
  let show = true;
  if (p.emergency) {
    card.classList.add('is-emergency');
    $('programIco').querySelector('use').setAttribute('href', '#i-estop');
    $('programTitle').textContent = 'Emergency stop';
    $('programSub').textContent = {
      sending: 'Sending stop until the heater confirms. Fuel is cut; the fan keeps cooling it.',
      confirmed: 'The heater confirmed: fuel is off and the fan is cooling it down. This is normal.',
      failed: "The heater didn't confirm the stop. Switch it off at the heater or its power isolator.",
    }[p.emergency];
    setRing(p.emergency === 'confirmed' ? 1 : 0.25);
    $('programCancel').hidden = true;
  } else if (p.program) {
    const copy = PROGRAM_COPY[p.program];
    card.style.setProperty('--prog', copy.colour);
    $('programIco').querySelector('use').setAttribute('href', '#' + copy.ico);
    $('programTitle').textContent = copy.title;
    const counting = p.remaining_s != null && p.total_s != null && p.remaining_s < p.total_s;
    const left = p.remaining_s == null ? null : fmtDur(p.remaining_s);
    let sub;
    if (p.program === 'turbo') {
      sub = p.total_s == null ? `Full power until you change the setting.`
        : `Full power, ${left} left, then back to ${restoreText(s)}.`;
    } else if (p.program === 'burn_off') {
      sub = `Full power to clear soot, ${left} left, then ${p.then === 'stop' ? 'the heater stops' : `back to ${restoreText(s)}`}.`;
      if (p.reason === 'start') sub = 'Start-up burn-off. ' + sub;
    } else {
      sub = `Burning off soot for ${left}, then the heater shuts down.`;
      setSeq('burn');
    }
    if (!counting && p.total_s != null && s && s.phase !== 'running') sub += ' The timer starts once the heater is fully lit.';
    sub += ' Keep this PC awake until it finishes.';
    $('programSub').textContent = sub;
    setRing(p.total_s ? p.remaining_s / p.total_s : 1);
    $('programCancel').hidden = false;
    $('programCancel').textContent = p.program === 'shutdown' ? 'Stop now' : (p.program === 'turbo' ? 'End turbo' : 'End burn-off');
  } else if (p.finishing === 'failed') {
    card.classList.add('is-emergency');
    $('programIco').querySelector('use').setAttribute('href', '#i-alert');
    $('programTitle').textContent = "The heater didn't confirm the end of the programme";
    $('programSub').textContent = 'It may still be at full power. Check the heater, or press Stop or Emergency stop.';
    setRing(0.25);
    $('programCancel').hidden = true;
  } else if (p.finishing && s && s.phase !== 'cooldown') {
    card.style.setProperty('--prog', 'var(--steel)');
    $('programIco').querySelector('use').setAttribute('href', p.finishing === 'stop' ? '#i-power' : '#i-bars');
    $('programTitle').textContent = p.finishing === 'stop' ? 'Making sure the heater stops' : 'Putting your setting back';
    $('programSub').textContent = 'Waiting for the heater to confirm. The app re-sends it if needed.';
    setRing(0.5);
    $('programCancel').hidden = true;
  } else if (s && s.phase === 'cooldown') {
    card.style.setProperty('--prog', 'var(--frost)');
    $('programIco').querySelector('use').setAttribute('href', '#i-fan');
    $('programIco').classList.add('spin');
    $('programTitle').textContent = 'Cooling down';
    const pct = p.cooldown != null ? ` About ${Math.round(p.cooldown * 100)} % done (approximate).` : '';
    $('programSub').textContent = `Fuel is off. The fan runs until the heat exchanger is cool.${pct}`;
    setRing(p.cooldown != null ? p.cooldown : 0.1);
    setSeq('cool');
    $('programCancel').hidden = true;
  } else {
    show = false;
  }
  card.hidden = !show;
}
function renderQuick(s) {
  const p = prog();
  const ok = controllable();
  const turboOn = p.program === 'turbo', burnOn = p.program === 'burn_off';
  const turboMin = S.cfg ? S.cfg.turbo_minutes : 30;
  $('turboBtn').classList.toggle('is-active', turboOn);
  $('burnBtn').classList.toggle('is-active', burnOn);
  $('turboSub').textContent = turboOn ? (p.remaining_s != null ? `${fmtDur(p.remaining_s)} left. Tap to end` : 'On. Tap to end')
    : (turboMin ? `Full power for ${turboMin} min` : 'Full power until changed');
  $('burnSub').textContent = burnOn ? `${fmtDur(p.remaining_s)} left. Tap to end`
    : `${S.cfg ? S.cfg.burn_off_minutes : 10} min at full power`;
  const c = caps();
  const phase = s ? s.phase : null;
  const priming = S.pending.prime ? S.pending.prime.value : (phase === 'priming');
  const blocked = !!p.emergency || p.program === 'shutdown' || !!S.pending.power || priming
    || Date.now() < (S.powerHoldUntil || 0) || Date.now() < (S.quickHoldUntil || 0)
    || ['cooldown', 'ventilation', 'priming', 'shutting_down'].includes(phase);
  $('turboBtn').disabled = !ok || (blocked && !turboOn);
  $('burnBtn').disabled = !ok || (blocked && !burnOn);
  const pb = $('primeBtn');
  const showPrime = !!(c && c.supports_priming);
  pb.hidden = !showPrime;
  if (showPrime) {
    pb.classList.toggle('is-active', priming);
    $('primeTitle').textContent = S.pending.prime ? (priming ? 'Starting pump…' : 'Stopping pump…')
      : (priming ? 'Stop priming' : 'Prime pump');
    $('primeSub').textContent = priming
      ? (s && s.priming_remaining_s > 0 ? `${s.priming_remaining_s}s left · Tap to stop` : 'Tap to stop')
      : 'Standby only';
    const canStartPrime = ok && !p.emergency && !p.program && !p.finishing && !S.pending.power
      && !(s && s.error_code) && !isOn(s) && ['off', 'standby'].includes(phase);
    pb.disabled = !!S.pending.prime || (priming ? (!ok || !!p.emergency) : !canStartPrime);
  }
}
function renderEmergency() {
  const link = S.snap ? S.snap.link : 'idle';
  $('estopBtn').hidden = !(st() && ['connected', 'reconnecting'].includes(link));
}

/* ---------------- charts ---------------- */
function niceStep(raw) {
  const p = Math.pow(10, Math.floor(Math.log10(raw || 1)));
  const n = raw / p;
  return (n <= 1 ? 1 : n <= 2 ? 2 : n <= 5 ? 5 : 10) * p;
}
function drawChart(cv, panes, minutes, hoverX) {
  const W = cv.clientWidth, H = cv.clientHeight;
  if (!W || !H) return null;
  const dpr = window.devicePixelRatio || 1;
  if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) {
    cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr);
  }
  const ctx = cv.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, W, H);
  const C = S.colors;
  const now = Date.now() / 1000, t0 = now - minutes * 60;
  const pts = S.history.filter((p) => p.t >= t0 - 2);
  const titled = panes.some((p) => p.title);
  const L = 46, R = 14, T = titled ? 24 : 6, B = 22, GAP = titled ? 40 : 22;
  const x = (t) => L + (t - t0) / (now - t0) * (W - L - R);
  const totalFrac = panes.reduce((a, p) => a + p.frac, 0);
  const avail = H - T - B - GAP * (panes.length - 1);
  ctx.font = '11px Bahnschrift, "Segoe UI", sans-serif';
  let y0 = T;
  const laid = [];
  for (const pane of panes) {
    const h = avail * pane.frac / totalFrac;
    const vals = [];
    pane.series.forEach((s) => pts.forEach((p) => { const v = s.get(p); if (v != null) vals.push(v); }));
    let lo = vals.length ? Math.min(...vals) : pane.empty[0];
    let hi = vals.length ? Math.max(...vals) : pane.empty[1];
    if (hi - lo < pane.minSpan) { const m = (hi + lo) / 2; lo = m - pane.minSpan / 2; hi = m + pane.minSpan / 2; }
    const step = niceStep((hi - lo) / (h > 140 ? 5 : 2));
    lo = Math.floor(lo / step) * step; hi = Math.ceil(hi / step) * step;
    const y = (v) => y0 + h - (v - lo) / (hi - lo) * h;

    ctx.lineWidth = 1; ctx.strokeStyle = C.line; ctx.fillStyle = C.faint;
    ctx.textAlign = 'right'; ctx.textBaseline = 'middle';
    for (let v = lo; v <= hi + step * 1e-6; v += step) {
      const yy = Math.round(y(v)) + 0.5;
      ctx.beginPath(); ctx.moveTo(L, yy); ctx.lineTo(W - R, yy); ctx.stroke();
      ctx.fillText(+v.toFixed(2) + (pane.tickUnit || ''), L - 8, yy);
    }
    if (pane.title) {
      ctx.save();
      ctx.font = '600 12px "Segoe UI Variable Text", "Segoe UI", sans-serif';
      ctx.textAlign = 'left'; ctx.textBaseline = 'bottom'; ctx.fillStyle = C.muted;
      ctx.fillText(pane.title, L, y0 - 11);
      ctx.restore();
    }
    for (const s of pane.series) {
      let stroke = s.color;
      if (s.heat) {
        const g = ctx.createLinearGradient(0, y(hi), 0, y(lo));
        for (let k = 0; k <= 4; k++) {
          const v = hi - (hi - lo) * k / 4;
          g.addColorStop(k / 4, heatColor(isF() ? (v - 32) * 5 / 9 : v));
        }
        stroke = g;
      }
      ctx.setLineDash(s.dash ? [5, 5] : []);
      ctx.lineWidth = s.width || 2; ctx.lineJoin = 'round'; ctx.lineCap = 'round'; ctx.strokeStyle = stroke;
      ctx.beginPath();
      let open = false, prevT = null;
      const segs = [];
      for (const p of pts) {
        const v = s.get(p);
        if (v == null || (prevT != null && p.t - prevT > 15)) { open = false; }
        if (v != null) {
          if (!open) { ctx.moveTo(x(p.t), y(v)); segs.push([]); open = true; } else ctx.lineTo(x(p.t), y(v));
          segs[segs.length - 1].push([x(p.t), y(v)]);
        }
        prevT = p.t;
      }
      ctx.stroke();
      ctx.setLineDash([]);
      if (s.fill && segs.length) {
        ctx.save(); ctx.globalAlpha = 0.13; ctx.fillStyle = stroke;
        for (const seg of segs) {
          if (seg.length < 2) continue;
          ctx.beginPath(); ctx.moveTo(seg[0][0], y0 + h);
          seg.forEach(([px, py]) => ctx.lineTo(px, py));
          ctx.lineTo(seg[seg.length - 1][0], y0 + h); ctx.closePath(); ctx.fill();
        }
        ctx.restore();
      }
    }
    laid.push({ pane, y, y0, h });
    y0 += h + GAP;
  }
  // time axis
  const every = minutes <= 5 ? 60 : minutes <= 15 ? 180 : 600;
  ctx.fillStyle = C.faint; ctx.textAlign = 'center'; ctx.textBaseline = 'top';
  for (let t = Math.ceil(t0 / every) * every; t <= now; t += every) {
    const d = new Date(t * 1000);
    ctx.fillText(`${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`, x(t), H - B + 7);
  }
  if (!pts.length) {
    ctx.fillStyle = C.muted; ctx.textAlign = 'center'; ctx.textBaseline = 'middle';
    ctx.fillText('Readings will appear here once the heater reports in.', (L + W - R) / 2, (T + H - B) / 2);
    return null;
  }
  if (hoverX == null || hoverX < L || hoverX > W - R) return null;
  const tH = t0 + (hoverX - L) / (W - L - R) * (now - t0);
  let best = pts[0];
  for (const p of pts) if (Math.abs(p.t - tH) < Math.abs(best.t - tH)) best = p;
  const bx = x(best.t);
  ctx.strokeStyle = C.muted; ctx.lineWidth = 1; ctx.setLineDash([3, 4]);
  ctx.beginPath(); ctx.moveTo(bx + 0.5, T); ctx.lineTo(bx + 0.5, H - B); ctx.stroke(); ctx.setLineDash([]);
  const rows = [];
  for (const { pane, y } of laid) {
    for (const s of pane.series) {
      const v = s.get(best);
      if (v == null) continue;
      ctx.fillStyle = s.heat ? heatColor(isF() ? (v - 32) * 5 / 9 : v) : s.color;
      ctx.beginPath(); ctx.arc(bx, y(v), 4, 0, Math.PI * 2); ctx.fill();
      rows.push([s.name, `${v.toFixed(s.digits ?? 1)} ${s.unit}`]);
    }
  }
  return { x: bx, t: best.t, rows };
}
const tempSeries = (key) => (p) => toDisp(p[key]);
function miniPanes() {
  return [{
    frac: 1, minSpan: 4, empty: [10, 25], tickUnit: '°',
    series: [
      { name: 'Room', get: tempSeries('cabin'), heat: true, fill: true, width: 2.5, unit: unit() },
      { name: 'Target', get: tempSeries('target'), color: S.colors.amber, dash: true, width: 1.5, unit: unit(), digits: 0 },
    ],
  }];
}
function bigPanes() {
  return [
    { title: 'Room and target', frac: 3, minSpan: 4, empty: [10, 25], tickUnit: '°', series: miniPanes()[0].series },
    { title: 'Heat exchanger', frac: 1.4, minSpan: 20, empty: [0, 100], tickUnit: '°',
      series: [{ name: 'Heat exchanger', get: tempSeries('case'), color: S.colors.ember, unit: unit(), digits: 0 }] },
    { title: 'Supply voltage', frac: 1, minSpan: 1, empty: [11, 14],
      series: [{ name: 'Supply', get: (p) => p.voltage, color: S.colors.steel, unit: 'V' }] },
  ];
}
function renderLegend(box, entries) {
  const sig = entries.map((e) => e[0]).join('|') + document.documentElement.dataset.theme;
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.innerHTML = entries.map(([name, style, dash]) =>
    `<span><i class="${dash ? 'dash' : ''}" style="${style}"></i>${name}</span>`).join('');
}
function renderCharts() {
  const heatGrad = `background:linear-gradient(90deg, ${heatColor(10)}, ${heatColor(22)}, ${heatColor(32)})`;
  if (S.view === 'dashboard' && !$('panel').hidden) {
    drawChart($('miniChart'), miniPanes(), 15, null);
    renderLegend($('miniLegend'), [['Room', heatGrad], ['Target', `color:${S.colors.amber}`, true]]);
  }
  if (S.view === 'history') {
    const tip = drawChart($('bigChart'), bigPanes(), S.range, S.hoverX);
    renderLegend($('seriesToggles'), [['Room', heatGrad], ['Target', `color:${S.colors.amber}`, true],
      ['Heat exchanger', `background:${S.colors.ember}`], ['Supply voltage', `background:${S.colors.steel}`]]);
    const box = $('chartTip');
    if (tip && tip.rows.length) {
      const d = new Date(tip.t * 1000);
      box.innerHTML = `<b>${d.toLocaleTimeString()}</b>` + tip.rows.map(([n, v]) => `<span>${n}: ${v}</span>`).join('');
      box.hidden = false;
      const cw = $('bigChart').clientWidth;
      box.style.left = `${Math.min(tip.x + 30, cw - 150)}px`;
      box.style.top = '30px';
    } else box.hidden = true;
  }
}
$('bigChart').addEventListener('mousemove', (e) => { S.hoverX = e.offsetX; renderCharts(); });
$('bigChart').addEventListener('mouseleave', () => { S.hoverX = null; renderCharts(); });
document.querySelectorAll('#rangeSeg button').forEach((b) => b.addEventListener('click', () => {
  S.range = +b.dataset.range;
  document.querySelectorAll('#rangeSeg button').forEach((x) => x.setAttribute('aria-checked', String(x === b)));
  renderCharts();
}));
window.addEventListener('resize', () => renderCharts());

/* ---------------- settings ---------------- */
function renderHeaterSettings() {
  const c = caps(), s = st();
  const box = $('heaterSettings');
  $('heaterSettingsNote').hidden = !!(c && live());
  if (!c || !live()) { box.innerHTML = ''; S.settingsSig = ''; return; }
  const sig = c.settings.map((x) => x.key).join(',') + (S.snap.family || '');
  if (sig !== S.settingsSig) {
    S.settingsSig = sig;
    box.innerHTML = '';
    if (!c.settings.length) {
      box.innerHTML = '<p class="muted small">This heater does not expose any settings over Bluetooth.</p>';
    }
    for (const spec of c.settings) box.append(settingRow(spec));
  }
  box.querySelectorAll('[data-key]').forEach((row) => {
    const key = row.dataset.key;
    const pend = S.pending['set:' + key];
    const v = pend ? pend.value : (s.settings || {})[key];
    const ctl = row.querySelector('[data-ctl]');
    if (!ctl) return; // action rows have no value to show
    row.querySelector('.pending').hidden = !pend;
    if (document.activeElement === ctl) return;
    if (ctl.tagName === 'SELECT') {
      ctl.value = v == null ? '' : String(v);
    } else if (ctl.type === 'checkbox') {
      ctl.checked = !!v;
    } else if (ctl.type === 'time') {
      ctl.value = v == null ? '' : `${String(Math.floor(v / 60) % 24).padStart(2, '0')}:${String(v % 60).padStart(2, '0')}`;
    } else if (ctl.tagName === 'OUTPUT') {
      ctl.textContent = v == null ? '--' : String(v);
    }
  });
}
function settingRow(spec) {
  const row = document.createElement('div');
  row.className = 'row';
  row.dataset.key = spec.key;
  const text = document.createElement('div');
  text.className = 'row-text';
  text.innerHTML = `<span class="row-label">${spec.label}${spec.experimental ? '<span class="tag-exp">Experimental</span>' : ''}</span>` +
    (spec.help ? `<span class="row-help">${spec.help}</span>` : '') +
    (spec.experimental && !spec.help ? '<span class="row-help">Not confirmed on every heater model.</span>' : '');
  const ctl = document.createElement('div');
  ctl.className = 'row-ctl';
  const pending = document.createElement('span');
  pending.className = 'pending';
  pending.style.position = 'static';
  pending.textContent = 'Saving';
  pending.hidden = true;
  const label = spec.label.toLowerCase();
  const send = (value) => cmd('set_setting', [spec.key, value], 'set:' + spec.key, value, label);
  if (spec.kind === 'choice') {
    const sel = document.createElement('select');
    sel.className = 'input';
    sel.dataset.ctl = '1';
    sel.setAttribute('aria-label', spec.label);
    sel.innerHTML = '<option value="" disabled>Unknown</option>' +
      spec.options.map(([v, l]) => `<option value="${v}">${l}</option>`).join('');
    sel.addEventListener('change', () => send(+sel.value));
    ctl.append(pending, sel);
  } else if (spec.kind === 'bool') {
    const sw = document.createElement('label');
    sw.className = 'switch';
    sw.innerHTML = `<input type="checkbox" data-ctl="1" aria-label="${spec.label}"><span></span>`;
    sw.querySelector('input').addEventListener('change', (e) => send(e.target.checked ? 1 : 0));
    ctl.append(pending, sw);
  } else if (spec.kind === 'time') {
    const inp = document.createElement('input');
    inp.type = 'time';
    inp.className = 'input';
    inp.style.width = '130px';
    inp.dataset.ctl = '1';
    inp.setAttribute('aria-label', spec.label);
    inp.addEventListener('change', () => {
      if (!inp.value) return;
      const [h, m] = inp.value.split(':').map(Number);
      send(h * 60 + m);
    });
    ctl.append(pending, inp);
  } else if (spec.kind === 'int') {
    const wrap = document.createElement('div');
    wrap.className = 'stepper stepper-sm';
    wrap.innerHTML = `<button class="step" aria-label="Decrease ${spec.label}"><svg class="ico"><use href="#i-minus"/></svg></button>` +
      `<output class="step-value" data-ctl="1" aria-label="${spec.label}">--</output>` +
      `<button class="step" aria-label="Increase ${spec.label}"><svg class="ico"><use href="#i-plus"/></svg></button>`;
    const [minus, , plus] = wrap.children;
    const bump = (d) => {
      const cur = S.pending['set:' + spec.key] ? S.pending['set:' + spec.key].value : ((st().settings || {})[spec.key]);
      const base = cur == null ? Math.max(spec.min ?? 0, Math.min(spec.max ?? 0, 0)) : cur;
      const next = Math.max(spec.min ?? -9999, Math.min(spec.max ?? 9999, base + d * (spec.step || 1)));
      if (next !== cur) send(next);
    };
    minus.addEventListener('click', () => bump(-1));
    plus.addEventListener('click', () => bump(1));
    ctl.append(pending, wrap);
  } else if (spec.kind === 'action') {
    const b = document.createElement('button');
    b.className = 'btn btn-quiet btn-small';
    b.textContent = 'Sync now';
    b.addEventListener('click', async () => {
      const res = await bridge.call('set_setting', spec.key, 0);
      toast(res && res.ok ? 'Heater clock set to this PC’s time.' : `Couldn't sync the clock: ${res && res.error}`,
        res && res.ok ? 'info' : 'error');
    });
    ctl.append(b);
  }
  row.append(text, ctl);
  return row;
}

async function saveConfig(patch) {
  const before = Object.assign({}, S.cfg);
  S.cfg = await bridge.call('set_config', patch);
  if (S.cfg.notice) { toast(S.cfg.notice); delete S.cfg.notice; }
  for (const k of Object.keys(patch)) {
    if (['pin', 'neo_password'].includes(k) && String(S.cfg[k]) !== String(patch[k]) && String(before[k]) === String(S.cfg[k])) {
      toast(k === 'pin' ? 'The PIN must be a number from 0 to 9999.' : 'The Neo password must be a whole number.', 'error');
    }
  }
  fillAppSettings();
  if ('theme' in patch || 'style' in patch) applyTheme();
}
function fillAppSettings() {
  const c = S.cfg;
  if (!c) return;
  $('cfgAuto').checked = !!c.auto_connect;
  $('cfgPin').value = String(c.pin).padStart(4, '0');
  $('cfgNeo').value = c.neo_password;
  $('cfgMac').value = c.mac_override || '';
  const poll = String(c.poll_interval_s);
  $('cfgPoll').value = ['0.5', '1', '2', '5'].includes(poll) ? poll : String(parseFloat(poll));
  $('cfgFan').checked = !!c.fan_only_opt_in;
  $('boMinutes').textContent = c.burn_off_minutes;
  $('cfgBoStart').checked = !!c.burn_off_on_start;
  $('cfgBoStop').checked = !!c.burn_off_on_stop;
  $('cfgTurbo').value = ['15', '30', '60', '0'].includes(String(c.turbo_minutes)) ? String(c.turbo_minutes) : '30';
  $('cfgLow').value = ['10', '15', '20', '25'].includes(String(c.low_fuel_pct)) ? String(c.low_fuel_pct) : '15';
  document.querySelectorAll('[data-style-choice]').forEach((b) =>
    b.setAttribute('aria-checked', String(b.dataset.styleChoice === (c.style || 'simple'))));
}
$('cfgFan').addEventListener('change', (e) => saveConfig({ fan_only_opt_in: e.target.checked }));
$('cfgBoStart').addEventListener('change', (e) => saveConfig({ burn_off_on_start: e.target.checked }));
$('cfgBoStop').addEventListener('change', (e) => saveConfig({ burn_off_on_stop: e.target.checked }));
$('cfgTurbo').addEventListener('change', (e) => saveConfig({ turbo_minutes: +e.target.value }));
$('cfgLow').addEventListener('change', (e) => saveConfig({ low_fuel_pct: +e.target.value }));
$('boMinus').addEventListener('click', () => saveConfig({ burn_off_minutes: (S.cfg.burn_off_minutes || 10) - 1 }));
$('boPlus').addEventListener('click', () => saveConfig({ burn_off_minutes: (S.cfg.burn_off_minutes || 10) + 1 }));
document.querySelectorAll('[data-style-choice]').forEach((b) =>
  b.addEventListener('click', () => saveConfig({ style: b.dataset.styleChoice })));

/* fuel & run time (per heater; needs a connection) */
const num = (v) => { const n = parseFloat(String(v).replace(',', '.')); return Number.isFinite(n) ? n : null; };
$('refillBtn').addEventListener('click', async () => {
  const added = num($('refillLitres').value);
  const res = await runAction('refill', [added], 'record the refill');
  if (res && res.ok) {
    $('refillLitres').value = '';
    toast(added && res.factor != null
      ? `Tank marked full. Fuel-use calibration is now ${Math.round(res.factor * 100)} % of the standard figures.`
      : 'Tank marked full.');
  }
});
$('tankLitres').addEventListener('change', (e) => { const v = num(e.target.value); if (v) runAction('set_tank', [v], 'set the tank size'); });
const saveRates = () => {
  const lo = num($('lphMin').value), hi = num($('lphMax').value);
  if (lo && hi) runAction('set_rates', [lo, hi], 'set the fuel use');
};
$('lphMin').addEventListener('change', saveRates);
$('lphMax').addEventListener('change', saveRates);
$('resetRun').addEventListener('click', () => runAction('reset_run_total', [], 'reset the total'));
function renderUsageSettings() {
  const u = S.snap && S.snap.usage;
  $('usageNote').hidden = !!u;
  $('usageRows').hidden = !u;
  if (!u) return;
  $('fuelBig').innerHTML = `${u.fuel_left_l.toFixed(1)} L<small>${Math.round(u.fuel_pct)} % of ${u.tank_l} L` +
    `${u.rate_lph ? `, using about ${u.rate_lph.toFixed(2)} L/h` : ''}</small>`;
  const focus = document.activeElement;
  if (focus !== $('tankLitres')) $('tankLitres').value = u.tank_l;
  if (focus !== $('lphMin')) $('lphMin').value = u.lph_min.toFixed(2);
  if (focus !== $('lphMax')) $('lphMax').value = u.lph_max.toFixed(2);
  $('totalRun').textContent = `${(u.total_run_s / 3600).toFixed(1)} hours on this heater`;
  $('fuelHelp').textContent = `Counted from heat output while the app is connected.` +
    (Math.abs(u.factor - 1) > 0.01 ? ` Calibrated by ${(u.factor * 100).toFixed(0)} % from your refills.` : '');
}
$('cfgAuto').addEventListener('change', (e) => saveConfig({ auto_connect: e.target.checked }));
$('cfgPin').addEventListener('change', (e) => saveConfig({ pin: e.target.value }));
$('cfgNeo').addEventListener('change', (e) => saveConfig({ neo_password: e.target.value }));
$('cfgMac').addEventListener('change', (e) => saveConfig({ mac_override: e.target.value }));
$('cfgPoll').addEventListener('change', (e) => saveConfig({ poll_interval_s: e.target.value }));

/* ---------------- diagnostics ---------------- */
const isPoll = (e) => e.note === 'status request' || e.note === 'status';
const DIR_NAMES = { tx: 'Sent', rx: 'Received', info: 'Info', error: 'Error' };
function logRow(e) {
  const tr = document.createElement('tr');
  const d = new Date(e.t * 1000);
  const time = d.toLocaleTimeString([], { hour12: false }) + '.' + String(d.getMilliseconds()).padStart(3, '0');
  tr.innerHTML = `<td>${time}</td><td class="dir dir-${e.dir}">${DIR_NAMES[e.dir] || e.dir}</td><td></td><td></td>`;
  tr.children[2].textContent = e.hex;
  tr.children[3].textContent = e.note;
  return tr;
}
function rebuildLog() {
  const body = $('logBody');
  body.innerHTML = '';
  S.logRendered = 0;
  appendLog();
}
function appendLog() {
  if (S.view !== 'diagnostics') return;
  const box = $('logBox');
  const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 40;
  const showPolls = $('showPolls').checked;
  const frag = document.createDocumentFragment();
  for (let i = S.logRendered; i < S.log.length; i++) {
    const e = S.log[i];
    if (!showPolls && isPoll(e)) continue;
    frag.append(logRow(e));
  }
  S.logRendered = S.log.length;
  const body = $('logBody');
  body.append(frag);
  while (body.children.length > 1500) body.firstChild.remove();
  if (atBottom) box.scrollTop = box.scrollHeight;
}
$('showPolls').addEventListener('change', rebuildLog);
$('exportLog').addEventListener('click', async () => {
  const res = await bridge.call('export_log');
  toast(res.ok ? `Log saved to ${res.path}` : `Couldn't save the log: ${res.error}`, res.ok ? 'info' : 'error');
});
$('clearLog').addEventListener('click', async () => {
  await bridge.call('clear_log');
  S.log = [];
  rebuildLog();
});
function renderFacts() {
  const snap = S.snap || {};
  const s = st();
  const facts = [
    ['Connection', { idle: 'Not connected', scanning: 'Scanning', connecting: 'Connecting', detecting: 'Identifying protocol',
      connected: 'Connected', reconnecting: 'Reconnecting' }[snap.link] || '--'],
    ['Device', snap.device ? snap.device.name : '--'],
    ['Bluetooth address', snap.device ? snap.device.address : '--'],
    ['Protocol', snap.family_label || '--'],
    ['Last reading', snap.status_age != null ? `${snap.status_age} s ago` : '--'],
  ];
  if (s) {
    facts.push(['Phase (raw code)', s.phase_raw != null ? `${s.phase} (${s.phase_raw})` : s.phase]);
    facts.push(['Fault code', s.error_code != null ? String(s.error_code) : '--']);
    for (const [k, v] of Object.entries(s.info || {})) facts.push([k, v]);
  }
  $('facts').innerHTML = facts.map(([k, v]) => `<div><dt>${k}</dt><dd></dd></div>`).join('');
  $('facts').querySelectorAll('dd').forEach((dd, i) => { dd.textContent = facts[i][1]; });
}

/* ---------------- connection pane & rail ---------------- */
function renderConnection() {
  const snap = S.snap || { link: 'idle', devices: [] };
  const link = snap.link;
  const name = snap.device ? snap.device.name : '';
  const dot = $('linkDot');
  dot.className = 'link-dot' + (link === 'connected' && !(snap.status_age > 6) ? ' is-on'
    : (['connecting', 'detecting', 'reconnecting'].includes(link) || snap.status_age > 6 ? ' is-busy' : ''));
  const titles = { idle: 'Not connected', scanning: 'Not connected', connecting: 'Connecting',
    detecting: 'Identifying heater', connected: name, reconnecting: 'Reconnecting' };
  $('linkTitle').textContent = titles[link] || link;
  let sub = 'No heater selected';
  if (link === 'connected') {
    sub = snap.family_label || 'Unknown protocol';
    if (snap.status_age > 6) sub = `No reply for ${Math.round(snap.status_age)} s`;
  } else if (link !== 'idle' && link !== 'scanning') sub = name;
  else if (S.cfg && S.cfg.last_device_name) sub = `Last used: ${S.cfg.last_device_name}`;
  $('linkSub').textContent = sub;
  $('linkAction').textContent = link === 'idle' || link === 'scanning' ? 'Find heaters'
    : (link === 'connected' ? 'Disconnect' : 'Cancel');

  const showPanel = hasReading() && ['connected', 'reconnecting'].includes(link);
  $('panel').hidden = !showPanel;
  $('connectPane').hidden = showPanel;

  const busy = ['connecting', 'detecting'].includes(link);
  if (!showPanel) {
    if (busy) {
      $('connectTitle').textContent = link === 'connecting' ? `Connecting to ${name}` : 'Identifying the heater';
      $('connectText').textContent = link === 'connecting'
        ? 'This can take up to 20 seconds.'
        : 'Trying each supported protocol to find the one this heater speaks.';
    } else if (link === 'connected' && st() && !snap.error) {
      $('connectTitle').textContent = 'Waiting for the heater';
      $('connectText').textContent = 'Connected. Waiting for its first reading before showing controls.';
    } else if (link === 'connected') {
      $('connectTitle').textContent = st() ? 'The heater needs attention' : 'Heater not recognised';
      $('connectText').textContent = snap.error || 'The device did not answer in a supported protocol.';
    } else {
      $('connectTitle').textContent = 'No heater connected';
      $('connectText').textContent = snap.error ||
        'Close the phone app first. The heater only talks to one device at a time. Then find it here.';
    }
    $('scanBtn').disabled = busy || snap.scanning;
    $('demoBtn').disabled = busy;
    $('scanBtn').textContent = snap.scanning ? 'Searching…' : 'Find heaters';
    const devs = snap.devices || [];
    $('devicesBox').hidden = !(snap.scanning || devs.length) || busy;
    $('scanSpin').hidden = !snap.scanning;
    const list = $('deviceList');
    const sig = devs.map((d) => d.address + d.rssi).join('|') + (snap.scanning ? 's' : '');
    if (list.dataset.sig !== sig) {
      list.dataset.sig = sig;
      list.innerHTML = '';
      if (!devs.length) {
        list.innerHTML = `<li class="devices-empty">${snap.scanning ? 'Searching for about six seconds…'
          : 'No Bluetooth devices found. Check the heater has power and is within a few metres.'}</li>`;
      }
      for (const d of devs) {
        const li = document.createElement('li');
        const b = document.createElement('button');
        b.className = 'device';
        const bars = d.rssi > -60 ? 4 : d.rssi > -70 ? 3 : d.rssi > -82 ? 2 : 1;
        b.innerHTML = `<span class="device-name"></span>` +
          `<span class="rssi" title="Signal ${d.rssi} dBm">${[1, 2, 3, 4].map((i) => `<i class="${i <= bars ? 'on' : ''}"></i>`).join('')}</span>` +
          `<span class="device-addr"></span>`;
        b.querySelector('.device-name').textContent = d.name;
        b.querySelector('.device-addr').textContent = d.address;
        if (d.heater_hint) {
          const tag = document.createElement('span');
          tag.className = 'device-tag';
          tag.textContent = ' Likely a heater';
          b.querySelector('.device-name').append(tag);
        }
        b.addEventListener('click', () => {
          list.querySelectorAll('.device').forEach((x) => { x.disabled = true; });  // one connect at a time
          bridge.call('clear_error');
          bridge.call('connect', d.address, d.name);
        });
        li.append(b);
        list.append(li);
      }
    }
  }

  // surface new errors once as a toast
  if (snap.error && snap.error !== S.lastError && showPanel) toast(snap.error, 'error');
  S.lastError = snap.error;
}

/* ---------------- dashboard render ---------------- */
function renderDashboard() {
  const s = st(), c = caps();
  const ok = controllable();
  renderDial(s);
  const pb = $('powerBtn');
  const on = S.pending.power ? S.pending.power.value : isOn(s);
  pb.setAttribute('aria-pressed', String(on));
  pb.classList.toggle('is-pending', !!S.pending.power);
  const priming = S.pending.prime ? S.pending.prime.value : (s && s.phase === 'priming');
  pb.disabled = !ok || !!S.pending.power || Date.now() < (S.powerHoldUntil || 0) || (!on && priming);
  $('powerLabel').textContent = S.pending.power ? (on ? 'Starting…' : 'Stopping…')
    : (prog().program === 'shutdown' ? 'Stop now' : (on ? 'Stop heater' : 'Start heater'));
  $('statusLine').textContent = S.snap && S.snap.link === 'reconnecting'
    ? 'Connection lost. Showing the last readings while reconnecting.' : statusText(s);

  renderModes(s, c);
  const mode = S.pending.mode ? S.pending.mode.value : (s && s.mode);
  const thermo = mode === 'temperature';
  $('targetField').hidden = !thermo;
  $('levelField').hidden = thermo;
  $('targetField').classList.toggle('is-disabled', !ok);
  $('levelField').classList.toggle('is-disabled', !ok);
  const target = S.targetDraft != null ? S.targetDraft : (S.pending.temp ? S.pending.temp.value : (s && s.set_temp));
  $('targetVal').textContent = target != null ? `${fmtTarget(target)}°` : '--';
  const tp = $('targetPending');
  tp.hidden = !(S.pending.temp || S.targetDraft != null);
  tp.textContent = S.targetDraft != null ? 'Release to send' : 'Sending';
  const [lo, hi] = dialRange();
  $('tMinus').disabled = !ok || (target != null && target <= lo);
  $('tPlus').disabled = !ok || (target != null && target >= hi);
  renderLevels(s, c);
  renderPhases(s);
  renderReadings(s);
  renderQuick(s);
  renderProgram(s);

  const age = S.snap ? S.snap.status_age : null;
  const stale = S.snap && S.snap.link === 'connected' && age != null && age > 6;
  $('panel').classList.toggle('is-stale', !!stale);
  $('staleNote').hidden = !stale;
  if (stale) $('staleNote').textContent = `No reply from the heater for ${Math.round(age)} s. These readings may be out of date.`;

  const locked = S.snap && S.snap.controls_locked;
  $('lockedNote').hidden = !locked;
  if (locked) $('lockedNote').textContent = locked;

  const fault = s && s.error_text;
  $('fault').hidden = !fault;
  if (fault) {
    $('faultText').textContent = `${s.error_text}${s.error_code ? ` (code E-${String(s.error_code).padStart(2, '0')})` : ''}`;
  }
}

function render() {
  if (!S.colors) readColors();
  settlePending();
  renderConnection();
  renderEmergency();
  if (S.view === 'dashboard') renderDashboard();
  if (S.view === 'settings') { renderHeaterSettings(); renderUsageSettings(); }
  if (S.view === 'diagnostics') { renderFacts(); appendLog(); }
  renderCharts();
}

/* ---------------- polling loop ---------------- */
function apply(snap) {
  if (snap.seq < S.seq) { S.history = []; S.log = []; S.logRendered = 0; $('logBody').innerHTML = ''; }
  const key = snap.device ? snap.device.address : null;
  if (key && key !== S.deviceKey) { S.history = []; S.pending = {}; }
  if (key) S.deviceKey = key;
  if (snap.history.length) S.history.push(...snap.history);
  if (S.history.length > 3600) S.history.splice(0, S.history.length - 3600);
  if (snap.log.length) S.log.push(...snap.log);
  if (S.log.length > 2000) {
    const drop = S.log.length - 2000;
    S.log.splice(0, drop);
    S.logRendered = Math.max(0, S.logRendered - drop);
  }
  S.seq = snap.seq;
  S.snap = snap;
  const low = !!(snap.usage && snap.usage.low);
  if (low && !S.lowWarned) {
    toast(`Fuel is low: about ${snap.usage.fuel_left_l.toFixed(1)} L left (estimate). Refill soon to avoid running dry.`, 'error');
  }
  S.lowWarned = low;
}
async function tick() {
  try {
    const snap = await bridge.call('get_snapshot', S.seq);
    if (snap) { apply(snap); safeRender(); }
  } catch (e) {
    console.error('snapshot failed', e);
  } finally {
    setTimeout(tick, document.hidden ? 1500 : 300);   // the loop must never stop
  }
}

(async function init() {
  readColors();
  try {
    S.cfg = await bridge.call('get_config');
    const info = await bridge.call('app_info');
    $('about').textContent = `${info.name} ${info.version} (revision ${info.revision}${info.build_date ? `, built ${info.build_date}` : ''}). ` +
      'Speaks AirHeaterBLE (AA55/AA66), Sunster V2.1, Sunster Neo, HeaterCC and HeatGenie / Boygu heaters. Open source under the MIT License.';
  } catch (e) {
    S.cfg = { theme: 'system' };
  }
  fillAppSettings();
  applyTheme();
  tick();
})();
