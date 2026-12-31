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
  return { split, word, hasExchanger, heatingLevels, hoursAtLevels };
})();
if (typeof module !== 'undefined') module.exports = Readings;
