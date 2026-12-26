/* Кнопка «Печать или PDF» ([data-print]): окно печати браузера; PDF — его средствами. */

/** Подключить поведение; повторный вызов ничего не делает. */
export function init() {
  if (document.body.dataset.printReady === "true") {
    return;
  }
  document.body.dataset.printReady = "true";
  document.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-print]");
    if (!button || button.disabled) return;
    button.disabled = true;
    try {
      const deadline = performance.now() + 15000;
      while (document.querySelector(".study-card:not(.is-off-report) .study-card__slot .study-card__waiting")) {
        if (performance.now() > deadline) throw new Error();
        await new Promise((resolve) => setTimeout(resolve, 100));
      }
      const charts = [...document.querySelectorAll("rl-chart")].filter((node) => !node.closest(".is-off-report"));
      if (charts.length) await import("../elements/chart.js");
      await Promise.all([...charts.map((chart) => chart.mount()), document.fonts.ready]);
      document.querySelectorAll(":popover-open").forEach((el) => el.hidePopover());
      window.print();
    } catch {
      const { show } = await import("../lib/toasts.js");
      show(document.querySelector("[data-print-error]").dataset.printError, "error");
    } finally {
      button.disabled = false;
    }
  });
}
