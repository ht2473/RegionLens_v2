/* Отметка текущего раздела в оглавлении: заголовок, последним дошедший до линии чтения —
   нижнего края шапки, строки пути и полосы-пилюль. Прокручивается только само оглавление. */

import { stickyOffset } from "../lib/tokens.js";

// Зазор между полосой-пилюль и заголовком раздела после перехода по ссылке.
const GAP = 24;
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const scrollBehavior = () => reducedMotion.matches ? "instant" : "smooth";

// Доля высоты под линией чтения, в которой раздел уже считается читаемым: при большей
// доле короткий раздел методики уступал бы отметку следующему сразу после перехода к нему.
const READING_SHARE = 0.15;

function addPicker(toc, entries) {
  const select = document.createElement("select");
  select.className = "select toc-pills__picker";
  select.setAttribute("aria-label", toc.dataset.tocPicker);
  select.add(new Option(toc.dataset.tocPicker, ""));
  const groups = new Map();
  entries.forEach(({ link }) => {
    const option = new Option(link.dataset.tocName || link.textContent.trim(), link.hash);
    const group = link.closest("[data-toc-group]");
    if (group && !groups.has(group)) {
      const options = document.createElement("optgroup");
      options.label = group.dataset.tocGroup;
      groups.set(group, options);
      select.append(options);
    }
    (groups.get(group) || select).append(option);
  });
  select.addEventListener("change", () => {
    entries.find(({ link }) => link.hash === select.value)?.link.click();
  });
  toc.prepend(select);
  toc.setAttribute("data-toc-picker-ready", "");
  return select;
}

function watch(toc) {
  const links = [...toc.querySelectorAll('a[href^="#"]')]
    .map((link) => ({ link, target: document.getElementById(decodeURIComponent(link.hash.slice(1))) }))
    .filter((entry) => entry.target);
  if (!links.length) {
    return;
  }

  const bar = toc.classList.contains("toc-pills");
  const strip = bar ? toc.querySelector("ul") || toc : toc;
  const picker = toc.hasAttribute("data-toc-picker") ? addPicker(toc, links) : null;
  const tracksSticky = bar || toc.hasAttribute("data-toc-sticky");
  if (bar) {
    addArrows(toc, strip);
  }
  const initial = links.find(({ link }) => link.getAttribute("aria-current") === "location");
  let current = initial || null;
  // Во время плавной прокрутки после нажатия отметка держится.
  let heldUntil = 0;
  const catalog = toc.classList.contains("catalog-index");
  const narrowReading = matchMedia(catalog ? "(max-width: 900px)" : "(max-width: 767px)");

  function isStickyBar() {
    return (bar || (tracksSticky && narrowReading.matches)) &&
      getComputedStyle(toc).position === "sticky";
  }

  /** Нижний край закреплённой части экрана. */
  function readingLine() {
    return isStickyBar()
      ? Math.max(stickyOffset(), toc.getBoundingClientRect().bottom)
      : stickyOffset();
  }

  /** Отступ заголовка после перехода — по настоящей высоте полосы-пилюль с зазором. */
  function syncOffset() {
    if (tracksSticky) {
      const navHeight = toc.getBoundingClientRect().height;
      const top = stickyOffset();
      toc.toggleAttribute("data-toc-unpinned", narrowReading.matches && top + navHeight > window.innerHeight / 2);
      const height = isStickyBar() ? navHeight : 0;
      const root = document.documentElement.style;
      root.setProperty("--toc-offset", `${top + height + GAP}px`);
      root.setProperty("--toc-bottom", `${top + height}px`);
    }
  }

  /** Показать отмеченную ссылку, прокрутив только само оглавление. */
  function reveal(link) {
    const box = link.getBoundingClientRect();
    const frame = strip.getBoundingClientRect();
    if (bar) {
      if (box.left < frame.left || box.right > frame.right) {
        strip.scrollBy({ left: box.left - frame.left - (frame.width - box.width) / 2, behavior: scrollBehavior() });
      }
    } else if (strip.scrollHeight > strip.clientHeight && (box.top < frame.top || box.bottom > frame.bottom)) {
      strip.scrollBy({ top: box.top - frame.top - (frame.height - box.height) / 2, behavior: scrollBehavior() });
    }
  }

  function mark(entry) {
    if (picker) {
      picker.value = entry?.link.hash || "";
    }
    if (entry === current) {
      return;
    }
    if (current) {
      current.link.classList.remove("is-current");
      current.link.removeAttribute("aria-current");
    }
    current = entry;
    if (current) {
      current.link.classList.add("is-current");
      current.link.setAttribute("aria-current", "location");
      reveal(current.link);
    }
  }

  function update() {
    if (performance.now() < heldUntil) {
      return;
    }
    const available = links.filter(({ target }) => target.getClientRects().length);
    if (picker) {
      links.forEach(({ target }, index) => {
        picker.options[index + 1].disabled = !target.getClientRects().length;
      });
    }
    const line = Math.min(readingLine(), window.innerHeight);
    const reach = line + (window.innerHeight - line) * READING_SHARE;
    let found = null;
    available.forEach((entry) => {
      if (entry.target.getBoundingClientRect().top <= reach) {
        found = entry;
      }
    });
    // Дочитанная до конца страница отмечает последний раздел.
    const root = document.documentElement;
    if (window.scrollY + window.innerHeight >= root.scrollHeight - 2) {
      found = available.at(-1) || null;
    }
    const fallback = catalog ? available[0] : initial;
    mark(found || (available.includes(fallback) ? fallback : null));
  }

  let scheduled = false;
  function schedule() {
    if (!scheduled) {
      scheduled = true;
      window.requestAnimationFrame(() => {
        scheduled = false;
        update();
      });
    }
  }

  // Нажатая ссылка отмечается сразу, не дожидаясь конца плавной прокрутки.
  toc.addEventListener("click", (event) => {
    const link = event.target.closest('a[href^="#"]');
    const entry = link && links.find((item) => item.link === link);
    if (entry) {
      heldUntil = performance.now() + 1500;
      mark(entry);
    }
  });
  toc.addEventListener("focusin", (event) => {
    const control = event.target;
    if (!isStickyBar()) {
      return;
    }
    requestAnimationFrame(() => {
      if (document.activeElement !== control) {
        return;
      }
      const box = control.getBoundingClientRect();
      const top = stickyOffset();
      if (box.bottom <= top) {
        window.scrollBy({ top: box.top - top, behavior: "instant" });
      }
    });
  });
  // По окончании прокрутки отмеченным остаётся нажатое.
  window.addEventListener("scrollend", () => {
    if (heldUntil) {
      heldUntil = 0;
      return;
    }
    update();
  });

  toc.addEventListener("toc:filter", schedule);
  window.addEventListener("scroll", schedule, { passive: true });
  window.addEventListener("resize", () => {
    syncOffset();
    schedule();
  });
  if (tracksSticky && "ResizeObserver" in window) {
    const observer = new ResizeObserver(() => requestAnimationFrame(syncOffset));
    [toc, document.getElementById("breadcrumbs")].forEach((element) => element && observer.observe(element));
  }
  syncOffset();
  update();
}

