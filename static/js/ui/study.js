/* Поле исследования: перетаскивание карточек и рядов панели (SortableJS) — ряд на поле
   встаёт картой, на карточку — сравнением с её рядом; те же действия без мыши — меню
   «Выше» и «Ниже», «Сравнить с …» в «Что сделать»; ширина и порядок на месте, название
   и заметка правятся на месте, «Развернуть» во весь экран, мой регион своим цветом.
   Без сценариев все действия — формы с переходом обратно на страницу. */

import * as toasts from "../lib/toasts.js";

const STATUS_DELAY = 2500;
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const sortDuration = () => reducedMotion.matches ? 0 : 150;
const MINE_CLASS = "is-mine";
// Пока ряд тянут из панели, у карточек видно место броска.
const DRAGGING_CLASS = "study-dragging";
// Ширина, ниже которой панель — лист (как в layout.css и sheet.js).
const SHEET_WIDTH = "(max-width: 767px)";

/** Корень страницы исследования; адрес правки есть только у владельца. */
const root = () => document.querySelector("[data-study]");

/** Заголовки запроса правки: признак сценария и токен CSRF из hx-headers страницы. */
function headers() {
  let token = "";
  try {
    token = JSON.parse(document.body.getAttribute("hx-headers") || "{}")["X-CSRFToken"] || "";
  } catch (error) {
    token = "";
  }
  return { "X-CSRFToken": token, "X-Study": "1" };
}

/** Строка «Сохранено» у сведений исследования; гаснет сама. */
let statusTimer = null;
let saves = Promise.resolve();
let waiting = 0;
let unconfirmed = false;
const failedConfigurations = new Set();

const changedTimers = new WeakMap();

/** Подтверждение у самой работы, даже когда шапка за пределами экрана. */
function markChange(card, text) {
  if (!card?.isConnected) return;
  let message = card.querySelector("[data-change-summary]");
  if (!message) {
    message = document.createElement("p");
    message.className = "study-change no-print";
    message.dataset.changeSummary = "";
    message.setAttribute("role", "status");
    card.prepend(message);
  }
  message.textContent = text;
  window.clearTimeout(changedTimers.get(card));
  changedTimers.set(card, window.setTimeout(() => message.remove(), 6500));
}

function confirmMove(card) {
  const position = order().indexOf(card.dataset.block) + 1;
  save({ action: "reorder", order: order() }).then(ok => {
    if (ok) markChange(card, root().dataset.labelPosition + " · " + position);
  });
}

function settingChanges(form) {
  const changes = [];
  for (const select of form.querySelectorAll("select[name]")) {
    const original = [...select.options].find(option => option.defaultSelected) || select.options[0];
    const current = select.selectedOptions[0];
    if (original && current && current !== original) {
      changes.push(select.labels[0].textContent + " · " + original.text + " → " + current.text);
    }
  }
  for (const field of form.querySelectorAll("fieldset")) {
    const label = field.querySelector("legend")?.textContent.trim();
    const radio = field.querySelector("input[type=radio]:checked");
    if (radio && !radio.defaultChecked) {
      changes.push(label + " · " + radio.labels[0].textContent.trim());
    }
    if (radio?.name === "regions" && radio.value !== "own") continue;
    const boxes = [...field.querySelectorAll("input[type=checkbox]")];
    const changed = boxes.filter(box => box.checked !== box.defaultChecked);
    if (changed.length) {
      changes.push(...changed.map(box => (box.checked ? "+ " : "− ") + box.labels[0].textContent.trim()));
    }
  }
  return changes.join(" · ");
}

function status(state) {
  const page = root();
  const node = document.querySelector("[data-study-status]");
  if (!page || !node) {
    return;
  }
  node.textContent = page.dataset[state];
  if (state === "labelFailed") toasts.show(page.dataset[state], "error");
  node.classList.toggle("is-failed", state === "labelFailed");
  page.querySelector("[data-study-reload]").hidden = state !== "labelFailed";
  window.clearTimeout(statusTimer);
  if (state === "labelSaved") {
    statusTimer = window.setTimeout(() => {
      node.textContent = "";
    }, STATUS_DELAY);
  }
}

