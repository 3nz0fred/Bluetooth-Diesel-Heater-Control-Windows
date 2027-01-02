'use strict';
/* Bluetooth Diesel Heater Control UI. Shows only what the heater reports; requested changes
   are marked "pending" until the heater confirms them. */

const $ = (id) => document.getElementById(id);
const PHASE_ORDER = ['standby', 'self_test', 'ignition', 'running', 'cooldown'];
const MODE_ICONS = { temperature: 'i-thermo', level: 'i-bars', ventilation: 'i-fan', boost: 'i-bolt', start_stop: 'i-power', cleaning: 'i-burn' };
const MODE_NAMES = { temperature: 'Thermostat', level: 'Fixed level', ventilation: 'Fan only', boost: 'Boost', start_stop: 'Auto start/stop', cleaning: 'Clean-out' };
const MODE_HELP = {
  temperature: 'Adjusts its output to hold the room at the target.',
  level: 'Runs at a constant heat output.',
  ventilation: 'Moves air without burning fuel.',
  boost: 'Maximum output.',
  start_stop: 'Stops when the room is warm and lights by itself when it cools. The heater can start with nobody there.',
  cleaning: 'The heater clears itself out, then stops.',
};
const PENDING_TIMEOUT_MS = 9000;

const S = {
  seq: 0, snap: null, history: [], log: [], deviceKey: null,
  view: 'dashboard', cfg: null, pending: {}, range: 15, hoverX: null,
  lastError: null, colors: null, ramp: null, dialSig: '', settingsSig: '', logRendered: 0,
  targetDraft: null, targetTimer: null, drag: null,
  prevAlert: { fault: null, lowV: false, is24v: false, coHigh: false, lowFuel: false, prog: null, link: 'idle' },
  fxRunning: false, sparks: [], scene: false, panelShown: false,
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
const programmesSupported = () => !!S.snap?.programmes_supported && !S.snap.stop_only && !S.snap.controls_locked;
const caps = () => (S.snap && S.snap.caps) || null;
const shown = () => (S.snap && S.snap.shown) || {};
const useUnits = () => Fmt.use(shown(), S.cfg && S.cfg.clock_12h);
const isF = () => shown().temp_unit === 'F';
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
// a heater with a fault to clear or a password to enter can only be stopped
const free = () => controllable() && !(S.snap && S.snap.stop_only);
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
  // Charts and the dial draw measured heat with this ramp, whatever the theme
  S.colors.amber = g('--h3'); S.colors.ember = g('--h4');
  S.ramp = [[8, g('--h1')], [16, g('--h2')], [23, g('--h3')], [30, g('--h4')], [36, g('--h5')]]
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
const isLightTheme = (t) => t === 'light';
const curThemeName = () => document.documentElement.dataset.theme || 'dark';
const lookKey = () => document.documentElement.dataset.look || '';
const LOOK_MODES = [['system', 'System'], ['light', 'Light'], ['dark', 'Dark'], ['black', 'Black']];
const lookChoice = () => {
  const c = S.cfg || {};
  return { mode: c.look_mode || 'system', colour: c.look_colour || 'slate', surface: c.look_surface || 'glass', custom: c.look_custom || '#ff8a3d' };
};
const isCalm = () => !!(S.cfg && S.cfg.calm_visuals);
function resolvedLook(over = {}) {
  const l = Object.assign(lookChoice(), over);
  if (l.mode === 'system') l.mode = darkQuery.matches ? 'dark' : 'light';
  return l;
}
function setThemeMenuOpen(open) {
  $('themeMenu').hidden = !open;
  $('themeToggle').setAttribute('aria-expanded', String(open));
}
/* One picker, shown in the rail menu and in Settings. */
function buildLook(box) {
  box.innerHTML = `<div class="look">
    <span class="field-label">Look</span>
    <div class="segmented" role="radiogroup" aria-label="Light or dark">${LOOK_MODES.map(([k, n]) => `<button type="button" role="radio" data-look="look_mode" data-value="${k}">${n}</button>`).join('')}</div>
    <div class="look-colours" role="radiogroup" aria-label="Colour theme">${[...Object.keys(Looks.COLOURS), 'custom'].map((k) =>
    `<button type="button" class="look-colour" role="radio" data-look="look_colour" data-value="${k}" title="${k === 'custom' ? 'Custom' : Looks.COLOURS[k].name}"><i></i><span>${k === 'custom' ? 'Custom' : Looks.COLOURS[k].name}</span></button>`).join('')}</div>
    <div class="look-custom"><label>Your colour <input type="color" class="color-swatch" aria-label="Pick your own theme colour"></label>
      <button type="button" class="btn btn-quiet btn-small" data-look-random>Surprise me</button></div>
    <div class="segmented" role="radiogroup" aria-label="Panel style"><button type="button" role="radio" data-look="look_surface" data-value="glass">Glass</button><button type="button" role="radio" data-look="look_surface" data-value="flat">Flat</button></div>
    <p class="look-check" role="status"></p></div>`;
  box.addEventListener('click', (e) => {
    const b = e.target.closest('button[data-look]');       // the page's root carries data-look too
    if (b) saveConfig({ [b.dataset.look]: b.dataset.value });
    else if (e.target.closest('[data-look-random]')) saveConfig({ look_custom: Looks.random(Math.random), look_colour: 'custom' });
  });
  const pick = box.querySelector('input[type=color]');
  // Preview while the picker is open; save once it closes
  pick.addEventListener('input', () => applyTheme({ colour: 'custom', custom: pick.value }));
  pick.addEventListener('change', () => saveConfig({ look_custom: pick.value, look_colour: 'custom' }));
}
function paintLook(box, l, p) {
  const c = lookChoice();
  box.querySelectorAll('[data-look]').forEach((b) =>
    b.setAttribute('aria-checked', String({ look_mode: c.mode, look_colour: l.colour, look_surface: c.surface }[b.dataset.look] === b.dataset.value)));
  box.querySelectorAll('.look-colour').forEach((b) => {
    const q = Looks.make(Object.assign({}, l, { colour: b.dataset.value }));
    b.querySelector('i').style.background = `linear-gradient(135deg, ${q.accent} 0 34%, ${q.accent2} 34% 50%, ${q.raised} 50% 76%, ${q.bg} 76%)`;
  });
  const pick = box.querySelector('input[type=color]');
  if (document.activeElement !== pick) pick.value = l.custom;
  const rows = Looks.check(p), low = rows.filter((x) => x.ratio < x.need), body = rows[0];
  const note = box.querySelector('.look-check');
  note.classList.toggle('is-bad', low.length > 0);
  note.innerHTML = low.length ? `<b>Hard to read:</b> ${low.map((x) => x.label.toLowerCase()).join(', ')}`
    : `<b>Easy to read.</b> Text contrast is at least ${Math.floor(body.ratio * 10) / 10}:1 in this look.`;
}
function applyTheme(over = {}) {
  const l = resolvedLook(over), p = Looks.make(l), root = document.documentElement;
  const vars = { '--bg': p.bg, '--glow': p.glow, '--surface': p.surface, '--raised': p.raised, '--menu': p.menu, '--line': p.line, '--line-soft': p.lineSoft,
    '--track': p.track, '--text': p.text, '--muted': p.muted, '--faint': p.faint, '--accent': p.accent, '--accent2': p.accent2, '--on-accent': p.onAccent,
    '--accent-text': p.accentText, '--amber': p.warn, '--hot': p.bad, '--ok': p.ok, '--frost': p.cold, '--estop': p.stop };
  for (const k in vars) root.style.setProperty(k, vars[k]);
  root.dataset.theme = p.dark ? 'dark' : 'light';
  root.dataset.surface = l.surface;
  root.dataset.black = String(p.black);
  root.dataset.strong = String(p.strong);
  root.dataset.calm = String(isCalm());
  root.dataset.look = [l.mode, l.colour, l.surface, l.colour === 'custom' ? l.custom : ''].join('-');
  const modeName = LOOK_MODES.find(([k]) => k === lookChoice().mode)[1].toLowerCase();
  $('themeLabel').textContent = `${l.colour === 'custom' ? 'Custom' : Looks.COLOURS[l.colour].name}, ${modeName}`;
  paintLook($('themeMenu'), l, p); paintLook($('lookSettings'), l, p);
  const lin = (h) => h.match(/[0-9a-f]{2}/gi).map((v) => parseInt(v, 16) / 255);
  Scene.theme({ day: p.dark ? 0 : 1, glass: l.surface === 'glass', bg0: Looks.sceneColour(p.bg), bg1: Looks.sceneColour(p.black ? p.bg : p.glow),
    tint: lin(p.accent).map((v) => v * v * 1.1), pan: lin(p.raised) });
  readColors();
  S.dialSig = '';
  bridge.call('set_dark_titlebar', p.dark).catch(() => {});
  safeRender();
}
buildLook($('themeMenu')); buildLook($('lookSettings'));
darkQuery.addEventListener('change', () => applyTheme());
$('themeToggle').addEventListener('click', (e) => { e.stopPropagation(); setThemeMenuOpen($('themeMenu').hidden); });
document.addEventListener('click', (e) => {
  if (!$('themeMenu').hidden && !e.target.closest('.theme-picker-wrap')) setThemeMenuOpen(false);
});
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && !$('themeMenu').hidden) { setThemeMenuOpen(false); $('themeToggle').focus(); }
});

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
async function cmd(method, args, pendKey, pendValue, label, owner = S.snap?.device?.address) {
  if (pendKey) S.pending[pendKey] = { value: pendValue, at: Date.now(), label };
  safeRender(); // a drawing bug must never stop a command being sent
  let res;
  try { res = await bridge.call('heater_action', owner, method, args); } catch (e) { res = { ok: false, error: String(e) }; }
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
const betaRemarks = [
    "I know I should’ve stayed on stable. When this annoys me, please remind me I ticked this twice.",
    "I’ve read the warning. I’ve ignored the warning. I look forward to asking why nobody warned me.",
    "I could’ve stayed on stable. Instead, I’ve chosen to find out what the next changelog is about.",
    "I understand that ‘Why did I do this?’ is a perfectly normal part of the beta experience.",
    "Yes, I’m sure. Please save this answer for when I inevitably claim I wasn’t asked.",
    "I understand that stable was right there, completely free, and I deliberately chose this instead.",
    "I have considered the consequences and decided they are a problem for future me.",
    "I accept that the developer may respond to my bug report with a screenshot of this setting.",
    "I would like to participate in the exciting process of discovering why this hasn't been released yet.",
    "I know I shouldn’t. This will annoy me. I’ll wish I’d stayed on stable. Anyway, where’s the download button?",
];

function showView(v) {
  if (v === 'info' && S.view !== 'info') {
    $('betaRemark').textContent = betaRemarks[Math.floor(Math.random() * betaRemarks.length)];
  }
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
$('reconnectBtn').addEventListener('click', () => {
  const c = S.cfg;
  if (c && c.last_device) {
    bridge.call('clear_error');
    bridge.call('connect', c.last_device, c.last_device_name || c.last_device);
  }
});
$('demoBtn').addEventListener('click', () => { bridge.call('clear_error'); bridge.call('start_demo'); });
$('linkAction').addEventListener('click', () => {
  const link = S.snap ? S.snap.link : 'idle';
  if (link === 'idle') { startScan(); return; }
  const p = prog();
  const owed = !!(p.program || p.finishing || p.emergency);
  if (owed && link === 'reconnecting') {
    openModal({
      title: 'Disconnect now?',
      bodyHtml: '<p class="muted">The app still owes a programme ending or stop to the heater. Disconnecting now leaves the heater at its current setting.</p>',
      buttons: [
        { label: 'Keep waiting', cls: 'btn btn-quiet', onClick: closeModal },
        { label: 'Disconnect anyway', cls: 'btn btn-primary', onClick: () => { closeModal(); bridge.call('disconnect'); } },
      ],
    });
    return;
  }
  bridge.call('disconnect');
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
  const sig = `${lo}-${hi}-${lookKey()}`;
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
  const thermo = s && (s.mode === 'temperature' || s.mode === 'start_stop');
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
    glow = { running: 0.35 + 0.065 * gear, ignition: 0.3, self_test: 0.12, cooldown: 0.18, ventilation: 0, cleaning: 0.45 }[s.phase] || 0;
  }
  const ember = $('ember');
  const curTheme = curThemeName();
  const themeK = isLightTheme(curTheme) ? 0.55 : 1;
  ember.style.opacity = (glow * themeK).toFixed(2);
  ember.classList.toggle('is-live', !!s && (s.phase === 'running' || s.phase === 'cleaning'));

  // level inner ring in level mode
  const lvlRing = $('levelRing');
  if (lvlRing) {
    const showLvl = !!s && s.mode === 'level' && s.set_level != null;
    lvlRing.toggleAttribute('hidden', !showLvl);
    if (showLvl) {
      const [, lhi] = (caps() && caps().level_range) || [1, 10];
      const frac = Math.max(0, Math.min(1, s.set_level / Math.max(1, lhi)));
      const aEnd = DIAL.a0 + frac * (DIAL.a1 - DIAL.a0);
      const [x1, y1] = polar(DIAL.a0, 134);
      const [x2, y2] = polar(aEnd, 134);
      const large = (aEnd - DIAL.a0) > 180 ? 1 : 0;
      lvlRing.setAttribute('d', `M ${x1.toFixed(1)} ${y1.toFixed(1)} A 134 134 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`);
    }
  }

  // pending target dashed arc
  const pendArc = $('pendingArc');
  if (pendArc) {
    const showPend = !!S.pending.temp && thermo && target != null;
    pendArc.toggleAttribute('hidden', !showPend);
    if (showPend) {
      const aEnd = angleFor(target);
      const [x1, y1] = polar(DIAL.a0, 177);
      const [x2, y2] = polar(aEnd, 177);
      const large = (aEnd - DIAL.a0) > 180 ? 1 : 0;
      pendArc.setAttribute('d', `M ${x1.toFixed(1)} ${y1.toFixed(1)} A 177 177 0 ${large} 1 ${x2.toFixed(1)} ${y2.toFixed(1)}`);
    }
  }

  const anim = !s ? null
    : (s.phase === 'running' && s.mode === 'ventilation') ? 'fan'
    : ({ running: 'flame', cleaning: 'flame', ignition: 'plug', self_test: 'plug', cooldown: 'fan', ventilation: 'fan', shutting_down: 'fan' })[s.phase];
  if (anim) $('dialAnim').dataset.anim = anim; else delete $('dialAnim').dataset.anim;
  ensureDialFx();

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
$('targetMark').addEventListener('pointercancel', () => {      // the system took the drag away: nothing was chosen
  S.drag = null;
  $('targetMark').classList.remove('is-dragging');
  safeRender();
});

function _wob(t, a, b, c, seed = 0) {
  return Math.sin(t * a + seed) * 0.5 + Math.sin(t * b + 1.7 + seed * 1.3) * 0.3 + Math.sin(t * c + 4.1 - seed) * 0.2;
}
function _tongue(ctx, bx, baseY, hw, h, lean) {
  ctx.beginPath();
  ctx.moveTo(bx - hw, baseY);
  ctx.bezierCurveTo(bx - hw * 1.15, baseY - h * 0.40, bx - hw * 0.35 + lean * 0.35, baseY - h * 0.72, bx + lean, baseY - h);
  ctx.bezierCurveTo(bx + hw * 0.35 + lean * 0.35, baseY - h * 0.62, bx + hw * 1.15, baseY - h * 0.38, bx + hw, baseY);
  ctx.bezierCurveTo(bx + hw * 0.6, baseY + hw * 0.55, bx - hw * 0.6, baseY + hw * 0.55, bx - hw, baseY);
  ctx.closePath();
}
function _drawFlameGlyph(ctx, tt, intensity, curTheme, calm) {
  ctx.save();
  ctx.scale(2, 2); // 44x50 logical units on 88x100 retina canvas
  const light = isLightTheme(curTheme);
  const top = light ? '#ffc21a' : '#ffe27a', mid = light ? '#f26b1d' : '#ff8a2b', bot = light ? '#d62f1f' : '#e0391f';

  if (calm) {
      const g = ctx.createLinearGradient(0, 6, 0, 45);
      g.addColorStop(0, top); g.addColorStop(0.5, mid); g.addColorStop(1, bot);
      ctx.fillStyle = g;
      _tongue(ctx, 22, 42, 11, 34, 0); ctx.fill();
      ctx.fillStyle = '#fff6d6';
      _tongue(ctx, 22, 42, 4.5, 16, 0); ctx.fill();
    ctx.restore();
    return;
  }

  const lv = Math.max(0, Math.min(1, intensity));
  const tall = 27 + 13 * lv, baseY = 45, sway = 3.2 + 2.4 * lv;
  const flick = 0.85 + 0.15 * (0.5 + 0.5 * _wob(tt, 9, 14, 23, 2));
  const bloomR = 32;
  const bg = ctx.createRadialGradient(22, 32, 0, 22, 32, bloomR);
  bg.addColorStop(0, light ? 'rgba(255,138,61,.16)' : 'rgba(255,122,43,.45)');
  bg.addColorStop(1, 'transparent');
  ctx.save();
  ctx.globalAlpha = (0.55 + 0.4 * lv) * flick;
  ctx.fillStyle = bg;
  ctx.beginPath(); ctx.arc(22, 32, bloomR, 0, Math.PI * 2); ctx.fill();
  ctx.restore();

  const lean = sway * _wob(tt, 2.3, 3.7, 6.1);
  const hMain = tall * (1 + 0.07 * _wob(tt, 5.2, 8.3, 12, 1));
  const hL = tall * 0.66 * (1 + 0.12 * _wob(tt, 6.1, 9.7, 13, 3));
  const hR = tall * 0.58 * (1 + 0.12 * _wob(tt, 5.7, 8.9, 14, 7));

  {
    const grad = ctx.createLinearGradient(0, 6, 0, 46);
    grad.addColorStop(0, top); grad.addColorStop(0.45, mid); grad.addColorStop(1, bot);
    ctx.fillStyle = grad;
    ctx.globalAlpha = 0.85;
    _tongue(ctx, 14.5, baseY, 5.4, hL, -2.5 + sway * 1.1 * _wob(tt, 3.1, 4.9, 7.7, 5)); ctx.fill();
    _tongue(ctx, 29.5, baseY, 5.2, hR, 2.5 + sway * 1.1 * _wob(tt, 3.5, 5.3, 8.1, 9)); ctx.fill();
    ctx.globalAlpha = 0.96;
    _tongue(ctx, 22, baseY, 8.6 + 2.6 * lv, hMain, lean); ctx.fill();
    if (light) {
      ctx.strokeStyle = '#a3221a'; ctx.lineWidth = 1.1; ctx.lineJoin = 'round';
      ctx.stroke();
    }
    ctx.fillStyle = top; ctx.globalAlpha = 0.88;
    _tongue(ctx, 22, baseY, 5.4 + 1.5 * lv, tall * 0.62, lean * 0.55); ctx.fill();
    ctx.fillStyle = '#fff6d6'; ctx.globalAlpha = 1;
    _tongue(ctx, 22, baseY + 0.5, 2.9 + 0.8 * lv, tall * 0.34, lean * 0.25); ctx.fill();
  }
  ctx.restore();
}
function _drawPlugGlyph(ctx, tt, curTheme, calm) {
  ctx.save();
  ctx.scale(2, 2);
  const hot = '#ff7a2b', hotInk = isLightTheme(curTheme) ? '#c2410c' : hot, white = '#fff6d6';
  const pulse = calm ? 1 : 0.5 + 0.5 * Math.sin(tt * 5.6);
  const bw = 13, bx = 22 - bw / 2;
  ctx.fillStyle = S.colors ? S.colors.muted : '#9eb0c4';
  ctx.globalAlpha = 0.6;
  ctx.beginPath(); ctx.roundRect(bx, 4, bw, 24, 4); ctx.fill();
  ctx.globalAlpha = 0.85;
  ctx.beginPath(); ctx.roundRect(bx - 2.5, 17, bw + 5, 4.5, 1.5); ctx.fill();
  ctx.globalAlpha = 1;
  const cx = 22, cy = 36;
  if (!calm) {
    const hr = 18 + 8 * pulse;
    const hg = ctx.createRadialGradient(cx, cy, 0, cx, cy, hr);
    hg.addColorStop(0, hot); hg.addColorStop(1, 'transparent');
    ctx.save(); ctx.globalAlpha = 0.55 * (0.5 + 0.5 * pulse); ctx.fillStyle = hg;
    ctx.beginPath(); ctx.arc(cx, cy, hr, 0, Math.PI * 2); ctx.fill(); ctx.restore();
    const u = (tt * 1.1) % 1;
    ctx.strokeStyle = hotInk; ctx.lineWidth = 1.4; ctx.globalAlpha = 0.5 * (1 - u);
    ctx.beginPath(); ctx.arc(cx, cy, 7 + 16 * u, 0, Math.PI * 2); ctx.stroke();
    ctx.globalAlpha = 1;
  }
  ctx.fillStyle = calm ? hotInk : (pulse > 0.55 ? white : hotInk);
  ctx.beginPath(); ctx.roundRect(cx - bw * 0.42, 27, bw * 0.84, 14, bw * 0.42); ctx.fill();
  if (!calm) {
    ctx.strokeStyle = 'rgba(0,0,0,.35)'; ctx.lineWidth = 1;
    for (let i = 0; i < 3; i++) {
      const y = 30 + i * 3.2;
      ctx.beginPath(); ctx.moveTo(cx - bw * 0.4, y); ctx.lineTo(cx + bw * 0.4, y); ctx.stroke();
    }
    for (let i = 0; i < 8; i++) {
      const s = (tt * (1.7 + 0.13 * i) + i * 0.37) % 1;
      const ang = (-160 + i * 20) * Math.PI / 180;
      const reach = 5 + 18 * s, tail = Math.max(0, reach - 4.5 * (1 - s));
      ctx.strokeStyle = white; ctx.globalAlpha = 1 - s; ctx.lineWidth = 1.3; ctx.lineCap = 'round';
      ctx.beginPath();
      ctx.moveTo(cx + Math.cos(ang) * reach, cy + Math.sin(ang) * reach * 0.9);
      ctx.lineTo(cx + Math.cos(ang) * tail, cy + Math.sin(ang) * tail * 0.9);
      ctx.stroke();
    }
  }
  ctx.restore();
}
function _drawFanGlyph(ctx, tt, curTheme, calm) {
  ctx.save();
  ctx.scale(2, 2);
  const col = S.colors ? S.colors.frost : '#6fa8d8';
  const cx = 22, cy = 25, r = 18;
  const angle = calm ? 0 : tt * 7.8;
  const drawBlades = (ang, alpha) => {
    ctx.save();
    ctx.translate(cx, cy); ctx.rotate(ang); ctx.globalAlpha = alpha; ctx.fillStyle = col;
    for (let i = 0; i < 4; i++) {
      ctx.rotate(Math.PI / 2);
      ctx.beginPath();
      ctx.moveTo(0, -0.1 * r);
      ctx.bezierCurveTo(0.45 * r, -0.35 * r, 0.45 * r, -0.85 * r, 0, -r);
      ctx.bezierCurveTo(-0.25 * r, -0.8 * r, -0.25 * r, -0.35 * r, 0, -0.1 * r);
      ctx.closePath(); ctx.fill();
    }
    ctx.restore();
  };
  if (!calm) {
    ctx.save();
    ctx.strokeStyle = col; ctx.lineWidth = 1.3; ctx.lineCap = 'round';
    ctx.globalAlpha = 0.24;
    ctx.beginPath(); ctx.arc(cx, cy, r, angle - 0.35, angle + 1.4); ctx.stroke();
    ctx.globalAlpha = 0.14;
    ctx.beginPath(); ctx.arc(cx, cy, r, angle + 2.8, angle + 4.5); ctx.stroke();
    ctx.restore();
    for (let j = 4; j >= 1; j--) drawBlades(angle - j * 0.22, 0.20 - j * 0.035);
  }
  drawBlades(angle, 0.92);
  ctx.fillStyle = S.colors ? S.colors.text : '#e8eef5';
  ctx.beginPath(); ctx.arc(cx, cy, r * 0.14, 0, Math.PI * 2); ctx.fill();
  ctx.restore();
}
function ensureDialFx() {
  if (S.fxRunning) return;
  const cvs = $('dialFx');
  const gCvs = $('dialGlyph');
  if (!cvs) return;
  const ctx = cvs.getContext('2d');
  const gCtx = gCvs ? gCvs.getContext('2d') : null;
  const shouldAnimate = () => {
    const calm = !!(S.cfg && S.cfg.calm_visuals);
    const s = st();
    const visible = !document.hidden && S.view === 'dashboard' && S.snap && ['connected', 'reconnecting'].includes(S.snap.link);
    const activePhase = s && !['off', 'standby', 'unknown'].includes(s.phase);
    return !calm && !S.scene && visible && activePhase;
  };
  const drawStaticOnce = () => {
    ctx.clearRect(0, 0, 400, 400);
    if (gCtx) gCtx.clearRect(0, 0, 88, 100);
    const s = st();
    const visible = !document.hidden && S.view === 'dashboard' && S.snap && ['connected', 'reconnecting'].includes(S.snap.link);
    const glyphKind = visible && $('dialAnim') ? $('dialAnim').dataset.anim : null;
    if (gCtx && glyphKind) {
      const curTheme = curThemeName();
      const gear = (s && (s.gear || s.set_level)) || 5;
      const inten = Math.max(0, Math.min(1, (gear - 1) / 9));
      const calm = !!(S.cfg && S.cfg.calm_visuals);
      if (glyphKind === 'flame') _drawFlameGlyph(gCtx, 0, inten, curTheme, calm);
      else if (glyphKind === 'plug') _drawPlugGlyph(gCtx, 0, curTheme, calm);
      else if (glyphKind === 'fan') _drawFanGlyph(gCtx, 0, curTheme, calm);
    }
  };
  if (!shouldAnimate()) { drawStaticOnce(); return; }
  S.fxRunning = true;
  let lastTs = 0;
  const tickFx = (ms) => {
    if (!shouldAnimate()) { S.fxRunning = false; drawStaticOnce(); return; }
    if (ms - lastTs < 32) { requestAnimationFrame(tickFx); return; }
    const dt = lastTs ? Math.min(0.1, (ms - lastTs) / 1000) : 0.033;
    lastTs = ms;
    const calm = false;
    const s = st();
    ctx.clearRect(0, 0, 400, 400);
    if (gCtx) gCtx.clearRect(0, 0, 88, 100);
    const curTheme = curThemeName();
    const light = isLightTheme(curTheme);
    const tt = ms / 1000;
    const glyphKind = $('dialAnim') ? $('dialAnim').dataset.anim : null;
    if (gCtx && glyphKind) {
      const gear = (s && (s.gear || s.set_level)) || 5;
      const inten = Math.max(0, Math.min(1, (gear - 1) / 9));
      if (glyphKind === 'flame') _drawFlameGlyph(gCtx, tt, inten, curTheme, calm);
      else if (glyphKind === 'plug') _drawPlugGlyph(gCtx, tt, curTheme, calm);
      else if (glyphKind === 'fan') _drawFanGlyph(gCtx, tt, curTheme, calm);
    }
    if (s) {
      const now = tt;
      if ((s.phase === 'running' || s.phase === 'cleaning') && s.mode !== 'ventilation') {
        const gear = s.gear || s.set_level || 5;
        const maxSparks = Math.min(18, 4 + gear * 2);
        while (S.sparks.length < maxSparks) {
          S.sparks.push({
            x: 184 + (Math.random() - 0.5) * 40,
            y: 132 + Math.random() * 14,
            vy: 18 + Math.random() * (14 + gear * 2),
            vx: (Math.random() - 0.5) * 14,
            life: 0.6 + Math.random() * 0.9,
            age: Math.random() * 0.6,
            size: 1.5 + Math.random() * 2,
          });
        }
        for (let i = S.sparks.length - 1; i >= 0; i--) {
          const sp = S.sparks[i];
          sp.age += dt;
          sp.x += (sp.vx + Math.sin(now * 5 + i) * 6) * dt;
          sp.y -= sp.vy * dt;
          const a = Math.max(0, 1 - sp.age / sp.life);
          if (a <= 0) { S.sparks.splice(i, 1); continue; }
          ctx.fillStyle = light ? `rgba(194, 65, 12, ${a.toFixed(2)})` : `rgba(255, 196, 86, ${a.toFixed(2)})`;
          ctx.beginPath(); ctx.arc(sp.x, sp.y, sp.size, 0, Math.PI * 2); ctx.fill();
        }
        ctx.strokeStyle = light ? 'rgba(194, 65, 12, 0.14)' : 'rgba(240, 168, 64, 0.14)';
        ctx.lineWidth = 1.4;
        for (let r = 0; r < 2; r++) {
          ctx.beginPath();
          for (let deg = -135; deg <= 135; deg += 6) {
            const rad = deg * Math.PI / 180;
            const radPx = 152 + r * 14 + Math.sin(now * 4 + deg * 0.12 + r * 2) * 2.2;
            const x = 200 + radPx * Math.sin(rad);
            const y = 205 - radPx * Math.cos(rad);
            if (deg === -135) ctx.moveTo(x, y); else ctx.lineTo(x, y);
          }
          ctx.stroke();
        }
      } else if (s.phase === 'ignition') {
        S.sparks.length = 0;
        for (let i = 0; i < 6; i++) {
          const ang = (now * 2.2 + i * 1.05);
          const dist = 10 + ((now * 16 + i * 5) % 16);
          const a = 1 - (dist - 10) / 16;
          ctx.fillStyle = `rgba(240, 168, 64, ${a.toFixed(2)})`;
          ctx.beginPath();
          ctx.arc(200 + Math.cos(ang) * dist, 114 + Math.sin(ang) * dist * 0.7, 1.8, 0, Math.PI * 2);
          ctx.fill();
        }
      } else {
        S.sparks.length = 0;
      }
    }
    requestAnimationFrame(tickFx);
  };
  requestAnimationFrame(tickFx);
}

/* ---------------- modals & hold-to-confirm ---------------- */
function openModal({ title, bodyHtml, buttons = [] }) {
  if ($('modalBackdrop').hidden) S.modalFrom = document.activeElement;
  $('modalTitle').textContent = title;
  $('modalBody').innerHTML = bodyHtml;
  const foot = $('modalFoot');
  foot.innerHTML = '';
  for (const b of buttons) {
    const btn = document.createElement('button');
    btn.className = b.cls || 'btn btn-quiet';
    btn.textContent = b.label;
    btn.addEventListener('click', b.onClick);
    foot.append(btn);
  }
  $('modalBackdrop').hidden = false;
  modalBox().focus();      // the box, not a button: a key already on its way must not answer the question
}
const modalBox = () => $('modalBackdrop').firstElementChild;
/* Closed by the app itself: the keyboard goes to no button, so the next Enter can't press one meant for another heater. */
function dropModal() {
  $('modalBackdrop').hidden = true;
  S.modalFrom = null;
  if ($('modalBackdrop').contains(document.activeElement)) document.activeElement.blur();
}
function closeModal() {
  const from = S.modalFrom, key = from && from.closest('[data-key]')?.dataset.key;
  dropModal();
  if (!key) { if (from && from.isConnected) from.focus(); return; }
  // a heater setting: show its real value again, and go to its row (the page leaves a control alone while it has the keyboard)
  S.settingsSig = '';
  safeRender();
  const row = document.querySelector(`[data-key="${key}"]`);
  if (row) { row.tabIndex = -1; row.focus(); }
}
document.addEventListener('keydown', (e) => {
  if ($('modalBackdrop').hidden) return;
  if (e.key === 'Escape') { e.preventDefault(); closeModal(); return; }
  if (e.key !== 'Tab') return;
  const box = modalBox(), stops = [...box.querySelectorAll('button, input, select, textarea, a[href]')].filter((n) => !n.disabled);
  const at = document.activeElement, first = stops[0], last = stops[stops.length - 1];
  const to = !box.contains(at) ? first : e.shiftKey && (at === first || at === box) ? last : !e.shiftKey && at === last ? first : null;
  if (to) { e.preventDefault(); to.focus(); }
});
$('modalClose').addEventListener('click', closeModal);
$('modalBackdrop').addEventListener('click', (e) => { if (e.target === $('modalBackdrop')) closeModal(); });

function bindHoldButton(btn, needsHold, onFire) {
  let timer = null, raf = null, t0 = 0;
  const HOLD_MS = 600;
  const cancel = () => {
    if (timer) { clearTimeout(timer); timer = null; }
    if (raf) { cancelAnimationFrame(raf); raf = null; }
    btn.style.setProperty('--hold-p', '0%');
    btn.classList.remove('is-holding');
  };
  btn.addEventListener('pointerdown', (e) => {
    if (btn.disabled || e.button !== 0) return;
    if (!needsHold()) { onFire(); return; }
    btn.setPointerCapture(e.pointerId);
    t0 = performance.now();
    btn.classList.add('is-holding');
    const step = () => {
      const p = Math.min(100, ((performance.now() - t0) / HOLD_MS) * 100);
      btn.style.setProperty('--hold-p', `${p.toFixed(0)}%`);
      if (p < 100 && timer) raf = requestAnimationFrame(step);
    };
    raf = requestAnimationFrame(step);
    const owner = S.snap?.device?.address;
    timer = setTimeout(() => {
      cancel();
      if (owner && owner === S.snap?.device?.address && !btn.disabled && !btn.hidden && needsHold()) onFire();
    }, HOLD_MS);
  });
  btn.addEventListener('pointerup', cancel);
  btn.addEventListener('pointercancel', cancel);
  btn.addEventListener('keydown', (e) => {
    if ((e.key === 'Enter' || e.key === ' ') && !btn.disabled && !btn.hidden) {
      e.preventDefault();
      if (!e.repeat) onFire();
    }
  });
}

function openTurboSheet() {
  const owner = S.snap?.device?.address;
  if (!Sections.canPickTurbo(S.snap, owner)) return;
  const choices = [[15, '15 minutes'], [30, '30 minutes'], [60, '60 minutes'], [0, 'Until changed']];
  openModal({
    title: 'Turbo duration',
    bodyHtml: '<p class="muted">Run at full power, then return to your previous setting.</p><div class="turbo-choices" id="turboChoices"></div>',
    buttons: [{ label: 'Cancel', cls: 'btn btn-quiet', onClick: closeModal }],
  });
  const box = $('turboChoices');
  box.dataset.owner = owner;
  for (const [m, label] of choices) {
    const b = document.createElement('button');
    b.className = 'btn btn-quiet';
    b.textContent = label;
    b.addEventListener('click', () => {
      closeModal();
      if (!Sections.canPickTurbo(S.snap, owner) || !isOn(st()) || $('turboBtn').disabled || prog().program === 'turbo') return;
      holdQuick();
      runAction('turbo', [m], 'start turbo');
    });
    box.append(b);
  }
}

function openRefillModal() {
  openModal({
    title: 'Add fuel',
    bodyHtml: '<p class="muted">How much went in? If you filled the tank to the top you can leave this empty, but the amount teaches the app how much your heater uses.</p>' +
      `<input class="input" id="modalRefillLitres" inputmode="decimal" placeholder="${volumeWord()} added" aria-label="${volumeWord()} added">`,
    buttons: [
      { label: 'Cancel', cls: 'btn btn-quiet', onClick: closeModal },
      {
        label: 'Added this much',
        cls: 'btn btn-quiet',
        onClick: async () => { if (await changeFuel('add', litresIn('modalRefillLitres'))) closeModal(); },
      },
      {
        label: 'Filled to the top',
        cls: 'btn btn-primary',
        onClick: () => { const added = litresIn('modalRefillLitres'); closeModal(); changeFuel('fill', added); },
      },
    ],
  });
}

/* ---------------- controls ---------------- */
bindHoldButton($('powerBtn'), () => { const s = st(); return !!s && !isOn(s); }, () => {
  const s = st();
  if (!s || S.pending.power || Date.now() < (S.powerHoldUntil || 0)) return;
  S.powerHoldUntil = Date.now() + 1500;
  if (!isOn(s)) { cmd('power', [true], 'power', true, 'start the heater'); return; }
  // Stop runs the shutdown sequence; with burn-off first the heater stays lit for a while,
  // so the programme card (not the pending marker) shows progress.
  if (S.cfg && S.cfg.burn_off_on_stop && s.phase === 'running') runAction('stop_heater', [false], 'stop the heater');
  else cmd('stop_heater', [false], 'power', false, 'stop the heater');
});
async function runAction(method, args, label, owner = S.snap?.device?.address) {
  let res;
  try {
    res = method === 'set_fuel_type' ? await bridge.call(method, ...args)      // this app's own setting
      : await bridge.call('heater_action', owner, method, args);
  } catch (e) { res = { ok: false, error: String(e) }; }
  if (!res || !res.ok) toast(`Couldn't ${label}: ${(res && res.error) || 'no response'}`, 'error');
  safeRender();
  return res;
}
$('estopBtn').addEventListener('click', async () => {
  const res = await runAction('emergency_stop', [], 'send the emergency stop');
  if (res && res.ok) {
    toast(res.queued
      ? 'Emergency stop armed. It will be sent the moment the heater connects.'
      : 'Emergency stop sent. Waiting for the heater to confirm.', 'error');
  }
});
const prog = () => (S.snap && S.snap.program) || {};
const holdQuick = () => { S.quickHoldUntil = Date.now() + 1500; safeRender(); };
bindHoldButton($('turboBtn'), () => { const s = st(); return prog().program !== 'turbo' && (!s || !isOn(s)); }, () => {
  if (Date.now() < (S.quickHoldUntil || 0)) return;
  if (prog().program === 'turbo') { holdQuick(); runAction('cancel_program', [], 'end turbo'); return; }
  const s = st();
  if (s && isOn(s)) { openTurboSheet(); return; }
  holdQuick();
  runAction('turbo', [null], 'start turbo');
});
bindHoldButton($('burnBtn'), () => { const s = st(); return prog().program !== 'burn_off' && (!s || !isOn(s)); }, () => {
  if (Date.now() < (S.quickHoldUntil || 0)) return;
  holdQuick();
  if (prog().program === 'burn_off') runAction('cancel_program', [], 'end the burn-off');
  else runAction('burn_off_now', [null], 'start the burn-off');
});
bindHoldButton($('primeBtn'), () => { const s = st(); return !s || s.phase !== 'priming'; }, () => {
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
  // whole steps in the unit the heater counts in, whatever is shown
  c = countsF() ? (Math.round(c * 9 / 5 + 32) - 32) * 5 / 9 : Math.round(c);
  c = Math.max(lo, Math.min(hi, c));
  S.targetDraft = null;
  cmd('set_temp', [c], 'temp', c, `the target temperature`);
}
const countsF = () => shown().step_unit === 'F';
function nudgeTarget(dir) {
  const s = st();
  if (!s) return;
  const base = S.targetDraft != null ? S.targetDraft
    : (S.pending.temp ? S.pending.temp.value : (s.set_temp != null ? s.set_temp : 20));
  const next = countsF() ? (Math.round(base * 9 / 5 + 32) + dir - 32) * 5 / 9 : Math.round(base) + dir;
  const [lo, hi] = dialRange();
  S.targetDraft = Math.max(lo, Math.min(hi, next));
  clearTimeout(S.targetTimer);
  const owner = S.snap?.device?.address;
  S.targetTimer = setTimeout(() => {
    if (owner && owner === S.snap?.device?.address && free()) sendTarget(S.targetDraft);
    else S.targetDraft = null;
  }, 600);
  safeRender();
}
$('tMinus').addEventListener('click', () => nudgeTarget(-1));
$('tPlus').addEventListener('click', () => nudgeTarget(1));

function renderModes(s, c) {
  const seg = $('modeSeg');
  const modes = c ? c.modes : ['temperature', 'level'];
  const order = ['temperature', 'level', 'start_stop', 'ventilation', 'cleaning', 'boost'].filter((m) => modes.includes(m));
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
    b.disabled = !free() || !((S.snap && S.snap.open_modes) || []).includes(b.dataset.mode);
  });
  $('modeHelp').textContent = MODE_HELP[shown] || '';
}

function renderLevels(s, c) {
  const box = $('levels');
  const [lo, hi] = (c && c.level_range) || [1, 10];
  const step = (c && c.level_step) || 1, count = Math.floor((hi - lo) / step) + 1;
  const sig = `${lo}-${hi}-${step}`;
  if (box.dataset.sig !== sig) {
    box.innerHTML = '';
    box.style.gridTemplateColumns = `repeat(${count}, 1fr)`;
    for (let i = lo; i <= hi; i += step) {
      const b = document.createElement('button');
      b.className = 'lv';
      b.setAttribute('role', 'radio');
      b.setAttribute('aria-label', `Level ${i / step}`);          // a fan in steps of two counts them 1, 2, 3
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
    b.disabled = !free();
  });
  $('levelVal').textContent = level != null ? `Level ${level / step}` : 'Level --';
  const pend = $('levelPending');
  pend.hidden = !S.pending.level;
  if (S.pending.level) pend.textContent = `Setting level ${S.pending.level.value / step}`;
}

function statusText(s) {
  if (!s) return '';
  switch (s.phase) {
    case 'self_test': return 'Running its self-test';
    case 'ignition': return 'Igniting. The glow plug is heating up.';
    case 'running':
      if (['temperature', 'start_stop'].includes(s.mode) && s.set_temp != null) return `Heating to ${fmtTarget(s.set_temp)}°`;
      return s.set_level ? `Heating at level ${s.set_level}` : 'Heating';
    case 'cooldown': return 'Cooling down. The fan runs until the heat exchanger is cool.';
    case 'shutting_down': return 'Shutting down';
    case 'fault': return 'Stopped by a fault';
    case 'cleaning': return 'Cleaning itself out';
    case 'priming': return s.priming_remaining_s > 0 ? `Priming fuel pump (${s.priming_remaining_s}s)` : 'Priming fuel pump';
    case 'ventilation': return 'Fan only, no fuel burning';
    case 'waiting': return 'Waiting for the room to cool. The heater will start by itself.';
    case 'off': case 'standby': return 'Standby';
    default: return s.power_on == null ? 'Connected' : s.power_on ? 'Running' : 'Standby';
  }
}

function renderPhases(s) {
  let phase = s ? s.phase : null;
  if (phase === 'off') phase = 'standby';
  if (phase === 'shutting_down') phase = 'cooldown';
  const vent = phase === 'ventilation';
  const priming = phase === 'priming';
  const cleaning = phase === 'cleaning', waiting = phase === 'waiting';
  const idx = vent || cleaning ? 3 : priming || waiting ? 0 : PHASE_ORDER.indexOf(phase);
  const colors = [S.colors.frost, S.colors.steel, S.colors.amber, S.colors.ember, S.colors.steel];
  document.querySelectorAll('#phases li').forEach((li, i) => {
    li.classList.toggle('is-now', i === idx);
    li.classList.toggle('is-done', idx > 0 && i < idx && i > 0);
    li.style.setProperty('--ph-color', vent && i === 3 ? S.colors.frost : colors[i]);
    if (i === 0) li.lastChild.textContent = priming ? 'Priming' : waiting ? 'Waiting' : 'Standby';
    if (i === 3) li.lastChild.textContent = vent ? 'Fan only' : cleaning ? 'Clean-out' : 'Heating';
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

const esc = (v) => String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function _readingHtml([label, value, un, ico, chip, cls, extra], stale) {
  return `<div class="reading ${cls || ''}${stale ? ' is-stale' : ''}"><div class="reading-label"><svg class="ico r-ico" style="--chip:${chip}"><use href="#${ico}"/></svg>${label}</div>` +
    `<div class="reading-value">${value}<span class="reading-unit">${un}</span>${stale ? ' <span class="stale-tag">STALE</span>' : ''}</div>${extra || ''}</div>`;
}
function renderReadings(s) {
  const primary = [], more = [];
  let facts = [];
  const u = S.snap && S.snap.usage;
  const age = S.snap ? S.snap.status_age : null;
  const stale = !!(S.snap && (S.snap.link === 'reconnecting' || (S.snap.link === 'connected' && age != null && age > 6)));
  if (s) {
    if (Readings.hasExchanger(S.snap?.family)) primary.push([S.scene ? 'Exchanger' : 'Heat exchanger', Readings.exchanger(s) != null ? fmtTemp(s.case_temp) : '--', unit(), 'i-waves', 'var(--ember)']);
    const pv = Readings.volts(s.voltage);
    const vWarn = pv != null && pv < Readings.supplyLimits(S.prevAlert.is24v, S.snap.family)[0];
    primary.push([S.scene ? 'Supply' : 'Supply voltage', Readings.supplyText(pv, S.snap.family), 'V', 'i-battery', 'var(--teal)', vWarn ? 'is-warn' : '']);
    const track = !u || u.tracking;
    const untimed = u && s.phase === 'unknown' && !u.total_run_s;       // a heater that never says when it heats can't be timed
    if (track) primary.push(['Fuel est.', u ? Fmt.left(u.fuel_left_l) : '--', u ? Fmt.volumeUnit() : '', 'i-drop', 'var(--teal)', u && u.low ? 'is-warn' : '']);
    if (S.scene && u) {
      if (track) {
        primary.push(['Soot est.', String(Math.round(u.soot_pct ?? 0)), '%', 'i-burn', 'var(--steel)', u.soot_due ? 'is-warn' : '']);
        primary.push(['Time left (est.)', isOn(s) ? fmtHours(u.hours_left) : '--', '', 'i-hourglass', 'var(--amber)']);
      }
      primary.push([u.session_est ? 'Heating time (est.)' : 'Heating time', untimed ? '--' : fmtDur(u.session_run_s), '', 'i-clock', 'var(--violet)']);
    }

    if (s.co_ppm != null) more.push(['CO level', String(Math.round(s.co_ppm)), 'ppm', 'i-cloud', 'var(--hot)', s.co_ppm >= 50 ? 'is-warn' : '']);
    if (shown().altitude != null) more.push(['Altitude', String(shown().altitude), shown().altitude_unit, 'i-mountain', 'var(--steel)']);
    if (s.remaining_min != null) {
      more.push(['Run time left', `${Math.floor(s.remaining_min / 60)}:${String(s.remaining_min % 60).padStart(2, '0')}`, 'h', 'i-hourglass', 'var(--amber)']);
    }
    if (u) {
      if (!S.scene) more.push([u.session_est ? 'Heating time (est.)' : 'Heating time', untimed ? '--' : fmtDur(u.session_run_s), '', 'i-clock', 'var(--violet)']);
      more.push(['Total run time', untimed ? '--' : `${(u.total_run_s / 3600).toFixed(1)}`, untimed ? '' : 'h', 'i-clock', 'var(--steel)']);
      if (u.tracking && !S.scene) more.push(['Time left (est.)', isOn(s) ? fmtHours(u.hours_left) : '--', '', 'i-hourglass', 'var(--amber)']);
    }
    const extra = Readings.split(s.info, !S.scene || !$('tags').hidden);
    for (const [k, v] of extra.live) more.push([k, esc(Fmt.text(v)), '', 'i-info', 'var(--steel)']);
    facts = extra.facts;
  }
  const fHtml = facts.map(([k, v]) => `<span>${esc(k)} <b>${esc(Fmt.text(v))}</b></span>`).join('');
  if ($('readingFacts').dataset.sig !== fHtml) {
    $('readingFacts').dataset.sig = fHtml;
    $('readingFacts').innerHTML = fHtml;
    $('readingFacts').hidden = !fHtml;
  }
  if (S.scene) for (const it of more.splice(0)) primary.push([...it.slice(0, 5), `${it[5] || ''} is-small`]);   // one panel beside the glass heater
  const pHtml = primary.map((it) => _readingHtml(it, stale)).join('');
  if ($('primaryReadings').dataset.sig !== pHtml) {
    $('primaryReadings').dataset.sig = pHtml;
    $('primaryReadings').innerHTML = pHtml;
  }
  const mHtml = more.map((it) => _readingHtml(it, stale)).join('');
  if ($('moreReadings').dataset.sig !== mHtml) {
    $('moreReadings').dataset.sig = mHtml;
    $('moreReadings').innerHTML = mHtml;
    $('moreReadings').hidden = !mHtml;
  }
  const grid = $('fuelSootGrid');
  const fc = $('fuelCard');
  const sc = $('sootCard');
  if (grid) grid.hidden = !u;
  if (fc) {
    fc.hidden = !u;
    if (u) {
      fc.classList.toggle('is-danger', !!u.low);
      const fp = FUEL_PROFILES[u.fuel_type] || FUEL_PROFILES.diesel;
      const tankLabel = Fmt.size(u.tank_l);
      const weightLine = `${Fmt.weight(u.fuel_weight_kg ?? 0)} · ${isOn(s) && u.hours_left != null ? `${fmtHours(u.hours_left)} left` : 'Standby'}`;
      const fHtml =
        `<canvas class="fuel-tank-canvas" id="fuelTankCanvas" width="208" height="284"></canvas>` +
        `<div class="fs-col">` +
          `<div class="fs-head"><span class="fs-kicker">Fuel tank</span><span class="fs-tag">${esc(fp.label)}</span></div>` +
          (u.tracking ? (
          `<div class="fuel-card-val ${u.low ? 'is-low' : ''}">${Fmt.volume(u.fuel_left_l)} · ${Math.round(u.fuel_pct)} % of ${tankLabel}</div>` +
          `<div class="fuel-card-sub">${weightLine}</div>` +
          (u.rate_lph ? `<div class="fuel-card-sub">Using about ${Fmt.rate(u.rate_lph)}</div>` : '') +
          hourBars(u, s && ((isOn(s) && s.gear) || (s.mode === 'temperature' || s.mode === 'start_stop' ? 0 : s.set_level))) +
          (u.low ? `<div class="fuel-card-sub" style="color:var(--hot);font-weight:700;">Fuel is low: refill soon.</div>` : '') +
          `<button class="btn btn-quiet btn-small fs-full" id="dashRefillBtn" type="button">Add fuel</button>`
          ) : `<div class="fuel-card-val">${tankLabel} tank</div><div class="fuel-card-sub">Fuel tracking is off, so this shows a full tank. You can turn it on in Settings.</div>`) +
        `</div>`;
      if (fc.dataset.sig !== fHtml) {
        fc.dataset.sig = fHtml;
        fc.innerHTML = fHtml;
      }
      ensureTankAnimLoop();
    }
  }
  if (sc) {
    sc.hidden = !u;
    if (u) {
      const fp = FUEL_PROFILES[u.fuel_type] || FUEL_PROFILES.diesel;
      const sp = Math.round(u.soot_pct ?? 0);
      const prog = S.snap && S.snap.program && S.snap.program.program;
      const burn = prog === 'burn_off' || prog === 'shutdown' || (s && s.phase === 'cleaning');
      const due = !!(u.soot_due && !burn);
      sc.classList.toggle('is-danger', due);
      const badgeTxt = burn ? 'Burning off' : due ? (programmesSupported() ? 'Burn-off due' : 'High') : sp >= 40 ? 'Moderate' : sp >= 15 ? 'Light' : 'Clean';
      const advice = burn
        ? 'High-heat burn-off clearing carbon deposits.'
        : !programmesSupported() ? 'Estimated from heating time and power.' : due
          ? 'Run a Burn-off to keep the glow-plug screen clean.'
          : 'Low levels build soot; full power or Burn-off clears it.';
      const none = !programmesSupported();
      const sHtml =
        `<canvas class="soot-canvas" id="sootCanvas" width="192" height="192"></canvas>` +
        `<div class="fs-col">` +
          `<div class="fs-head"><span class="fs-kicker">Soot build-up (estimate)</span><span class="fs-tag ${due ? 'is-danger' : ''}">${u.tracking || burn ? badgeTxt : 'Not tracked'}</span></div>` +
          `<div class="fuel-card-val">${u.tracking ? `${sp} %` : 'Shown clean'}</div>` +
          `<div class="fuel-card-sub">${u.tracking || burn ? advice : 'Soot tracking is off, so this shows a clean burner. You can turn it on in Settings.'}</div>` +
          `<div class="soot-actions">` +
            (none ? '' : `<button class="btn btn-quiet btn-small" id="dashBurnSootBtn" type="button"${(!free() || burn) ? ' disabled' : ''}>Burn off</button>`) +
            (u.tracking ? `<button class="btn btn-quiet btn-small" id="dashCleanSootBtn" type="button">Cleaned</button>` : '') +
          `</div>` +
        `</div>`;
      if (sc.dataset.sig !== sHtml) {
        sc.dataset.sig = sHtml;
        sc.innerHTML = sHtml;
      }
      ensureTankAnimLoop();
    }
  }
}
/* Hours the fuel would last at each level (the glass heater's fuel panel) */
function hourBars(u, level) {
  const levels = programmesSupported() ? Readings.heatingLevels(caps(), st()?.phase) : [];
  if (!levels.length) return '';
  const hrs = Readings.hoursAtLevels(levels, u.fuel_left_l, u.lph_min, u.lph_max, u.factor);
  const top = Math.max(...hrs, 0.1);
  const description = levels.map((l, i) => `L${l}: ${Math.round(hrs[i])} h`).join(', ');
  return `<div class="bars" role="img" aria-label="Estimated hours, ${description}">` + hrs.map((h, i) =>
    `<div class="${levels[i] === level ? 'is-now' : ''}"><i style="height:${Math.max(3, h / top * 52).toFixed(0)}px"></i>${Math.round(h)} h<br>L${levels[i]}</div>`).join('') + '</div>';
}
$('fuelCard').addEventListener('click', (e) => {
  if (e.target.closest('#dashRefillBtn')) openRefillModal();
});
$('sootCard').addEventListener('click', (e) => {
  if (e.target.closest('#dashBurnSootBtn')) runAction('burn_off_now', [], 'start burn-off');
  else if (e.target.closest('#dashCleanSootBtn')) runAction('reset_soot', [], 'reset soot estimate');
});

const FUEL_PROFILES = {
  diesel:        { liquid: { dye: [1.9, 0.62, 0.09], abs: [0.55, 1.7, 4.8] }, label: 'Standard Diesel', density: 0.835, mj: 35.8, top: '#fbbf24', mid: '#d97706', bot: '#92400e', glow: 'rgba(245, 158, 11, 0.55)' },
  red_diesel:    { liquid: { dye: [1.7, 0.12, 0.12], abs: [0.5, 4.2, 4.0] }, label: 'Red Diesel',      density: 0.840, mj: 35.8, top: '#fb7185', mid: '#e11d48', bot: '#881337', glow: 'rgba(244, 63, 94, 0.55)' },
  winter_diesel: { liquid: { dye: [1.7, 0.95, 0.28], abs: [0.5, 0.95, 2.9] }, label: 'Winter Diesel',   density: 0.815, mj: 35.0, top: '#fcd34d', mid: '#0ea5e9', bot: '#0369a1', glow: 'rgba(56, 189, 248, 0.52)' },
  kerosene:      { liquid: { dye: [0.5, 0.95, 1.25], abs: [1.5, 0.7, 0.45] }, label: 'Kerosene',        density: 0.800, mj: 35.3, top: '#a5f3fc', mid: '#38bdf8', bot: '#0284c7', glow: 'rgba(56, 189, 248, 0.58)' },
  hvo:           { liquid: { dye: [0.45, 1.3, 0.75], abs: [2.2, 0.55, 1.4] }, label: 'HVO Renewable',   density: 0.780, mj: 34.4, top: '#6ee7b7', mid: '#10b981', bot: '#047857', glow: 'rgba(16, 185, 129, 0.58)' },
};

const _fuelBubbles = Array.from({ length: 24 }, (_, i) => ({
  x: (i * 0.6180339) % 1, y: (i * 0.381966) % 1, r: 1.4 + (i % 4) * 0.6, s: 0.45 + (i % 5) * 0.18, p: i * 0.7,
}));
const _sootSpecks = Array.from({ length: 40 }, (_, i) => ({
  a: i * 2.39996, r: Math.sqrt((i + 0.5) / 40), sz: 1.3 + (i % 4) * 0.7, ph: i * 0.9,
}));
let _tankAnimId = 0;
let _tankLastMs = 0;

function ensureTankAnimLoop() {
  if (_tankAnimId) return;
  const drawOnce = (ms) => {
    const u = S.snap && S.snap.usage;
    if (!u) return false;
    const fc = $('fuelTankCanvas'), sc = $('sootCanvas');
    const t = ms / 1000;
    const calm = !!(S.cfg && S.cfg.calm_visuals);
    const s = st();
    const on = isOn(s);
    const prog = S.snap && S.snap.program && S.snap.program.program;
    const isTurbo = prog === 'turbo';
    const isBurn = prog === 'burn_off' || prog === 'shutdown' || (s && s.phase === 'cleaning');
    const lvl = !on ? 0 : (isTurbo ? 11 : Math.max(1, Math.min(10, (s && (s.gear || s.set_level)) || 5)));
    if (S.scene) return false;
    if (fc) _drawWinFuelTank(fc, u, lvl, calm, t);
    if (sc) _drawSootGauge(sc, u.soot_pct ?? 0, isBurn, calm, t);
    return !calm && !S.scene && !document.hidden && S.view === 'dashboard' && lvl > 0;
  };
  const tick = (ms) => {
    if (ms - _tankLastMs < 32) { _tankAnimId = requestAnimationFrame(tick); return; }
    _tankLastMs = ms;
    if (drawOnce(ms)) _tankAnimId = requestAnimationFrame(tick);
    else _tankAnimId = 0;
  };
  if (drawOnce(performance.now())) _tankAnimId = requestAnimationFrame(tick);
}

function _rrect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.closePath();
}

function _drawWinFuelTank(canvas, u, lvl, calm, t) {
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const isLight = isLightTheme(curThemeName());
  const fp = FUEL_PROFILES[u.fuel_type] || FUEL_PROFILES.diesel;
  const pal = u.low ? { top: '#fda4af', mid: '#ef4444', bot: '#991b1b', glow: 'rgba(239,68,68,0.72)' } : fp;
  const intensity = lvl === 0 ? 0.08 : lvl === 11 ? 1.25 : 0.15 + (lvl / 10) * 0.85;
  const pad = 16, capH = 14;
  const tx = pad, ty = pad + capH, tw = w - pad * 2, th = h - pad * 2 - capH - 24;
  const r = 26;

  _rrect(ctx, w / 2 - 28, pad - 2, 56, capH + 4, 8);
  ctx.fillStyle = isLight ? 'rgba(15, 23, 42, 0.16)' : 'rgba(255, 255, 255, 0.18)';
  ctx.fill();

  if (!calm && (intensity > 0.55 || u.low)) {
    const pulse = 0.5 + 0.5 * Math.sin(t * (2.5 + intensity * 4.2));
    ctx.save();
    _rrect(ctx, tx - 3, ty - 3, tw + 6, th + 6, r + 3);
    ctx.strokeStyle = pal.top;
    ctx.globalAlpha = 0.22 + 0.32 * pulse;
    ctx.lineWidth = 4;
    ctx.stroke();
    ctx.restore();
  }

  ctx.save();
  _rrect(ctx, tx, ty, tw, th, r);
  ctx.fillStyle = isLight ? 'rgba(15, 23, 42, 0.07)' : 'rgba(2, 6, 23, 0.52)';
  ctx.fill();
  ctx.clip();

  const frac = Math.max(0.05, Math.min(0.96, (u.fuel_pct || 0) / 100));
  const surfY = ty + th * (1 - frac);
  const amp = calm ? 0 : (2.0 + intensity * 8.4);
  const speed = calm ? 0 : (1.5 + intensity * 5.4);

  ctx.beginPath();
  ctx.moveTo(tx, ty + th);
  for (let x = 0; x <= tw; x += 4) {
    ctx.lineTo(tx + x, surfY + Math.sin((x / tw) * Math.PI * 2.4 - t * speed * 0.85) * amp * 0.72);
  }
  ctx.lineTo(tx + tw, ty + th);
  ctx.closePath();
  ctx.fillStyle = pal.bot;
  ctx.globalAlpha = 0.55;
  ctx.fill();

  const grad = ctx.createLinearGradient(0, surfY - 12, 0, ty + th);
  grad.addColorStop(0, pal.top);
  grad.addColorStop(0.48, pal.mid);
  grad.addColorStop(1, pal.bot);
  ctx.beginPath();
  ctx.moveTo(tx, ty + th);
  for (let x = 0; x <= tw; x += 3) {
    ctx.lineTo(tx + x, surfY + Math.sin((x / tw) * Math.PI * 2.1 + t * speed) * amp
      + Math.cos((x / tw) * Math.PI * 4.2 - t * speed * 1.3) * amp * 0.25);
  }
  ctx.lineTo(tx + tw, ty + th);
  ctx.closePath();
  ctx.globalAlpha = 0.92;
  ctx.fillStyle = grad;
  ctx.fill();

  ctx.beginPath();
  for (let x = 0; x <= tw; x += 3) {
    const y = surfY + Math.sin((x / tw) * Math.PI * 2.1 + t * speed) * amp
      + Math.cos((x / tw) * Math.PI * 4.2 - t * speed * 1.3) * amp * 0.25;
    if (x === 0) ctx.moveTo(tx + x, y); else ctx.lineTo(tx + x, y);
  }
  ctx.strokeStyle = 'rgba(255,255,255,0.65)';
  ctx.lineWidth = 2.6;
  ctx.stroke();

  if (!calm && lvl > 0) {
    const count = Math.floor(3 + intensity * 12);
    for (let i = 0; i < Math.min(count, _fuelBubbles.length); i++) {
      const b = _fuelBubbles[i];
      const prog = (b.y + t * b.s * (0.28 + intensity * 0.9)) % 1;
      const by = ty + th - prog * (th * frac - 10);
      const bx = tx + 16 + b.x * (tw - 32) + Math.sin(t * 3 + b.p) * (3 + intensity * 4);
      if (by > surfY + 6) {
        ctx.beginPath();
        ctx.arc(bx, by, b.r * (1.2 + intensity * 0.7), 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(255,255,255,0.42)';
        ctx.fill();
      }
    }
  }

  ctx.strokeStyle = isLight ? 'rgba(15, 23, 42, 0.22)' : 'rgba(255, 255, 255, 0.22)';
  ctx.lineWidth = 2;
  for (let m = 1; m <= 3; m++) {
    const my = ty + (th * m) / 4;
    ctx.beginPath();
    ctx.moveTo(tx + tw - 18, my);
    ctx.lineTo(tx + tw - 4, my);
    ctx.stroke();
  }

  const sheen = ctx.createLinearGradient(tx, 0, tx + tw * 0.45, 0);
  sheen.addColorStop(0, 'rgba(255,255,255,0.24)');
  sheen.addColorStop(0.35, 'rgba(255,255,255,0.04)');
  sheen.addColorStop(1, 'rgba(255,255,255,0)');
  ctx.fillStyle = sheen;
  ctx.fillRect(tx, ty, tw * 0.45, th);
  ctx.restore();

  _rrect(ctx, tx, ty, tw, th, r);
  ctx.strokeStyle = isLight ? 'rgba(15, 23, 42, 0.24)' : 'rgba(255, 255, 255, 0.28)';
  ctx.lineWidth = 2.6;
  ctx.stroke();

  const px = w / 2, py = ty + th + 14;
  if (!calm && lvl > 0) {
    const pf = (t * (1.2 + intensity * 3.5)) % 1;
    ctx.beginPath();
    ctx.arc(px, py, 5 + pf * 12, 0, Math.PI * 2);
    ctx.strokeStyle = pal.top;
    ctx.globalAlpha = (1 - pf) * 0.85;
    ctx.lineWidth = 2.6;
    ctx.stroke();
    ctx.globalAlpha = 1;
  }
  ctx.beginPath();
  ctx.arc(px, py, 5.5, 0, Math.PI * 2);
  ctx.fillStyle = lvl === 0 ? '#64748b' : pal.top;
  ctx.fill();

  const pctInt = Math.round(Math.max(0, Math.min(100, u.fuel_pct || 0)));
  ctx.font = '700 30px system-ui, -apple-system, sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = (isLight && pctInt < 48) ? '#0f172a' : '#ffffff';
  if (!isLight || pctInt >= 48) {
    ctx.lineWidth = 3;
    ctx.strokeStyle = 'rgba(0,0,0,0.42)';
    ctx.strokeText(`${pctInt}%`, w / 2, ty + th / 2);
  }
  ctx.fillText(`${pctInt}%`, w / 2, ty + th / 2);
}

function _drawSootGauge(canvas, sootPct, burn, calm, t) {
  const ctx = canvas.getContext('2d');
  const w = canvas.width, h = canvas.height;
  ctx.clearRect(0, 0, w, h);
  const isLight = isLightTheme(curThemeName());
  const cx = w / 2, cy = h / 2, R = w * 0.41;
  const frac = Math.max(0, Math.min(1, sootPct / 100));
  const ringColor = burn ? '#fb923c' : frac >= 0.75 ? '#ef4444' : frac >= 0.4 ? '#f59e0b' : '#38bdf8';

  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, R - 11, 0, Math.PI * 2);
  ctx.fillStyle = isLight ? 'rgba(15, 23, 42, 0.09)' : 'rgba(2, 6, 23, 0.72)';
  ctx.fill();
  ctx.clip();

  if (burn) {
    const pulse = calm ? 0.85 : (0.72 + 0.28 * Math.sin(t * 7));
    const eg = ctx.createRadialGradient(cx, cy, 6, cx, cy, R - 11);
    eg.addColorStop(0, `rgba(255, 237, 213, ${0.9 * pulse})`);
    eg.addColorStop(0.5, `rgba(249, 115, 22, ${0.75 * pulse})`);
    eg.addColorStop(1, 'rgba(124, 45, 18, 0.45)');
    ctx.fillStyle = eg;
    ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
  } else if (frac > 0.02) {
    const cg = ctx.createRadialGradient(cx, cy, 6, cx, cy, R - 11);
    cg.addColorStop(0, `rgba(15, 23, 42, ${0.2 + frac * 0.55})`);
    cg.addColorStop(1, `rgba(2, 6, 23, ${0.3 + frac * 0.65})`);
    ctx.fillStyle = cg;
    ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
  }

  ctx.strokeStyle = burn ? 'rgba(255,237,213,0.35)' : (isLight ? 'rgba(15,23,42,0.16)' : 'rgba(148,163,184,0.18)');
  ctx.lineWidth = 1.6;
  const step = 14;
  for (let d = -R; d <= R; d += step) {
    ctx.beginPath(); ctx.moveTo(cx + d, cy - R); ctx.lineTo(cx + d, cy + R); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(cx - R, cy + d); ctx.lineTo(cx + R, cy + d); ctx.stroke();
  }

  const vis = Math.floor(frac * _sootSpecks.length);
  for (let i = 0; i < vis; i++) {
    const sp = _sootSpecks[i];
    const drift = (calm || !burn) ? 0 : Math.sin(t * 4 + sp.ph) * 4;
    const rise = (calm || !burn) ? 0 : ((t * 24 + sp.ph * 12) % 28);
    const sx = cx + Math.cos(sp.a) * sp.r * (R - 20) + drift;
    const sy = cy + Math.sin(sp.a) * sp.r * (R - 20) - rise;
    ctx.beginPath();
    ctx.arc(sx, sy, sp.sz * 1.4, 0, Math.PI * 2);
    ctx.fillStyle = burn ? `rgba(253,186,116,${Math.max(0.15, 1 - rise / 28)})` : 'rgba(15,23,42,0.9)';
    ctx.fill();
  }
  ctx.restore();

  ctx.beginPath();
  ctx.arc(cx, cy, R, 0, Math.PI * 2);
  ctx.strokeStyle = isLight ? 'rgba(15, 23, 42, 0.12)' : 'rgba(255, 255, 255, 0.12)';
  ctx.lineWidth = 10;
  ctx.stroke();

  if (frac > 0.005 || burn) {
    ctx.beginPath();
    ctx.arc(cx, cy, R, -Math.PI / 2, -Math.PI / 2 + Math.PI * 2 * (burn ? 1 : frac));
    ctx.strokeStyle = ringColor;
    ctx.lineWidth = 10;
    ctx.lineCap = 'round';
    ctx.stroke();
  }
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
    $('programSub').textContent = Readings.emergencyText(p.emergency, S.snap.link);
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
    sub = (Readings.overdueText(p, S.snap.link) || sub) + ' Keep this PC awake until it finishes.';
    $('programSub').textContent = sub;
    setRing(p.total_s ? p.remaining_s / p.total_s : 1);
    $('programCancel').hidden = false;
    $('programCancel').disabled = !controllable();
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
    $('programSub').textContent = S.snap.link === 'connected' ? 'Waiting for the heater to confirm. The app re-sends it if needed.'
      : "The heater is out of range and hasn't confirmed this. The app sends it again as soon as it reconnects.";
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
  const ok = free();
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
    || ['cooldown', 'ventilation', 'priming', 'shutting_down', 'cleaning', 'waiting'].includes(phase)
    || (s && s.mode === 'start_stop');
  $('turboBtn').hidden = !turboOn && !programmesSupported();
  $('burnBtn').hidden = !burnOn && !programmesSupported();
  $('turboBtn').disabled = !ok || (blocked && !turboOn);
  $('burnBtn').disabled = !ok || (blocked && !burnOn);
  const pump = c && live() && Sections.find(c.settings, 'fuel_pump');
  $('pumpBtn').hidden = !pump;
  $('pumpBtn').disabled = !free() || !!p.emergency;
  const pb = $('primeBtn');
  const showPrime = !!(c && c.supports_priming);
  pb.hidden = !showPrime;
  $('quick').hidden = !showPrime && !pump && !turboOn && !burnOn && !programmesSupported();
  if (showPrime) {
    pb.classList.toggle('is-active', priming);
    $('primeTitle').textContent = S.pending.prime ? (priming ? 'Starting pump…' : 'Stopping pump…')
      : (priming ? 'Stop priming' : 'Prime pump');
    $('primeSub').textContent = priming
      ? (s && s.priming_remaining_s > 0 ? `${s.priming_remaining_s}s left · Tap to stop` : 'Tap to stop')
      : 'Standby only';
    const canStartPrime = ok && !p.emergency && !p.program && !p.finishing && !S.pending.power
      && !(s && s.error_code && !(c.prime_faults || []).includes(s.error_code)) && !isOn(s) && ['off', 'standby'].includes(phase);
    pb.disabled = !!S.pending.prime || (priming ? (!ok || !!p.emergency) : !canStartPrime);
  }
}
function renderEmergency() {
  const link = S.snap ? S.snap.link : 'idle';
  $('estopBtn').hidden = !!(S.snap && S.snap.controls_locked) || !['connecting', 'detecting', 'connected', 'reconnecting'].includes(link);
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
    ctx.fillText(Fmt.stamp(d), x(t), H - B + 7);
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
    ...(Readings.hasExchanger(S.snap?.family) ? [{ title: 'Heat exchanger', frac: 1.4, minSpan: 20, empty: [0, 100], tickUnit: '°',
      series: [{ name: 'Heat exchanger', get: tempSeries('case'), color: S.colors.ember, unit: unit(), digits: 0 }] }] : []),
    { title: 'Supply voltage', frac: 1, minSpan: 1, empty: [11, 14],
      series: [{ name: 'Supply', get: (p) => p.voltage, color: S.colors.steel, unit: 'V' }] },
  ];
}
function renderLegend(box, entries) {
  const sig = entries.map((e) => e[0]).join('|') + lookKey();
  if (box.dataset.sig === sig) return;
  box.dataset.sig = sig;
  box.innerHTML = entries.map(([name, style, dash]) =>
    `<span><i class="${dash ? 'dash' : ''}" style="${style}"></i>${name}</span>`).join('');
}
let _chartSig = '';
function renderCharts(force = false) {
  const lastH = S.history.length ? S.history[S.history.length - 1].seq : 0;
  const sig = `${S.snap?.family}|${S.view}|${S.panelShown}|${S.scene}|${S.history.length}|${lastH}|${S.range}|${S.hoverX}|${lookKey()}|${Fmt.key()}`;
  if (!force && sig === _chartSig) return;
  _chartSig = sig;
  const heatGrad = `background:linear-gradient(90deg, ${heatColor(10)}, ${heatColor(22)}, ${heatColor(32)})`;
  if (S.view === 'dashboard' && S.panelShown) {
    drawChart($('miniChart'), miniPanes(), 15, null);
    renderLegend($('miniLegend'), [['Room', heatGrad], ['Target', `color:${S.colors.amber}`, true]]);
  }
  if (S.view === 'history') {
    const tip = drawChart($('bigChart'), bigPanes(), S.range, S.hoverX);
    renderLegend($('seriesToggles'), [['Room', heatGrad], ['Target', `color:${S.colors.amber}`, true],
      ...(Readings.hasExchanger(S.snap?.family) ? [['Heat exchanger', `background:${S.colors.ember}`]] : []), ['Supply voltage', `background:${S.colors.steel}`]]);
    const box = $('chartTip');
    if (tip && tip.rows.length) {
      const d = new Date(tip.t * 1000);
      box.innerHTML = `<b>${Fmt.stamp(d, 's')}</b>` + tip.rows.map(([n, v]) => `<span>${n}: ${v}</span>`).join('');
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
window.addEventListener('resize', () => renderCharts(true));
document.addEventListener('visibilitychange', () => {
  if (!document.hidden && S.view === 'dashboard') { ensureDialFx(); ensureTankAnimLoop(); }
});

/* ---------------- settings ---------------- */
const NO_TIME_LIMIT = 65535; // a timer run time the heater reports when it runs until stopped
function renderHeaterSettings() {
  const c = caps();
  const box = $('heaterSettings');
  const usable = c && live() && !S.snap.stop_only;
  $('heaterSettingsNote').hidden = !!usable;
  $('heaterSettingsNote').textContent = (c && live() && S.snap.stop_only) || 'Connect to a heater to change its settings.';
  const daily = $('dailyRows');
  if (!usable) { box.innerHTML = daily.innerHTML = ''; $('dailyCard').hidden = true; S.settingsSig = ''; return; }
  const specs = c.settings, parts = Sections.of(specs, st().settings);
  const sig = JSON.stringify([S.deviceKey, parts]) + (S.snap.family || '') + Fmt.key() + c.pin_change + c.factory_reset;
  if (sig !== S.settingsSig) {
    S.settingsSig = sig;
    box.innerHTML = '';
    const add = (to, list) => { for (const x of list) { const row = settingRow(x.spec); row.classList.toggle('row-sub', x.sub); to.append(row); } };
    add(box, parts.main);
    if (parts.display.length > 1) box.insertAdjacentHTML('beforeend', '<h3 class="row-head">Heater’s own display</h3>');
    add(box, parts.display);
    daily.innerHTML = '';
    add(daily, parts.timer);
    $('dailyCard').hidden = !parts.timer.length;
    if (c.pin_change && !S.snap.controls_locked) box.append(pinRow(c));
    if (c.factory_reset && !S.snap.controls_locked) box.append(resetRow());
    if (parts.installer.length) {
      const more = document.createElement('details');
      more.className = 'advanced';
      more.innerHTML = '<summary>Installer settings</summary><p class="muted small">These set up the burner for the parts fitted. '
        + 'A wrong value can overheat the heater or fill it with fuel. Note each value before you change it.</p>';
      add(more, parts.installer);
      box.append(more);
    }
    if (!box.children.length) box.innerHTML = '<p class="muted small">This heater has no settings to change over Bluetooth.</p>';
  }
  const s = st();
  for (const row of [box, daily].flatMap((x) => [...x.querySelectorAll('[data-key]')])) {
    const key = row.dataset.key;
    const pend = S.pending['set:' + key];
    const v = pend ? pend.value : (s.settings || {})[key];
    const ctl = row.querySelector('[data-ctl]');
    if (!ctl) continue; // action rows have no value to show
    row.querySelector('.pending').hidden = !pend;
    if (ctl.contains(document.activeElement)) continue;
    const spec = specs.find((x) => x.key === key);
    if (ctl.tagName === 'SELECT') {
      const why = Fmt.missing(spec.options, v);     // an entry of its own only while the heater's value is none of the choices
      if (ctl.options[0] && ctl.options[0].value === '') ctl.remove(0);
      if (why) { const none = new Option(why, ''); none.disabled = true; ctl.add(none, 0); }
      ctl.value = why ? '' : String(v);
    } else if (ctl.type === 'checkbox') {
      ctl.checked = !!v;
    } else if (ctl.classList.contains('time-holder')) {
      if (ctl.dataset.now !== String(v)) { ctl.dataset.now = String(v); ctl.replaceChildren(Fmt.timeField(spec.label, v ?? null, 1, ctl.picked)); }
    } else if (ctl.tagName === 'OUTPUT') {
      ctl.textContent = v == null ? '--' : key === 'timer_duration' && !v ? 'Not set' : key === 'timer_duration' && v === NO_TIME_LIMIT ? 'No limit' : Fmt.value(spec, v);
    }
  }
}
function plainRow(label, help) {
  const row = document.createElement('div');
  row.className = 'row';
  const text = document.createElement('div');
  text.className = 'row-text';
  text.innerHTML = `<span class="row-label">${label}</span><span class="row-help">${help}</span>`;
  row.append(text);
  return row;
}
function askFirst(title, text, label, go) {
  openModal({ title, bodyHtml: '<p class="muted"></p>', buttons: [
    { label: 'Cancel', cls: 'btn btn-quiet', onClick: () => { closeModal(); S.settingsSig = ''; safeRender(); } },
    { label, cls: 'btn btn-primary', onClick: () => { closeModal(); go(); } },
  ] });
  $('modalBody').firstElementChild.textContent = text;
}
function rowButton(row, label, onClick) {
  const b = document.createElement('button');
  b.className = 'btn btn-quiet btn-small';
  b.textContent = label;
  b.addEventListener('click', onClick);
  row.append(b);
  return row;
}
function pinRow(c) {
  return rowButton(plainRow('Heater PIN', 'Gives the heater a new PIN. Phones and other apps will need it too.'), 'Change PIN', () => {
    const owner = S.snap?.device?.address;
    openModal({
      title: 'Change the heater’s PIN',
      bodyHtml: '<p class="muted" id="pinHow"></p>'
        + '<input class="input" id="pinNew" type="password" inputmode="numeric" maxlength="4" placeholder="New PIN, 4 digits" aria-label="New PIN">'
        + '<input class="input" id="pinAgain" type="password" inputmode="numeric" maxlength="4" placeholder="The same again" aria-label="New PIN again" style="margin-top:8px">'
        + '<p class="muted small" id="pinError" role="alert"></p>',
      buttons: [
        { label: 'Cancel', cls: 'btn btn-quiet', onClick: closeModal },
        { label: 'Change PIN', cls: 'btn btn-primary', onClick: async (e) => {
          const pin = $('pinNew').value.trim();
          if (!/^[0-9]{4}$/.test(pin)) { $('pinError').textContent = 'The PIN must be four digits.'; return; }
          if (pin !== $('pinAgain').value.trim()) { $('pinError').textContent = 'The two PINs are not the same.'; return; }
          e.target.disabled = true;
          $('pinError').textContent = 'Asking the heater…';
          const res = await bridge.call('heater_action', owner, 'change_pin', [pin]);
          e.target.disabled = false;
          if (!res || !res.ok) { S.cfg = await bridge.call('get_config'); fillAppSettings(); if ($('pinError')) $('pinError').textContent = (res && res.error) || 'No response.'; return; }
          closeModal();
          await pinSaved(res, 'The heater took the new PIN.');
        } },
      ],
    });
    $('pinHow').textContent = c.pin_change;
  });
}
function resetRow() {
  return rowButton(plainRow('Factory reset', 'Puts every setting of the heater back, the PIN included.'), 'Reset', () => {
    const owner = S.snap?.device?.address;
    askFirst('Reset the heater?', 'All its settings and timers go back to how it left the factory, and its PIN to 1234. This can’t be undone.', 'Reset the heater', async () => {
      const res = await runAction('factory_reset', [], 'reset the heater', owner);
      if (res && res.ok) await pinSaved(res, 'The heater has been reset.');
    });
  });
}
async function pinSaved(res, text) {
  toast(res.notice || text);
  S.cfg = await bridge.call('get_config');
  fillAppSettings();
}
const OWN_UNITS = ['temp_unit', 'altitude_unit'];
function settingRow(spec) {
  const row = document.createElement('div');
  row.className = 'row';
  row.dataset.key = spec.key;
  const help = spec.help || (OWN_UNITS.includes(spec.key) ? 'What the heater itself uses. Units, under This app, sets what this app shows.' : '');
  const text = document.createElement('div');
  text.className = 'row-text';
  text.innerHTML = `<span class="row-label">${Fmt.label(spec)}${spec.experimental ? '&nbsp; <span class="tag-exp">Experimental</span>' : ''}</span>` +
    (help ? `<span class="row-help">${help}</span>` : '') +
    (spec.experimental && !spec.help ? '<span class="row-help">Not confirmed on every heater model.</span>' : '');
  const ctl = document.createElement('div');
  ctl.className = 'row-ctl';
  const pending = document.createElement('span');
  pending.className = 'pending';
  pending.style.position = 'static';
  pending.textContent = 'Saving';
  pending.hidden = true;
  const label = spec.label.toLowerCase();
  const owner = S.snap?.device?.address;
  const now = (value) => cmd('set_setting', [spec.key, value], 'set:' + spec.key, value, label, owner);
  const send = (value) => (spec.confirm ? askFirst(spec.label, spec.confirm, 'Change it', () => now(value)) : now(value));
  if (spec.kind === 'choice') {
    const sel = document.createElement('select');
    sel.className = 'input';
    sel.dataset.ctl = '1';
    sel.setAttribute('aria-label', spec.label);
    for (const [v, l] of spec.options) sel.append(new Option(Fmt.text(l), v));
    sel.addEventListener('change', () => send(+sel.value));
    ctl.append(pending, sel);
  } else if (spec.kind === 'bool') {
    const sw = document.createElement('label');
    sw.className = 'switch';
    sw.innerHTML = `<input type="checkbox" data-ctl="1" aria-label="${spec.label}"><span></span>`;
    sw.querySelector('input').addEventListener('change', (e) => send(e.target.checked ? 1 : 0));
    ctl.append(pending, sw);
  } else if (spec.kind === 'time') {
    const holder = document.createElement('div');
    holder.className = 'time-holder';
    holder.dataset.ctl = '1';
    // the hour and the minutes are picked one after the other: send once, when the time is finished
    let wait = 0, picked = null;
    const commit = () => {
      clearTimeout(wait);
      if (picked == null) return;
      const v = picked;
      picked = null;
      send(v);
    };
    holder.picked = (v) => { picked = v; clearTimeout(wait); wait = setTimeout(commit, 1500); };
    holder.addEventListener('focusout', (e) => { if (!holder.contains(e.relatedTarget)) commit(); });
    ctl.append(pending, holder);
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
      if (next !== cur && !(d > 0 && next < cur)) send(next);
    };
    minus.addEventListener('click', () => bump(-1));
    plus.addEventListener('click', () => bump(1));
    ctl.append(pending, wrap);
  } else if (spec.kind === 'action') {
    const b = document.createElement('button');
    b.className = 'btn btn-quiet btn-small';
    b.textContent = spec.button || 'Sync now';
    b.addEventListener('click', () => pressAction(spec));
    ctl.append(b);
  }
  row.append(text, ctl);
  return row;
}

/* A setting that is a button: on this page, or beside the controls */
function pressAction(spec, done) {
  const press = async () => {
    const res = await runAction('set_setting', [spec.key, 0], done ? 'do that' : `send "${spec.label}"`);
    if (res && res.ok) toast(done || `${spec.label}: sent to the heater.`);
  };
  return spec.confirm ? askFirst(spec.label, spec.confirm, spec.button, press) : press();
}
$('syncNow').addEventListener('click', () => pressAction(Sections.find(caps().settings, 'sync_clock'), 'Heater clock set to this PC’s time.'));
$('pumpBtn').addEventListener('click', () => pressAction(Sections.find(caps().settings, 'fuel_pump')));

/* The PIN, password and typed address of the heater the settings page is about (config.with_details) */
function details(address) {
  const c = S.cfg, own = (c.heater_details || {})[address] || {};
  return { pin: c.pin, neo_password: c.neo_password, mac_override: !c.last_device || c.last_device === address ? c.mac_override : '', ...own };
}
const detailsFor = () => (S.snap && S.snap.details_for) || '';
async function saveConfig(patch, address = '') {
  const before = details(address);
  S.cfg = await bridge.call('set_config', patch, address || null);
  const now = details(address);
  if (S.cfg.notice) { toast(S.cfg.notice); delete S.cfg.notice; }
  for (const k of Object.keys(patch)) {
    if (['pin', 'neo_password'].includes(k)) {
      const parsed = /^\d+$/.test(String(patch[k]).trim()) ? parseInt(String(patch[k]).trim(), 10) : null;
      if (parsed === null || Number(now[k]) !== parsed) {
        if (Number(before[k]) === Number(now[k])) {
          toast(k === 'pin' ? 'The PIN must be a number from 0 to 9999.' : 'The Neo password must be a whole number.', 'error');
        }
      }
    }
  }
  fillAppSettings();
  if ('clock_12h' in patch) rebuildLog();
  safeRender();
  if (Object.keys(patch).some((k) => k.startsWith('look_') || k === 'calm_visuals')) { arrange(); applyTheme(); }
}
const FAN_LEVEL_FAMILIES = ['AA55', 'AA55-enc', 'AA66', 'AA66-enc', 'CBFF'];
/* App settings that only make sense for some heaters: while one is connected, only its own are shown. */
function updateFanOptInUi() {
  const c = live() ? caps() : null;
  $('programSheet').hidden = !!S.snap && S.snap.link !== 'idle' && (!c || !programmesSupported());
  const row = (id) => $(id).closest('.row');
  const locked = !!(S.snap && S.snap.controls_locked);          // a refused PIN: show where to enter the right one
  if (locked && !S.pinShown) row('cfgPin').closest('details').open = true;
  S.pinShown = locked;
  const clock = c && Sections.find(c.settings, 'sync_clock');
  row('cfgFan').hidden = !!c && !c.fan_opt_in;
  row('cfgPin').hidden = !!c && c.credential !== 'pin';
  row('cfgNeo').hidden = !!c && c.credential !== 'password';
  row('cfgMac').hidden = !!c && S.snap.family !== 'CBFF';
  row('cfgClock').hidden = !!c && !clock;
  $('syncNow').disabled = !clock || !free();
  labelDetails();
  $('clockHelp').textContent = `Sets the heater's clock from this PC on connecting and every hour, so its timer starts on time.${clock && clock.help ? ` ${clock.help}` : ''}`;
}
function fillDetails() {
  const address = S.detailsOf = detailsFor(), d = details(address);
  $('cfgPin').value = String(d.pin).padStart(4, '0');
  $('cfgNeo').value = d.neo_password;
  $('cfgMac').value = d.mac_override || '';
  labelDetails();
}
function labelDetails() {
  const text = S.detailsOf ? `For ${heaterName(S.detailsOf, bluetoothName(S.detailsOf))} only. Each heater keeps its own.` : '';
  $('detailsFor').hidden = !text || (S.snap && S.snap.demo) || ['cfgPin', 'cfgNeo', 'cfgMac'].every((id) => $(id).closest('.row').hidden);
  if ($('detailsFor').textContent !== text) $('detailsFor').textContent = text;
}
function fillAppSettings() {
  const c = S.cfg;
  if (!c) return;
  $('cfgAuto').checked = !!c.auto_connect;
  $('cfgClock').checked = !!c.auto_sync_clock;
  if ($('cfgUpdateCheck')) $('cfgUpdateCheck').checked = !!c.update_check;
  $('cfgCalm').checked = !!c.calm_visuals;
  $('cfgDiagLog').checked = c.diagnostics_log !== false;
  $('cfgTrack').checked = c.track_fuel_soot !== false;
  $('cfgLabelFuel').checked = c.label_fuel !== false;
  $('cfgLabelSoot').checked = c.label_soot !== false;
  $('cfgUnits').value = c.units || '';
  $('cfgClock12').value = c.clock_12h ? '12' : '24';
  document.querySelectorAll('.track-only').forEach((x) => { x.hidden = c.track_fuel_soot === false; });
  fillDetails();
  const poll = String(c.poll_interval_s);
  $('cfgPoll').value = ['0.5', '1', '2', '5'].includes(poll) ? poll : String(parseFloat(poll));
  $('cfgFan').checked = !!c.fan_only_opt_in;
  updateFanOptInUi();
  if (document.activeElement !== $('boMinutes')) $('boMinutes').value = c.burn_off_minutes;
  $('boMinus').disabled = (c.burn_off_minutes || 10) <= 1;
  $('boPlus').disabled = (c.burn_off_minutes || 10) >= 60;
  $('cfgBoStart').checked = !!c.burn_off_on_start;
  $('cfgBoStop').checked = !!c.burn_off_on_stop;
  const tv = Number(c.turbo_minutes);
  document.querySelectorAll('#turboChips .choice-chip').forEach((b) => {
    const active = Number(b.dataset.turbo) === tv;
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-checked', String(active));
  });
  if (document.activeElement !== $('cfgTurboCustom')) $('cfgTurboCustom').value = tv > 0 ? String(tv) : '';
  const ft = c.fuel_type || 'diesel';
  document.querySelectorAll('#fuelTypeChips .choice-chip').forEach((b) => {
    const active = b.dataset.fuelType === ft;
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-checked', String(active));
  });
  const low = String(c.low_fuel_pct);
  $('cfgLow').value = c.notify_fuel === false ? '0' : ['10', '15', '20', '25'].includes(low) ? low : '15';
  $('cfgNotifyAlerts').checked = c.notify_alerts !== false;
  $('cfgNotifyLink').checked = c.notify_link !== false;
  $('cfgNotifyFaults').checked = c.notify_faults !== false;
  $('cfgNotifyProg').checked = c.notify_programme !== false;
  for (const id of ['cfgNotifyLink', 'cfgNotifyFaults', 'cfgLow', 'cfgNotifyProg']) $(id).disabled = c.notify_alerts === false;
}
$('cfgCalm').addEventListener('change', (e) => saveConfig({ calm_visuals: e.target.checked }));
$('cfgDiagLog').addEventListener('change', (e) => {
  saveConfig({ diagnostics_log: e.target.checked });
  if (!e.target.checked) { S.log = []; rebuildLog(); }
});
$('cfgTrack').addEventListener('change', (e) => saveConfig({ track_fuel_soot: e.target.checked }));
$('cfgLabelFuel').addEventListener('change', (e) => saveConfig({ label_fuel: e.target.checked }));
$('cfgLabelSoot').addEventListener('change', (e) => saveConfig({ label_soot: e.target.checked }));
$('cfgUnits').addEventListener('change', (e) => saveConfig({ units: e.target.value }));
$('cfgClock12').addEventListener('change', (e) => saveConfig({ clock_12h: e.target.value === '12' }));
$('togglePin').addEventListener('click', () => { const el = $('cfgPin'); el.type = el.type === 'password' ? 'text' : 'password'; });
$('toggleNeo').addEventListener('click', () => { const el = $('cfgNeo'); el.type = el.type === 'password' ? 'text' : 'password'; });
$('cfgNotifyAlerts').addEventListener('change', (e) => saveConfig({ notify_alerts: e.target.checked }));
$('cfgNotifyLink').addEventListener('change', (e) => saveConfig({ notify_link: e.target.checked }));
$('cfgNotifyFaults').addEventListener('change', (e) => saveConfig({ notify_faults: e.target.checked }));
$('cfgNotifyProg').addEventListener('change', (e) => saveConfig({ notify_programme: e.target.checked }));
$('cfgFan').addEventListener('change', (e) => saveConfig({ fan_only_opt_in: e.target.checked }));
$('cfgBoStart').addEventListener('change', (e) => saveConfig({ burn_off_on_start: e.target.checked }));
$('cfgBoStop').addEventListener('change', (e) => saveConfig({ burn_off_on_stop: e.target.checked }));
document.querySelectorAll('#turboChips .choice-chip').forEach((b) =>
  b.addEventListener('click', () => saveConfig({ turbo_minutes: +b.dataset.turbo })));
$('cfgTurboCustom').addEventListener('change', (e) => {
  const v = Math.round(num(e.target.value) || 0);
  if (v >= 1 && v <= 240) saveConfig({ turbo_minutes: v });
  else fillAppSettings();
});
document.querySelectorAll('#fuelTypeChips .choice-chip').forEach((b) =>
  b.addEventListener('click', () => runAction('set_fuel_type', [b.dataset.fuelType], 'set fuel type')));
$('cfgLow').addEventListener('change', (e) => saveConfig(+e.target.value ? { notify_fuel: true, low_fuel_pct: +e.target.value } : { notify_fuel: false }));
$('boMinus').addEventListener('click', () => saveConfig({ burn_off_minutes: (S.cfg.burn_off_minutes || 10) - 1 }));
$('boPlus').addEventListener('click', () => saveConfig({ burn_off_minutes: (S.cfg.burn_off_minutes || 10) + 1 }));
$('boMinutes').addEventListener('change', (e) => {
  const v = Math.round(num(e.target.value) || 0);
  if (v >= 1 && v <= 60) saveConfig({ burn_off_minutes: v });
  else fillAppSettings();
});

/* fuel & run time (per heater; needs a connection) */
const num = (v) => { const n = parseFloat(String(v).replace(',', '.')); return Number.isFinite(n) ? n : null; };
const volumeWord = () => (Fmt.volumeUnit() === 'L' ? 'Litres' : 'Gallons');
const litresIn = (id) => { const v = num($(id).value); return v == null ? null : Fmt.fromVolume(v); };
/* what: 'fill' (to the top, the amount optional), 'add' (some) or 'set' (what is in the tank now) */
async function changeFuel(what, litres) {
  if (what === 'add' && !(litres > 0)) { toast('Enter how much you added first.', 'error'); return false; }
  if (what === 'set' && !(litres >= 0 && litres != null)) { toast('Enter how much is in the tank first.', 'error'); return false; }
  const [method, label] = { fill: ['refill', 'record the refill'], add: ['add_fuel', 'add the fuel'], set: ['set_fuel_left', 'set the fuel left'] }[what];
  const u = S.snap && S.snap.usage, was = u ? u.fuel_left_l : 0, tank = u ? u.tank_l : 0;
  const res = await runAction(method, [litres], label);
  if (!res || !res.ok) return false;
  if (res.notice) toast(res.notice, 'error');
  else if (what !== 'fill') toast(`Fuel left is now about ${Fmt.volume(Math.min(tank, what === 'add' ? was + litres : litres))}.`);
  else toast(litres > 0 && res.factor != null
    ? `Tank marked full. Fuel-use calibration is now ${Math.round(res.factor * 100)} % of the standard figures.` : 'Tank marked full.');
  return true;
}
for (const [id, what] of [['fillBtn', 'fill'], ['addFuelBtn', 'add'], ['setFuelBtn', 'set']]) {
  $(id).addEventListener('click', async () => { if (await changeFuel(what, litresIn('fuelAmount'))) $('fuelAmount').value = ''; });
}
$('gaugeBtn').addEventListener('click', () => changeFuel('fill', null));
async function applyTankSize(litres) {
  if (litres == null || litres < 0.5 || litres > 200) {
    renderUsageSettings();
    return;
  }
  const res = await runAction('set_tank', [litres], 'set the tank size');
  if (res && res.notice) toast(res.notice, 'error');
}
$('tankChips').addEventListener('click', (e) => { const b = e.target.closest('[data-tank]'); if (b) applyTankSize(+b.dataset.tank); });
$('tankLitres').addEventListener('change', (e) => {
  const v = litresIn('tankLitres');
  if (v != null && v >= 0.5 && v <= 200) applyTankSize(v);
  else {
    const [lo, hi] = Fmt.limits(0.5, 200);
    toast(`Tank size must be between ${lo} and ${hi} ${volumeWord().toLowerCase()}.`, 'error');
    e.target.blur();
    renderUsageSettings();
  }
});
const saveRates = () => {
  const u = S.snap.usage;       // a figure left alone keeps its exact value, not the rounded one shown
  const read = (id, was) => ($(id).value === Fmt.rateNumber(was) ? was : litresIn(id));
  const lo = read('lphMin', u.lph_min), hi = read('lphMax', u.lph_max);
  if (lo && hi && lo > 0 && hi > 0) runAction('set_rates', [lo, hi], 'set the fuel use');
  else { toast(`Fuel use must be numbers of ${volumeWord().toLowerCase()} per hour.`, 'error'); document.activeElement.blur(); renderUsageSettings(); }
};
$('lphMin').addEventListener('change', saveRates);
$('lphMax').addEventListener('change', saveRates);
$('resetRun').addEventListener('click', () => {
  openModal({
    title: 'Reset total heating time?',
    bodyHtml: '<p class="muted">This clears the cumulative heating hours recorded for this heater.</p>',
    buttons: [
      { label: 'Cancel', cls: 'btn btn-quiet', onClick: closeModal },
      { label: 'Reset', cls: 'btn btn-primary', onClick: () => { closeModal(); runAction('reset_run_total', [], 'reset the total'); } },
    ],
  });
});
function renderUsageSettings() {
  const u = S.snap && S.snap.usage;
  $('usageNote').hidden = !!u;
  $('usageRows').hidden = !u;
  $('rateRow').hidden = !u || !u.tracking;
  if (!u) return;
  const c = free() ? caps() : null, own = c && Sections.tank(c.settings, st().settings);
  $('gaugeRow').hidden = u.tracking || !(c && Sections.find(c.settings, 'reset_fuel'));
  $('fuelBig').innerHTML = `${Fmt.volume(u.fuel_left_l)}<small>${Math.round(u.fuel_pct)} % of ${Fmt.size(u.tank_l)}` +
    `${u.rate_lph ? `, using about ${Fmt.rate(u.rate_lph)}` : ''}</small>`;
  const many = volumeWord(), per = many.toLowerCase(), [least, most] = Fmt.limits(0.5, 200);
  $('fuelAmount').placeholder = many;
  $('tankLitres').placeholder = `Custom (${least}–${most} ${Fmt.volumeUnit()})`;
  $('tankLitres').setAttribute('aria-label', `Custom tank size in ${per}`);
  $('tankHelp').textContent = `Choose a size or enter your own, from ${least} to ${most} ${Fmt.volumeUnit()}.`
    + (!own ? '' : own.now == null || Math.abs(own.now - u.tank_l) < 0.01 ? ' The sizes shown are set in the heater too.'
      : ` The heater itself is set to ${Fmt.size(own.now)}${own.sizes.some((n) => Math.abs(n - u.tank_l) < 0.01) ? '. Choose a size to set both.' : `: it has no setting for ${Fmt.size(u.tank_l)}.`}`);
  const sizes = own ? own.sizes : [5, 10, 15, 20, 25, 30, 40, 50];
  if ($('tankChips').dataset.sizes !== String(sizes)) {
    $('tankChips').dataset.sizes = String(sizes);
    $('tankChips').innerHTML = sizes.map((n) => `<button class="choice-chip" type="button" role="radio" data-tank="${n}"></button>`).join('');
  }
  $('rateLabel').textContent = `Fuel use (${per} per hour)`;
  $('rateHelp').textContent = `At level 1 and at the highest level. Most 5 kW and “8 kW” heaters: ${Fmt.rateNumber(0.13)} to ${Fmt.rateNumber(0.40)}.`
    + (u.by_pump ? ' While heating, the app uses this heater’s own pump speed instead.' : '');
  $('lphMin').setAttribute('aria-label', `${many} per hour at level 1`);
  $('lphMax').setAttribute('aria-label', `${many} per hour at the highest level`);
  const focus = document.activeElement;
  document.querySelectorAll('#tankChips .choice-chip').forEach((b) => {
    const active = Math.abs(Number(b.dataset.tank) - u.tank_l) < 0.05;
    b.textContent = Fmt.size(+b.dataset.tank);
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-checked', String(active));
  });
  if (focus !== $('tankLitres')) $('tankLitres').value = +Fmt.toVolume(u.tank_l).toFixed(2);
  const ft = u.fuel_type || 'diesel';
  document.querySelectorAll('#fuelTypeChips .choice-chip').forEach((b) => {
    const active = b.dataset.fuelType === ft;
    b.classList.toggle('is-active', active);
    b.setAttribute('aria-checked', String(active));
  });
  if (focus !== $('lphMin')) $('lphMin').value = Fmt.rateNumber(u.lph_min);
  if (focus !== $('lphMax')) $('lphMax').value = Fmt.rateNumber(u.lph_max);
  $('totalRun').textContent = `${(u.total_run_s / 3600).toFixed(1)} hours on this heater`;
  const learnt = u.by_pump ? u.pump_factor : u.factor;
  $('fuelHelp').textContent = `Counted from ${u.by_pump ? 'the fuel pump’s speed' : 'heat output'} while the app is connected.` +
    (Math.abs(learnt - 1) > 0.01 ? ` Calibrated to ${(learnt * 100).toFixed(0)} % from your refills.` : '');
}
$('cfgAuto').addEventListener('change', (e) => saveConfig({ auto_connect: e.target.checked }));
$('cfgClock').addEventListener('change', (e) => saveConfig({ auto_sync_clock: e.target.checked }));
if ($('cfgUpdateCheck')) $('cfgUpdateCheck').addEventListener('change', (e) => saveConfig({ update_check: e.target.checked }));
$('cfgPin').addEventListener('change', (e) => saveConfig({ pin: e.target.value }, S.detailsOf));
$('cfgNeo').addEventListener('change', (e) => saveConfig({ neo_password: e.target.value }, S.detailsOf));
$('cfgMac').addEventListener('change', (e) => saveConfig({ mac_override: e.target.value }, S.detailsOf));
$('cfgPoll').addEventListener('change', (e) => saveConfig({ poll_interval_s: e.target.value }));

/* ---------------- diagnostics ---------------- */
const isPoll = (e) => e.note === 'status request' || e.note === 'status';
const DIR_NAMES = { tx: 'Sent', rx: 'Received', info: 'Info', error: 'Error' };
function logRow(e) {
  const tr = document.createElement('tr');
  const d = new Date(e.t * 1000);
  const time = Fmt.stamp(d, 'ms');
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
$('copyLog').addEventListener('click', async () => {
  const res = await bridge.call('log_text');
  try {
    if (!res.ok) throw new Error(res.error);
    await navigator.clipboard.writeText(res.text);
    toast('Diagnostics log copied to clipboard.');
  } catch (e) {
    toast('Could not copy log to clipboard.', 'error');
  }
});
$('exportLog').addEventListener('click', async () => {
  const res = await bridge.call('export_log');
  toast(res.ok ? `Log saved to ${res.path}` : `Couldn't save the log: ${res.error}`, res.ok ? 'info' : 'error');
});
/* Shown before it goes anywhere: what is copied or saved is exactly what was read. */
$('supportReport').addEventListener('click', async () => {
  const res = await bridge.call('support_report');
  if (!res.ok) { toast(`Couldn't make the report: ${res.error}`, 'error'); return; }
  openModal({
    title: 'Support report',
    bodyHtml: '<p class="muted small">Nothing is sent from here. Read it, then copy or save it to share with someone who is helping you.</p><pre class="modal-pre" id="reportText" tabindex="0" aria-label="Report"></pre>',
    buttons: [
      { label: 'Close', onClick: closeModal },
      { label: 'Save', onClick: async () => {
        const r = await bridge.call('save_support_report');
        toast(r.ok ? `Report saved to ${r.path}` : `Couldn't save the report: ${r.error}`, r.ok ? 'info' : 'error');
      } },
      { label: 'Copy', cls: 'btn btn-primary', onClick: async () => {
        try { await navigator.clipboard.writeText(res.text); toast('Report copied.'); }
        catch (e) { toast("Couldn't copy the report. Use Save instead.", 'error'); }
      } },
    ],
  });
  $('reportText').textContent = res.text;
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
/* The name you gave a heater, or the one it sends over Bluetooth. Only for showing: everything else goes by the address. */
const heaterName = (address, name) => (S.cfg && S.cfg.heater_names && S.cfg.heater_names[address]) || name;
const bluetoothName = (address) => (S.cfg && S.cfg.bluetooth_names && S.cfg.bluetooth_names[address]) || address;
const connectedTo = () => (S.snap && S.snap.device && S.snap.device.address) || '';
const otherHeaters = (not) => Object.keys((S.cfg && S.cfg.heater_names) || {}).filter((a) => a !== not);
function renameHeater(address, called) {
  const { [address]: now, ...others } = S.cfg.heater_names || {};
  const save = async () => {
    const name = $('nameNew').value;
    closeModal();
    await saveConfig({ heater_names: { [address]: name, ...others } });
    safeRender();
  };
  openModal({
    title: 'Name this heater',
    bodyHtml: '<p class="muted about-heater"></p><input class="input" id="nameNew" style="width:100%" maxlength="30" autocomplete="off" aria-label="Your name for this heater">',
    buttons: [{ label: 'Cancel', cls: 'btn btn-quiet', onClick: closeModal }, { label: 'Save name', cls: 'btn btn-primary', onClick: save }],
  });
  $('modalBody').firstElementChild.textContent = `Only this app uses it. The heater still calls itself ${called}. Leave this empty to go back to that and take it off your list of heaters.`;
  $('modalBody').firstElementChild.dataset.owner = connectedTo();
  $('nameNew').value = now || '';
  $('nameNew').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); save(); } });
}
$('renameBtn').addEventListener('click', () => { const d = S.snap && S.snap.device; if (d) renameHeater(d.address, d.name); });
async function switchTo(address) {
  closeModal();
  await bridge.call('clear_error');
  const res = await bridge.call('connect', address);      // ends a running programme first, or says why it can't switch
  if (res && res.ok) return;
  S.lastError = res && res.error;
  toast((res && res.error) || 'Couldn’t switch heaters: no response.', 'error');
}
function heaterRow(address) {
  const li = document.createElement('li'), go = document.createElement('button'), edit = document.createElement('button');
  li.className = 'heater-row';
  go.className = 'device';
  go.innerHTML = '<span class="device-name"></span><span class="device-addr"></span>';
  const name = heaterName(address, address), bt = bluetoothName(address);
  go.firstChild.textContent = name;
  go.lastChild.textContent = bt === address ? address : `${bt} · ${address}`;
  go.addEventListener('click', () => switchTo(address));
  edit.className = 'link-name';
  edit.innerHTML = '<svg class="ico"><use href="#i-edit"/></svg>';
  edit.title = `Rename ${name}`;
  edit.setAttribute('aria-label', edit.title);
  edit.addEventListener('click', () => renameHeater(address, bt));
  li.append(go, edit);
  return li;
}
$('switchBtn').addEventListener('click', () => {
  const dev = S.snap && S.snap.device;
  if (!dev) return;
  const name = heaterName(dev.address, dev.name), p = prog(), ends = { turbo: 'Turbo', burn_off: 'The burn-off' }[p.program];
  const stopping = p.emergency === 'sending' || p.finishing === 'stop', off = p.program && (p.then === 'stop' || !isOn(st()));   // as on_exit ends it
  const first = S.snap.link !== 'connected' && (stopping || p.finishing || p.program) ? `${name} is out of reach with something still to finish, so you may have to reconnect to it before you can switch. `
    : stopping ? `${name} hasn’t confirmed that it is off yet. You can switch once it has. `
      : p.finishing === 'restore' ? `${name} hasn’t confirmed its previous setting yet. You can switch once it has. `
        : off ? `${name} is turned off first. The switch waits until it confirms that. ` : '';
  openModal({ title: 'Switch heater', bodyHtml: '<p class="muted about-heater"></p><ul class="device-list"></ul>',
    buttons: [{ label: 'Cancel', cls: 'btn btn-quiet', onClick: closeModal }] });
  const about = $('modalBody').firstElementChild;
  about.dataset.owner = dev.address;
  about.textContent = (S.snap.demo ? '' : first || (ends ? `${ends} ends first and your setting goes back. ` : '')
    + `${name} carries on with what it is doing. `) + 'The app shows and controls one heater at a time, and so does its emergency stop.';
  $('modalBody').lastElementChild.append(...otherHeaters(dev.address).map(heaterRow));
});
function renderConnection() {
  const snap = S.snap || { link: 'idle', devices: [] };
  const link = snap.link;
  const name = snap.device ? heaterName(snap.device.address, snap.device.name) : '';
  const dot = $('linkDot');
  dot.className = 'link-dot' + (link === 'connected' && !(snap.status_age > 6) ? ' is-on'
    : (['connecting', 'detecting', 'reconnecting'].includes(link) || snap.status_age > 6 ? ' is-busy' : ''));
  const titles = { idle: 'Not connected', scanning: 'Not connected', connecting: 'Connecting',
    detecting: 'Identifying heater', connected: name, reconnecting: 'Reconnecting' };
  $('linkTitle').textContent = titles[link] || link;
  $('renameBtn').hidden = link !== 'connected' || snap.demo;
  let sub = 'No heater selected';
  if (link === 'connected') {
    sub = snap.family_label || 'Unknown protocol';
    if (snap.status_age > 6) sub = `No reply for ${Math.round(snap.status_age)} s`;
  } else if (link !== 'idle' && link !== 'scanning') sub = name;
  else if (S.cfg && S.cfg.last_device_name) sub = `Last used: ${heaterName(S.cfg.last_device, S.cfg.last_device_name)}`;
  $('linkSub').textContent = sub;
  $('switchBtn').hidden = !['connected', 'reconnecting'].includes(link) || !otherHeaters(connectedTo()).length;
  $('linkAction').textContent = link === 'idle' || link === 'scanning' ? 'Find heaters'
    : (link === 'connected' ? 'Disconnect' : 'Cancel');

  const showPanel = hasReading() && ['connected', 'reconnecting'].includes(link);
  S.panelShown = showPanel;
  $('panel').hidden = !showPanel || S.scene;
  $('cut').hidden = !showPanel || !S.scene;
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
      const back = link === 'reconnecting';
      $('connectTitle').textContent = back ? `Reconnecting to ${name}` : 'No heater connected';
      $('connectText').textContent = snap.error || (back ? 'It connects by itself as soon as the heater is in range.' :
        'Close the phone app first. The heater only talks to one device at a time. Then find it here. '
        + 'The demo heater is simulated and has the features of every make, so your own heater may show fewer.');
    }
    $('scanBtn').disabled = busy || snap.scanning;
    $('demoBtn').disabled = busy;
    const rb = $('reconnectBtn');
    const lastAddr = S.cfg && S.cfg.last_device;
    const lastName = heaterName(lastAddr, (S.cfg && S.cfg.last_device_name) || lastAddr);
    rb.hidden = !(link === 'idle' && lastAddr && !snap.scanning);
    if (!rb.hidden) rb.textContent = `Reconnect to ${lastName}`;
    rb.disabled = busy;
    const mine = $('myHeaters'), ready = link === 'idle' ? otherHeaters(lastAddr) : [];
    mine.hidden = !ready.length;
    const readySig = ready.map((a) => [a, heaterName(a), bluetoothName(a)]).join('|');
    if (mine.dataset.sig !== readySig) { mine.dataset.sig = readySig; mine.lastElementChild.replaceChildren(...ready.map(heaterRow)); }
    $('scanBtn').textContent = snap.scanning ? 'Searching…' : 'Find heaters';
    const devs = snap.devices || [];
    $('devicesBox').hidden = !(snap.scanning || devs.length) || busy;
    $('scanSpin').hidden = !snap.scanning;
    const list = $('deviceList');
    const sig = devs.map((d) => d.address + d.rssi + heaterName(d.address, '')).join('|') + (snap.scanning ? 's' : '');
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
        const shown = heaterName(d.address, d.name);
        b.querySelector('.device-name').textContent = shown;
        b.querySelector('.device-addr').textContent = shown === d.name ? d.address : `${d.name} · ${d.address}`;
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
    list.querySelectorAll('.device').forEach((x) => { x.disabled = busy; });
  }

  // surface new errors once as a toast
  if (snap.error && snap.error !== S.lastError && showPanel) toast(snap.error, 'error');
  S.lastError = snap.error;
}

/* ---------------- dashboard render ---------------- */
function renderDashboard() {
  const s = st(), c = caps();
  const ok = free();
  renderDial(s);
  const pb = $('powerBtn');
  const on = S.pending.power ? S.pending.power.value : isOn(s);
  pb.setAttribute('aria-pressed', String(on));
  pb.classList.toggle('is-pending', !!S.pending.power);
  const priming = S.pending.prime ? S.pending.prime.value : (s && s.phase === 'priming');
  pb.disabled = !(on ? controllable() : ok) || !!S.pending.power || Date.now() < (S.powerHoldUntil || 0) || (!on && priming);
  $('powerLabel').textContent = S.pending.power ? (on ? 'Starting…' : 'Stopping…')
    : (prog().program === 'shutdown' ? 'Stop now' : (on ? 'Stop heater' : 'Start heater'));
  $('statusLine').textContent = S.snap && S.snap.link === 'reconnecting'
    ? 'Connection lost. Showing the last readings while reconnecting.' : statusText(s);

  const none = !!c && !c.modes.length;              // readings only
  $('controls').hidden = none;
  pb.hidden = none;
  renderModes(s, c);
  const mode = S.pending.mode ? S.pending.mode.value : (s && s.mode);
  const thermo = mode === 'temperature' || mode === 'start_stop';
  const showLevel = mode === 'level' || (mode === 'ventilation' && [...FAN_LEVEL_FAMILIES, 'HEATGENIE', 'HCALORY2', 'HCALORY12'].includes(S.snap && S.snap.family));
  $('targetField').hidden = !thermo;
  $('levelField').hidden = !showLevel;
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
  $('cut').classList.toggle('is-stale', !!stale);
  $('staleNote').hidden = !stale;
  if (stale) $('staleNote').textContent = `No reply from the heater for ${Math.round(age)} s. These readings may be out of date.`;

  const locked = S.snap && (S.snap.controls_locked || S.snap.stop_only);
  $('lockedNote').hidden = !locked;
  if (locked) $('lockedNote').textContent = locked;

  const fault = s && s.error_text;
  $('fault').hidden = !fault;
  if (fault) {
    $('faultText').textContent = s.error_text + faultCode(s, 'code ');
  }
}

/* The heater's own number, unless the text already carries the maker's (a different one would only confuse). */
const faultCode = (s, word) => (!s.error_code || /\bE\d\d\b/.test(s.error_text) ? '' : ` (${word}E-${String(s.error_code).padStart(2, '0')})`);
function renderInfo() {
  const snap = S.snap || {};
  const d = snap.device;
  const rows = (d && ['connected', 'reconnecting'].includes(snap.link))
    ? [
        ['Name', d.name || '(no name)'],
        ['Address', snap.demo ? 'Demo heater' : d.address],
        ['Protocol', snap.family_label || snap.family || 'Detecting…'],
      ]
    : [['Heater', 'Not connected']];
  $('infoHeater').innerHTML = rows.map(([k, v]) => `<div><dt>${k}</dt><dd></dd></div>`).join('');
  $('infoHeater').querySelectorAll('dd').forEach((dd, i) => { dd.textContent = rows[i][1]; });
}

/* ---------------- the glass heater ---------------- */
/* Two dashboards share one set of controls: the live cutaway, and the classic panel (calm mode, or no WebGL 2). */
const narrow = window.matchMedia('(max-width: 760px), (max-height: 480px)');   // a small window, or large Windows text: no room for the moving picture
narrow.addEventListener('change', () => { arrange(); safeRender(); });
function arrange() {
  const live = !!S.sceneOk && !isCalm() && !narrow.matches;
  if (live === S.scene && S.arranged) return;
  S.scene = live; S.arranged = true;
  if (live) {
    $('slotPhases').append($('phases'));
    $('slotSay').append($('statusLine'));
    $('slotProg').append($('programCard'));
    $('slotRead').append($('primaryReadings'), $('readingFacts'));
    $('slotCore').append($('dialWrap'), $('powerBtn'));
    $('slotCtl').append($('controls'));
    $('slotFuel').append($('fuelCard'));
    $('slotSoot').append($('sootCard'));
    $('slotMore').append($('mini'));
  } else {
    $('controls').prepend($('powerBtn'), $('statusLine'));
    $('cockpit').append($('dialWrap'), $('controls'));
    $('fuelSootGrid').append($('fuelCard'), $('sootCard'));
    $('panel').append($('cockpit'), $('programCard'), $('still'), $('phases'), $('primaryReadings'), $('moreReadings'), $('readingFacts'), $('fuelSootGrid'), $('mini'));
  }
  for (const id of ['primaryReadings', 'moreReadings', 'fuelCard', 'sootCard']) delete $(id).dataset.sig;
}
const stageEl = document.querySelector('.stage');
const toStage = Stages.init(stageEl, () => S.scene && S.panelShown && !$('cut').hidden && $('cut').offsetParent !== null);
const TAGS = [...document.querySelectorAll('.tag')];
function sceneLayout() {
  const left = innerWidth > 760 ? document.querySelector('.rail').getBoundingClientRect().right : 0;
  if (!S.panelShown) {
    $('tags').hidden = true;
    const b = $('connectPane').getBoundingClientRect(), low = Math.max($('connectPane').firstElementChild.getBoundingClientRect().bottom, 0);
    return { left, top: Math.min(low, innerHeight - 220), bottoms: Array(4).fill(Math.min(b.bottom, innerHeight) - 10), tags: [] };
  }
  const secs = [...document.querySelectorAll('.sec')], y = (el, sec) => el.offsetTop - sec.offsetTop;
  let top = $('slotPhases').offsetHeight + 40;
  for (const id of ['fault', 'staleNote', 'lockedNote']) if (!$(id).hidden) top += $(id).offsetHeight + 12;
  // Too little room for the heater: its labels would land on each other, and the readings say the same
  $('tags').hidden = y($('slotSay'), secs[0]) - top < 170;
  return { left, top, bottoms: secs.map((s, i) => (i ? y(s.firstElementChild, s) : y($('slotSay'), s) - 12)), tags: TAGS };
}
/* What each part of the heater is doing, worked out from the readings the heater sends. Ignition starts with the glow plug
   alone. When the pump joins in is known only on heaters that report it, so nothing is pumped or lit without that. */
function heaterParts(s) {
  const ph = s ? s.phase : 'off', lvl = Math.max(1, Math.min(10, (s && (s.gear || s.set_level)) || 5)) / 10;
  const vent = ph === 'ventilation' || (ph === 'running' && s.mode === 'ventilation');
  const p = { fan: 0, flame: 0, glow: 0, pump: 0 };
  if (vent) p.fan = 0.3 + 0.6 * lvl;
  else if (ph === 'running') Object.assign(p, { fan: 0.35 + 0.6 * lvl, flame: 0.25 + 0.75 * lvl, pump: 0.2 + 0.8 * lvl });
  else if (ph === 'cleaning') Object.assign(p, { fan: 0.95, flame: 1, pump: 1 });
  else if (ph === 'self_test') p.fan = 0.3;
  else if (ph === 'ignition') Object.assign(p, { fan: 0.35, glow: 1, flame: s.pump_on ? 0.12 : 0 });
  else if (ph === 'cooldown' || ph === 'shutting_down') p.fan = 0.8;
  else if (ph === 'priming') p.pump = 1;
  if (s && s.pump_on != null) p.pump = s.pump_on ? p.pump || 0.3 : 0;
  if (s && s.glow_on != null) p.glow = s.glow_on ? 1 : 0;
  p.heat = s && Readings.exchanger(s) != null ? Math.max(0, Math.min(1.1, (s.case_temp - 20) / 190)) : p.flame * 0.7;
  return p;
}
function partWords(s, p, u) {
  const fuel = p.flame > 0.2, sent = Readings.split(s && s.info, true).parts;
  const mute = s && s.phase === 'unknown';                 // it doesn't say what it is doing, so nothing is "off"
  const unsaid = (on, phase) => (mute || (s && s.phase === phase)) && on == null && 'Not reported';
  return { fan: Readings.word(sent.fan, mute ? 'Not reported' : p.fan ? 'Running' : 'Off'), plug: Readings.word(sent.plug, unsaid(s && s.glow_on, 'self_test') || (p.glow > 0.3 ? 'On' : 'Off')),
    pump: Readings.word(sent.pump, unsaid(s && s.pump_on, 'ignition') || (p.pump ? 'Running' : 'Off')),
    burner: fuel ? (s.phase === 'cleaning' ? 'Cleaning' : `Level ${s.gear || s.set_level || '--'}`) : s && s.phase === 'ignition' ? 'Lighting' : mute ? 'Not reported' : 'Off',
    exchanger: !Readings.hasExchanger(S.snap?.family) ? '' : s && Readings.exchanger(s) != null ? `${fmtTemp(s.case_temp)}°` : '--',
    tank: S.cfg && S.cfg.label_fuel === false ? '' : Fmt.fuelTag(u), soot: S.cfg && S.cfg.label_soot === false ? '' : Fmt.sootTag(u) };
}
function renderScene() {
  const live = S.scene && S.view === 'dashboard';
  $('gl').hidden = !live;
  if (!live) $('tags').hidden = true;
  document.documentElement.dataset.gl = live ? 'on' : 'off';
  const s = S.panelShown ? st() : null, u = S.panelShown && S.snap ? S.snap.usage : null, p = heaterParts(s);
  if (live) {
    const words = partWords(s, p, u);
    for (const t of TAGS) if (t.lastChild.textContent !== words[t.dataset.part] || t.hidden !== !words[t.dataset.part]) {
      t.lastChild.textContent = words[t.dataset.part];
      t.hidden = !words[t.dataset.part];
      Scene.poke();
    }
    if (u) Scene.fuel((FUEL_PROFILES[u.fuel_type] || FUEL_PROFILES.diesel).liquid);
    if (u && S.sceneFuel != null && u.fuel_left_l > S.sceneFuel + 0.2) Scene.splash();
    S.sceneFuel = u ? u.fuel_left_l : null;
    Scene.state({ fan: p.fan, flame: p.flame, glow: p.glow, pump: p.pump, heat: p.heat, tank: u ? u.fuel_pct / 100 : 1, soot: u ? u.soot_pct / 100 : 0,
      burn: p.flame && (s.phase === 'cleaning' || (s.gear || s.set_level || 0) >= 8) ? p.flame : 0 });
    const sig = [S.panelShown, $('programCard').hidden, $('fault').hidden, $('staleNote').hidden, $('lockedNote').hidden, $('devicesBox').hidden, $('slotCtl').offsetHeight, $('slotRead').offsetHeight].join();
    if (sig !== S.sceneSig) { S.sceneSig = sig; Scene.poke(); }
  } else if (S.view === 'dashboard' && S.panelShown) renderStill(s, u, p);
  Scene.show(live);
}
/* Calm mode's still drawing of the same cutaway: colour and size carry the state, nothing moves. */
function renderStill(s, u, p) {
  const w = partWords(s, p, u), tank = u ? u.fuel_pct / 100 : 1, soot = u ? u.soot_pct / 100 : 0;
  const sig = [lookKey(), Object.values(p).map((v) => v.toFixed(2)), Object.values(w), tank.toFixed(2), soot.toFixed(2), u && u.fuel_type, u && u.tracking].join();
  if ($('still').dataset.sig === sig) return;
  $('still').dataset.sig = sig;
  const fuel = (FUEL_PROFILES[u && u.fuel_type] || FUEL_PROFILES.diesel).mid, line = 'var(--muted)', off = 'var(--track)', heat = p.heat > 0.05 ? heatColor(8 + p.heat * 28) : off;
  const L = 60 + 180 * p.flame, wheel = `<path d="M84 42V110${[-30, -18, -6, 6, 18, 30].map((y) => `M84 ${76 + y}Q66 ${76 + y} 54 ${68 + y * 0.6}`).join('')}"/>`;
  const label = (x, name, v, y = 172) => `<text x="${x}" y="${y}">${name} <tspan class="v">${esc(v)}</tspan></text>`;
  $('still').innerHTML = `<rect x="24" y="16" width="616" height="116" rx="54" fill="color-mix(in srgb, var(--text) 5%, transparent)" stroke="${line}" stroke-width="2"/>
    <path d="M70 26H520" stroke="var(--text)" stroke-opacity=".35" stroke-width="3" stroke-linecap="round"/>
    <g fill="none" stroke="${p.fan ? 'var(--frost)' : off}" stroke-width="4" stroke-linecap="round">${wheel}<g transform="translate(64 0)">${wheel}</g></g><rect x="90" y="58" width="16" height="36" rx="5" fill="${line}"/><path d="M104 76H146" stroke="${line}" stroke-width="5"/>
    <path data-p="housing" d="M110 36H150L186 48V104L150 116H110Z" fill="color-mix(in srgb, var(--text) 6%, transparent)" stroke="${line}" stroke-width="2.5" stroke-linejoin="round"/>
    <path data-p="intake" d="M150 140V124H118V116" fill="none" stroke="${p.fan ? 'var(--frost)' : line}" stroke-width="7" stroke-linejoin="round"/>
    <path data-p="exhaust" d="M456 122H232V140" fill="none" stroke="${heat}" stroke-width="7" stroke-linejoin="round"/>
    <path d="M134 131H248M150 136V152M232 136V152" stroke="${line}" stroke-width="7" stroke-linecap="round"/>
    ${p.fan ? '<path data-p="air" d="M154 47C178 50 178 60 160 63S180 76 163 80S180 92 166 99" fill="none" stroke="var(--frost)" stroke-width="3.5" stroke-linecap="round"/>' : ''}
    <path d="M186 40H440M186 112H440M186 40V112" fill="none" stroke="${line}" stroke-width="5" stroke-linecap="round"/><path data-p="plate" d="M198 48V104" stroke="${line}" stroke-width="5" stroke-dasharray="8 4"/>
    ${soot > 0.02 ? `<path d="M190 ${44 + soot * 5}H436M190 ${108 - soot * 5}H436" stroke="#0d0a09" stroke-width="${(soot * 11).toFixed(1)}"/>` : ''}
    ${p.flame ? `<path d="M204 76C${204 + L * 0.25} 44 ${204 + L * 0.6} 50 ${204 + L} 76C${204 + L * 0.6} 102 ${204 + L * 0.25} 108 204 76Z" fill="var(--h4)"/><path d="M208 76C${208 + L * 0.2} 60 ${208 + L * 0.4} 62 ${208 + L * 0.62} 76C${208 + L * 0.4} 90 ${208 + L * 0.2} 92 208 76Z" fill="var(--h3)"/>` : ''}
    <path d="M212 24V52" stroke="${p.glow > 0.3 ? 'var(--h5)' : line}" stroke-width="7" stroke-linecap="round"/>
    <g fill="${heat}">${Array.from({ length: 6 }, (_, i) => `<rect x="456" y="${34 + i * 15.2}" width="156" height="8" rx="3"/>`).join('')}<rect x="456" y="34" width="10" height="84" rx="3"/><rect x="602" y="34" width="10" height="84" rx="3"/></g>
    <path d="M196 98H191V146H760V132" fill="none" stroke="${p.pump ? fuel : off}" stroke-width="4" stroke-linejoin="round"/><rect x="404" y="138" width="44" height="16" rx="5" fill="${line}"/>
    <clipPath id="stillTank"><rect x="690" y="22" width="186" height="110" rx="20"/></clipPath>
    <rect x="690" y="${132 - 110 * tank}" width="186" height="${110 * tank}" fill="${u && u.low ? 'var(--h5)' : fuel}" clip-path="url(#stillTank)"/>
    <rect x="690" y="22" width="186" height="110" rx="20" fill="none" stroke="${line}" stroke-width="2"/><rect x="820" y="10" width="34" height="12" rx="4" fill="${line}"/>
    ${label(40, 'Fan', w.fan)}${label(222, 'Burner', w.burner)}${w.exchanger ? label(548, 'Exchanger', w.exchanger) : ''}${label(366, 'Fuel pump', w.pump)}${label(180, 'Glow plug', w.plug, 2)}${w.tank ? label(690, 'Fuel', w.tank) : ''}${w.soot ? label(366, 'Soot', w.soot, 2) : ''}`;
}
document.addEventListener('click', (e) => {
  const b = e.target.closest('[data-to]');
  if (b) toStage(+b.dataset.to);
});

function render() {
  useUnits();
  if (!S.colors) readColors();
  settlePending();
  renderConnection();
  renderEmergency();
  if (S.view === 'dashboard') renderDashboard();
  renderScene();
  if (S.view === 'settings') { renderHeaterSettings(); Timers.render(); Scenes.render(); renderUsageSettings(); updateFanOptInUi(); }
  if (S.view === 'diagnostics') {
    const on = !S.cfg || S.cfg.diagnostics_log !== false;
    $('logOffNote').hidden = on;
    $('logBox').hidden = !on;
    renderFacts();
    if (on) appendLog();
  }
  if (S.view === 'info') renderInfo();
  renderCharts();
}

/* ---------------- polling loop ---------------- */
function notifyEnabled(cat) {
  if (!S.cfg) return true;
  if (S.cfg.notify_alerts === false) return false;
  return S.cfg[cat] !== false;
}
function apply(snap) {
  if (snap.seq < S.seq) { S.history = []; S.log = []; S.logRendered = 0; $('logBody').innerHTML = ''; }
  const key = snap.device ? snap.device.address : null;
  if (S.deviceKey && key !== S.deviceKey && !$('modalBackdrop').hidden) dropModal();
  if (key !== S.deviceKey || snap.link !== 'connected' || !snap.fresh) {
    clearTimeout(S.targetTimer);
    S.targetDraft = null;
    S.drag = null;
  }
  if (key && key !== S.deviceKey) { S.history = []; S.pending = {}; S.prevAlert = { fault: null, lowV: false, is24v: false, coHigh: false, lowFuel: false, prog: null, link: 'idle' }; }
  if (snap.notice && snap.notice !== S.notice) toast(snap.notice);
  S.notice = snap.notice;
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
  const choices = $('turboChoices');
  if (choices && (!Sections.canPickTurbo(snap, choices.dataset.owner) || !isOn(st()))) dropModal();
  const about = document.querySelector('#modalBody .about-heater');
  if (about && !$('modalBackdrop').hidden && about.dataset.owner !== connectedTo()) dropModal();
  useUnits();
  if (S.cfg && snap.last_device != null) {
    if (snap.last_device !== S.cfg.last_device) {
      S.cfg.burn_off_on_start = $('cfgBoStart').checked = !!snap.burn_off_on_start;
      S.cfg.burn_off_on_stop = $('cfgBoStop').checked = !!snap.burn_off_on_stop;
      bridge.call('get_config').then((c) => { S.cfg.mac_override = c.mac_override; S.cfg.heater_details = c.heater_details; fillDetails(); }).catch(() => {});
    }
    S.cfg.last_device = snap.last_device;
    S.cfg.last_device_name = snap.last_device_name || '';
    if (snap.last_device && snap.last_device_name) S.cfg.bluetooth_names = { ...S.cfg.bluetooth_names, [snap.last_device]: snap.last_device_name };
    if (S.detailsOf !== detailsFor()) fillDetails();
  }
  const s = snap.state;
  const pa = S.prevAlert;
  const fault = s && s.error_text ? s.error_text + faultCode(s, '') : null;
  if (fault && fault !== pa.fault && notifyEnabled('notify_faults')) toast(`Heater fault: ${fault}`, 'error');
  pa.fault = fault;

  if (Readings.supplyAlert(pa, s ? s.voltage : null, snap.family, Date.now()) && notifyEnabled('notify_faults')) {
    toast(`Supply voltage is low (${Readings.supplyText(s.voltage, snap.family)} V).`, 'error');
  }

  if (s && s.co_ppm != null) {
    if (!pa.coHigh && s.co_ppm >= 50) {
      pa.coHigh = true;
      toast(`High CO reading: ${Math.round(s.co_ppm)} ppm. Ventilate immediately.`, 'error');
    } else if (pa.coHigh && s.co_ppm < 40) {
      pa.coHigh = false;
    }
  }

  const low = !!(snap.usage && snap.usage.low);
  if (low && !pa.lowFuel && notifyEnabled('notify_fuel')) {
    toast(`Fuel is low: about ${Fmt.volume(snap.usage.fuel_left_l)} left (estimate). Refill soon to avoid running dry.`, 'error');
  }
  pa.lowFuel = low;
  S.lowWarned = low;

  const p = snap.program || {};
  if (pa.link === 'connected' && snap.link === 'reconnecting' && p.program && notifyEnabled('notify_link')) {
    toast(`Connection lost while ${p.program.replace('_', '-')} is running.`, 'error');
  }
  if (pa.prog && !p.program && !p.emergency && pa.left != null && pa.left <= 5 && snap.link === 'connected' && notifyEnabled('notify_programme')) {
    toast(Readings.finishedText(pa.prog, p.finishing));
  }
  if (p.finishing === 'failed' && pa.finishing !== 'failed' && notifyEnabled('notify_programme')) {
    toast("The heater didn't confirm the end of the programme. It may still be at full power: press Stop or Emergency stop.", 'error');
  }
  if (p.emergency === 'confirmed' && pa.emergency !== 'confirmed') toast('Emergency stop confirmed. The heater is off and the fan keeps running to cool it.');
  if (p.emergency === 'failed' && pa.emergency !== 'failed') toast("The heater didn't confirm the emergency stop. Switch it off at the heater or its power isolator.", 'error');
  pa.finishing = p.finishing;
  pa.emergency = p.emergency;
  if (snap.link === 'reconnecting' && (pa.prog === 'turbo' || pa.prog === 'burn_off')) {
    pa.reconnectingProg = true;
  } else if (snap.link === 'idle') {
    pa.reconnectingProg = false;
  }
  if (snap.link === 'connected' && pa.reconnectingProg) {
    if (!p.program) {
      pa.reconnectingProg = false;
      const dismissed = ((S.cfg && S.cfg.hints_dismissed) || '').split(',').map((x) => x.trim());
      const why = Readings.endedAway(p);
      if (why && !dismissed.includes('programme_ending')) {
        openModal({
          title: 'Why did my programme end?',
          bodyHtml: `<p class="muted">${why}</p>`,
          buttons: [
            {
              label: "Don't show this again",
              cls: 'btn btn-quiet',
              onClick: () => {
                closeModal();
                const next = [...new Set([...dismissed.filter(Boolean), 'programme_ending'])].join(',');
                saveConfig({ hints_dismissed: next });
              },
            },
            { label: 'OK', cls: 'btn btn-primary', onClick: closeModal },
          ],
        });
      }
    } else if (snap.fresh) {
      pa.reconnectingProg = false;
    }
  }
  pa.prog = p.program || null;
  pa.left = p.program ? p.remaining_s : null;     // one ended early was ended by the user, who knows
  pa.link = snap.link;
}
async function tick() {
  try {
    const snap = await bridge.call('get_snapshot', S.seq);
    if (snap && !snap.unchanged) { apply(snap); safeRender(); }
  } catch (e) {
    console.error('snapshot failed', e);
  } finally {
    setTimeout(tick, document.hidden ? 1500 : 300);   // the loop must never stop
  }
}

let _updateTimer = null;
async function refreshUpdatePanel() {
  try {
    const u = await bridge.call('get_update_state');
    if (!u) return;
    const status = $('updateStatus'), notes = $('updateNotes'), prog = $('updateProgress'),
          fill = $('updateProgressFill'), pText = $('updateProgressText'), block = $('updateBlockNote'),
          chk = $('updateCheckBtn'), dl = $('updateDownloadBtn'), can = $('updateCancelBtn'), inst = $('updateInstallBtn');
    if (!status) return;
    const stName = u.state || 'idle';
    $('betaUpdates').checked = !!u.beta_requested;
    $('betaAcknowledged').checked = !!u.beta_acknowledged;
    $('updateChannel').textContent = u.beta ? 'Beta updates on' : 'Stable updates only';
    $('betaAcknowledged').disabled = $('betaUpdates').disabled = ['checking', 'downloading'].includes(stName);
    $('betaWarning').hidden = !(u.current_version || '').includes('-beta.');
    if (stName === 'checking') status.textContent = 'Checking GitHub Releases…';
    else if (stName === 'up_to_date') status.textContent = `You have the latest version (${u.current_version || ''}).`;
    else if (stName === 'available') {
      const mb = u.size ? ` (${(u.size / 1048576).toFixed(1)} MB)` : '';
      status.textContent = `Version ${u.latest_version} is available${mb}.`;
    } else if (stName === 'downloading') status.textContent = `Downloading v${u.latest_version}…`;
    else if (stName === 'ready') status.textContent = `v${u.latest_version} is ready to install.`;
    else if (stName === 'failed') status.textContent = u.error || 'Update check failed.';
    else status.textContent = 'Check GitHub Releases for a newer Windows version.';

    if (notes) { notes.hidden = !(u.notes && ['available', 'downloading', 'ready'].includes(stName)); notes.textContent = u.notes || ''; }
    if (prog) {
      prog.hidden = stName !== 'downloading';
      const pct = u.size ? Math.min(100, Math.round((u.downloaded || 0) * 100 / u.size)) : 0;
      if (fill) fill.style.width = `${pct}%`;
      if (pText) pText.textContent = u.size
        ? `${pct}% (${((u.downloaded || 0) / 1048576).toFixed(1)} / ${(u.size / 1048576).toFixed(1)} MB)`
        : `${((u.downloaded || 0) / 1048576).toFixed(1)} MB`;
    }
    if (block) { block.hidden = !u.blocked_reason; block.textContent = u.blocked_reason || ''; }
    if (chk) chk.hidden = ['downloading', 'ready'].includes(stName);
    if (chk) chk.disabled = stName === 'checking';
    if (dl) { dl.hidden = stName !== 'available'; dl.disabled = !!u.blocked_reason; }
    if (can) can.hidden = stName !== 'downloading';
    if (inst) { inst.hidden = stName !== 'ready'; inst.disabled = !!u.blocked_reason; }
    if (_updateTimer) { clearTimeout(_updateTimer); _updateTimer = null; }
    if ((stName === 'downloading' || stName === 'checking') && S.view === 'info') {
      _updateTimer = setTimeout(() => { _updateTimer = null; refreshUpdatePanel(); }, 400);
    }
  } catch (_) {}
}
document.querySelectorAll('.nav-item').forEach((b) =>
  b.addEventListener('click', () => { if (b.dataset.view === 'info') refreshUpdatePanel(); }));
function changeBetaPreference(e) {
  const acknowledgement = e.target === $('betaAcknowledged');
  const other = $(acknowledgement ? 'betaUpdates' : 'betaAcknowledged');
  const enabled = e.target.checked;
  e.target.checked = !enabled;
  const apply = async () => {
    const result = await bridge.call('set_beta_updates', enabled, acknowledgement);
    if (!result.ok) toast(result.error || 'Could not change the update channel.', 'error');
    await refreshUpdatePanel();
  };
  if (enabled && other.checked) askFirst('Include beta updates?', 'Preview builds may have Bluetooth or control bugs. Verify operation at the heater. Turning this off waits for a newer stable release and does not downgrade the app.', 'Enable beta', apply);
  else apply();
}
$('betaUpdates').addEventListener('change', changeBetaPreference);
$('betaAcknowledged').addEventListener('change', changeBetaPreference);
if ($('updateCheckBtn')) {
  $('updateCheckBtn').addEventListener('click', async () => { await bridge.call('check_updates'); refreshUpdatePanel(); });
  $('updateDownloadBtn').addEventListener('click', async () => { await bridge.call('download_update'); refreshUpdatePanel(); });
  $('updateCancelBtn').addEventListener('click', async () => { await bridge.call('cancel_update'); refreshUpdatePanel(); });
  $('updateInstallBtn').addEventListener('click', async () => {
    const r = await bridge.call('install_update');
    if (r && !r.ok) toast(r.error || 'Could not launch installer.', 'error');
  });
}

(async function init() {
  readColors();
  try {
    Timers.init({ $, S, caps, st, live, controllable, bridge, toast, unit });
    Scenes.init({ $, caps, st, live, free, runAction, unit });
    S.cfg = await bridge.call('get_config');
    const info = await bridge.call('app_info');
    $('infoVersion').textContent = info.version || '--';
    $('infoRevision').textContent = info.revision || '--';
    $('infoBuildDate').textContent = info.build_date || 'Source';
    $('about').textContent = `${info.name} ${info.version} (revision ${info.revision}${info.build_date ? `, built ${info.build_date}` : ''}). ` +
      'Speaks AirHeaterBLE (AA55/AA66), Sunster V2.1, Sunster Neo, HeaterCC, Hcalory, FDIK and HeatGenie / Boygu heaters. Open source under the MIT License.';
  } catch (e) {
    S.cfg = {};
  }
  const REPO_URL = 'https://github.com/3nz0fred/Bluetooth-Diesel-Heater-Control-Windows';
  $('infoRepoBtn').addEventListener('click', () => bridge.call('open_url', REPO_URL));
  $('infoChangelogBtn').addEventListener('click', () => bridge.call('open_url', `${REPO_URL}/blob/main/CHANGELOG.md`));
  $('infoIssuesBtn').addEventListener('click', () => bridge.call('open_url', `${REPO_URL}/issues`));
  $('infoNoticesBtn').addEventListener('click', async () => {
    const res = await bridge.call('third_party_notices');
    openModal({
      title: 'Third-party notices',
      bodyHtml: `<pre class="modal-pre" id="noticesPre"></pre>`,
      buttons: [{ label: 'Close', cls: 'btn btn-primary', onClick: closeModal }],
    });
    $('noticesPre').textContent = (res && res.ok) ? res.text : ((res && res.error) || 'Could not load notices.');
  });
  fillAppSettings();
  S.sceneOk = Scene.init($('gl'), document.querySelector('.stage'), [...document.querySelectorAll('.sec')], sceneLayout, (ok) => { S.sceneOk = ok; arrange(); safeRender(); });
  arrange();
  applyTheme();
  tick();
  setTimeout(async () => {
    try {
      const u = await bridge.call('get_update_state');
      if (u && u.state === 'available' && u.latest_version && S.cfg && S.cfg.update_check) {
        toast(`Update v${u.latest_version} is available (open Info → Updates).`);
      }
    } catch (_) {}
  }, 2500);
})();
