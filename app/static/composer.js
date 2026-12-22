// Message length: warns instead of cutting the text. The server checks the same limit without JavaScript.
(() => {
  "use strict";
  const box = document.querySelector("textarea[data-limit]");
  const count = document.getElementById("body-count");
  if (!box || !count) return;
  const limit = Number(box.dataset.limit);
  function update() {
    const length = [...box.value.trim()].length;  // characters as the server counts them (an emoji is 1)
    const over = length - limit;
    count.hidden = length < limit * 0.9;
    count.textContent = over > 0 ? `${length} / ${limit} characters: ${over} too many` : `${length} / ${limit} characters`;
    box.setCustomValidity(over > 0 ? `The message is ${over} characters too long. Shorten it before sending.` : "");
  }
  box.addEventListener("input", update);
  window.addEventListener("pageshow", update);
  update();
})();
