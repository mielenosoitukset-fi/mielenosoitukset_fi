// Copies a demonstration's public link from the dashboard row.
// The button keeps its copy icon; a check shows only for 1.5 s as feedback.
document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-copy-public-link]");
  if (!button) return;
  const icon = button.querySelector("i");
  const original = icon ? icon.className : "";
  const title = button.getAttribute("title");
  try {
    await navigator.clipboard.writeText(button.dataset.copyPublicLink);
    if (icon) icon.className = "fa-solid fa-check";
    button.setAttribute("title", "Kopioitu");
    setTimeout(() => {
      if (icon) icon.className = original;
      if (title) button.setAttribute("title", title);
    }, 1500);
  } catch (_error) {
    window.prompt("Kopioi linkki:", button.dataset.copyPublicLink);
  }
});
