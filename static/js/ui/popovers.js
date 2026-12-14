/* Место всплывающих панелей (popover) у их кнопки; без сценариев панель посреди окна,
   на телефоне — лист. anchor positioning не берём: в Firefox он слишком новый.
   Панель держится за окно (position: fixed) и при прокрутке страницы, рейля или окна
   переставляется за кнопкой: кнопка в закреплённом рейле при прокрутке документа стоит
   на месте, и панель, привязанная к документу, уезжала бы от неё. Под кнопкой места
   нет, а над ней есть — панель встаёт над кнопкой. */

const SHEET_MENU_QUERY = "(max-width: 560px)";
// Зазор между кнопкой и панелью и отступ панели от края окна.
const GAP = 6;
const EDGE = 8;

function invokerOf(panel) {
  return panel.id ? document.querySelector(`[popovertarget="${CSS.escape(panel.id)}"]`) : null;
}

function reset(panel) {
  delete panel.dataset.anchored;
  panel.style.removeProperty("top");
  panel.style.removeProperty("left");
  panel.style.removeProperty("translate");
  panel.style.removeProperty("max-height");
}

/** Поставить панель у кнопки в координатах окна; высота известна, когда панель открыта. */
function position(panel, invoker) {
  const box = invoker.getBoundingClientRect();
  const height = panel.scrollHeight + panel.offsetHeight - panel.clientHeight;
  const below = box.bottom + GAP;
  const roomBelow = window.innerHeight - EDGE - below;
  const roomAbove = box.top - GAP - EDGE;
  const up = height > roomBelow && roomAbove > roomBelow;
  const available = up ? roomAbove : roomBelow;
  const top = up ? box.top - GAP - Math.min(height, available) : below;
  panel.style.top = `${Math.max(top, EDGE)}px`;
  panel.style.maxHeight = `${Math.max(0, available)}px`;
  const viewport = document.documentElement.clientWidth;
  const width = panel.offsetWidth;
  const rightAligned = box.left + box.width / 2 > viewport / 2;
  if (!width) {
    panel.style.left = `${rightAligned ? box.right : box.left}px`;
    panel.style.translate = rightAligned ? "-100% 0" : "none";
    return;
  }
  const left = rightAligned ? box.right - width : box.left;
  panel.style.left = `${Math.max(EDGE, Math.min(left, viewport - width - EDGE))}px`;
  panel.style.removeProperty("translate");
}

function place(panel) {
  const invoker = invokerOf(panel);
  if (
    !invoker ||
    (window.matchMedia(SHEET_MENU_QUERY).matches && !panel.hasAttribute("data-anchor-fixed"))
  ) {
    reset(panel);
    if (invoker && !panel.querySelector(":scope > .popover-head")) {
      const head = document.getElementById("popover-head")?.content.firstElementChild.cloneNode(true);
      if (head) {
        head.firstElementChild.textContent = panel.getAttribute("aria-label") || invoker.textContent.trim();
        panel.prepend(head);
      }
    }
    return;
  }
  panel.dataset.anchored = "";
  position(panel, invoker);
}

/** Открытые привязанные панели — за своими кнопками; кнопка ушла из окна — панель закрыта. */
function follow() {
  document.querySelectorAll(".menu-popover[data-anchored]:popover-open").forEach((panel) => {
    const invoker = invokerOf(panel);
    const box = invoker?.getBoundingClientRect();
    if (!box || box.bottom < 0 || box.top > window.innerHeight || box.width === 0) {
      panel.hidePopover();
      return;
    }
    position(panel, invoker);
  });
}

export function init() {
  trackTapTargets();
  document.addEventListener("click", event => {
    const panel = event.target.closest(".popover-head button")?.closest(":popover-open");
    if (panel) {
      panel.hidePopover();
      invokerOf(panel)?.focus({ preventScroll: true });
    }
  });
  document.addEventListener("focusin", event => {
    document.querySelectorAll(".menu-popover:not([data-anchored]):popover-open").forEach(panel => {
      if (!panel.contains(event.target) && event.target !== invokerOf(panel)) panel.hidePopover();
    });
  });
  // beforetoggle и toggle не всплывают — перехват на погружении покрывает и панели из HTMX.
  document.addEventListener(
    "beforetoggle",
    (event) => {
      const panel = event.target;
      if (event.newState === "open" && panel.classList?.contains("menu-popover")) {
        place(panel);
      }
    },
    true
  );
  // Открытая панель уже имеет высоту (и содержимое, которое сценарии вставляют при
  // открытии): второй расчёт ставит её над кнопкой, если под ней не помещается.
  document.addEventListener(
    "toggle",
    (event) => {
      const panel = event.target;
      if (event.newState === "open" && panel.classList?.contains("menu-popover")) {
        requestAnimationFrame(() => place(panel));
      }
    },
    true
  );
  // Прокрутка документа, рейля или окна (scroll не всплывает — тоже на погружении).
  let pending = false;
  document.addEventListener(
    "scroll",
    () => {
      if (pending) {
        return;
      }
      pending = true;
      requestAnimationFrame(() => {
        pending = false;
        follow();
      });
    },
    { capture: true, passive: true }
  );
  matchMedia(SHEET_MENU_QUERY).addEventListener("change", () => {
    document.querySelectorAll(".menu-popover:popover-open").forEach(panel => panel.hidePopover());
  });
  // При смене ширины окна привязанная панель закрывается; лист — нет: окно меняет
  // высоту, когда выезжает клавиатура.
  window.addEventListener("resize", () => {
    document
      .querySelectorAll(".menu-popover[data-anchored]:popover-open")
      .forEach((panel) => panel.hidePopover());
  });
}

/* Всплывающие элементы и карта открываются при касании фактической цели. */

const TARGET = [
  "select",
  ".combobox__trigger",
  "[popovertarget]:not([popovertargetaction='hide'])",
  "[data-dialog-open]",
  "[data-rail-open]",
  "[data-rail-focus]",
  "[data-map-open]",
  "[data-map-step]",
  "[data-map-reset]",
  "[data-geo-map] a[data-region]",
].join(", ");
const CLICK_DELAY_LIMIT = 500;

function targetAt(element) {
  return element?.closest("label")?.control?.closest(TARGET) || element?.closest(TARGET);
}

function trackTapTargets() {
  let contact = null;
  document.addEventListener("pointerdown", () => {
    contact = null;
  }, true);

  document.addEventListener("touchend", (event) => {
    if (event.touches.length || event.changedTouches.length !== 1) {
      return;
    }
    const touch = event.changedTouches[0];
    const physical = targetAt(document.elementFromPoint(touch.clientX, touch.clientY));
    const target = targetAt(touch.target);
    contact = { target: physical, endedAt: performance.now() };
    if (event.cancelable && target && target !== physical) {
      event.preventDefault();
    }
  }, { capture: true, passive: false });

  // WebKit может перенести только итоговый click, сохранив цель событий касания.
  document.addEventListener("click", (event) => {
    if (!contact || event.detail === 0 || performance.now() - contact.endedAt > CLICK_DELAY_LIMIT) {
      return;
    }
    const target = targetAt(event.target);
    const physical = contact.target;
    contact = null;
    if (target && target !== physical) {
      event.preventDefault();
      event.stopImmediatePropagation();
    }
  }, true);
}
