/* Standard mode's stages (heater, fuel, soot, last 15 minutes): one scroll, one stage.
   The Android app has the same rule in SceneMath.kt (`stageStop`). */
const Stages = (() => {
  const GLIDE_MS = 420, PAUSE_MS = 180;

  /* Where a scroll from `top` in direction `dir` ends. Stage i starts at tops[i] and is extras[i] taller than the window. */
  function next(top, dir, view, tops, extras) {
    let i = tops.length - 1;
    while (i > 0 && tops[i] > top + 2) i--;
    const end = tops[i] + extras[i];
    if (dir > 0) {
      if (end - top > 24) return end - top <= view * 1.1 ? end : top + view * 0.9;
      return i + 1 < tops.length ? tops[i + 1] : end;
    }
    if (top > end + 2) return end;                       // between two stages: back to this one
    if (top - tops[i] > 24) return top - tops[i] <= view * 1.1 ? tops[i] : top - view * 0.9;
    return i ? tops[i - 1] + extras[i - 1] : 0;
  }

  /* True for the first wheel event of a scroll, false for the rest of it (more notches, a trackpad's tail). */
  function gate() {
    let last = -Infinity;
    return (t) => { const first = t - last > PAUSE_MS; last = t; return first; };
  }

  function init(box, on) {
    const fresh = gate(), reduced = matchMedia('(prefers-reduced-motion: reduce)');
    let run = 0, until = 0, inside = null;
    const secs = () => [...box.querySelectorAll('.sec')];
    const stop = () => { run++; until = 0; box.style.scrollSnapType = ''; };

    function glide(to) {
      const from = box.scrollTop, id = ++run, t0 = performance.now();
      if (Math.abs(to - from) < 1) return;
      if (reduced.matches) { box.scrollTop = to; return; }
      until = t0 + GLIDE_MS;
      box.style.scrollSnapType = 'none';                 // or the browser pulls against it
      requestAnimationFrame(function step(now) {
        if (id !== run) return;
        const k = Math.min(1, Math.max(0, (now - t0) / GLIDE_MS));
        box.scrollTop = from + (to - from) * (1 - (1 - k) ** 3 * (1 + 3 * k * (1 - k)));
        if (k < 1) requestAnimationFrame(step); else stop();
      });
    }

    /* A panel under the pointer that can still scroll that way (the readings) keeps the wheel for the whole scroll. */
    function innerScroller(el, dir) {
      for (; el && el !== box; el = el.parentElement) {
        if (el.scrollHeight - el.clientHeight < 2 || !/auto|scroll/.test(getComputedStyle(el).overflowY)) continue;
        if (dir > 0 ? el.scrollTop < el.scrollHeight - el.clientHeight - 1 : el.scrollTop > 1) return el;
      }
      return null;
    }

    box.addEventListener('wheel', (e) => {
      if (!on() || e.ctrlKey || Math.abs(e.deltaX) > Math.abs(e.deltaY) || !e.deltaY) return;
      const dir = Math.sign(e.deltaY), first = fresh(e.timeStamp);
      if (first) inside = innerScroller(e.target, dir);
      if (inside) { if (!innerScroller(e.target, dir)) e.preventDefault(); return; }
      e.preventDefault();
      if (!first || performance.now() < until) return;
      const s = secs(), zero = s[0].offsetTop, view = box.clientHeight;
      glide(next(box.scrollTop, dir, view, s.map((x) => x.offsetTop - zero), s.map((x) => Math.max(0, x.offsetHeight - view))));
    }, { passive: false });
    box.addEventListener('pointerdown', () => { if (until) stop(); });
    return (i) => { const s = secs(); glide(s[i].offsetTop - s[0].offsetTop); };
  }

  return { next, gate, init };
})();
if (typeof module !== 'undefined') module.exports = Stages;
