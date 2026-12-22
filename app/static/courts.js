// Animated court (templates/_court.html). The same circles take the line-up of each sport:
// 7 v 7 football, 5 v 5 basketball, 6 v 6 volleyball, singles tennis, doubles padel, singles table tennis.
(() => {
  "use strict";
  // home positions in the 520 x 320 drawing; the away side is the point reflection
  const SPORTS = {
    "football":     {at: [[72,160],[140,90],[140,230],[195,160],[245,70],[245,250],[232,130]], ball: [7, "#fff"],
                     play: [3, 6, 4, 9, 13, 10, 5, 3, 1], roam: 12},
    "basketball":   {at: [[196,160],[150,72],[150,248],[92,112],[100,214]], ball: [8, "#F26B1D"],
                     play: [0, 1, 3, 0, 2, 8, 10, 7, 9], roam: 10},
    "volleyball":   {at: [[75,90],[75,160],[75,230],[222,95],[222,160],[222,225]], ball: [8, "#FFE14A"],
                     play: [1, 4, 3, 8, 11, 12, 2, 4, 5], roam: 7},
    "tennis":       {at: [[62,196]], ball: [5.5, "#D9F24B"], play: [0, 7, 0, 7, 0, 7, 0, 7], roam: 52},
    "padel":        {at: [[120,105],[150,215]], ball: [5.5, "#D9F24B"], play: [0, 8, 1, 7, 0, 7, 1, 8], roam: 26},
    "table tennis": {at: [[74,180]], ball: [4.5, "#fff"], play: [0, 7, 0, 7, 0, 7, 0, 7, 0, 7], roam: 34, fast: true},
  };
  const NAMES = Object.keys(SPORTS);
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const move = (el, x, y) => { el.style.transform = `translate(${x}px, ${y}px)`; };

  document.querySelectorAll("[data-courts]").forEach(box => {
    const dots = [...box.querySelectorAll(".players circle")];   // 0-6 home, 7-13 away
    const ball = box.querySelector(".ball");
    const word = document.querySelector("[data-sport-word]");
    let now = 0, pass = 0, timer = 0, auto = true, from = [260, 160], base = [];

    function lineUp(name, instant) {
      const s = SPORTS[name];
      base = dots.map((dot, i) => {
        const p = s.at[i % 7], away = i > 6;
        dot.style.opacity = p ? 1 : 0;
        const spot = p ? (away ? [520 - p[0], 320 - p[1]] : p) : [away ? 500 : 20, 160];
        dot.style.transitionDelay = instant ? "0s" : (i % 7) * 35 + "ms";
        move(dot, ...spot);
        return spot;
      });
    }
    function show(name) {
      now = NAMES.indexOf(name); pass = 0;
      box.querySelectorAll(".sport").forEach(g => g.classList.toggle("on", g.dataset.sport === name));
      box.querySelectorAll("[data-pick]").forEach(b => b.setAttribute("aria-pressed", b.dataset.pick === name));
      if (word && word.textContent !== name) {
        word.textContent = name;
        if (!still.matches) word.animate([{opacity: 0, transform: "translateY(.35em)"}, {opacity: 1, transform: "none"}],
                                         {duration: 380, easing: "cubic-bezier(.2,.8,.3,1)"});
      }
      const [r, colour] = SPORTS[name].ball;
      ball.setAttribute("r", r); ball.style.fill = colour;
      lineUp(name);
    }
    function throwTo(i) {
      const s = SPORTS[NAMES[now]], away = i > 6, ms = s.fast ? 430 : 720;
      const spot = [base[i][0] + (Math.random() - .5) * 8, base[i][1] + (Math.random() - .5) * 2 * s.roam];
      dots[i].style.transitionDelay = "0s";
      move(dots[i], ...spot);
      const to = [spot[0] + (away ? -15 : 15), spot[1]], mid = [(from[0] + to[0]) / 2, (from[1] + to[1]) / 2];
      const high = 1 + Math.min(Math.hypot(to[0] - from[0], to[1] - from[1]) / 330, .9);   // a longer pass flies higher
      ball.animate([{transform: `translate(${from[0]}px, ${from[1]}px) scale(1)`, easing: "ease-out"},
                    {transform: `translate(${mid[0]}px, ${mid[1]}px) scale(${high})`, easing: "ease-in"},
                    {transform: `translate(${to[0]}px, ${to[1]}px) scale(1)`}], {duration: ms, fill: "forwards"});
      from = to;
      return ms + (s.fast ? 20 : 110);
    }
    function tick() {
      const s = SPORTS[NAMES[now]];
      if (pass >= s.play.length) {
        if (auto) { show(NAMES[(now + 1) % NAMES.length]); timer = setTimeout(tick, 1000); return; }
        pass = 0;
      }
      timer = setTimeout(tick, throwTo(s.play[pass++]));
    }
    const stop = () => { clearTimeout(timer); timer = 0; };
    const start = () => { if (!timer && !still.matches && !document.hidden) timer = setTimeout(tick, 900); };

    box.querySelectorAll("[data-pick]").forEach(b => b.addEventListener("click", () => {
      auto = false; stop(); show(b.dataset.pick);   // a chosen sport stays
      if (still.matches) move(ball, 260, 160); else start();
    }));
    document.addEventListener("visibilitychange", () => document.hidden ? stop() : start());
    still.addEventListener("change", () => still.matches ? stop() : start());
    lineUp(NAMES[0], true);
    start();
  });
})();
