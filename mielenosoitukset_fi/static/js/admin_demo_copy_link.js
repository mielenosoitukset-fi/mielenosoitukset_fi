// Copies a demonstration's public link from the dashboard row; shows the result on the button.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-public-link]");
  if (!button) return;
  const icon = button.querySelector("i");
  const original = icon ? icon.className : "";
  try {
    await navigator.clipboard.writeText(button.dataset.copyPublicLink);
    if (icon) icon.className = "fa-solid fa-check";
  } catch (_error) {
    window.prompt("Kopioi linkki:", button.dataset.copyPublicLink);
  }
  if (icon) setTimeout(() => { icon.className = original; }, 1500);
});
