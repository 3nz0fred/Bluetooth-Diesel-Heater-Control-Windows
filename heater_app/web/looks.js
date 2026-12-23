/* Theme engine: one seed colour + a mode -> every colour the app uses, always readable.
   The Android app has the same engine in Looks.kt; android/tools/gen_looks.js writes the vectors that keep them equal. */
(function (root) {
  'use strict';
  const COLOURS = {
    ember: { name: 'Ember', seed: '#ff9a4d', turn: -22, lean: -14 },
    amber: { name: 'Amber', seed: '#efc05f', turn: -28 },
    sunset: { name: 'Sunset', seed: '#ff8fa3', turn: 35 },
    forest: { name: 'Forest', seed: '#7fd8a4', turn: 40 },
    ocean: { name: 'Ocean', seed: '#6fc3f7', turn: 35 },
    colourful: { name: 'Colourful', seed: '#b79cff', turn: 110 },
    slate: { name: 'Slate', seed: '#a9bfe3', turn: -20 },
    mono: { name: 'Graphite', seed: '#c6c6c6', turn: 0 },
    'high-contrast': { name: 'High contrast', seed: '#ffd84d', turn: 0, strong: true },
  };
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const toLin = (v) => (v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
  const toGam = (v) => (v <= 0.0031308 ? v * 12.92 : 1.055 * Math.pow(v, 1 / 2.4) - 0.055);
  const parse = (h) => [1, 3, 5].map((i) => parseInt(h.slice(i, i + 2), 16) / 255);
  const hex = (rgb) => '#' + rgb.map((v) => Math.floor(clamp(v, 0, 1) * 255 + 0.5).toString(16).padStart(2, '0')).join('');

  function toLch(h) {
    const [r, g, b] = parse(h).map(toLin);
    const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
    const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
    const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
    const A = 1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s;
    const B = 0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s;
    const c = Math.sqrt(A * A + B * B);
    return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s, c < 0.002 ? 0 : c, c < 0.002 ? 0 : Math.atan2(B, A) * 180 / Math.PI];
  }
  function lchLin(L, C, H) {
    const a = C * Math.cos(H * Math.PI / 180), b = C * Math.sin(H * Math.PI / 180);
    const l = Math.pow(L + 0.3963377774 * a + 0.2158037573 * b, 3), m = Math.pow(L - 0.1055613458 * a - 0.0638541728 * b, 3),
      s = Math.pow(L - 0.0894841775 * a - 1.2914855480 * b, 3);
    return [4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s, -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
      -0.0041960863 * l - 0.7034186147 * m + 1.7076147010 * s];
  }
  /* OKLCH -> hex; colour that doesn't fit the screen loses chroma, never lightness. */
  function lch(L, C, H) {
    let c = C;
    for (let i = 0; i < 40; i++) {
      const v = lchLin(L, c, H);
      if (v.every((x) => x > -0.0005 && x < 1.0005)) break;
      c *= 0.92;
    }
    return hex(lchLin(L, c, H).map((x) => toGam(clamp(x, 0, 1))));
  }
  const lum = (h) => { const [r, g, b] = parse(h).map(toLin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const contrast = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  /* The first lightness from L towards white (up) or black that reads on every background. */
  function readable(L, C, H, bgs, need, up) {
    let l = L;
    for (;;) {
      const h = lch(l, C, H);
      if (bgs.every((b) => contrast(h, b) >= need)) return h;
      if (up ? l >= 1 : l <= 0) return up ? '#ffffff' : '#000000';
      l = up ? Math.min(1, l + 0.01) : Math.max(0, l - 0.01);
    }
  }
  /* What the glass panels can be behind text at worst: the shader and the CSS both keep inside this. */
  const GLASS = { dark: '#525252', light: '#b8b8b8' };

  function make({ mode, colour, surface, custom }) {
    const def = COLOURS[colour] || { seed: /^#[0-9a-f]{6}$/i.test(custom || '') ? custom : '#ff8a3d', turn: -22 };
    const strong = !!def.strong, dark = mode !== 'light', black = mode === 'black';
    const [sl, sc, H] = toLch(def.seed), t = strong ? 0 : Math.min(1, sc / 0.13), H2 = H + def.turn;
    const n = (L, C) => lch(L, C * t, H + (def.lean || 0));   // backgrounds; Ember's lean red
    const p = dark
      ? { bg: black ? '#000000' : n(0.155, 0.014), glow: n(black ? 0.2 : 0.31, black ? 0.05 : 0.075), surface: n(black ? 0.15 : 0.215, 0.02), raised: n(black ? 0.21 : 0.27, 0.024), menu: n(black ? 0.18 : 0.24, 0.022),
        line: n(strong ? 0.8 : 0.4, 0.03), lineSoft: n(strong ? 0.6 : 0.31, 0.026), track: n(0.38, 0.03) }
      : { bg: n(0.925, 0.016), glow: n(0.985, 0.012), surface: n(0.975, 0.008), raised: n(0.995, 0.003), menu: n(0.99, 0.005),
        line: n(strong ? 0.3 : 0.8, 0.03), lineSoft: n(strong ? 0.5 : 0.87, 0.022), track: n(0.82, 0.03) };
    const glass = surface === 'glass';
    const bgs = [p.bg, p.surface, p.raised, p.menu, ...(glass ? [p.glow, dark ? GLASS.dark : GLASS.light] : [])];
    const ink = (L, C, need) => readable(L, C * t, H, bgs, need, dark);
    // On light looks the button colours also carry white labels
    const onLight = (L, C, h, on) => readable(toLch(readable(L, C, h, [p.surface], 4.6, false))[0], C, h, on, 3, false);
    p.text = strong ? (dark ? '#ffffff' : '#000000') : ink(dark ? 0.975 : 0.23, 0.014, 7);
    p.muted = ink(dark ? 0.82 : 0.44, 0.03, strong ? 7 : 4.5);
    p.faint = ink(dark ? 0.74 : 0.5, 0.03, strong ? 7 : 4.5);
    p.accent = dark ? readable(clamp(sl, 0.74, 0.88), sc, H, bgs, 3, true) : onLight(Math.min(sl, 0.58), Math.max(sc, 0.09 * t), H, bgs);
    p.accent2 = dark ? readable(clamp(sl - 0.08, 0.66, 0.82), Math.min(sc * 1.15, 0.2), H2, [p.surface], 3, true)
      : onLight(0.54, Math.max(sc, 0.1 * t), H2, [p.surface]);
    p.onAccent = [p.accent, p.accent2].map((a) => Math.min(contrast('#ffffff', a), 99)).every((r) => r >= 4.5) ? '#ffffff' : readable(0.24, 0.04 * t, H, [p.accent, p.accent2], 4.5, false);
    p.accentText = readable(dark ? clamp(sl, 0.76, 0.9) : 0.5, sc, H, bgs, 4.5, dark);
    // Meaning, not decoration: the same in every theme, moved only as far as reading needs
    const sig = (L, C, h) => readable(L, C, h, bgs, 4.5, dark);
    p.warn = sig(dark ? 0.8 : 0.5, 0.13, 75);
    p.bad = sig(dark ? 0.72 : 0.5, 0.17, 25);
    p.ok = sig(dark ? 0.78 : 0.48, 0.13, 160);
    p.cold = sig(dark ? 0.78 : 0.5, 0.09, 235);
    p.stop = '#c62a30';
    p.onStop = '#ffffff';
    return Object.assign(p, { dark, black, glass, strong });
  }
  /* The legibility check: worst contrast of each text colour, with what it needs (WCAG AA; AAA for body text). */
  function check(p) {
    const bgs = [p.bg, p.surface, p.raised, p.menu, ...(p.glass ? [p.glow, p.dark ? GLASS.dark : GLASS.light] : [])];
    const worst = (c, on) => Math.min(...on.map((b) => contrast(c, b)));
    return [['Text', 'text', 7], ['Labels', 'muted', 4.5], ['Small print', 'faint', 4.5], ['Highlights', 'accentText', 4.5], ['Warnings', 'warn', 4.5], ['Faults', 'bad', 4.5], ['Good', 'ok', 4.5], ['Cold', 'cold', 4.5], ['Controls', 'accent', 3]]
      .map(([label, k, need]) => ({ label, ratio: worst(p[k], bgs), need }))
      .concat([{ label: 'Buttons', ratio: worst(p.onAccent, [p.accent, p.accent2]), need: 4.5 }, { label: 'Emergency stop', ratio: contrast(p.onStop, p.stop), need: 4.5 }]);
  }
  /* Linear value the shader's tone curve turns back into y (also linear). */
  function inverseTone(y) {
    const a = 2.51 - 2.43 * y, b = 0.03 - 0.59 * y, c = -0.14 * y;
    return (-b + Math.sqrt(b * b - 4 * a * c)) / (2 * a);
  }
  const sceneColour = (h) => parse(h).map((v) => inverseTone(Math.min(toLin(v), 0.98)));
  const random = (r) => lch(0.78, 0.06 + 0.12 * r(), 360 * r());
  const api = { COLOURS, make, check, contrast, inverseTone, sceneColour, random, lch, GLASS };
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.Looks = api;
})(this);