/**
 * Отправить правку без перехода; вернуть, удалась ли она.
 *
 * @param {Record<string, string|string[]>} values поля формы
 */
async function save(values) {
  const page = root();
  if (!page || !page.dataset.study) {
    return false;
  }
  const body = new URLSearchParams();
  Object.entries(values).forEach(([name, value]) => {
    (Array.isArray(value) ? value : [value]).forEach((item) => body.append(name, item));
  });
  waiting += 1;
  status("labelSaving");
  const next = saves.then(async () => {
    let ok = false;
    try {
      const response = await fetch(page.dataset.study, {
        method: "POST",
        headers: headers(),
        body,
        credentials: "same-origin",
        redirect: "error",
      });
      ok = response.ok;
      return ok;
    } catch {
      return false;
    } finally {
      if (values.action === "configure") {
        if (ok) failedConfigurations.delete(values.block);
        else failedConfigurations.add(values.block);
      } else {
        unconfirmed ||= !ok;
      }
      waiting -= 1;
      if (!waiting) {
        status(unconfirmed || failedConfigurations.size ? "labelFailed" : "labelSaved");
      }
    }
  });
  saves = next;
  return next;
}

/* --- Порядок: перетаскивание и «Выше»/«Ниже» ------------------------------------------- */

const cards = () => document.getElementById("study-cards");

function order() {
  const field = cards();
  return field ? [...field.children].map((node) => node.dataset.block).filter(Boolean) : [];
}

/** Графики меняют размер вместе с карточкой. */
function refit() {
  window.dispatchEvent(new Event("resize"));
}

function bindSortable() {
  const field = cards();
  const Sortable = window.Sortable;
  if (!field || !Sortable || !root()?.dataset.study) {
    return;
  }
  field.querySelectorAll("[data-grip]").forEach((grip) => {
    grip.hidden = false;
  });
  if (!field.dataset.sortableReady) {
    field.dataset.sortableReady = "true";
    Sortable.create(field, {
      group: { name: "study", pull: false, put: true },
      handle: "[data-grip]",
      animation: sortDuration(),
      onEnd: (event) => {
        if (event.from === event.to && event.oldIndex !== event.newIndex) {
          confirmMove(event.item);
        }
      },
      onAdd: (event) => {
        const key = event.item.dataset.series;
        const at = String(event.newIndex);
        event.item.remove();
        if (key) {
          drop(key, at);
        }
      },
    });
  }
  // Ряды панели — источник: перетаскивается копия, сама строка остаётся на месте.
  // Пока ряд тянут, у карточек видно место броска «Сравнить».
  document.querySelectorAll("[data-drag-source]").forEach((list) => {
    if (list.dataset.sortableReady) {
      return;
    }
    list.dataset.sortableReady = "true";
    Sortable.create(list, {
      group: { name: "study", pull: "clone", put: false },
      sort: false,
      draggable: "[data-series]",
      delay: 200,
      delayOnTouchOnly: true,
      onStart: () => root()?.classList.add(DRAGGING_CLASS),
      onEnd: () => root()?.classList.remove(DRAGGING_CLASS),
    });
  });
  // Ряд, брошенный на середину карточки, — сравнение с её рядом.
  field.querySelectorAll("[data-card-drop]").forEach((zone) => {
    if (zone.dataset.sortableReady) {
      return;
    }
    zone.dataset.sortableReady = "true";
    Sortable.create(zone, {
      group: { name: "study", pull: false, put: true },
      sort: false,
      onAdd: (event) => {
        const key = event.item.dataset.series;
        event.item.remove();
        const card = zone.closest(".study-card");
        if (key && card) {
          compareDrop(card, key);
        }
      },
    });
  });
}

/** Отправить форму броска: что поставить, какие ряды и куда. */
function submitDrop(values, at) {
  const form = document.getElementById("study-drop");
  if (!form) {
    return;
  }
  Object.entries(values).forEach(([name, value]) => {
    form.elements[name].value = value;
  });
  form.elements.at.value = at;
  form.dataset.at = at;
  form.requestSubmit();
}

