/* Where the dashboard puts each extra reading a heater sends: beside its part on the drawing, in a tile, or in the line of facts. */
const Readings = (() => {
  const PARTS = { 'Fan speed': 'fan', 'Fuel pump': 'pump', 'Glow plug': 'plug' };
  const CLOCKS = ['Heater clock', 'Heater clock (est.)', 'Clock last set'];
  const LIVE = ['Fuel used', 'Heating time (heater)', 'Heater run time', 'Ignitions', 'Fuel level', 'Intake temp', 'Outlet temp', 'Level target', 'Altitude sensor'];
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

  return { split, word };
})();
if (typeof module !== 'undefined') module.exports = Readings;
