/* Состояние запроса фильтров: ошибка оставляет последний результат и позволяет повторить GET. */

import { say } from "../lib/toasts.js";

const LOADING_DELAY = 250;
let active = null;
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

/** Общая область объявлений остаётся доступной и при открытом листе фильтров. */
function showLoading() {
  const status = document.getElementById("live-status");
  if (!status || !active?.target.isConnected) return;
  active.target.classList.add("is-filter-loading");
  status.classList.remove("visually-hidden");
  status.setAttribute("data-filter-loading", "");
  status.textContent = active.message;
}

/** Убрать временное оформление до сохранения страницы в истории. */
function finishLoading() {
  if (!active) return;
  window.clearTimeout(active.timer);
  active.target.removeAttribute("aria-busy");
  active.target.classList.remove("is-filter-loading");
  const status = document.querySelector("#live-status[data-filter-loading]");
  if (status) {
    status.classList.add("visually-hidden");
    status.removeAttribute("data-filter-loading");
    if (status.textContent === active.message) status.textContent = "";
  }
  active = null;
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

  document.body.addEventListener("htmx:beforeSend", (event) => {
    const { target, xhr } = event.detail;
    const workspace = workspaceOf(target);
    if (!workspace) {
      return;
    }
    finishLoading();
    active = {
      target,
      xhr,
      message: workspace.querySelector("[data-filter-loading-text]").dataset.filterLoadingText,
      timer: window.setTimeout(showLoading, LOADING_DELAY),
    };
    failed.delete(workspace);
    showError(workspace, false);
    target.setAttribute("aria-busy", "true");
    // При смене вкладки HTMX заменяет саму рабочую область до события afterRequest.
    xhr.addEventListener("loadend", () => {
      if (active?.xhr === xhr) finishLoading();
    }, { once: true });
  });
  document.body.addEventListener("htmx:beforeHistorySave", finishLoading);
  window.addEventListener("pagehide", finishLoading);

  for (const name of ["sendError", "timeout", "responseError"]) {
    document.body.addEventListener(`htmx:${name}`, (event) => {
      const { target, elt, xhr, requestConfig } = event.detail;
      const workspace = workspaceOf(target);
      if (!workspace || !target.isConnected) {
        return;
      }
      // Ответ отменённого запроса не относится к действующим настройкам.
      if (active?.xhr !== xhr) {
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