/** Ряд, брошенный на поле: карта ряда в место броска. */
function drop(key, at) {
  submitDrop({ do: "view:map", series: key, other: "" }, at);
}

/** Ряд, брошенный на карточку: сравнение с рядом карточки — следом за ней. */
function compareDrop(card, key) {
  const own = card.dataset.series;
  if (!own || own === key) {
    return;
  }
  const at = String([...cards().children].indexOf(card) + 1);
  submitDrop({ do: "answer:comparison", series: own, other: key }, at);
}

/** Новая карточка пришла в конец поля: поставить в место броска и показать. */
function settleNew() {
  const field = cards();
  const fresh = field ? field.querySelector(".is-new:not([data-settled])") : null;
  if (!fresh) {
    return;
  }
  fresh.dataset.settled = "true";
  const form = document.getElementById("study-drop");
  const at = form && form.dataset.at ? Number(form.dataset.at) : null;
  if (at !== null && field.children[at] && field.children[at] !== fresh) {
    field.insertBefore(fresh, field.children[at]);
  }
  if (form) {
    delete form.dataset.at;
  }
  // На телефоне лист панели закрывается: новую карточку видно.
  const panel = document.querySelector(".study-panel.is-open [data-rail-close]");
  if (panel) {
    panel.click();
  }
  markChange(fresh, root().dataset.labelAdded);
  const rect = fresh.getBoundingClientRect();
  const top = document.getElementById("breadcrumbs")?.getBoundingClientRect().bottom ?? 0;
  if (rect.top < top || rect.top > window.innerHeight - 160) {
    fresh.scrollIntoView({ block: "start" });
  }
}

/* --- Меню карточки: ширина, порядок, развернуть ---------------------------------------- */

function onMenuSubmit(event) {
  const form = event.target.closest("[data-card-actions]");
  const submitter = event.submitter;
  if (!form || !submitter || submitter.hasAttribute("hx-post")) {
    return;
  }
  const action = submitter.value;
  const block = form.elements.block.value;
  const card = document.getElementById(`block-${block}`);
  if (!card || !["resize", "report", "up", "down"].includes(action)) {
    return;
  }
  event.preventDefault();
  form.closest("[popover]")?.hidePopover();
  if (action === "report") {
    const off = card.classList.toggle("is-off-report");
    const label = submitter.querySelector("[data-in-label]");
    if (label) {
      label.textContent = off ? label.dataset.outLabel : label.dataset.inLabel;
    }
    save({ action: "report", block }).then(ok => {
      if (ok) markChange(card, root().dataset[off ? "labelExcluded" : "labelIncluded"]);
    });
    return;
  }
  if (action === "resize") {
    const wide = card.classList.toggle("study-card--wide");
    const label = submitter.querySelector("[data-wide-label]");
    if (label) {
      label.textContent = wide ? label.dataset.wideLabel : label.dataset.narrowLabel;
    }
    refit();
    save({ action: "resize", block }).then(ok => {
      if (ok) markChange(card, root().dataset[wide ? "labelWide" : "labelNarrow"]);
    });
    return;
  }
  const sibling = action === "up" ? card.previousElementSibling : card.nextElementSibling;
  if (!sibling) {
    return;
  }
  if (action === "up") {
    sibling.before(card);
  } else {
    sibling.after(card);
  }
  card.querySelector("[popovertarget]")?.focus();
  confirmMove(card);
}

/** Название и пояснение из меню, настройки «Вида»: сохранить и перестроить карточку. */
function onChangeSubmit(event) {
  const form = event.target.closest("[data-card-change]");
  if (!form || !window.htmx) {
    return;
  }
  event.preventDefault();
  if (form.hasAttribute("aria-busy")) return;
  // Повторённое поле (свои регионы карточки) — списком значений.
  const values = {};
  new FormData(form).forEach((value, name) => {
    if (name !== "csrfmiddlewaretoken") {
      values[name] = name in values ? [].concat(values[name], value) : value;
    }
  });
  if (form.hasAttribute("data-card-settings")) {
    applyCardSettings(form, values);
    return;
  }
  form.closest("[popover]")?.hidePopover();
  save(values).then((ok) => {
    const card = document.getElementById(`block-${values.block}`);
    if (!ok || !card) {
      return;
    }
    markChange(card, root().dataset.labelChanged);
    const slot = card.querySelector(".study-card__slot");
    if (slot) {
      window.htmx.ajax("GET", slot.getAttribute("hx-get"), { target: slot, swap: "innerHTML" });
    }
    const note = card.querySelector(".study-note__body");
    if (note && values.text !== undefined) {
      note.textContent = values.text;
    }
  });
}

