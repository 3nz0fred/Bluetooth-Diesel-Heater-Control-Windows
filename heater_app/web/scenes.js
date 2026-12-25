'use strict';
/* Hcalory's scenes: a target with its own restart difference, kept in the heater. Only shown when it reports them. */
(function () {
  let sig = '', root = null;                // the page's helpers, from app.js
  const at = (id) => root.$(id);

  function row(spec, n, saved, unit, own) {
    const box = document.createElement('div');
    box.className = 'row row-stack';
    const text = document.createElement('div');
    text.className = 'row-text';
    text.innerHTML = '<span class="row-label"></span><span class="row-help"></span>';
    text.firstChild.textContent = `Scene ${n}`;
    text.lastChild.textContent = saved ? `Holds ${Fmt.target(saved.temp, own)} ${unit}, give or take ${Fmt.gap(saved.diff, own)}°.` : 'Empty.';
    const ctl = document.createElement('div');
    ctl.className = 'row-ctl';
    const num = (label, range, value) => {
      const i = document.createElement('input');
      Object.assign(i, { type: 'number', className: 'input input-sm', min: range[0], max: range[1], step: 'any', value });
      i.setAttribute('aria-label', `Scene ${n} ${label}`);
      i.title = label;
      return i;
    };
    const temp = num('target', spec.temp.map((v) => Fmt.target(v, own)), Fmt.target(saved ? saved.temp : own === 'F' ? 72 : 20, own));
    const diff = num('difference', spec.diff.map((v) => Fmt.gap(v, own)), Fmt.gap(saved ? saved.diff : Math.max(spec.diff[0], own === 'F' ? 6 : 3), own));
    const button = (label, go) => {
      const b = document.createElement('button');
      b.className = 'btn btn-quiet btn-small';
      b.textContent = label;
      b.setAttribute('aria-label', `${label} scene ${n}`);
      b.addEventListener('click', go);
      return b;
    };
    const send = (action, label, ...more) => root.runAction('scene', [action, n, ...more], label);
    ctl.append(temp, diff, button('Save', () => send('save', 'save the scene', Fmt.fromTarget(+temp.value, own), Fmt.fromGap(+diff.value, own))));
    if (saved) {
      const use = button('Use', () => send('run', 'use the scene'));
      use.dataset.use = '1';
      ctl.append(use, button('Delete', () => send('delete', 'delete the scene')));
    }
    box.append(text, ctl);
    return box;
  }

  function render() {
    const c = root.caps(), s = root.st(), spec = c && root.live() ? c.scenes : null;
    at('sceneCard').hidden = !spec;
    if (!spec) { sig = ''; return; }
    const own = s.temp_unit === 'F' ? 'F' : 'C', unit = root.unit(), now = JSON.stringify([spec, s.scenes, unit, own]);
    const box = at('sceneRows');
    if (now !== sig) {
      sig = now;
      box.innerHTML = '';
      for (let n = 1; n <= spec.count; n++) box.append(row(spec, n, (s.scenes || []).find((x) => x.id === n), unit, own));
    }
    const heating = ['self_test', 'ignition', 'running'].includes(s.phase);
    box.querySelectorAll('button').forEach((b) => { b.disabled = !root.free() || (!!b.dataset.use && !heating); });
  }
  window.Scenes = { init: (page) => { root = page; }, render };
})();
