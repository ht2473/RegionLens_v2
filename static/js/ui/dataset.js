/* Показать выбранный показатель после получения его данных. */

export function init() {
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const link = event.detail.requestConfig?.elt;
    if (!link?.matches("[data-dataset-pick]") || !event.detail.target.matches("#dataset-detail")) {
      return;
    }
    const root = link.closest("[data-dataset-browser]");
    root.querySelector("[data-dataset-pick][aria-current]")?.removeAttribute("aria-current");
    link.setAttribute("aria-current", "true");
    root.classList.add("is-picked");
    const detail = root.querySelector("#dataset-detail");
    if (detail?.querySelector(".dataset-detail__back")?.getClientRects().length) {
      detail.focus({ preventScroll: true });
      detail.scrollIntoView({ block: "nearest" });
    }
  });
}
