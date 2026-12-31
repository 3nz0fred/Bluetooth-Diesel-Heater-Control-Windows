'use strict';
/* The heater's own weekly timers (Settings). They run on the heater even with this app closed, so nothing
   is filled in by guesswork: the card shows what the heater reports, and only Save sends anything. */
(function (root) {
  const DAYS = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  const NAMES = { level: 'Fixed level', temperature: 'Thermostat', ventilation: 'Fan only', boost: 'Boost', smart: 'Smart', other: 'As set on the heater' };
  const blank = (spec) => ({ enabled: false, days: spec.choose_days ? 0 : 127, on: 0, off: 0,
    minutes: spec.run_time ? 0 : null, repeat: true, mode: null, value: null });
  /* What the card starts from: the heater's list, or a week of "off" when it never reports one. */
  function starting(spec, reported) {
    if (reported) return reported.map((t) => Object.assign({}, t));
    return spec.reported ? null : Array.from({ length: spec.count }, () => blank(spec));
  }
  /* Why the list can't be sent yet, or ''. The app checks again before sending. */
  function problem(spec, items, family) {
    for (let i = 0; i < items.length; i++) {
      const t = items[i], name = spec.per_day ? DAYS[i] : `Timer ${i + 1}`;
      if (!t.enabled) continue;
      if (!spec.run_time && t.on === t.off) return `${name}: the start and stop times must differ.`;
      if (family === 'HCALORY2' && !spec.run_time && t.on > t.off) return `${name}: the stop time must be later on the same day.`;
      if (spec.modes.length && !t.mode) return `${name}: choose what the heater should do.`;
      if (spec.modes.length && t.mode && t.value == null) return `${name}: enter a level or target.`;
    }
    return '';
  }
  const api = { DAYS, NAMES, blank, starting, problem };
  if (typeof module !== 'undefined' && module.exports) { module.exports = api; return; }

  const T = { draft: null, dirty: false, sentAt: 0, sig: '', owner: null };      // owner: the heater the draft was made for
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  const field = (label, control) => {
    const f = el('label', 'tm-field');
    f.append(el('span', 'row-help', label), control);
    return f;
  };
  /* Marked as changed without drawing the rows again, which would take the focus from the time being picked. */
  function touched() { T.dirty = true; T.sentAt = 0; state(); }
  function changed() { T.dirty = true; T.sentAt = 0; draw(); }

  function row(spec, t, i) {
    const box = el('div', 'tm-row');
    const name = spec.per_day ? DAYS[i] : spec.count === 1 ? 'Every day' : `Timer ${i + 1}`;
    const head = el('div', 'tm-head');
    head.append(el('span', 'row-label', name));
    const sw = el('label', 'switch');
    sw.innerHTML = '<input type="checkbox"><span></span>';
    const on = sw.querySelector('input');
    on.checked = !!t.enabled;
    on.setAttribute('aria-label', `${name} on`);
    on.addEventListener('change', () => { t.enabled = on.checked; changed(); });
    head.append(sw);
    box.append(head);

    const line = el('div', 'tm-line');
    const time = (key, label) => {
      const f = el('div', 'tm-field');
      f.append(el('span', 'row-help', label), Fmt.timeField(`${name} ${label.toLowerCase()}`, t[key], spec.minute_step, (v) => { t[key] = v; touched(); }));
      line.append(f);
    };
    time('on', 'Start');
    if (spec.run_time) {
      const inp = el('input', 'input input-sm');
      Object.assign(inp, { type: 'number', min: 0, max: 600, step: spec.run_step, value: t.minutes || 0 });
      inp.addEventListener('change', () => { t.minutes = Math.max(0, Math.min(600, Math.round(+inp.value || 0))); changed(); });
      line.append(field('Minutes (0: until stopped)', inp));
    } else time('off', 'Stop');
    if (spec.once) {
      const sel = el('select', 'input');
      sel.innerHTML = '<option value="1">Every week</option><option value="0">Once</option>';
      sel.value = t.repeat ? '1' : '0';
      sel.addEventListener('change', () => { t.repeat = sel.value === '1'; changed(); });
      line.append(field('Repeat', sel));
    }
    if (spec.modes.length) {
      const sel = el('select', 'input');
      sel.append(new Option('Choose', ''));
      for (const m of spec.modes.filter((x) => !(spec.kept || []).includes(x) || x === t.mode)) sel.append(new Option(NAMES[m] || m, m));
      sel.value = t.mode || '';
      sel.addEventListener('change', () => { t.mode = sel.value || null; t.value = t.mode === 'boost' ? 11 : null; changed(); });
      line.append(field('Mode', sel));
      if (t.mode && !['boost', 'other'].includes(t.mode)) {       // boost has no level of its own
        const inp = el('input', 'input input-sm'), target = ['temperature', 'smart'].includes(t.mode);
        const own = (root.st() || {}).temp_unit === 'F' ? 'F' : 'C';      // the heater holds whole degrees of its own unit
        const c = root.caps(), [lo, hi] = target ? c.temp_range.map((v) => (own === 'F' ? Math.round(v * 9 / 5 + 32) : v)) : c.level_range;
        Object.assign(inp, { type: 'number', step: 1, value: t.value == null ? '' : target ? Fmt.target(t.value, own) : t.value });
        inp.addEventListener('change', () => {
          t.value = inp.value === '' ? null : Math.max(lo, Math.min(hi, target ? Fmt.fromTarget(+inp.value, own) : Math.round(+inp.value)));
          changed();
        });
        line.append(field(target ? `Target (${root.unit()})` : 'Level', inp));
      }
    }
    box.append(line);

    if (spec.choose_days) {
      const days = el('div', 'choice-chips');
      days.setAttribute('role', 'group');
      days.setAttribute('aria-label', `${name} days`);
      DAYS.forEach((d, bit) => {
        const b = el('button', `choice-chip${t.days >> bit & 1 ? ' is-active' : ''}`, d.slice(0, 3));
        b.setAttribute('aria-pressed', String(!!(t.days >> bit & 1)));
        b.setAttribute('aria-label', d);
        b.addEventListener('click', () => { t.days ^= 1 << bit; changed(); });
        days.append(b);
      });
      box.append(days);
      if (!t.days) box.append(el('span', 'row-help', 'No days chosen: runs once, at the next start time.'));
    }
    if (!spec.per_day && !spec.fixed) {
      const rm = el('button', 'btn btn-quiet btn-small', 'Remove');
      rm.setAttribute('aria-label', `Remove ${name}`);
      rm.addEventListener('click', () => { T.draft.splice(i, 1); changed(); });
      box.append(rm);
    }
    return box;
  }

  function draw() {
    const spec = root.caps() && root.caps().timers, body = root.$('timerRows');
    if (!spec || !T.draft) return;
    body.innerHTML = '';
    if (!T.draft.length) body.append(el('p', 'muted small', 'No timers are set on the heater.'));
    T.draft.forEach((t, i) => body.append(row(spec, t, i)));
    state();
  }
  function state() {
    const spec = root.caps().timers;
    root.$('timerAdd').hidden = spec.per_day || spec.fixed || T.draft.length >= spec.count;
    const why = problem(spec, T.draft, root.S.snap?.family);
    root.$('timerState').textContent = why || (T.dirty ? 'Not saved to the heater yet.' : '');
    root.$('timerSave').disabled = !T.dirty || !!why || !root.controllable();
    root.$('timerUndo').hidden = !T.dirty;
  }

  function render() {
    const c = root.caps(), s = root.st(), spec = c && root.live() && !root.S.snap.stop_only ? c.timers : null;
    root.$('timerCard').hidden = !spec;
    if (!spec) { Object.assign(T, { draft: null, dirty: false, sentAt: 0, sig: '' }); return; }
    if (T.draft && T.owner !== root.S.deviceKey) Object.assign(T, { draft: null, dirty: false, sentAt: 0, sig: '' });
    if (T.sentAt && Date.now() - T.sentAt > 4000) { T.sentAt = 0; T.dirty = false; T.sig = ''; }
    const sig = JSON.stringify([root.S.deviceKey, spec, s.timers, root.controllable(), Fmt.key()]);
    if (T.dirty && T.shownAs !== Fmt.key()) { T.shownAs = Fmt.key(); draw(); }      // the same timers in other words
    if (sig === T.sig || T.dirty) return;       // never overwrite what is being edited
    T.shownAs = Fmt.key();
    T.sig = sig;
    T.owner = root.S.deviceKey;
    if (s.timers || !T.draft) T.draft = starting(spec, s.timers);
    root.$('timerNote').hidden = spec.reported;
    draw();
  }

  async function save() {
    const items = T.draft.map((t) => Object.assign({}, t));
    root.$('timerSave').disabled = true;
    let res;
    try { res = await root.bridge.call('heater_action', T.owner, 'set_timers', [items]); } catch (e) { res = { ok: false, error: String(e) }; }
    if (res && res.ok) {
      T.sentAt = Date.now();                    // keep showing them until the heater has read them back
      root.$('timerState').textContent = 'Sent to the heater.';
      root.$('timerUndo').hidden = true;
      root.toast('Timers sent to the heater.');
    } else {
      root.toast(`Couldn't save the timers: ${(res && res.error) || 'no response'}`, 'error');
      draw();
    }
  }
  function init(app) {
    Object.assign(root = Object.create(null), app);
    root.$('timerAdd').addEventListener('click', () => { T.draft.push(blank(root.caps().timers)); changed(); });
    root.$('timerUndo').addEventListener('click', () => { Object.assign(T, { draft: null, dirty: false, sig: '' }); render(); });
    root.$('timerSave').addEventListener('click', save);
  }
  window.Timers = { init, render };
})(this);
