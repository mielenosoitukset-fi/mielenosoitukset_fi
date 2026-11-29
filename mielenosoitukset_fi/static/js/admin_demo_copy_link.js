// Copies a demonstration's public link from the dashboard row.
// The button keeps its copy icon; a check shows only for 1.5 s as feedback.
const COPY_ICON = "fa-solid fa-copy";
const COPY_TITLE = "Kopioi julkinen linkki";
const copyTimers = new WeakMap();

function resetCopyButton(button) {
  const icon = button.querySelector("i");
  if (icon) icon.className = COPY_ICON;
  button.setAttribute("title", COPY_TITLE);
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-public-link]");
  if (!button) return;
  try {
    await navigator.clipboard.writeText(button.dataset.copyPublicLink);
  } catch (_error) {
    window.prompt("Kopioi linkki:", button.dataset.copyPublicLink);
    return;
  }
  // Always restore from constants, so a second click within the delay can never
  // leave the check icon stuck on the button.
  clearTimeout(copyTimers.get(button));
  const icon = button.querySelector("i");
  if (icon) icon.className = "fa-solid fa-check";
  button.setAttribute("title", "Kopioitu");
  copyTimers.set(button, setTimeout(() => resetCopyButton(button), 1500));
});

// Self-heal: if the page was restored from cache mid-feedback, show the copy icon.
window.addEventListener("pageshow", () => {
  document.querySelectorAll("[data-copy-public-link]").forEach(resetCopyButton);
});
