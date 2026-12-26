/* Быстрый переход и подсказки поля поиска: перебор найденного стрелками, переход по Enter;
   список приходит с сервера, поэтому отмеченная строка ищется в разметке заново. */

import * as dialogs from "./dialogs.js";

const PALETTE_ID = "palette";

/* --- Недавно открытое: при пустом поле; хранится в браузере ------------------------
   Запись помнит язык страницы: в перечне — только страницы языка, на котором он открыт. */

const RECENT_KEY = "regionlens:recent-public";
const RECENT_LIMIT = 6;

const recent = {
  /** Прочитать перечень, пережив испорченную или недоступную запись; записи без языка — отбросить. */
  read() {
    try {
      const stored = JSON.parse(window.localStorage.getItem(RECENT_KEY) || "[]");
      return Array.isArray(stored)
        ? stored.filter((item) => item && item.url && item.title && item.lang)
        : [];
    } catch (error) {
      return [];
    }
  },

  /** Язык текущей страницы. */
  language() {
    return document.documentElement.lang || "ru";
  },

  /** Запомнить открытую страницу. */
  remember() {
    try {
      window.localStorage.removeItem("regionlens:recent");
    } catch (error) {
      return;
    }
    if (!document.getElementById(PALETTE_ID)?.hasAttribute("data-remember-public-page")
        || window.location.search || window.location.hash) {
      return;
    }
    const path = window.location.pathname;

    const title = document.title.split(" — ")[0];
    if (!title) {
      return;
    }

    const lang = recent.language();
    const stored = recent.read().filter((item) => item.url !== path);
    const same = [{ url: path, title: title, lang: lang }, ...stored.filter((item) => item.lang === lang)];
    const other = stored.filter((item) => item.lang !== lang);
    try {
      window.localStorage.setItem(RECENT_KEY, JSON.stringify([...same.slice(0, RECENT_LIMIT), ...other]));
    } catch (error) {
      // Запись недоступна — перечень недавнего необязателен.
    }
  },

  /** Показать перечень в палитре. */
  show(results, title) {
    const lang = recent.language();
    const items = recent.read().filter((item) => item.lang === lang);
    if (!items.length || !results) {
      return;
    }

    const heading = document.createElement("div");
    heading.className = "palette__group-title";
    heading.textContent = title;

    const list = document.createDocumentFragment();
    list.appendChild(heading);
    items.forEach((item) => {
      const link = document.createElement("a");
      link.className = "palette__item";
      link.href = item.url;
      const label = document.createElement("span");
      label.className = "palette__item-title";
      // Название — текстом: из хранилища браузера оно могло вернуться изменённым.
      label.textContent = item.title;
      link.appendChild(label);
      list.appendChild(link);
    });

    results.replaceChildren(list);
  },
};

/** Перечень найденного в палитре или в подсказках поля. */
function items(box = document.getElementById(PALETTE_ID)) {
  return box ? [...box.querySelectorAll(".palette__item")] : [];
}

/** Поле, которому принадлежит перечень: поле палитры или поле с aria-controls на него. */
function fieldOf(box) {
  return box.querySelector(".palette__input") || document.querySelector(`[aria-controls="${box.id}"]`);
}

/**
 * Сообщить программе чтения отмеченную строку (WCAG 4.1.2): перечень — listbox, строки —
 * option, поле указывает на отмеченную через aria-activedescendant. Без отметки — снять.
 */
function expose(box, chosen) {
  const list = box.matches(".palette__results") ? box : box.querySelector(".palette__results");
  const field = fieldOf(box);
  if (!list || !field) {
    return;
  }
  const found = items(box);
  if (!chosen) {
    field.removeAttribute("aria-activedescendant");
    if (!found.length) {
      list.removeAttribute("role");
    }
    return;
  }
  list.setAttribute("role", "listbox");
  found.forEach((item, at) => {
    item.id = item.id || `${list.id}-option-${at}`;
    item.setAttribute("role", "option");
    item.setAttribute("aria-selected", String(item === chosen));
  });
  field.setAttribute("aria-activedescendant", chosen.id);
}

