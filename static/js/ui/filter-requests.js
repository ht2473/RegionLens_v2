/* Состояние запроса фильтров: ошибка оставляет последний результат и позволяет повторить GET. */

import { say } from "../lib/toasts.js";

const pending = new WeakMap();
const failed = new WeakMap();

function workspaceOf(target) {
  if (target?.matches("#surface")) {
    return target.querySelector(":scope > .workspace");
  }
  return target?.matches("[data-filter-result]") ? target.closest(".workspace") : null;
}

function showError(workspace, visible) {
  const notices = workspace.querySelectorAll("[data-filter-error]");
  notices.forEach((notice) => {
    notice.hidden = !visible;
  });
  if (visible) {
    say(notices[0]?.querySelector("[data-filter-error-text]")?.textContent.trim());
  }
}

/* --- Отборы, применяемые сразу (data-autosubmit); поиск — по Enter; кнопка скрыта,
   если поля поиска нет. ------------------------------------------------------------- */

function enhanceAutoSubmit() {
  document.querySelectorAll("form[data-autosubmit]").forEach((form) => {
    if (form.dataset.autosubmitReady === "true") {
      return;
    }
    form.dataset.autosubmitReady = "true";
    if (!form.querySelector('input[type="search"], input[type="text"]')) {
      form.querySelectorAll("[data-autosubmit-button]").forEach((button) => {
        button.hidden = true;
      });
    }
    form.addEventListener("change", (event) => {
      if (event.target.matches("select, input[type='checkbox'], input[type='radio']")) {
        form.requestSubmit();
      }
    });
  });
}

export function init() {
  // Первый выбор возможен до загрузки дополнительных модулей формы.
  enhanceAutoSubmit();
  document.body.addEventListener("htmx:afterSwap", enhanceAutoSubmit);

  document.body.addEventListener("htmx:beforeRequest", (event) => {
    const { target, xhr } = event.detail;
    const workspace = workspaceOf(target);
    if (!workspace) {
      return;
    }
    pending.get(workspace)?.target.removeAttribute("aria-busy");
    pending.set(workspace, { target, xhr });
    failed.delete(workspace);
    showError(workspace, false);
    target.setAttribute("aria-busy", "true");
    workspace.querySelectorAll("[data-filter-loading]").forEach((hint) => { hint.hidden = false; });
  });

  document.body.addEventListener("htmx:afterRequest", (event) => {
    const { target, xhr } = event.detail;
    const workspace = workspaceOf(target);
    if (!target?.isConnected || pending.get(workspace)?.xhr !== xhr) {
      return;
    }
    pending.delete(workspace);
    target.removeAttribute("aria-busy");
    workspace.querySelectorAll("[data-filter-loading]").forEach((hint) => { hint.hidden = true; });
  });

  for (const name of ["sendError", "timeout", "responseError"]) {
    document.body.addEventListener(`htmx:${name}`, (event) => {
      const { target, elt, xhr, requestConfig } = event.detail;
      const workspace = workspaceOf(target);
      if (!workspace || !target.isConnected) {
        return;
      }
      // Ответ отменённого запроса не относится к действующим настройкам.
      if (pending.has(workspace) && pending.get(workspace).xhr !== xhr) {
        return;
      }
      failed.set(workspace, {
        source: elt?.matches("[data-filter-source], a[hx-get]") ? elt : requestConfig?.path,
        year: elt?.id === "surface-rail" ? requestConfig?.parameters?.year : null,
      });
      showError(workspace, true);
    });
  }

  document.body.addEventListener("click", (event) => {
    const button = event.target.closest?.("[data-filter-retry]");
    if (!button) {
      return;
    }
    const workspace = button.closest(".workspace");
    const { source, year } = failed.get(workspace) || {};
    const form = workspace.querySelector("[data-filter-source]") || workspace;
    const range = year && form.querySelector("#surface-year");
    if (range) {
      range.value = year;
      range.dispatchEvent(new Event("input", { bubbles: true }));
    }
    if (source instanceof HTMLElement) {
      const control = source.isConnected ? source : form;
      window.htmx.trigger(control, control.matches("a") ? "click" : "change");
    } else if (source) {
      window.htmx.ajax("GET", source, {
        source: form,
        target: workspace.querySelector("[data-filter-result]"),
        swap: "innerHTML"
      });
    }
  });
}