/** Стрелки у краёв полосы-пилюль: видна та, с чьей стороны есть скрытые пилюли. */
function addArrows(toc, strip) {
  const labels = document.body.dataset;
  const make = (side, label, direction) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = `toc-pills__arrow toc-pills__arrow--${side}`;
    button.title = label || "";
    // Пилюли доступны клавишей Tab, стрелки нужны только указателю.
    button.tabIndex = -1;
    button.setAttribute("aria-hidden", "true");
    button.innerHTML = '<svg aria-hidden="true"><use href="#icon-chevron-down"></use></svg>';
    button.hidden = true;
    button.addEventListener("click", () => {
      strip.scrollBy({ left: direction * strip.clientWidth * 0.7, behavior: scrollBehavior() });
    });
    toc.appendChild(button);
    return button;
  };
  const back = make("back", labels.scrollBack, -1);
  const forward = make("forward", labels.scrollForward, 1);

  function sync() {
    const hidden = strip.scrollWidth - strip.clientWidth;
    back.hidden = strip.scrollLeft <= 1;
    forward.hidden = strip.scrollLeft >= hidden - 1;
  }

  strip.addEventListener("scroll", sync, { passive: true });
  new ResizeObserver(sync).observe(strip);
  sync();
}

export function init() {
  document.querySelectorAll("[data-toc]").forEach(watch);
  document.querySelectorAll("[data-toc-dialog]").forEach((dialog) => {
    if (typeof dialog.showModal !== "function") {
      return;
    }
    const media = matchMedia("(max-width: 1023px)");
    const opener = document.querySelector(`[data-dialog-open="${dialog.id}"]`);
    if (!opener) {
      return;
    }
    opener.hidden = false;
    media.addEventListener("change", () => {
      if (!media.matches && dialog.open) {
        dialog.close();
      }
    });
    dialog.addEventListener("click", (event) => {
      if (
        event.target.closest('a[href^="#"]') &&
        !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
      ) {
        dialog.close();
      }
    });
  });
}
