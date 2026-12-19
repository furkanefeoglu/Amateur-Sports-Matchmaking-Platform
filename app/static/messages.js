// The form also works without JavaScript. Reading the inbox never acknowledges a post.
(() => {
  "use strict";
  window.addEventListener("pageshow", event => {
    if (event.persisted) window.location.reload();
  });
  const form = document.getElementById("read-page");
  if (!form) return;
  const cards = document.querySelectorAll("main > .card");
  const positions = form.dataset.positions.split(",").map(Number);
  if (positions.some(i => !cards[i])) return;
  for (const i of positions) {
    const label = document.createElement("span");
    label.className = "new-post";
    label.textContent = "New";
    cards[i].classList.add("just-read");
    cards[i].prepend(label);
  }

  async function acknowledge() {
    if (document.visibilityState !== "visible") return;
    document.removeEventListener("visibilitychange", acknowledge);
    const button = form.querySelector("button");
    const status = form.querySelector("[role=status]");
    button.disabled = true;
    try {
      const response = await fetch(form.action, {
        method: "POST", body: new FormData(form), credentials: "same-origin",
        headers: {Accept: "application/json"}, keepalive: true
      });
      if (!response.ok || !(await response.json()).ok) throw new Error();
      status.textContent = positions.length === 1 ? "1 new message on this page" :
        positions.length + " new messages on this page";
      button.remove();
    } catch {
      status.textContent = "Read status could not be confirmed. Retry or reload this page.";
      button.disabled = false;
    }
  }
  document.addEventListener("visibilitychange", acknowledge);
  acknowledge();
})();