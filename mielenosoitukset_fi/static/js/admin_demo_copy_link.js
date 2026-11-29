// Copies a demonstration's public link from the dashboard row; shows "Kopioitu" on the button.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-public-link]");
  if (!button) return;
  const icon = button.querySelector("i");
  const label = button.querySelector("[data-copy-label]");
  const originalIcon = icon ? icon.className : "";
  const originalText = label ? label.textContent : "";
  let copied = false;
  try {
    await navigator.clipboard.writeText(button.dataset.copyPublicLink);
    copied = true;
  } catch (_error) {
    window.prompt("Kopioi linkki:", button.dataset.copyPublicLink);
  }
  if (!copied) return;
  if (icon) icon.className = "fa-solid fa-check";
  if (label) label.textContent = "Kopioitu";
  button.setAttribute("aria-live", "polite");
  setTimeout(() => {
    if (icon) icon.className = originalIcon;
    if (label) label.textContent = originalText;
  }, 1500);
});
