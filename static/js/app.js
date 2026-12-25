/* Входной ES-модуль без сборки: подключает службы lib/ и поведения шапки; остальные
   поведения ui/ и пользовательские элементы elements/ загружаются, когда их признак
   появляется в документе. */

import * as highlight from "./lib/highlight.js";
import * as theme from "./lib/theme.js";
import * as toasts from "./lib/toasts.js";
import * as dialogs from "./ui/dialogs.js";
import * as filterRequests from "./ui/filter-requests.js";
import * as fold from "./ui/fold.js";
import * as palette from "./ui/palette.js";
import * as popovers from "./ui/popovers.js";

/* --- Пользовательские элементы: адреса строками — так их переписывает хранилище статики -- */

const ELEMENTS = {
  "rl-chart": () => import("./elements/chart.js"),
  "rl-choropleth": () => import("./elements/choropleth.js"),
  "rl-combobox": () => import("./elements/combobox.js"),
  "rl-coverage": () => import("./elements/coverage.js"),
  "rl-stories": () => import("./elements/stories.js"),
  "rl-portrait": () => import("./elements/portrait.js"),
  "rl-sight": () => import("./elements/sight.js"),
  "rl-journey": () => import("./elements/journey.js"),
  "rl-live-map": () => import("./elements/live-map.js"),
  "rl-map-viewer": () => import("./elements/map-viewer.js"),
  "rl-time-slider": () => import("./elements/time-slider.js"),
};

/** Загрузить определения элементов, которые стоят в документе, но ещё не определены. */
function defineElements() {
  Object.entries(ELEMENTS).forEach(([tag, load]) => {
    if (!customElements.get(tag) && document.querySelector(tag)) {
      load().catch((error) => window.console.error(`Не удалось загрузить ${tag}`, error));
    }
  });
}

/* --- Поведения по признаку в разметке. fold.js — в шапке модуля: он сворачивает блоки
   при загрузке, и запоздавший модуль дал бы скачок раскрытого блока. ------------------- */

const BEHAVIOURS = {
  calc: ["[data-calc-form], #calc-dialog", () => import("./ui/calc.js")],
  correlation: ["[data-pair-axis]", () => import("./ui/correlation.js")],
  clipboard: ["[data-copy], [data-select-all]", () => import("./ui/clipboard.js")],
  forms: [
    "[data-count-of], [data-filter-input], [data-summary-of]",
    () => import("./ui/forms.js"),
  ],
  dataset: ["[data-dataset-browser]", () => import("./ui/dataset.js")],
  formula: ["#formula-form", () => import("./ui/formula.js")],
  inplace: ["[data-inplace-url]", () => import("./ui/inplace.js")],
  invalid: ["[aria-invalid='true']", () => import("./ui/invalid.js")],
  loginTimer: ["[data-login-timer]", () => import("./ui/login-timer.js")],
  more: ["[data-more-toggle]", () => import("./ui/more.js")],
  print: ["[data-print]", () => import("./ui/print.js")],
  regions: ["#territory-groups", () => import("./ui/regions.js")],
  report: ["form[data-report]", () => import("./ui/report.js")],
  revisionTrace: ["[data-revision-toggle]", () => import("./ui/revision-trace.js")],
  scroll: [
    "#breadcrumbs, .data-table-wrapper, .admin-table-wrapper, .edition-list, .admin-log, .code-block, .methodology__formula-content",
    () => import("./ui/scroll.js"),
  ],
  sheet: ["[data-rail-open]", () => import("./ui/sheet.js")],
  study: ["[data-study]", () => import("./ui/study.js")],
  glossary: ["[data-glossary-search]", () => import("./ui/glossary.js")],
  toc: ["[data-toc]", () => import("./ui/toc.js")],
  yearTable: ["[data-year-table]", () => import("./ui/year-table.js")],
  upload: [
    "form[data-upload-form], textarea.textarea--table, [data-error-summary]",
    () => import("./ui/upload.js"),
  ],
};

// Загруженные поведения: имя → обещание модуля с выполненным init().
const loaded = new Map();