async function applyCardSettings(form, values) {
  const card = form.closest(".study-card");
  const slot = card.querySelector(".study-card__slot");
  const feedback = card.querySelector("[data-card-feedback]");
  const submit = form.querySelector('button[type="submit"]');
  const error = form.querySelector("[data-card-error]");
  const controls = [...form.querySelectorAll("input:enabled:not([type=hidden]), select:enabled")];
  const labels = root().dataset;
  feedback.textContent = labels.labelSaving;
  feedback.classList.remove("is-failed");
  error.textContent = labels.labelSaving;
  error.hidden = false;
  form.querySelector("[data-card-draft]").hidden = true;
  form.setAttribute("aria-busy", "true");
  submit.setAttribute("aria-disabled", "true");
  controls.forEach((input) => { input.disabled = true; });
  const changes = settingChanges(form);
  const saved = await save(values);
  if (!form.isConnected) return;
  if (!saved) {
    feedback.textContent = error.textContent = labels.labelFailed;
    feedback.classList.add("is-failed");
    form.removeAttribute("aria-busy");
    submit.removeAttribute("aria-disabled");
    controls.forEach((input) => { input.disabled = false; });
    updateRegionLimit(form.querySelector("[data-region-limit]"));
    return;
  }
  const refocus = form.contains(document.activeElement);
  form.closest("[popover]")?.hidePopover();
  let finished = false;
  function finish(successful) {
    if (finished) return;
    finished = true;
    slot.removeEventListener("htmx:afterRequest", afterRefresh);
    feedback.textContent = successful ? labels.labelCardApplied : labels.labelCardStale;
    if (successful && changes) markChange(card, changes);
    if (form.isConnected) {
      form.removeAttribute("aria-busy");
      submit.removeAttribute("aria-disabled");
      controls.forEach((input) => { input.disabled = false; });
      updateRegionLimit(form.querySelector("[data-region-limit]"));
      error.textContent = feedback.textContent;
    }
    if (refocus && document.activeElement === document.body) {
      slot.querySelector(".card-settings__toggle")?.focus({ preventScroll: true });
    }
  }
  function afterRefresh(event) {
    finish(event.detail.successful);
  }
  slot.addEventListener("htmx:afterRequest", afterRefresh);
  window.htmx.ajax("GET", slot.getAttribute("hx-get"), { source: slot, target: slot, swap: "innerHTML" })
    .catch(() => finish(false));
}

function updateRegionLimit(picker) {
  if (!picker || picker.closest('[aria-busy="true"]')) return;
  const inputs = [...picker.querySelectorAll("input[name=territory][type=checkbox]")];
  const count = inputs.filter((input) => input.checked).length;
  const limit = Number(picker.dataset.regionLimit);
  const status = picker.querySelector("[data-region-count]");
  status.textContent = status.dataset.format.replace("{count}", count).replace("{limit}", limit);
  inputs.forEach((input) => { input.disabled = !input.checked && count >= limit; });
}

function bindExpand() {
  if (!document.fullscreenEnabled) {
    return;
  }
  document.querySelectorAll("[data-expand]").forEach((button) => {
    button.hidden = false;
  });
}

function onExpand(event) {
  const button = event.target.closest("[data-expand]");
  if (!button) {
    return;
  }
  const card = button.closest(".study-card");
  button.closest("[popover]")?.hidePopover();
  card?.requestFullscreen?.().catch(() => {});
}

/* --- Правка на месте: название исследования и карточки, текст заметки ------------------ */

