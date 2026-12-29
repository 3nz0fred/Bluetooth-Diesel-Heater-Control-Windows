/* Where each of the heater's own settings goes on the Settings page. The same rules as settingSections in Supported.kt. */
(() => {
  // a setting, then the ones that only matter with it
  const ORDER = ['auto_start_stop', 'startup_temp_diff', 'shutdown_temp_diff', 'max_heat', 'high_altitude', 'altitude_correction',
    'co_shutoff', 'co_limit', 'temp_offset', 'rf433', 'prime_seconds'];
  const PARENT = { startup_temp_diff: 'auto_start_stop', shutdown_temp_diff: 'auto_start_stop', altitude_correction: 'high_altitude', co_limit: 'co_shutoff' };
  const NEEDS_PARENT_ON = ['startup_temp_diff', 'shutdown_temp_diff', 'co_limit'];
  const DISPLAY = ['temp_unit', 'altitude_unit', 'language', 'sound', 'backlight'];
  const TIMER = ['timer_start', 'timer_duration', 'timer_enabled'];
  const TANK = ['tank_volume', 'neo_tank'];
  const ELSEWHERE = [...TANK, 'reset_fuel', 'sync_clock', 'fuel_pump'];     // in the fuel card, the clock row and the dashboard

  function of(specs, settings) {
    const now = settings || {};
    const place = (k) => (DISPLAY.includes(k) ? 'display' : TIMER.includes(k) ? 'timer' : 'main');
    const out = { main: [], display: [], timer: [], installer: [] };
    const rank = (x) => { const i = ORDER.indexOf(x.key); return i < 0 ? ORDER.length : i; };
    for (const spec of specs.map((x, i) => [x, i]).sort((a, b) => rank(a[0]) - rank(b[0]) || a[1] - b[1]).map((x) => x[0])) {
      if (ELSEWHERE.includes(spec.key)) continue;
      const sub = !!PARENT[spec.key] && specs.some((x) => x.key === PARENT[spec.key]);
      if (sub && NEEDS_PARENT_ON.includes(spec.key) && now[PARENT[spec.key]] === 0) continue;     // only while its switch is there to turn on
      out[spec.group === 'installer' ? 'installer' : place(spec.key)].push({ spec, sub });
    }
    return out;
  }
  const find = (specs, key) => (specs || []).find((x) => x.key === key) || null;
  /* The tank sizes the heater can be set to, and the one it is set to: {sizes, now}, or null */
  function tank(specs, settings) {
    const spec = (specs || []).find((x) => TANK.includes(x.key));
    if (!spec) return null;
    const litres = (n) => { const o = spec.options.find((x) => x[0] === n); return (o && parseFloat(o[1])) || null; };
    return { sizes: spec.options.map((x) => litres(x[0])).filter(Boolean), now: litres((settings || {})[spec.key]) };
  }
  function canPickTurbo(snap, owner) {
    return !!owner && owner === snap?.device?.address && snap.link === 'connected'
      && !!snap.fresh && snap.status_age != null && !!snap.state && !!snap.programmes_supported
      && !snap.stop_only && !snap.controls_locked;
  }
  const api = { of, find, tank, canPickTurbo };
  if (typeof module !== 'undefined') module.exports = api; else window.Sections = api;
})();
