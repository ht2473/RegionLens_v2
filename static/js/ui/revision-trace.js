/* Версии наблюдения раскрываются внутри страницы, сохраняя адрес и положение списка. */

function toggle(button, panel, open) {
  button.dataset.openLabel ||= button.textContent.trim();
  button.textContent = open ? button.dataset.closeLabel : button.dataset.openLabel;
  button.setAttribute("aria-expanded", String(open));
  panel.hidden = !open;
}

export function init() {
  document.addEventListener("click", (event) => {
    const button = event.target.closest("[data-revision-toggle]");
    if (button && !event.ctrlKey && !event.metaKey && !event.shiftKey && !event.altKey) {
      const panel = document.getElementById(button.getAttribute("aria-controls"));
      if (!panel || !window.htmx) {
        return;
      }
      const open = panel.hidden;
      toggle(button, panel, open);
      if (!open || panel.hasAttribute("data-loaded")) {
        event.preventDefault();
        event.stopPropagation();
      }
      return;
    }
    const closer = event.target.closest("[data-revision-close]");
    const panel = closer?.closest("[data-revision-panel]");
    const opener = panel && document.querySelector(`[data-revision-toggle][aria-controls="${panel.id}"]`);
    if (opener) {
      toggle(opener, panel, false);
      opener.focus({ preventScroll: true });
      opener.scrollIntoView({ block: "nearest" });
    }
  }, { capture: true });
  document.body.addEventListener("htmx:afterSwap", (event) => {
    const panel = event.detail.target;
    if (panel?.hasAttribute("data-revision-panel")) {
      panel.setAttribute("data-loaded", "");
      panel.querySelector("[data-revision-close]").hidden = false;
    }
  });
  document.body.addEventListener("htmx:afterRequest", (event) => {
    const { elt, target, failed } = event.detail;
    if (failed && elt?.hasAttribute("data-revision-toggle") && target?.hasAttribute("data-revision-panel")) {
      target.textContent = elt.dataset.error;
    }
  });
}