/** Отметить строку под номером классом is-selected, не выходя за границы списка. */
function mark(index, box = document.getElementById(PALETTE_ID)) {
  const found = items(box);
  if (!found.length) {
    if (box) {
      expose(box, null);
    }
    return;
  }
  const chosen = Math.min(Math.max(index, 0), found.length - 1);
  found.forEach((item, at) => item.classList.toggle("is-selected", at === chosen));
  found[chosen].scrollIntoView({ block: "nearest" });
  expose(box, found[chosen]);
}

/** Номер отмеченной строки или −1. */
function current(box) {
  return items(box).findIndex((item) => item.classList.contains("is-selected"));
}

/** Стрелки — перебор строк, Enter — переход по отмеченной; true — клавиша обработана. */
function navigate(event, box) {
  const found = items(box);
  if (!found.length) {
    return false;
  }
  if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    event.preventDefault();
    const step = event.key === "ArrowDown" ? 1 : -1;
    const at = current(box);
    const start = step > 0 ? 0 : found.length - 1;
    mark(at === -1 ? start : at + step, box);
    return true;
  }
  if (event.key === "Enter") {
    const at = current(box);
    if (at !== -1) {
      event.preventDefault();
      found[at].click();
      return true;
    }
  }
  return false;
}

/* --- Поле поиска на странице: подсказки под полем и отбор плиток -------------------- */

/** Показать или скрыть плитки по ключам подходящих показателей; без ключей — все. */
function filterTiles(box) {
  const holder = box.querySelector("[data-find-keys]");
  const keys = holder ? new Set(holder.dataset.findKeys.split(" ").filter(Boolean)) : null;
  let shown = 0;
  document.querySelectorAll("[data-find-key]").forEach((tile) => {
    const on = !keys || keys.has(tile.dataset.findKey);
    tile.hidden = !on;
    shown += on ? 1 : 0;
  });
  document.querySelectorAll("[data-find-section]").forEach((section) => {
    section.hidden = !section.querySelector("[data-find-key]:not([hidden])");
  });
  // Оглавление тем — только по темам, где что-то осталось.
  document.querySelectorAll("[data-toc] a[href^='#']").forEach((link) => {
    const target = document.getElementById(link.hash.slice(1));
    link.parentElement.hidden = Boolean(target && target.hidden);
    const count = link.querySelector(".toc-pills__count");
    if (count && target) {
      count.textContent = target.querySelectorAll("[data-find-key]:not([hidden])").length;
      const option = Array.from(link.closest("[data-toc]").querySelectorAll("option"))
        .find((item) => item.value === link.hash);
      if (option) option.text = link.dataset.tocName.replace(/\d+$/, count.textContent);
    }
  });
  const themes = document.querySelector(".catalog-layout");
  if (themes) {
    themes.hidden = !shown;
    themes.querySelector("[data-toc]")?.dispatchEvent(new Event("toc:filter"));
  }
  const status = document.querySelector("[data-find-status]");
  if (status) {
    status.hidden = !keys;
    status.textContent = !keys ? "" : shown ? `${status.dataset.found} ${shown}` : status.dataset.empty;
  }
}