/** В пути и меню показываем последнее подтверждённое название исследования. */
async function renameStudy(button, title) {
  button.setAttribute("aria-label", button.dataset.editLabel.replace("__title__", () => title));
  if (!await save({ action: "rename", title }) || !button.isConnected) return;
  document.title = title + " — " + button.dataset.project;
  const crumb = document.querySelector("#breadcrumbs .breadcrumbs__current");
  if (crumb) crumb.textContent = title;
  const input = document.getElementById("study-title");
  if (input) {
    if (input.value === input.defaultValue) input.value = title;
    input.defaultValue = title;
  }
}

function startInplace(button) {
  const kind = button.dataset.inplace;
  const multiline = kind === "text";
  const field = document.createElement(multiline ? "textarea" : "input");
  field.className = multiline ? "textarea inplace__field" : "input inplace__field";
  const original = multiline ? button.innerText.trim() : button.textContent.trim();
  field.value = original;
  field.setAttribute("aria-label", button.getAttribute("aria-label") || "");
  field.maxLength = multiline ? 4000 : 200;
  if (multiline) {
    field.rows = Math.max(3, field.value.split("\n").length);
  }
  button.hidden = true;
  button.after(field);
  field.focus();
  field.select();

  let done = false;
  const finish = (keep) => {
    if (done) {
      return;
    }
    done = true;
    const value = field.value.trim();
    field.remove();
    button.hidden = false;
    button.focus();
    if (!keep || value === original || (kind === "study-title" && !value)) {
      return;
    }
    const shown = value || button.dataset.default || "";
    if (multiline) {
      button.innerText = shown;
    } else {
      button.textContent = shown;
    }
    if (kind === "study-title") {
      renameStudy(button, value);
      return;
    }
    const card = button.closest(".study-card, .study-note");
    save({ action: "change", block: button.dataset.block, [kind]: value }).then(ok => {
      if (ok) markChange(card, root().dataset.labelChanged);
    });
  };
  field.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      event.preventDefault();
      finish(false);
    } else if (event.key === "Enter" && (!multiline || event.ctrlKey || event.metaKey)) {
      event.preventDefault();
      finish(true);
    }
  });
  field.addEventListener("blur", () => finish(true));
}

function onInplace(event) {
  const button = event.target.closest("[data-inplace]");
  if (button && root()?.dataset.study) {
    event.preventDefault();
    startInplace(button);
  }
}

/* --- Мой регион своим цветом ----------------------------------------------------------- */

function markMine(scope = document) {
  const code = root()?.dataset.myRegion;
  if (!code) {
    return;
  }
  scope.querySelectorAll(`[data-territory="${CSS.escape(code)}"]`).forEach((node) => {
    node.classList.add(MINE_CLASS);
  });
}

/* --- Выбор ряда сайта: перечень грузится, когда окно открыто ---------------------------- */

function onPickerToggle(event) {
  const panel = event.target;
  if (panel.id !== "study-site-picker" || event.newState !== "open") {
    return;
  }
  const slot = panel.querySelector("[data-picker-slot]");
  const template = panel.querySelector("#study-site-picker-content");
  if (!slot || !template || slot.childElementCount) {
    return;
  }
  slot.append(template.content.cloneNode(true));
  import("../elements/combobox.js").catch(() => {});
}

/* --- «Сравнить с другим показателем» из меню карточки: выбор второго — в панели ---------- */

function onPickPartner(event) {
  const link = event.target.closest("[data-pick-partner]");
  if (!link) {
    return;
  }
  link.closest("[popover]")?.hidePopover();
  // На телефоне панель — лист: открыть его, чтобы выбор второго показателя было видно.
  const panel = document.getElementById("study-panel");
  if (panel && !panel.classList.contains("is-open") && window.matchMedia(SHEET_WIDTH).matches) {
    document.querySelector("[data-rail-open][aria-controls='study-panel']")?.click();
  }
}

/* --- Новая ссылка показывается сразу ------------------------------------------------------ */

function openNewShare() {
  const share = document.getElementById("study-share");
  if (share && share.querySelector(".own-share-new") && share.showPopover) {
    share.showPopover();
  }
}

/* --------------------------------------------------------------------------------------- */

