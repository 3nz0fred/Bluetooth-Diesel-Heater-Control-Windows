'use strict';
/* Units and times as people read them (Settings, "Units" and "Clock"). Only the wording: everything the app keeps or sends
   stays in litres, °C, the heater's own unit and minutes after midnight. */
const Fmt = (() => {
  const GAL = { gal_uk: 4.54609, gal_us: 3.785411784 }, M_FT = 3.28084, KG_LB = 2.2046226218;
  let u = {}, h12 = false;
  const isF = () => u.temp_unit === 'F', ft = () => u.altitude_unit === 'ft', litres = () => GAL[u.volume_unit] || 1;
  const metric = () => litres() === 1;
  const short = (v, digits) => String(+v.toFixed(digits));
  const two = (n) => String(n).padStart(2, '0');

  /* fuel: litres in, litres out */
  const volumeUnit = () => (metric() ? 'L' : 'gal');
  const toVolume = (l) => l / litres();
  const fromVolume = (v) => v * litres();
  const left = (l) => toVolume(l).toFixed(metric() ? 1 : 2);
  const volume = (l) => `${left(l)} ${volumeUnit()}`;
  const size = (l) => `${short(toVolume(l), 1)} ${volumeUnit()}`;
  const rateNumber = (l) => toVolume(l).toFixed(metric() ? 2 : 3);
  const rate = (l) => `${rateNumber(l)} ${volumeUnit()}/h`;
  const weight = (kg) => (metric() ? `${kg.toFixed(1)} kg` : `${(kg * KG_LB).toFixed(1)} lb`);
  /* a range to print, rounded inwards so that both ends are accepted */
  const limits = (lo, hi) => [Math.ceil(toVolume(lo) * 10 - 1e-9) / 10, Math.floor(toVolume(hi) * 10 + 1e-9) / 10];

  /* temperatures held in the heater's own unit ('C' or 'F'): a target, and a difference between two */
  const same = (own) => (own === 'F') === isF();
  const target = (v, own) => Math.round(same(own) ? v : own === 'F' ? (v - 32) * 5 / 9 : v * 9 / 5 + 32);
  const fromTarget = (v, own) => Math.round(same(own) ? v : own === 'F' ? v * 9 / 5 + 32 : (v - 32) * 5 / 9);
  const gap = (v, own) => +(same(own) ? v : own === 'F' ? v * 5 / 9 : v * 9 / 5).toFixed(1);
  const fromGap = (v, own) => Math.round(same(own) ? v : own === 'F' ? v * 9 / 5 : v * 5 / 9);

  /* a heater setting that carries a unit of its own */
  function label(spec) {
    const name = { C: isF() ? '°F' : '°C', F: isF() ? '°F' : '°C', m: ft() ? 'ft' : 'm', ft: ft() ? 'ft' : 'm' }[spec.unit];
    return name ? `${spec.label} (${name})` : spec.label;
  }
  function value(spec, v) {
    if (spec.unit === 'C' || spec.unit === 'F') return String(gap(v, spec.unit));
    if (spec.unit === 'm' || spec.unit === 'ft') return String((spec.unit === 'ft') === ft() ? v : Math.round(ft() ? v * M_FT : v / M_FT));
    return String(v / (spec.scale || 1));
  }

  /* times: minutes after midnight, or a Date */
  const parts = (min) => { const h = Math.floor(min / 60) % 24; return { h: h12 ? h % 12 || 12 : h, m: min % 60, pm: h >= 12 }; };
  const minutes = (h, m, pm) => (h12 ? h % 12 + (pm ? 12 : 0) : h) * 60 + m;
  function time(min, rest = '') {
    const p = parts(min);
    return h12 ? `${p.h}:${two(p.m)}${rest} ${p.pm ? 'PM' : 'AM'}` : `${two(p.h)}:${two(p.m)}${rest}`;
  }
  const stamp = (d, to) => time(d.getHours() * 60 + d.getMinutes(),
    (to ? `:${two(d.getSeconds())}` : '') + (to === 'ms' ? `.${String(d.getMilliseconds()).padStart(3, '0')}` : ''));

  /* a reading the heater sends as text: "21.5 °C", "12.34 L", "450 m", its clock */
  function text(s) {
    const clock = /^(\d\d):(\d\d)$/.exec(s);
    if (clock) return time(clock[1] * 60 + +clock[2]);
    const m = /^(-?\d+(?:\.\d+)?) (°C|°F|L|m|ft)$/.exec(s);
    if (!m) return s;
    const v = +m[1], un = m[2];
    if (un === 'L') return metric() ? s : `${toVolume(v).toFixed(/\.\d\d/.test(m[1]) ? 2 : 1)} gal`;
    if (un === 'm' || un === 'ft') return (un === 'ft') === ft() ? s : `${Math.round(ft() ? v * M_FT : v / M_FT)} ${ft() ? 'ft' : 'm'}`;
    return (un === '°F') === isF() ? s : `${short(isF() ? v * 9 / 5 + 32 : (v - 32) * 5 / 9, 1)} ${isF() ? '°F' : '°C'}`;
  }

  /* What a list says when the heater's value is none of its options; '' when it is one. */
  const missing = (options, v) => (v == null ? 'Not reported yet' : options.some(([o]) => o === v) ? '' : `Other (${v})`);

  /* labels on the heater picture; '' when nothing is estimated */
  const fuelTag = (use) => (use && use.tracking ? `${Math.round(use.fuel_pct)} % · ${volume(use.fuel_left_l)}` : '');
  const sootTag = (use) => (use && use.tracking ? `${Math.round(use.soot_pct || 0)} %` : '');

  /* A time picker that follows the Clock setting: the browser's own follows Windows instead. `value` is minutes after midnight, or null. */
  function timeField(name, value, step, onChange) {
    const box = document.createElement('div');
    box.className = 'time-field';
    const list = (what, options, chosen) => {
      const sel = document.createElement('select');
      sel.className = 'input';
      sel.setAttribute('aria-label', `${name}, ${what}`);
      for (const [v, l] of options) sel.append(new Option(l, v));
      sel.value = chosen == null ? '' : String(chosen);
      sel.addEventListener('change', () => {
        for (const s of box.children) if (s.value === '' && s !== sel) s.value = s.options[0].value;
        box.value = minutes(+hour.value, +minute.value, !!half && half.value === '1');
        onChange(box.value);
      });
      box.append(sel);
      return sel;
    };
    const p = value == null ? {} : parts(value), mins = [];
    for (let m = 0; m < 60; m += step || 1) mins.push(m);
    if (p.m != null && !mins.includes(p.m)) mins.push(p.m);
    const hour = list('hour', Array.from({ length: h12 ? 12 : 24 }, (_, i) => (h12 ? [i || 12, String(i || 12)] : [i, two(i)])), p.h);
    const minute = list('minutes', mins.sort((a, b) => a - b).map((m) => [m, two(m)]), p.m);
    const half = h12 ? list('AM or PM', [['0', 'AM'], ['1', 'PM']], p.pm == null ? null : +p.pm) : null;
    box.value = value;
    return box;
  }

  return {
    use(units, twelve) { u = units || {}; h12 = !!twelve; }, get h12() { return h12; }, key: () => [u.temp_unit, u.altitude_unit, u.volume_unit, h12].join(),
    volumeUnit, toVolume, fromVolume, left, volume, size, rateNumber, rate, weight, limits, target, fromTarget, gap, fromGap, label, value,
    parts, minutes, time, stamp, text, missing, fuelTag, sootTag, timeField,
  };
})();
if (typeof module !== 'undefined') module.exports = Fmt;