/** Подсказки под полем: раскрываются по мере ввода, закрываются по Esc и уходу фокуса. */
function initField(form) {
  const field = form.querySelector("input[name='q']");
  const box = form.querySelector(".find-suggest");
  if (!field || !box) {
    return;
  }
  const show = (open) => {
    const visible = open && items(box).length > 0;
    box.hidden = !visible;
    field.setAttribute("aria-expanded", String(visible));
    if (!visible) {
      field.removeAttribute("aria-activedescendant");
    }
  };

  form.addEventListener("htmx:afterSwap", () => {
    // Новый список — без прежней отметки: ссылка на строку старого списка устарела.
    expose(box, null);
    show(document.activeElement === field);
    if (form.hasAttribute("data-find-filter")) {
      filterTiles(box);
    }
  });
  const full = form.hasAttribute("data-find-filter") && document.querySelector("[data-all-series]");
  if (full) {
    field.addEventListener("input", () => {
      const url = new URL(full.href);
      const query = field.value.trim();
      if (query) url.searchParams.set("q", query);
      else url.searchParams.delete("q");
      full.href = url.href;
    });
  }
  field.addEventListener("focus", () => show(true));
  field.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !box.hidden) {
      event.preventDefault();
      show(false);
      return;
    }
    if (box.hidden && (event.key === "ArrowDown" || event.key === "ArrowUp")) {
      show(true);
    }
    // Enter без отмеченной строки отправляет форму — страница результатов.
    if (!box.hidden) {
      navigate(event, box);
    }
  });
  form.addEventListener("focusout", (event) => {
    if (!form.contains(event.relatedTarget)) {
      show(false);
    }
  });
  // Исправление опечатки подставляется в поле.
  box.addEventListener("click", (event) => {
    const suggestion = event.target.closest("[data-palette-suggest]");
    if (suggestion) {
      event.preventDefault();
      field.value = suggestion.dataset.paletteSuggest;
      field.focus();
      field.dispatchEvent(new Event("input", { bubbles: true }));
    }
  });
}

/** Раскрыть палитру, перенеся в её поле знак, набранный на кнопке вызова. */
function openWith(char) {
  dialogs.open(PALETTE_ID);
  const field = document.querySelector(".palette__input");
  if (!field) {
    return;
  }
  field.value = char;
  field.setSelectionRange(char.length, char.length);
  // input вручную: значение изменено из кода.
  field.dispatchEvent(new Event("input", { bubbles: true }));
}

export function init() {
  recent.remember();

  // Ctrl+K или Cmd+K открывает быстрый переход.
  document.addEventListener("keydown", (event) => {
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
      event.preventDefault();
      dialogs.open(PALETTE_ID);
    }
  });

  document.querySelectorAll("[data-find]").forEach(initField);

  const panel = document.getElementById(PALETTE_ID);
  if (!panel) {
    return;
  }

  // Пустая палитра предлагает недавнее при фокусе в поле.
  const field = panel.querySelector(".palette__input");
  const results = panel.querySelector("#palette-results");
  if (field && panel.dataset.recentTitle) {
    field.addEventListener("focus", () => {
      if (!field.value) {
        recent.show(results, panel.dataset.recentTitle);
        mark(0);
      }
    });
  }

  document.querySelectorAll(`[data-dialog-open="${PALETTE_ID}"]`).forEach((trigger) => {
    trigger.addEventListener("keydown", (event) => {
      if (event.ctrlKey || event.metaKey || event.altKey) {
        return;
      }
      // Печатный знак — одна буква; пробел оставлен кнопке.
      if (event.key.length !== 1 || event.key === " ") {
        return;
      }
      event.preventDefault();
      openWith(event.key);
    });
  });

  panel.addEventListener("keydown", (event) => {
    // Esc закрывает палитру с первого нажатия, а не стирает поле.
    if (event.key === "Escape" && panel.open) {
      event.preventDefault();
      panel.close();
      return;
    }
    navigate(event, panel);
  });

  // Исправление опечатки подставляется в поле, палитра остаётся раскрытой.
  panel.addEventListener("click", (event) => {
    const suggestion = event.target.closest("[data-palette-suggest]");
    if (suggestion) {
      event.preventDefault();
      openWith(suggestion.dataset.paletteSuggest);
    }
  });

  // Новый список — без прежней отметки.
  panel.addEventListener("htmx:afterSwap", () => mark(0));
}