/** Загрузить поведения, признак которых есть в документе. */
function loadBehaviours() {
  Object.entries(BEHAVIOURS).forEach(([name, [selector, load]]) => {
    if (loaded.has(name) || !document.querySelector(selector)) {
      return;
    }
    const module = load()
      .then((behaviour) => {
        behaviour.init();
        return behaviour;
      })
      .catch((error) => window.console.error(`Не удалось загрузить ${name}`, error));
    loaded.set(name, module);
  });
}

/**
 * Обновить уже загруженное поведение для пришедшего фрагмента.
 *
 * @param {string} name имя поведения
 * @param {(behaviour: object) => void} callback что сделать с модулем
 */
function refresh(name, callback) {
  loaded.get(name)?.then((behaviour) => behaviour && callback(behaviour));
}

/* --------------------------------------------------------------------------------- */

// Модуль выгрузки нужен лишь при выборе файла. При недоступной статике
// ссылка сохраняет исходное поведение браузера.
document.addEventListener("click", event => {
  const open = event.target.closest("[data-report-open]");
  if (open) {
    import("./ui/preview.js").then(module => module.preview(open));
    return;
  }
  const link = event.target.closest("a[data-document]");
  if (!link || event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  const menu = link.closest("[popover]");
  if (!menu?.querySelector("[data-document-status]")) return;
  event.preventDefault();
  import("./ui/downloads.js").then(module => module.onDownload(link), () => location.assign(link.href));
});

theme.init();
toasts.init();
highlight.init();
dialogs.init();
palette.init();
popovers.init();
fold.init();
filterRequests.init();
loadBehaviours();
defineElements();

const surfaceTabRequests = new WeakMap();
const surfaceYearAnchors = new WeakMap();
const yearAnchorSelectors = [
  "[data-timeline-period-controls]",
  "[data-year-table] .year-table-tools",
  "rl-chart[data-shared-year]",
];

// Оси меняются местами до того, как HTMX прочитает форму.
document.addEventListener("change", (event) => {
  const field = event.target;
  if (!(field instanceof HTMLSelectElement) || !field.hasAttribute("data-pair-axis")) {
    return;
  }
  const other = document.getElementById(field.dataset.pairAxis);
  if (other?.value === field.value) {
    other.value = Array.from(field.options).find((option) => option.defaultSelected).value;
  }
}, true);

function restoreSurfaceYear(target, xhr) {
  const anchor = surfaceYearAnchors.get(xhr);
  if (!anchor || target?.id !== "surface-main") return;
  const input = target.querySelector(anchor.selector);
  const control = anchor.byField ? input?.closest(".view-field") || input : input;
  if (control?.getClientRects().length) {
    window.scrollBy({ top: control.getBoundingClientRect().top - anchor.top, behavior: "instant" });
  }
}
document.body.addEventListener("htmx:beforeRequest", (event) => {
  const { elt, target: canvas, xhr } = event.detail;
  if (elt?.hasAttribute("data-surface-tab")) {
    surfaceTabRequests.set(xhr, window.scrollY);
  }
  if (canvas?.matches(".canvas:not([data-filter-result])")) {
    canvas.setAttribute("aria-busy", "true");
  }
});

document.body.addEventListener("htmx:afterSettle", (event) => {
  const { xhr } = event.detail;
  const target = event.target;
  if (target?.id === "surface-main") {
    restoreSurfaceYear(target, xhr);
    surfaceYearAnchors.delete(xhr);
  }
  if (target?.id === "surface" && surfaceTabRequests.has(xhr)) {
    const current = target.querySelector("[data-surface-tab][aria-current=page]");
    current?.focus({ preventScroll: true });
    // Вернуть место вкладки до загрузки. Если вкладка уже скрыта, показать начало вида.
    const top = surfaceTabRequests.get(xhr);
    surfaceTabRequests.delete(xhr);
    const header = document.getElementById("breadcrumbs")?.getBoundingClientRect().bottom ?? 0;
    const y = current?.getBoundingClientRect().top + window.scrollY - top;
    window.scrollTo({ top: y >= header && y < window.innerHeight ? top : 0, behavior: "instant" });
  }
});

document.body.addEventListener("htmx:afterRequest", (event) => {
  const canvas = event.detail.target;
  if (canvas?.matches(".canvas:not([data-filter-result])")) {
    canvas.removeAttribute("aria-busy");
  }
});

// Раскрытые панели с data-keep-open остаются раскрытыми после замены фрагмента:
// «Настроить вид» не закрывается от каждой смены параметра.
let keptOpen = [];
document.body.addEventListener("htmx:beforeSwap", (event) => {
  keptOpen = [...document.querySelectorAll("details[data-keep-open][open][id]")].map((node) => node.id);
  const { target, xhr, requestConfig } = event.detail;
  const control = requestConfig?.triggeringEvent?.target;
  if (target?.id === "surface-main" && control?.id && control.closest("#surface-view")) {
    const field = control.closest(".view-field") || control;
    surfaceYearAnchors.set(xhr, {
      selector: "#" + CSS.escape(control.id),
      top: field.getBoundingClientRect().top,
      byField: true,
    });
    return;
  }
  if (target?.id !== "surface-main" || requestConfig?.triggeringEvent?.target?.id !== "surface-year") {
    return;
  }
  const stickyBottom = document.getElementById("breadcrumbs")?.getBoundingClientRect().bottom ?? 0;
  for (const selector of yearAnchorSelectors) {
    const control = target.querySelector(selector);
    const rect = control?.getBoundingClientRect();
    if (control?.closest("dialog[open]")) continue;
    if (rect?.height && rect.bottom > stickyBottom && rect.top < window.innerHeight) {
      surfaceYearAnchors.set(xhr, { selector, top: rect.top });
      break;
    }
  }
});

// Пришедший фрагмент: элементы, поведения, формы, счётчики и состояние листа рейля.
document.body.addEventListener("htmx:afterSwap", (event) => {
  const { target, xhr } = event.detail;
  if (surfaceYearAnchors.has(xhr)) queueMicrotask(() => restoreSurfaceYear(target, xhr));
  keptOpen.forEach((id) => {
    const node = document.getElementById(id);
    if (node instanceof HTMLDetailsElement) {
      node.open = true;
    }
  });
  keptOpen = [];
  defineElements();
  // Уведомления, пришедшие с фрагментом (внеполосные блоки — во всём документе).
  toasts.init(document);
  // Весь документ: вместе с целью могли прийти внеполосные блоки (группа регионов рейля).
  refresh("forms", (forms) => {
    forms.enhance(document);
    forms.refreshCounters();
  });
  refresh("more", (more) => more.enhance(event.target));
  refresh("scroll", (scroll) => scroll.enhance(event.target));
  refresh("sheet", (sheet) => sheet.reflect());
  refresh("yearTable", (table) => table.enhance(event.target));
  loadBehaviours();
  fold.enhance(event.target);
  toasts.fromSwap(event.target);
});

/* Одно знакомство со знаком за всё время, пока браузер помнит выбор. */
function showLensOnce() {
  const logo = document.querySelector(".app-header .brand");
  if (!logo || !logo.animate) return;
  if (document.visibilityState !== "visible") {
    document.addEventListener("visibilitychange", showLensOnce, { once: true });
    return;
  }
  const key = "regionlens:lens-shown";
  let recorded = false;
  for (const name of ["localStorage", "sessionStorage"]) {
    try {
      if (window[name].getItem(key)) return;
      window[name].setItem(key, "1");
      recorded = true;
      break;
    } catch {
      // При запрете постоянного хранения пробуем запомнить показ на время вкладки.
    }
  }
  const reduced = matchMedia("(prefers-reduced-motion: reduce)");
  if (!recorded || reduced.matches) return;

  const timing = { fill: "backwards", easing: "cubic-bezier(.28,.04,.22,1)" };
  logo.querySelectorAll(".bar").forEach((bar, i) => {
    bar.animate(
      [{ transform: `translateY(${10 + i * 4}px)` }, { transform: "translateY(0)" }],
      { ...timing, delay: i * 90, duration: 320 + i * 40 },
    );
  });
  const sun = logo.querySelector(".sun");
  const accent = sun.animate(
    [{ opacity: 0.55, transform: "scale(.72)" }, { opacity: 1, transform: "scale(1)" }],
    { ...timing, delay: 535, duration: 165 },
  );
  const finish = () => logo.getAnimations({ subtree: true }).forEach((item) => item.finish());
  reduced.addEventListener("change", finish, { once: true });
  const cleanup = () => reduced.removeEventListener("change", finish);
  accent.finished.then(cleanup, cleanup);
}

showLensOnce();