export function init() {
  if (!root()) {
    return;
  }
  reducedMotion.addEventListener("change", () => {
    const field = cards();
    if (field) window.Sortable?.get(field)?.option("animation", sortDuration());
  });
  document.addEventListener("submit", onMenuSubmit);
  document.addEventListener("submit", onChangeSubmit);
  document.addEventListener("click", onExpand);
  document.addEventListener("click", onInplace);
  document.addEventListener("click", onPickPartner);
  root().querySelector("[data-study-reload]")?.addEventListener("click", () => location.reload());
  document.addEventListener("beforetoggle", onPickerToggle, true);
  document.addEventListener("beforetoggle", (event) => {
    if (event.newState === "open" && event.target instanceof HTMLElement) {
      updateRegionLimit(event.target.querySelector("[data-region-limit]"));
    }
  }, true);
  root().addEventListener("change", (event) => {
    const picker = event.target.closest("[data-region-limit]");
    if (picker && event.target.name === "territory") updateRegionLimit(picker);
    const form = event.target.closest("[data-card-settings]");
    if (form && event.target.matches("input[name], select[name]")) {
      const draft = form.querySelector("[data-card-draft]");
      const changes = settingChanges(form);
      draft.dataset.label ||= draft.textContent;
      draft.textContent = draft.dataset.label + " " + changes;
      draft.hidden = !changes;
      form.querySelector("[data-card-reset]").hidden = !changes;
      form.querySelector("[data-card-error]").hidden = true;
    }
  });
  root().addEventListener("reset", event => {
    const form = event.target.closest("[data-card-settings]");
    if (!form) return;
    form.querySelector("[data-card-draft]").hidden = true;
    form.querySelector("[data-card-reset]").hidden = true;
    queueMicrotask(() => updateRegionLimit(form.querySelector("[data-region-limit]")));
  });
  document.addEventListener("fullscreenchange", refit);
  document.body.addEventListener("htmx:afterSwap", (event) => {
    enableInplace();
    markMine(event.target);
    bindSortable();
    bindExpand();
    settleNew();
  });
  // Заметка добавлена: поле очищается, форма сворачивается.
  // Окно открывается сразу, его содержимое приходит следом: до ответа — «Загружается…»,
  // а не прежнее содержимое для другого показателя.
  document.body.addEventListener("htmx:beforeRequest", (event) => {
    const target = event.detail.target;
    if (!target?.dataset?.waiting || !event.detail.elt.closest?.("[data-dialog-open]")) {
      return;
    }
    const waiting = document.createElement("p");
    waiting.className = "study-card__waiting";
    waiting.textContent = target.dataset.waiting;
    target.replaceChildren(waiting);
  });
  // Показатель, по которому открыто окно, отмечен и в панели.
  document.body.addEventListener("click", (event) => {
    const item = event.target.closest?.('.study-series__item[data-dialog-open="choose-dialog"]');
    if (!item || item.closest(".study-panel")?.querySelector(".study-pick")) {
      return;
    }
    document.querySelectorAll(".study-series__item.is-chosen").forEach((other) => {
      other.classList.remove("is-chosen");
      other.removeAttribute("aria-current");
    });
    item.classList.add("is-chosen");
    item.setAttribute("aria-current", "true");
  });
  document.body.addEventListener("htmx:afterRequest", (event) => {
    const form = event.target.closest?.(".study-add-note__form");
    if (form && event.detail.successful) {
      form.reset();
      form.closest("details")?.removeAttribute("open");
    }
    // Карточка из окна «Добавить карточку» встала на поле — окно закрывается.
    const choose = event.target.closest?.("[data-choose-form]");
    if (choose && event.detail.successful) {
      choose.closest("dialog")?.close();
    }
  });
  enableInplace();
  markMine();
  bindExpand();
  openNewShare();
  if (window.Sortable) {
    bindSortable();
  } else {
    window.addEventListener("load", bindSortable, { once: true });
  }
}

function enableInplace() {
  root()?.querySelectorAll("button[data-inplace]:disabled").forEach((button) => {
    button.disabled = false;
  });
}
