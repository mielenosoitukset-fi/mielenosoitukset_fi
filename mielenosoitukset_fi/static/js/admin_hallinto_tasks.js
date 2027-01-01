(() => {
  const panel = document.getElementById("hallinto-tasks");
  const groups = panel.querySelector("[data-groups]");
  const message = panel.querySelector('[role="status"]');
  const labels = panel.dataset;

  function status(text) {
    message.textContent = text;
    message.hidden = !text;
  }

  function showTasks(section, tasks) {
    section.querySelector(".admin-status-badge").textContent = String(tasks.length);
    const list = section.querySelector("ul");
    list.replaceChildren();
    tasks.sort((a, b) => Number(b.urgent) - Number(a.urgent) ||
      (a.due || "9999").localeCompare(b.due || "9999"));
    for (const task of tasks.slice(0, 3)) {
      const row = document.createElement("li");
      row.className = "mt-1";
      if (task.urgent) {
        const badge = document.createElement("span");
        badge.className = "admin-status-badge admin-status-badge--danger me-1";
        badge.textContent = labels.urgent;
        row.append(badge);
      }
      row.append(task.action);
      if (task.due) {
        const date = new Date(task.due + "T12:00:00");
        row.append(" · " + date.toLocaleDateString("fi-FI"));
      }
      list.append(row);
    }
  }

  async function load() {
    status(labels.loading);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 8000);
    try {
      const endpoint = new URL("/api/dashboard-tasks", panel.querySelector("a").href);
      if (endpoint.protocol !== "https:") throw new Error();
      const response = await fetch(endpoint, {
        credentials: "include", cache: "no-store", redirect: "error", referrerPolicy: "no-referrer",
        headers: { "X-Dashboard-Account": labels.account }, signal: controller.signal,
      });
      if ([401, 403].includes(response.status)) return status(labels.signin);
      if (!response.ok) throw new Error();
      const { tasks, incomplete } = await response.json();
      if (!Array.isArray(tasks) || typeof incomplete !== "boolean") throw new Error();
      showTasks(groups.children[0], tasks.filter(task => !task.shared));
      showTasks(groups.children[1], tasks.filter(task => task.shared));
      groups.hidden = !tasks.length;
      status(incomplete ? labels.partial : tasks.length ? "" : labels.empty);
    } catch {
      status(labels.error);
    } finally {
      clearTimeout(timer);
    }
  }

  // A restored page may belong to a previous login.
  window.addEventListener("pageshow", event => {
    if (event.persisted) location.reload();
  });
  load();
})();
