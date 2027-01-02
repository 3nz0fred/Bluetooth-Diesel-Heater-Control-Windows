/* Where the dashboard puts each extra reading a heater sends: beside its part on the drawing, in a tile, or in the line of facts. */
const Readings = (() => {
  const PARTS = { 'Fan speed': 'fan', 'Fuel pump': 'pump', 'Glow plug': 'plug' };
  const CLOCKS = ['Heater clock', 'Heater clock (est.)', 'Clock last set'];
  const LIVE = ['Fuel used', 'Fuel used this run', 'Heating time this run (heater)', 'Heater run time', 'Ignitions', 'Fuel level', 'Intake temp', 'Outlet temp', 'Level target', 'Altitude sensor'];
  const RAW = ['Glow plug (raw)', 'Run state (raw)', 'Board info', 'Fault family'];   // for the Diagnostics page only

  /* labelled: the drawing shows the part readings; without its labels they go in tiles. */
  function split(info, labelled) {
    const out = { parts: {}, live: [], facts: [] }, clocks = [];
    for (const [k, v] of Object.entries(info || {})) {
      if (v == null || v === '' || RAW.includes(k)) continue;
      if (PARTS[k]) out.parts[PARTS[k]] = v;
      if (PARTS[k] ? !labelled : LIVE.includes(k)) out.live.push([k, v]);
      else if (!PARTS[k]) (CLOCKS.includes(k) ? clocks : out.facts).push([k, v]);
    }
    out.facts.unshift(...clocks);
    return out;
  }
  /* A part's reading, or what it is doing: "Off" says more than "0 rpm". */
  const word = (value, doing) => (value && (parseFloat(value) || doing !== 'Off') ? value : doing);

  // Keep a supported sensor's slot when standby temporarily withholds the value.
  const exchangerFamilies = new Set(['AA55', 'AA55-enc', 'AA66', 'AA66-enc', 'CBFF', 'NEO', 'ABBA',
    'HCALORY', 'HCALORY12', 'HCALORY2', 'HEATGENIE']);
  const hasExchanger = (family) => exchangerFamilies.has(family);
  function heatingLevels(c, phase) {
    if (!c?.modes.includes('level') || phase === 'ventilation') return [];
    const [lo, hi] = c.level_range, step = Math.max(1, c.level_step || 1);
    return Array.from({ length: Math.floor((hi - lo) / step) + 1 }, (_, i) => lo + i * step);
  }
  function hoursAtLevels(levels, fuel, minRate, maxRate, factor) {
    const span = Math.max(1, levels[levels.length - 1] - levels[0]);
    return levels.map(level => fuel / ((minRate + (maxRate - minRate) * (level - levels[0]) / span) * factor));
  }
  /* The emergency stop's card. Until the heater confirms, it never says the fuel is off. */
  const emergencyText = (state, link) => ({
    sending: link === 'connected' ? 'Sending stop until the heater confirms. Once it has, the fan keeps running to cool it.'
      : "The heater is out of range and hasn't confirmed the stop, so it may still be heating. The stop goes out as soon as it reconnects.",
    confirmed: 'The heater confirmed: fuel is off and the fan is cooling it down. This is normal.',
    failed: "The heater didn't confirm the stop. Switch it off at the heater or its power isolator.",
  }[state]);
  /* Supply voltage. Outside 5 to 36 V it isn't a reading: heaters send 0 when they measure nothing. */
  const BLANK_MS = 60000, WHOLE_VOLTS = ['ABBA', 'FDIK'];     // these send 11.9 V as 11
  const volts = (v) => (v != null && v >= 5 && v <= 36 ? v : null);
  const supplyText = (v, family) => (volts(v) == null ? '--' : v.toFixed(WHOLE_VOLTS.includes(family) ? 0 : 1));
  const supplyLimits = (is24v, family) => (WHOLE_VOLTS.includes(family) ? (is24v ? [23, 24] : [11, 12]) : is24v ? [23.6, 24.4] : [11.8, 12.2]);
  /* True when the supply has just become low. pa remembers the occurrence; a reading that drops out for a moment doesn't end it. */
  function supplyAlert(pa, reading, family, now) {
    const v = volts(reading);
    if (v == null) { pa.blankAt ??= now; return false; }
    if (pa.blankAt != null && now - pa.blankAt >= BLANK_MS) pa.lowV = false;
    pa.blankAt = null;
    if (v > 16) pa.is24v = true;
    const [low, ok] = supplyLimits(pa.is24v, family), was = pa.lowV;
    if (v < low) pa.lowV = true; else if (v >= ok) pa.lowV = false;
    return pa.lowV && !was;
  }
  /* Heaters that measure nothing while off send 0 for the exchanger too, in either unit. */
  const exchanger = (s) => (s.voltage != null && volts(s.voltage) == null && [0, -17.8].includes(s.case_temp) ? null : s.case_temp);
  /* A programme whose time ran out away from the heater isn't over: nobody has told the heater. Null while it still counts. */
  const overdueText = (p, link) => (link === 'connected' || !p.program || p.remaining_s == null || p.remaining_s > 0 ? null
    : 'Its time is up, but the heater is out of range and may still be at full power. The app '
      + (p.then === 'stop' ? 'stops the heater' : 'puts your setting back') + ' as soon as it reconnects.');
  const finishedText = (program, finishing) => ({ turbo: 'Turbo', burn_off: 'Burn-off' }[program] || 'Shutdown') + ' finished.'
    + ({ restore: ' Putting your setting back…', stop: ' Stopping the heater…' }[finishing] || '');
  /* Why a programme is gone once the heater is back in range; null when another message says it (emergency stop, failed ending). */
  function endedAway(p) {
    if (p.emergency || p.finishing === 'failed') return null;
    return 'The programme ended while the heater was out of range' + (p.finishing === 'stop' ? ', so the app is now stopping the heater.'
      : p.finishing === 'restore' ? ', so the app is now putting your previous setting back.' : '.');
  }
  return { split, word, hasExchanger, heatingLevels, hoursAtLevels, emergencyText, endedAway, overdueText, finishedText, volts, supplyText, supplyLimits, supplyAlert, exchanger };
})();
if (typeof module !== 'undefined') module.exports = Readings;
